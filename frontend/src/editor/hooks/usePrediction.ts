import type { Editor } from "@tiptap/react";
import { useEffect, useRef, useState } from "react";
import { aiClient, CancelledError } from "../../ai/aiClient";
import type { NextWord } from "../../api/types";
import { blockText } from "../extensions/AIUnderline";
import { clearPrediction, getPredictionState, setPrediction } from "../extensions/Prediction";

interface Options {
  completionEnabled: boolean;
  nextWordEnabled: boolean;
  debounceMs: number;
  documentId?: string;
}

export interface NextWordPopup {
  words: NextWord[];
  left: number;
  top: number;
}

/** Context-aware sentence prediction (ghost text) and next-word suggestions. */
export function usePrediction(editor: Editor | null, { completionEnabled, nextWordEnabled, debounceMs, documentId }: Options) {
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [popup, setPopup] = useState<NextWordPopup | null>(null);
  const enabled = completionEnabled || nextWordEnabled;

  useEffect(() => {
    if (!editor) return;
    const run = async () => {
      if (editor.isDestroyed) return;
      const { state, view } = editor;
      const { selection } = state;
      if (!selection.empty || !view.hasFocus()) return;
      const $pos = selection.$from;
      const parent = $pos.parent;
      if (!parent.isTextblock || parent.type.name === "codeBlock") return;
      const text = blockText(parent);
      const offset = $pos.parentOffset;
      const before = text.slice(0, offset);
      const after = text.slice(offset);
      if (before.trim().length < 2 || (after && !/^\s/.test(after))) return;
      // Context: previous blocks (closest first, up to ~3000 chars).
      let context = "";
      const blockStart = $pos.before($pos.depth);
      state.doc.nodesBetween(Math.max(0, blockStart - 8000), blockStart, (node) => {
        if (node.isTextblock) {
          context += blockText(node) + "\n";
          return false;
        }
        return true;
      });
      const docAtRequest = state.doc;
      const posAtRequest = selection.from;
      try {
        const result = await aiClient.predict(before, after, context.slice(-3000), documentId);
        if (editor.isDestroyed || editor.state.doc !== docAtRequest || editor.state.selection.from !== posAtRequest) return;
        const completion = completionEnabled ? result.completion : "";
        const words = nextWordEnabled ? result.next_words : [];
        if (!completion && !words.length) return;
        setPrediction(editor.view, posAtRequest, completion, completionEnabled ? result.alternatives : [], words);
        if (words.length) {
          const coords = editor.view.coordsAtPos(posAtRequest);
          setPopup({ words, left: coords.left, top: coords.bottom });
        }
      } catch (error) {
        if (!(error instanceof CancelledError)) console.warn("Prediction failed", error);
      }
    };
    const onUpdate = ({ transaction }: { transaction: import("@tiptap/pm/state").Transaction }) => {
      if (timer.current) clearTimeout(timer.current);
      if (!transaction.docChanged) return;
      aiClient.cancel("predict");
      setPopup(null);
      if (!enabled) return;
      // Typing that matches the ghost text keeps it; nothing to fetch.
      if (getPredictionState(editor.state).text) return;
      timer.current = setTimeout(run, debounceMs);
    };
    const onSelection = () => {
      const s = getPredictionState(editor.state);
      if (s.pos === null || s.pos !== editor.state.selection.from) setPopup(null);
    };
    const onBlur = () => {
      if (timer.current) clearTimeout(timer.current);
      setTimeout(() => {
        if (!editor.isDestroyed && !editor.view.hasFocus()) {
          clearPrediction(editor.view);
          setPopup(null);
        }
      }, 200);
    };
    const onTransaction = () => {
      const s = getPredictionState(editor.state);
      if (!s.nextWords.length) setPopup(null);
    };
    editor.on("update", onUpdate);
    editor.on("selectionUpdate", onSelection);
    editor.on("blur", onBlur);
    editor.on("transaction", onTransaction);
    return () => {
      editor.off("update", onUpdate);
      editor.off("selectionUpdate", onSelection);
      editor.off("blur", onBlur);
      editor.off("transaction", onTransaction);
      if (timer.current) clearTimeout(timer.current);
    };
  }, [editor, enabled, completionEnabled, nextWordEnabled, debounceMs, documentId]);

  return { popup, closePopup: () => setPopup(null) };
}
