import { Extension, Mark, mergeAttributes, type Editor } from "@tiptap/core";
import type { Node as PMNode } from "@tiptap/pm/model";
import type { Transaction } from "@tiptap/pm/state";

/**
 * Tracked changes (Word "w:ins" / "w:del").
 *
 * Insertions and deletions are marks. AI writing suggestions are applied as
 * tracked changes so the user explicitly accepts or rejects each one; tracked
 * changes in imported Word files are preserved and exported back to Word.
 */

declare module "@tiptap/core" {
  interface Commands<ReturnType> {
    trackChanges: {
      acceptChange: () => ReturnType;
      rejectChange: () => ReturnType;
      acceptAllChanges: () => ReturnType;
      rejectAllChanges: () => ReturnType;
      suggestReplacement: (from: number, to: number, text: string, author?: string) => ReturnType;
    };
  }
}

const attrs = {
  author: { default: "", parseHTML: (el: HTMLElement) => el.getAttribute("data-author") || "" },
  date: { default: "", parseHTML: (el: HTMLElement) => el.getAttribute("data-date") || "" },
};

export const Insertion = Mark.create({
  name: "insertion",
  inclusive: false,
  excludes: "deletion",
  addAttributes: () => attrs,
  parseHTML: () => [{ tag: 'ins[data-type="insertion"]' }, { tag: "ins" }],
  renderHTML({ HTMLAttributes, mark }) {
    return ["ins", mergeAttributes(HTMLAttributes, {
      "data-type": "insertion", "data-author": mark.attrs.author, "data-date": mark.attrs.date, class: "wp-insertion",
      title: `Inserted${mark.attrs.author ? " by " + mark.attrs.author : ""}`,
    }), 0];
  },
});

export const Deletion = Mark.create({
  name: "deletion",
  inclusive: false,
  excludes: "insertion",
  addAttributes: () => attrs,
  parseHTML: () => [{ tag: 'del[data-type="deletion"]' }],
  renderHTML({ HTMLAttributes, mark }) {
    return ["del", mergeAttributes(HTMLAttributes, {
      "data-type": "deletion", "data-author": mark.attrs.author, "data-date": mark.attrs.date, class: "wp-deletion",
      title: `Deleted${mark.attrs.author ? " by " + mark.attrs.author : ""}`,
    }), 0];
  },
});

type Range = { from: number; to: number; type: "insertion" | "deletion" };

function collectRanges(doc: PMNode, from: number, to: number): Range[] {
  const ranges: Range[] = [];
  doc.nodesBetween(from, to, (node, pos) => {
    if (!node.isText) return;
    for (const mark of node.marks) {
      if (mark.type.name === "insertion" || mark.type.name === "deletion") {
        ranges.push({ from: pos, to: pos + node.nodeSize, type: mark.type.name });
      }
    }
  });
  return ranges;
}

/** Expand a cursor position to the full contiguous tracked-change range around it. */
function rangesAtSelection(editor: Editor): Range[] {
  const { state } = editor;
  const { from, to, empty } = state.selection;
  if (!empty) return collectRanges(state.doc, from, to);
  const $pos = state.doc.resolve(from);
  const parent = $pos.parent;
  const start = $pos.start();
  const all = collectRanges(state.doc, start, start + parent.content.size);
  // contiguous run touching the cursor
  const hit = all.filter((r) => r.from <= from && r.to >= from);
  if (!hit.length) return [];
  const type = hit[0].type;
  let lo = hit[0].from;
  let hi = hit[0].to;
  let grew = true;
  while (grew) {
    grew = false;
    for (const r of all) {
      if (r.type === type && ((r.to === lo) || (r.from === hi))) {
        if (r.from < lo) { lo = r.from; grew = true; }
        if (r.to > hi) { hi = r.to; grew = true; }
      }
    }
  }
  return [{ from: lo, to: hi, type }];
}

function resolve(tr: Transaction, ranges: Range[], accept: boolean) {
  // Process from the end so positions stay valid.
  const sorted = [...ranges].sort((a, b) => b.from - a.from);
  const schema = tr.doc.type.schema;
  for (const r of sorted) {
    const keepText = (r.type === "insertion") === accept;
    if (keepText) tr.removeMark(r.from, r.to, schema.marks[r.type]);
    else tr.delete(r.from, r.to);
  }
  return tr;
}

export function countTrackedChanges(doc: PMNode): number {
  let count = 0;
  let previousEnd = -1;
  doc.descendants((node, pos) => {
    if (!node.isText) return;
    if (node.marks.some((m) => m.type.name === "insertion" || m.type.name === "deletion")) {
      if (pos !== previousEnd) count += 1;
      previousEnd = pos + node.nodeSize;
    }
  });
  return count;
}

export const TrackChanges = Extension.create({
  name: "trackChangesCommands",
  addCommands() {
    return {
      acceptChange: () => ({ editor, tr, dispatch }) => {
        const ranges = rangesAtSelection(editor);
        if (!ranges.length) return false;
        if (dispatch) dispatch(resolve(tr, ranges, true));
        return true;
      },
      rejectChange: () => ({ editor, tr, dispatch }) => {
        const ranges = rangesAtSelection(editor);
        if (!ranges.length) return false;
        if (dispatch) dispatch(resolve(tr, ranges, false));
        return true;
      },
      acceptAllChanges: () => ({ state, tr, dispatch }) => {
        const ranges = collectRanges(state.doc, 0, state.doc.content.size);
        if (!ranges.length) return false;
        if (dispatch) dispatch(resolve(tr, ranges, true));
        return true;
      },
      rejectAllChanges: () => ({ state, tr, dispatch }) => {
        const ranges = collectRanges(state.doc, 0, state.doc.content.size);
        if (!ranges.length) return false;
        if (dispatch) dispatch(resolve(tr, ranges, false));
        return true;
      },
      suggestReplacement: (from, to, text, author = "AI Assistant") => ({ state, tr, dispatch }) => {
        const schema = state.schema;
        const date = new Date().toISOString();
        const marksAtFrom = state.doc.resolve(from).marks().filter((m) => m.type.name !== "insertion" && m.type.name !== "deletion");
        if (from < to) tr.addMark(from, to, schema.marks.deletion.create({ author, date }));
        if (text) {
          const node = schema.text(text, [...marksAtFrom, schema.marks.insertion.create({ author, date })]);
          tr.insert(to, node);
        }
        if (dispatch) dispatch(tr);
        return true;
      },
    };
  },
});
