import { Mark, mergeAttributes } from "@tiptap/core";
import type { Node as PMNode } from "@tiptap/pm/model";
import { Fragment, Slice } from "@tiptap/pm/model";
import { Plugin, PluginKey } from "@tiptap/pm/state";

/**
 * Review comment anchors.
 *
 * The commented text is wrapped in `<span data-comment-id="…" class="wp-comment">`.
 * The comment itself (text, replies, resolved state) lives on the server, so the
 * mark only records where the thread is anchored. Several comments can overlap.
 * Highlighting is applied by the comments panel for open threads only, so anchors
 * of resolved, deleted or copied-in threads stay invisible.
 */

declare module "@tiptap/core" {
  interface Commands<ReturnType> {
    comment: {
      /** Anchor a comment thread to the current selection. */
      setComment: (commentId: string) => ReturnType;
      /** Remove every anchor of a comment thread from the document. */
      unsetComment: (commentId: string) => ReturnType;
    };
  }
}

export const COMMENT_ID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export const Comment = Mark.create({
  name: "comment",
  inclusive: false,
  excludes: "",
  spanning: true,

  addAttributes() {
    return {
      commentId: {
        default: null,
        parseHTML: (el: HTMLElement) => el.getAttribute("data-comment-id"),
        renderHTML: (attrs: { commentId?: string | null }) => (attrs.commentId ? { "data-comment-id": attrs.commentId } : {}),
      },
    };
  },

  parseHTML() {
    return [{
      tag: "span[data-comment-id]",
      getAttrs: (el) => (COMMENT_ID_RE.test((el as HTMLElement).getAttribute("data-comment-id") || "") ? null : false),
    }];
  },

  renderHTML({ HTMLAttributes }) {
    return ["span", mergeAttributes(HTMLAttributes, { class: "wp-comment" }), 0];
  },

  addCommands() {
    return {
      setComment: (commentId) => ({ state, tr, dispatch }) => {
        const { from, to, empty } = state.selection;
        if (empty || !COMMENT_ID_RE.test(commentId)) return false;
        if (dispatch) dispatch(tr.addMark(from, to, this.type.create({ commentId })));
        return true;
      },
      unsetComment: (commentId) => ({ state, tr, dispatch }) => {
        let found = false;
        state.doc.descendants((node, pos) => {
          if (!node.isInline) return;
          const mark = node.marks.find((m) => m.type === this.type && m.attrs.commentId === commentId);
          if (mark) {
            found = true;
            tr.removeMark(pos, pos + node.nodeSize, mark);
          }
        });
        if (found && dispatch) dispatch(tr);
        return found;
      },
    };
  },

  addProseMirrorPlugins() {
    const type = this.type;
    const strip = (fragment: Fragment): Fragment => {
      const nodes: PMNode[] = [];
      fragment.forEach((node) => {
        let next = node.isText ? node : node.copy(strip(node.content));
        if (next.marks.some((m) => m.type === type)) next = next.mark(next.marks.filter((m) => m.type !== type));
        nodes.push(next);
      });
      return Fragment.fromArray(nodes);
    };
    return [new Plugin({
      key: new PluginKey("commentPaste"),
      props: {
        // Pasted text must not carry comment anchors: a thread belongs to one place in one document.
        transformPasted: (slice) => new Slice(strip(slice.content), slice.openStart, slice.openEnd),
      },
    })];
  },
});

export interface CommentAnchor {
  from: number;
  to: number;
  text: string;
}

/** Where each comment thread is anchored, in document order. */
export function commentAnchors(doc: PMNode): Map<string, CommentAnchor> {
  const anchors = new Map<string, CommentAnchor>();
  doc.descendants((node, pos) => {
    if (!node.isInline) return;
    for (const mark of node.marks) {
      if (mark.type.name !== "comment" || !mark.attrs.commentId) continue;
      const id = mark.attrs.commentId as string;
      const end = pos + node.nodeSize;
      const existing = anchors.get(id);
      if (existing) {
        existing.to = Math.max(existing.to, end);
        existing.from = Math.min(existing.from, pos);
      } else anchors.set(id, { from: pos, to: end, text: "" });
    }
  });
  anchors.forEach((a) => { a.text = doc.textBetween(a.from, a.to, " ", " "); });
  return anchors;
}

/** Ids of the comment threads anchored at a document position (innermost last). */
export function commentIdsAt(doc: PMNode, pos: number): string[] {
  const $pos = doc.resolve(Math.max(0, Math.min(pos, doc.content.size)));
  const marks = $pos.marks().concat($pos.nodeAfter?.marks ?? []);
  return Array.from(new Set(marks.filter((m) => m.type.name === "comment").map((m) => m.attrs.commentId as string)));
}
