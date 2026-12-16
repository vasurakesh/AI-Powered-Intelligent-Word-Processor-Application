import { Extension } from "@tiptap/core";
import { Plugin, PluginKey, type EditorState } from "@tiptap/pm/state";
import { ReplaceStep } from "@tiptap/pm/transform";
import { Decoration, DecorationSet, type EditorView } from "@tiptap/pm/view";
import type { NextWord } from "../../api/types";

/**
 * Inline "ghost text" sentence prediction and next-word suggestions.
 *
 *  Tab        accept the predicted continuation
 *  Esc        dismiss it
 *  Alt+] / [  cycle through alternative predictions
 *  Alt+1..5   insert one of the suggested next words
 *  typing     keeps the prediction while the typed characters match it, otherwise ignores it
 */

export interface PredictionState {
  pos: number | null;
  text: string;
  alternatives: string[];
  index: number;
  nextWords: NextWord[];
  docVersion: number;
}

export const predictionKey = new PluginKey<PredictionState>("prediction");

const EMPTY: PredictionState = { pos: null, text: "", alternatives: [], index: 0, nextWords: [], docVersion: 0 };

type Meta =
  | { type: "set"; pos: number; text: string; alternatives: string[]; nextWords: NextWord[] }
  | { type: "clear" }
  | { type: "cycle"; delta: number };

function ghostWidget(state: PredictionState) {
  const wrapper = document.createElement("span");
  wrapper.className = "wp-ghost";
  wrapper.setAttribute("contenteditable", "false");
  wrapper.setAttribute("aria-hidden", "true");
  wrapper.textContent = state.text;
  const total = state.alternatives.length;
  const hint = document.createElement("span");
  hint.className = "wp-ghost-hint";
  hint.textContent = total > 1 ? `Tab ↹  ·  Alt+] ${state.index + 1}/${total}` : "Tab ↹";
  wrapper.appendChild(hint);
  return wrapper;
}

export const Prediction = Extension.create({
  name: "prediction",
  priority: 1000,

  addProseMirrorPlugins() {
    return [
      new Plugin<PredictionState>({
        key: predictionKey,
        state: {
          init: () => EMPTY,
          apply(tr, value, _old, newState) {
            const meta = tr.getMeta(predictionKey) as Meta | undefined;
            if (meta?.type === "clear") return { ...EMPTY, docVersion: value.docVersion };
            if (meta?.type === "set") {
              const alternatives = [meta.text, ...meta.alternatives.filter((a) => a && a !== meta.text)].filter(Boolean);
              return { pos: meta.pos, text: alternatives[0] || "", alternatives, index: 0, nextWords: meta.nextWords,
                docVersion: value.docVersion };
            }
            if (meta?.type === "cycle" && value.alternatives.length > 1) {
              const index = (value.index + meta.delta + value.alternatives.length) % value.alternatives.length;
              return { ...value, index, text: value.alternatives[index] };
            }
            if (tr.docChanged) {
              const version = value.docVersion + 1;
              if (value.pos !== null && value.text && tr.steps.length === 1 && tr.steps[0] instanceof ReplaceStep) {
                const step = tr.steps[0] as ReplaceStep & { from: number; to: number };
                const inserted = step.slice.content.textBetween(0, step.slice.content.size);
                if (step.from === value.pos && step.to === value.pos && inserted && value.text.startsWith(inserted)) {
                  const rest = value.text.slice(inserted.length);
                  if (rest.trim()) {
                    return { ...value, pos: value.pos + inserted.length, text: rest, alternatives: [rest], index: 0,
                      nextWords: [], docVersion: version };
                  }
                }
              }
              return { ...EMPTY, docVersion: version };
            }
            if (tr.selectionSet && value.pos !== null && newState.selection.from !== value.pos) {
              return { ...EMPTY, docVersion: value.docVersion };
            }
            return value;
          },
        },
        props: {
          decorations(state: EditorState) {
            const s = predictionKey.getState(state);
            if (!s || s.pos === null || !s.text) return null;
            return DecorationSet.create(state.doc, [
              Decoration.widget(s.pos, () => ghostWidget(s), { side: 1, key: `ghost-${s.pos}-${s.index}-${s.text}`, ignoreSelection: true }),
            ]);
          },
          handleKeyDown(view: EditorView, event: KeyboardEvent) {
            const s = predictionKey.getState(view.state);
            if (!s) return false;
            if (event.key === "Tab" && !event.shiftKey && s.pos !== null && s.text) {
              event.preventDefault();
              acceptPrediction(view);
              return true;
            }
            if (event.key === "Escape" && (s.text || s.nextWords.length)) {
              clearPrediction(view);
              return true;
            }
            // event.code keeps the shortcuts working on layouts where Alt changes the typed character (macOS).
            const bracket = event.code === "BracketRight" || event.key === "]" ? 1 : event.code === "BracketLeft" || event.key === "[" ? -1 : 0;
            if (event.altKey && bracket && s.alternatives.length > 1) {
              view.dispatch(view.state.tr.setMeta(predictionKey, { type: "cycle", delta: bracket }));
              return true;
            }
            const digit = /^Digit([1-5])$/.exec(event.code)?.[1] ?? (/^[1-5]$/.test(event.key) ? event.key : null);
            if (event.altKey && digit && s.nextWords.length) {
              const word = s.nextWords[Number(digit) - 1];
              if (word) {
                insertNextWord(view, word);
                return true;
              }
            }
            return false;
          },
        },
      }),
    ];
  },
});

export function setPrediction(view: EditorView, pos: number, text: string, alternatives: string[], nextWords: NextWord[]) {
  view.dispatch(view.state.tr.setMeta(predictionKey, { type: "set", pos, text, alternatives, nextWords }).setMeta("addToHistory", false));
}

export function clearPrediction(view: EditorView) {
  const s = predictionKey.getState(view.state);
  if (s && (s.pos !== null || s.nextWords.length)) {
    view.dispatch(view.state.tr.setMeta(predictionKey, { type: "clear" }).setMeta("addToHistory", false));
  }
}

export function acceptPrediction(view: EditorView) {
  const s = predictionKey.getState(view.state);
  if (!s || s.pos === null || !s.text) return false;
  const tr = view.state.tr.insertText(s.text, s.pos);
  tr.setMeta(predictionKey, { type: "clear" });
  view.dispatch(tr);
  return true;
}

export function insertNextWord(view: EditorView, word: NextWord) {
  const { from } = view.state.selection;
  let insert = word.insert ?? word.word;
  const charBefore = view.state.doc.textBetween(Math.max(0, from - 1), from);
  if (!/[\s]$/.test(charBefore) && !insert.startsWith(" ") && word.insert === undefined && /\w/.test(insert[0])) insert = " " + insert;
  const after = /[.,;:!?]$/.test(insert) ? "" : " ";
  const tr = view.state.tr.insertText(insert + after, from);
  tr.setMeta(predictionKey, { type: "clear" });
  view.dispatch(tr);
  view.focus();
}

export function getPredictionState(state: EditorState) {
  return predictionKey.getState(state) ?? EMPTY;
}
