import type { Editor as CoreEditor } from "@tiptap/core";
import type { Editor } from "@tiptap/react";
import { useCallback, useEffect, useRef, useState } from "react";
import { formatRun, parseUtterance, type Piece } from "./commands";
import { DictationSession, MicrophoneUnavailable, type DictationState } from "./dictation";

export interface DictationApi {
  state: DictationState;
  partial: string;
  level: number;
  error: string;
  /** Last recognised utterance, shown briefly in the bar. */
  lastHeard: string;
  streaming: boolean;
  toggle: () => void;
  stop: () => void;
  clearError: () => void;
}

/** Text of the current paragraph before the cursor (inline nodes count as one character). */
function textBeforeCursor(editor: CoreEditor): string {
  const { $from } = editor.state.selection;
  return $from.parent.textBetween(0, $from.parentOffset, undefined, "\ufffc");
}

interface Inserted { from: number; to: number; text: string }

/** Apply one recognised utterance to the editor at the cursor. Returns false when "stop dictation" was said. */
export function applyUtterance(editor: CoreEditor, utterance: string, engineCapitalises: boolean, last: { current: Inserted | null }): boolean {
  let keepGoing = true;
  let run: Piece[] = [];
  let firstFrom: number | null = null;
  const flush = () => {
    if (!run.length) return;
    const { state } = editor;
    const { from, to } = state.selection;
    const ins = formatRun(run, textBeforeCursor(editor), { engineCapitalises });
    run = [];
    const start = from - ins.deleteBefore;
    const tr = state.tr.insertText(ins.text, start, to);
    editor.view.dispatch(tr.scrollIntoView());
    if (firstFrom === null) firstFrom = start;
  };
  for (const piece of parseUtterance(utterance)) {
    if (piece.kind === "word" || piece.kind === "symbol" || piece.kind === "newSentence") { run.push(piece); continue; }
    flush();
    if (piece.kind === "paragraph") {
      if (firstFrom === null) firstFrom = editor.state.selection.from;
      editor.chain().focus().splitBlock().scrollIntoView().run();
    } else if (piece.kind === "newline") {
      if (firstFrom === null) firstFrom = editor.state.selection.from;
      editor.chain().focus().setHardBreak().scrollIntoView().run();
    } else if (piece.kind === "deleteWord") {
      const before = textBeforeCursor(editor);
      const m = /\S+\s*$/.exec(before);
      if (m) {
        const pos = editor.state.selection.from;
        editor.view.dispatch(editor.state.tr.delete(pos - m[0].length, pos));
      }
      firstFrom = null;
      last.current = null;
    } else if (piece.kind === "scratch") {
      const prev = last.current;
      if (prev && prev.to <= editor.state.doc.content.size && editor.state.doc.textBetween(prev.from, prev.to, "\n", "\ufffc") === prev.text) {
        editor.view.dispatch(editor.state.tr.delete(prev.from, prev.to));
      }
      last.current = null;
      firstFrom = null;
    } else if (piece.kind === "stop") {
      keepGoing = false;
    }
  }
  flush();
  if (firstFrom !== null) {
    const to = editor.state.selection.from;
    last.current = to > firstFrom ? { from: firstFrom, to, text: editor.state.doc.textBetween(firstFrom, to, "\n", "\ufffc") } : null;
  }
  return keepGoing;
}

export function useDictation(editor: Editor | null, enabled: boolean, engine: string): DictationApi {
  const [state, setState] = useState<DictationState>("idle");
  const [partial, setPartial] = useState("");
  const [level, setLevel] = useState(0);
  const [error, setError] = useState("");
  const [lastHeard, setLastHeard] = useState("");
  const [streaming, setStreaming] = useState(true);
  const sessionRef = useRef<DictationSession | null>(null);
  const lastInsert = useRef<Inserted | null>(null);
  const editorRef = useRef(editor);
  editorRef.current = editor;
  const capsRef = useRef(engine === "whisper");
  capsRef.current = engine === "whisper";

  const stop = useCallback(() => sessionRef.current?.stop(), []);

  const start = useCallback(async () => {
    if (!editorRef.current || !enabled) return;
    setError("");
    setLastHeard("");
    lastInsert.current = null;
    const session = new DictationSession({
      onState: setState,
      onPartial: setPartial,
      onLevel: (l) => setLevel((prev) => (Math.abs(prev - l) > 0.02 || l === 0 ? l : prev)),
      onError: setError,
      onReady: (info) => setStreaming(info.streaming),
      onFinal: (text) => {
        const ed = editorRef.current;
        setLastHeard(text);
        if (!ed || ed.isDestroyed || !ed.isEditable) return;
        if (!applyUtterance(ed, text, capsRef.current, lastInsert)) session.stop();
      },
    });
    sessionRef.current = session;
    editorRef.current.commands.focus();
    try {
      await session.start();
    } catch (err) {
      const message = err instanceof Error ? err.message : "Dictation could not start.";
      setError(err instanceof MicrophoneUnavailable && message === "insecure" ? "insecure" : message);
    }
  }, [enabled]);

  const toggle = useCallback(() => {
    const current = sessionRef.current?.current ?? "idle";
    if (current === "idle") void start();
    else stop();
  }, [start, stop]);

  useEffect(() => () => sessionRef.current?.stop(), []);
  useEffect(() => { if (!enabled) sessionRef.current?.stop(); }, [enabled]);

  return { state, partial, level, error, lastHeard, streaming, toggle, stop, clearError: () => setError("") };
}
