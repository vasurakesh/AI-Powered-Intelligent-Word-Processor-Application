import { Mark, mergeAttributes } from "@tiptap/core";

/**
 * Marks placeholder text for Word features the editor cannot represent
 * (charts, SmartArt, equations…). Kept visible so nothing is silently lost.
 */
export const Unsupported = Mark.create({
  name: "unsupported",
  inclusive: false,
  addAttributes() {
    return { kind: { default: "feature", parseHTML: (el) => el.getAttribute("data-unsupported") } };
  },
  parseHTML() {
    return [{ tag: "span[data-unsupported]" }, { tag: "sup[data-unsupported]" }];
  },
  renderHTML({ HTMLAttributes, mark }) {
    return ["span", mergeAttributes(HTMLAttributes, {
      "data-unsupported": mark.attrs.kind,
      class: "wp-unsupported",
      title: "This Word feature is not supported in the browser editor and is shown as a placeholder.",
    }), 0];
  },
});
