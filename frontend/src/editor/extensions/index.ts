import type { AnyExtension } from "@tiptap/core";
import StarterKit from "@tiptap/starter-kit";
import { TextStyle, Color, FontFamily, FontSize } from "@tiptap/extension-text-style";
import Highlight from "@tiptap/extension-highlight";
import TextAlign from "@tiptap/extension-text-align";
import Subscript from "@tiptap/extension-subscript";
import Superscript from "@tiptap/extension-superscript";
import { Table, TableCell, TableHeader, TableRow } from "@tiptap/extension-table";
import { CharacterCount, Placeholder } from "@tiptap/extensions";
import Collaboration from "@tiptap/extension-collaboration";
import CollaborationCaret from "@tiptap/extension-collaboration-caret";
import type { CollabSession, CollabUser } from "../../collab/collabSession";
import type { Layout } from "../../api/types";
import { AIUnderline, type IssueClick } from "./AIUnderline";
import { PageBreak } from "./PageBreak";
import { Pagination } from "./Pagination";
import { ParagraphFormat } from "./ParagraphFormat";
import { Prediction } from "./Prediction";
import { ResizableImage } from "./ResizableImage";
import { Deletion, Insertion, TrackChanges } from "./TrackChanges";
import { Unsupported } from "./Unsupported";

export interface EditorExtensionOptions {
  getLayout: () => Layout;
  onPagesChange: (pages: number) => void;
  onHeaderFooterClick: (part: "header" | "footer") => void;
  onIssueClick: (click: IssueClick) => void;
  paginate?: boolean;
  /** Real-time co-editing: the shared document replaces local content and history. */
  collaboration?: { session: CollabSession; user: CollabUser };
  /** false shows the continuous "Normal" view: same line breaks, no page boundaries. */
  isPageView?: () => boolean;
}

/** Rich-text formatting extensions shared by the main editor and the header/footer editor. */
export function formattingExtensions(opts: { history?: boolean } = {}): AnyExtension[] {
  return [
    StarterKit.configure({
      heading: { levels: [1, 2, 3, 4, 5, 6] },
      link: { openOnClick: false, autolink: true, defaultProtocol: "https", HTMLAttributes: { target: "_blank", rel: "noopener noreferrer" } },
      // With co-editing, undo/redo come from the Collaboration extension (only your own edits are undone).
      undoRedo: opts.history === false ? false : { depth: 500 },
    }),
    TextStyle,
    Color,
    FontFamily,
    FontSize,
    Highlight.configure({ multicolor: true }),
    TextAlign.configure({ types: ["heading", "paragraph"], alignments: ["left", "center", "right", "justify"] }),
    Subscript,
    Superscript,
    ParagraphFormat,
    Unsupported,
  ];
}

export function editorExtensions(options: EditorExtensionOptions): AnyExtension[] {
  const collab = options.collaboration;
  const list: AnyExtension[] = [
    ...formattingExtensions({ history: !collab }),
    Table.configure({ resizable: true, allowTableNodeSelection: true }),
    TableRow,
    TableHeader,
    TableCell,
    ResizableImage,
    PageBreak,
    Insertion,
    Deletion,
    TrackChanges,
    CharacterCount,
    Placeholder.configure({ placeholder: "Start typing your document…" }),
    AIUnderline.configure({ onIssueClick: options.onIssueClick }),
    Prediction,
  ];
  if (collab) {
    list.push(
      Collaboration.configure({ document: collab.session.doc, field: "default" }),
      CollaborationCaret.configure({ provider: collab.session.provider, user: collab.user }),
    );
  }
  if (options.paginate !== false) {
    list.push(Pagination.configure({
      getLayout: options.getLayout,
      onPagesChange: options.onPagesChange,
      onHeaderFooterClick: options.onHeaderFooterClick,
      isPageView: options.isPageView ?? (() => true),
    }));
  }
  return list;
}
