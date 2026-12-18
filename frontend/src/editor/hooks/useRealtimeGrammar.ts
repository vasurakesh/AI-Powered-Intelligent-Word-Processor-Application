import type { Editor } from "@tiptap/react";
import { useCallback, useEffect, useRef, useState } from "react";
import { aiClient, CancelledError } from "../../ai/aiClient";
import type { AIIssue } from "../../api/types";
import { setBlockIssues, textBlocks, clearIssues, type TextBlock } from "../extensions/AIUnderline";

interface Options {
  enabled: boolean;
  debounceMs: number;
  documentId?: string;
  ignored: Set<string>;
  personalWords: Set<string>;
  /** Run the second, Grammarly-style pass with the local language model. */
  llmProofread?: boolean;
}

export interface ProofreadStatus {
  /** Blocks still waiting for the local AI check. */
  pending: number;
  /** The local AI is checking a block right now. */
  running: boolean;
  /** Last error from the local AI server (instant checks keep working). */
  error: string;
}

const MAX_BLOCKS_PER_REQUEST = 40;
const CACHE_LIMIT = 5000;
const PROOFREAD_IDLE_MS = 1200;

/** Key used to remember issues the user chose to ignore (rule + text), so they stay hidden. */
export const ignoreKey = (issue: AIIssue) => `${issue.rule}|${issue.original.toLowerCase()}`;

export const isRewrite = (issue: AIIssue) => issue.rule === "LLM_REWRITE";

/**
 * Combine the instant (built-in) issues with the local-LLM proofreading of the same block.
 * The language model understands context, so where both flag the same words its suggestion wins, and
 * built-in spelling flags are dropped once the model has checked the block. Other built-in findings the
 * model did not cover are kept. Sentence rewrites may overlap anything.
 */
export function mergeIssues(builtin: AIIssue[], llm: AIIssue[] | undefined): AIIssue[] {
  if (!llm) return builtin;
  const fixes = llm.filter((i) => !isRewrite(i));
  // The model reads the whole sentence, so a word it accepted (a name, jargon, "Sandboxing") is not a typo.
  const kept = builtin.filter((b) => b.type !== "spelling" && !fixes.some((l) => b.start < l.end && l.start < b.end));
  return [...fixes, ...kept, ...llm.filter(isRewrite)].sort((a, b) => a.start - b.start || a.end - b.end);
}

const wordCount = (text: string) => (text.match(/[A-Za-z]{2,}/g) || []).length;

/**
 * Incremental, debounced grammar/spelling analysis in two passes:
 *  1. instant built-in checks for every changed block (fast, while typing);
 *  2. when a local LLM is configured, Grammarly-style proofreading of finished blocks, nearest to the
 *     cursor first, one block at a time. The server caches results per sentence, so only new or edited
 *     sentences reach the model.
 * Results are cached by block text so undo/redo, copy-paste and re-opened documents reuse them.
 */
export function useRealtimeGrammar(editor: Editor | null, { enabled, debounceMs, documentId, ignored, personalWords, llmProofread = false }: Options) {
  const cache = useRef(new Map<string, AIIssue[]>());
  const llmCache = useRef(new Map<string, AIIssue[]>());
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const proofTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const running = useRef(false);
  const rerun = useRef(false);
  const proofRunning = useRef(false);
  const lastEdit = useRef(0);
  const failedAt = useRef(0);
  const [status, setStatus] = useState<ProofreadStatus>({ pending: 0, running: false, error: "" });

  const filterIssues = useCallback((issues: AIIssue[], text: string, cursorOffset: number | null) =>
    issues.filter((issue) => {
      if (ignored.has(ignoreKey(issue))) return false;
      if (issue.type === "spelling" && personalWords.has(issue.original.toLowerCase())) return false;
      // Do not flag the word that is still being typed.
      if (cursorOffset !== null && issue.end === cursorOffset && !/\s/.test(text[cursorOffset] ?? " ") && issue.type === "spelling") return false;
      return true;
    }), [ignored, personalWords]);

  const cursorOffsetIn = (block: TextBlock, cursor: number) =>
    cursor > block.pos && cursor < block.pos + block.node.nodeSize ? cursor - block.pos - 1 : null;

  const needsProofread = useCallback((block: TextBlock) =>
    llmProofread && block.node.type.name !== "codeBlock" && wordCount(block.text) >= 3 && !llmCache.current.has(block.text),
  [llmProofread]);

  // ------------------------------------------------------------------ LLM pass
  const proofread = useCallback(async () => {
    if (!editor || editor.isDestroyed || !enabled || !llmProofread || proofRunning.current) return;
    const idle = Date.now() - lastEdit.current;
    if (idle < PROOFREAD_IDLE_MS) {
      proofTimer.current = setTimeout(() => void proofread(), PROOFREAD_IDLE_MS - idle + 20);
      return;
    }
    const state = editor.state;
    const cursor = state.selection.from;
    const waiting = textBlocks(state.doc).filter(needsProofread);
    // The paragraph being typed is checked once its sentence is finished (or the cursor leaves it).
    const ready = waiting.filter((b) => cursorOffsetIn(b, cursor) === null || /[.!?]["')”’]?\s*$/.test(b.text));
    setStatus((s) => ({ ...s, pending: waiting.length, running: false }));
    if (!ready.length) return;
    ready.sort((a, b) => Math.abs(a.pos - cursor) - Math.abs(b.pos - cursor));
    const block = ready[0];
    proofRunning.current = true;
    setStatus((s) => ({ ...s, running: true }));
    let again = false;
    try {
      const response = await aiClient.proofread([{ id: "0", text: block.text }], documentId);
      const result = response.results[0];
      if (result?.error) {
        failedAt.current = Date.now();
        setStatus((s) => ({ ...s, error: result.error! }));
      } else if (result) {
        failedAt.current = 0;
        if (llmCache.current.size > CACHE_LIMIT) llmCache.current.clear();
        llmCache.current.set(block.text, result.issues);
        setStatus((s) => (s.error ? { ...s, error: "" } : s));
        if (editor.isDestroyed) return;
        const updates: { pos: number; text: string; issues: AIIssue[] }[] = [];
        const curCursor = editor.state.selection.from;
        for (const b of textBlocks(editor.state.doc)) {
          if (b.text !== block.text) continue;
          const builtin = cache.current.get(`${b.kind}|${b.text}`);
          if (!builtin) continue;
          updates.push({ pos: b.pos, text: b.text, issues: filterIssues(mergeIssues(builtin, result.issues), b.text, cursorOffsetIn(b, curCursor)) });
        }
        if (updates.length) setBlockIssues(editor.view, updates);
        again = true;
      }
    } catch (error) {
      if (!(error instanceof CancelledError)) {
        failedAt.current = Date.now();
        setStatus((s) => ({ ...s, error: error instanceof Error ? error.message : "The local AI check failed." }));
      }
    } finally {
      proofRunning.current = false;
      setStatus((s) => ({ ...s, running: false }));
      // After a failure, wait before trying again so a stopped AI server is not hammered.
      if (again) proofTimer.current = setTimeout(() => void proofread(), 30);
      else if (failedAt.current) proofTimer.current = setTimeout(() => void proofread(), 30_000);
    }
  }, [editor, enabled, llmProofread, documentId, needsProofread, filterIssues]);

  const scheduleProofread = useCallback((delay = PROOFREAD_IDLE_MS) => {
    if (!llmProofread) return;
    if (proofTimer.current) clearTimeout(proofTimer.current);
    proofTimer.current = setTimeout(() => void proofread(), delay);
  }, [llmProofread, proofread]);

  // ------------------------------------------------------------- instant pass
  const analyze = useCallback(async () => {
    if (!editor || editor.isDestroyed || !enabled) return;
    if (running.current) {
      rerun.current = true;
      return;
    }
    running.current = true;
    try {
      const state = editor.state;
      const blocks = textBlocks(state.doc).filter((b) => b.text.trim().length > 1 && b.node.type.name !== "codeBlock");
      const cursor = state.selection.from;
      const apply: { pos: number; text: string; issues: AIIssue[] }[] = [];
      const missing: typeof blocks = [];
      for (const block of blocks) {
        const cached = cache.current.get(`${block.kind}|${block.text}`);
        if (cached) apply.push({ pos: block.pos, text: block.text,
          issues: filterIssues(mergeIssues(cached, llmCache.current.get(block.text)), block.text, cursorOffsetIn(block, cursor)) });
        else missing.push(block);
      }
      if (apply.length) setBlockIssues(editor.view, apply);
      if (!missing.length) return;
      // Prioritise blocks closest to the cursor.
      missing.sort((a, b) => Math.abs(a.pos - cursor) - Math.abs(b.pos - cursor));
      const batch = missing.slice(0, MAX_BLOCKS_PER_REQUEST);
      const nearIndex = blocks.findIndex((b) => b.pos >= cursor);
      const ctxBlocks = blocks.slice(Math.max(0, nearIndex - 15), nearIndex + 15);
      const context = ctxBlocks.map((b) => b.text).join("\n").slice(-6000);
      const payload = batch.map((b, i) => {
        const inBlock = cursor > b.pos && cursor < b.pos + b.node.nodeSize;
        return { id: String(i), text: b.text, kind: b.kind, complete: !inBlock || /[.!?]\s*$/.test(b.text) };
      });
      const response = await aiClient.analyze(payload, context, documentId);
      if (editor.isDestroyed) return;
      const latest = textBlocks(editor.state.doc);
      const byText = new Map<string, typeof latest>();
      latest.forEach((b) => {
        const list = byText.get(b.text) ?? [];
        list.push(b);
        byText.set(b.text, list);
      });
      const updates: { pos: number; text: string; issues: AIIssue[] }[] = [];
      const curCursor = editor.state.selection.from;
      response.results.forEach((result) => {
        const sent = batch[Number(result.id)];
        if (!sent) return;
        if (cache.current.size > CACHE_LIMIT) cache.current.clear();
        cache.current.set(`${sent.kind}|${sent.text}`, result.issues);
        for (const block of byText.get(sent.text) ?? []) {
          updates.push({ pos: block.pos, text: block.text,
            issues: filterIssues(mergeIssues(result.issues, llmCache.current.get(block.text)), block.text, cursorOffsetIn(block, curCursor)) });
        }
      });
      if (updates.length) setBlockIssues(editor.view, updates);
      if (missing.length > batch.length) rerun.current = true;
    } catch (error) {
      if (!(error instanceof CancelledError)) {
        // Analysis failures are non-fatal: the editor keeps working without underlines.
        console.warn("Grammar analysis failed", error);
      }
    } finally {
      running.current = false;
      if (rerun.current) {
        rerun.current = false;
        timer.current = setTimeout(analyze, 50);
      } else {
        scheduleProofread();
      }
    }
  }, [editor, enabled, documentId, filterIssues, scheduleProofread]);

  const schedule = useCallback((delay = debounceMs) => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(analyze, delay);
  }, [analyze, debounceMs]);

  useEffect(() => {
    if (!editor) return;
    if (!enabled) {
      clearIssues(editor.view);
      return;
    }
    const onUpdate = ({ transaction }: { transaction: import("@tiptap/pm/state").Transaction }) => {
      if (!transaction.docChanged) return;
      lastEdit.current = Date.now();
      // Sentence or paragraph completed => analyse quickly; otherwise wait for a typing pause.
      const { from } = editor.state.selection;
      const lastChar = editor.state.doc.textBetween(Math.max(0, from - 1), from, "\n", "\n");
      const quick = /[.!?;:]/.test(lastChar) || transaction.getMeta("paste") || transaction.steps.length > 3;
      aiClient.cancel("analyze");
      schedule(quick ? Math.min(150, debounceMs) : debounceMs);
    };
    editor.on("update", onUpdate);
    schedule(300);
    return () => {
      editor.off("update", onUpdate);
      if (timer.current) clearTimeout(timer.current);
      if (proofTimer.current) clearTimeout(proofTimer.current);
    };
  }, [editor, enabled, schedule, debounceMs]);

  // Re-apply filters when the ignore list / dictionary changes.
  useEffect(() => {
    if (editor && enabled) schedule(10);
  }, [ignored, personalWords, editor, enabled, schedule]);

  return {
    reanalyze: () => schedule(0),
    clearCache: () => { cache.current.clear(); llmCache.current.clear(); },
    proofreadStatus: status,
  };
}
