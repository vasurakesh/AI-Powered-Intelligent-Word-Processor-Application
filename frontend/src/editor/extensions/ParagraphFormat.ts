import { Extension } from "@tiptap/core";

declare module "@tiptap/core" {
  interface Commands<ReturnType> {
    paragraphFormat: {
      setLineHeight: (value: string | null) => ReturnType;
      setParagraphSpacing: (before: number | null, after: number | null) => ReturnType;
      increaseIndent: () => ReturnType;
      decreaseIndent: () => ReturnType;
      setFirstLineIndent: (pt: number | null) => ReturnType;
      clearParagraphFormat: () => ReturnType;
    };
  }
}

const TYPES = ["paragraph", "heading"];
const INDENT_STEP_PT = 36;

function ptFrom(value: string | null | undefined): number | null {
  if (!value) return null;
  const m = value.trim().match(/^(-?[\d.]+)\s*(pt|px|em|rem|cm|mm|in)?$/);
  if (!m) return null;
  const n = parseFloat(m[1]);
  const unit = m[2] || "px";
  const factor: Record<string, number> = { pt: 1, px: 0.75, em: 11, rem: 11, cm: 28.35, mm: 2.835, in: 72 };
  return Math.round(n * factor[unit] * 10) / 10;
}

/** Paragraph-level formatting stored as inline styles (Word-compatible). */
export const ParagraphFormat = Extension.create({
  name: "paragraphFormat",

  addGlobalAttributes() {
    return [
      {
        types: TYPES,
        attributes: {
          lineHeight: {
            default: null,
            parseHTML: (el) => el.style.lineHeight || null,
            renderHTML: (attrs) => (attrs.lineHeight ? { style: `line-height: ${attrs.lineHeight}` } : {}),
          },
          spacingBefore: {
            default: null,
            parseHTML: (el) => ptFrom(el.style.marginTop),
            renderHTML: (attrs) => (attrs.spacingBefore != null ? { style: `margin-top: ${attrs.spacingBefore}pt` } : {}),
          },
          spacingAfter: {
            default: null,
            parseHTML: (el) => ptFrom(el.style.marginBottom),
            renderHTML: (attrs) => (attrs.spacingAfter != null ? { style: `margin-bottom: ${attrs.spacingAfter}pt` } : {}),
          },
          indent: {
            default: 0,
            parseHTML: (el) => {
              const pt = ptFrom(el.style.marginLeft);
              return pt ? Math.max(0, Math.round(pt / INDENT_STEP_PT)) : 0;
            },
            renderHTML: (attrs) => (attrs.indent ? { style: `margin-left: ${attrs.indent * INDENT_STEP_PT}pt` } : {}),
          },
          firstLineIndent: {
            default: null,
            parseHTML: (el) => ptFrom(el.style.textIndent),
            renderHTML: (attrs) => (attrs.firstLineIndent ? { style: `text-indent: ${attrs.firstLineIndent}pt` } : {}),
          },
          backgroundColor: {
            default: null,
            parseHTML: (el) => el.style.backgroundColor || null,
            renderHTML: (attrs) => (attrs.backgroundColor ? { style: `background-color: ${attrs.backgroundColor}` } : {}),
          },
        },
      },
    ];
  },

  addCommands() {
    const updateAll = (fn: (attrs: Record<string, unknown>) => Record<string, unknown>) =>
      ({ tr, state, dispatch }: { tr: import("@tiptap/pm/state").Transaction; state: import("@tiptap/pm/state").EditorState; dispatch?: (tr: import("@tiptap/pm/state").Transaction) => void }) => {
        const { from, to } = state.selection;
        let changed = false;
        state.doc.nodesBetween(from, to, (node, pos) => {
          if (TYPES.includes(node.type.name)) {
            tr.setNodeMarkup(pos, undefined, { ...node.attrs, ...fn(node.attrs) });
            changed = true;
          }
        });
        if (changed && dispatch) dispatch(tr);
        return changed;
      };
    return {
      setLineHeight: (value) => updateAll(() => ({ lineHeight: value })),
      setParagraphSpacing: (before, after) => updateAll(() => ({ spacingBefore: before, spacingAfter: after })),
      increaseIndent: () => ({ editor, ...rest }) => {
        if (editor.isActive("listItem")) return editor.commands.sinkListItem("listItem");
        return updateAll((a) => ({ indent: Math.min(((a.indent as number) || 0) + 1, 10) }))(rest);
      },
      decreaseIndent: () => ({ editor, ...rest }) => {
        if (editor.isActive("listItem")) return editor.commands.liftListItem("listItem");
        return updateAll((a) => ({ indent: Math.max(((a.indent as number) || 0) - 1, 0) }))(rest);
      },
      setFirstLineIndent: (pt) => updateAll(() => ({ firstLineIndent: pt })),
      clearParagraphFormat: () => updateAll(() => ({ lineHeight: null, spacingBefore: null, spacingAfter: null, indent: 0,
        firstLineIndent: null, backgroundColor: null })),
    };
  },

  addKeyboardShortcuts() {
    return {
      Tab: () => {
        // Tab is reserved for accepting AI predictions; the prediction plugin handles it first.
        if (this.editor.isActive("listItem")) return this.editor.commands.sinkListItem("listItem");
        return false;
      },
      "Shift-Tab": () => (this.editor.isActive("listItem") ? this.editor.commands.liftListItem("listItem") : false),
      "Mod-]": () => this.editor.commands.increaseIndent(),
      "Mod-[": () => this.editor.commands.decreaseIndent(),
    };
  },
});
