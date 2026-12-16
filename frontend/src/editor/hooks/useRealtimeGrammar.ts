import type { Editor } from "@tiptap/react";
import { useCallback, useEffect, useRef } from "react";
import { aiClient, CancelledError } from "../../ai/aiClient";
import type { AIIssue } from "../../api/types";
import { setBlockIssues, textBlocks, clearIssues } from "../extensions/AIUnderline";

interface Options {
  enabled: boolean;
  debounceMs: number;
  documentId?: string;
  ignored: Set<string>;
  personalWords: Set<string>;
}

const MAX_BLOCKS_PER_REQUEST = 40;
const CACHE_LIMIT = 5000;

/** Key used to remember issues the user chose to ignore (rule + text), so they stay hidden. */
export const ignoreKey = (issue: AIIssue) => `${issue.rule}|${issue.original.toLowerCase()}`;

/**
 * Incremental, debounced grammar/spelling analysis.
 * Only blocks whose text changed since the last analysis are sent; results are
 * cached by block text so undo/redo, copy-paste and re-opened documents reuse them.
 */
export function useRealtimeGrammar(editor: Editor | null, { enabled, debounceMs, documentId, ignored, personalWords }: Options) {
  const cache = useRef(new Map<string, AIIssue[]>());
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const running = useRef(false);
  const rerun = useRef(false);

  const filterIssues = useCallback((issues: AIIssue[], text: string, cursorOffset: number | null) =>
    issues.filter((issue) => {
      if (ignored.has(ignoreKey(issue))) return false;
      if (issue.type === "spelling" && personalWords.has(issue.original.toLowerCase())) return false;
      // Do not flag the word that is still being typed.
      if (cursorOffset !== null && issue.end === cursorOffset && !/\s/.test(text[cursorOffset] ?? " ") && issue.type === "spelling") return false;
      return true;
    }), [ignored, personalWords]);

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
        const key = `${block.kind}|${block.text}`;
        const cached = cache.current.get(key);
        const inBlock = cursor > block.pos && cursor < block.pos + block.node.nodeSize;
        const cursorOffset = inBlock ? cursor - block.pos - 1 : null;
        if (cached) apply.push({ pos: block.pos, text: block.text, issues: filterIssues(cached, block.text, cursorOffset) });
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
          const inBlock = curCursor > block.pos && curCursor < block.pos + block.node.nodeSize;
          updates.push({ pos: block.pos, text: block.text, issues: filterIssues(result.issues, block.text, inBlock ? curCursor - block.pos - 1 : null) });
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
      }
    }
  }, [editor, enabled, documentId, filterIssues]);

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
    };
  }, [editor, enabled, schedule, debounceMs]);

  // Re-apply filters when the ignore list / dictionary changes.
  useEffect(() => {
    if (editor && enabled) schedule(10);
  }, [ignored, personalWords, editor, enabled, schedule]);

  return { reanalyze: () => schedule(0), clearCache: () => cache.current.clear() };
}
