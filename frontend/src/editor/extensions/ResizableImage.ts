import Image from "@tiptap/extension-image";

/** Inline image with width/height attributes (preserved in DOCX import/export). */
export const ResizableImage = Image.extend({
  inline: true,
  group: "inline",
  draggable: true,
  addAttributes() {
    return {
      ...this.parent?.(),
      width: {
        default: null,
        parseHTML: (el) => el.getAttribute("width") || (el as HTMLElement).style.width?.replace("px", "") || null,
        renderHTML: (attrs) => (attrs.width ? { width: attrs.width } : {}),
      },
      height: {
        default: null,
        parseHTML: (el) => el.getAttribute("height"),
        renderHTML: (attrs) => (attrs.height ? { height: attrs.height } : {}),
      },
    };
  },
}).configure({ allowBase64: true });
