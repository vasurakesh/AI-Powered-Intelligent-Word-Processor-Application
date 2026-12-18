import { Editor } from "@tiptap/core";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { CommentThread } from "../api/types";
import { editorExtensions } from "../editor/extensions";
import { commentAnchors, commentIdsAt } from "../editor/extensions/Comment";
import { DEFAULT_LAYOUT } from "../utils/layout";

const api = {
  comments: vi.fn(), addComment: vi.fn(), replyComment: vi.fn(), updateComment: vi.fn(), deleteComment: vi.fn(),
};
vi.mock("../api/endpoints", () => ({ documentsApi: api }));
const { CommentsPanel, highlightCss, sortThreads } = await import("../editor/CommentsPanel");
const { ToastProvider } = await import("../context/ToastContext");

const ID1 = "11111111-1111-4111-8111-111111111111";
const ID2 = "22222222-2222-4222-8222-222222222222";

let editor: Editor | null = null;
function makeEditor(html: string) {
  const element = document.createElement("div");
  document.body.appendChild(element);
  editor = new Editor({
    element, content: html,
    extensions: editorExtensions({ getLayout: () => DEFAULT_LAYOUT, onPagesChange: vi.fn(), onHeaderFooterClick: vi.fn(), onIssueClick: vi.fn(), paginate: false }),
  });
  return editor;
}

function thread(partial: Partial<CommentThread>): CommentThread {
  return {
    id: ID1, parent: null, author: { id: 1, username: "alice", name: "Alice Smith" }, author_name: "Alice Smith", body: "Note",
    quote: "", edited: false, resolved: false, resolved_by: null, resolved_at: null, created_at: "2026-12-17T05:00:00Z",
    updated_at: "2026-12-17T05:00:00Z", can_edit: true, can_delete: true, can_resolve: true, replies: [], ...partial,
  };
}

afterEach(() => {
  editor?.destroy();
  editor = null;
  document.body.innerHTML = "";
  vi.clearAllMocks();
});

describe("comment anchors", () => {
  it("anchors a comment to the selection and round-trips through HTML", () => {
    const ed = makeEditor("<p>Hello brave new world</p>");
    ed.chain().setTextSelection({ from: 7, to: 12 }).setComment(ID1).run();
    expect(ed.getHTML()).toContain(`<span data-comment-id="${ID1}" class="wp-comment">brave</span>`);
    const anchors = commentAnchors(ed.state.doc);
    expect(anchors.get(ID1)).toMatchObject({ from: 7, to: 12, text: "brave" });
    expect(commentIdsAt(ed.state.doc, 9)).toEqual([ID1]);

    const again = makeEditor(ed.getHTML());
    expect(commentAnchors(again.state.doc).get(ID1)?.text).toBe("brave");
  });

  it("allows overlapping comments and removes one without the other", () => {
    const ed = makeEditor("<p>Hello brave new world</p>");
    ed.chain().setTextSelection({ from: 1, to: 12 }).setComment(ID1).run();
    ed.chain().setTextSelection({ from: 7, to: 16 }).setComment(ID2).run();
    expect(commentIdsAt(ed.state.doc, 9).sort()).toEqual([ID1, ID2]);
    expect(ed.commands.unsetComment(ID1)).toBe(true);
    const anchors = commentAnchors(ed.state.doc);
    expect(anchors.has(ID1)).toBe(false);
    expect(anchors.get(ID2)?.text).toBe("brave new");
  });

  it("does not extend the anchor when typing after it, and ignores bad ids", () => {
    const ed = makeEditor("<p>Hello world</p>");
    ed.chain().setTextSelection({ from: 1, to: 6 }).setComment(ID1).run();
    ed.chain().setTextSelection(6).insertContent("XYZ").run();
    expect(commentAnchors(ed.state.doc).get(ID1)?.text).toBe("Hello");
    expect(ed.chain().setTextSelection({ from: 1, to: 3 }).setComment("not-an-id").run()).toBe(false);
    const parsed = makeEditor('<p><span data-comment-id="evil">x</span></p>');
    expect(commentAnchors(parsed.state.doc).size).toBe(0);
  });
});

describe("comments panel helpers", () => {
  it("orders threads by position in the document, then by date", () => {
    const anchors = new Map([[ID2, { from: 3, to: 5, text: "" }], [ID1, { from: 10, to: 12, text: "" }]]);
    const loose = thread({ id: "33333333-3333-4333-8333-333333333333", created_at: "2026-01-01T00:00:00Z" });
    const sorted = sortThreads([thread({ id: ID1 }), loose, thread({ id: ID2 })], anchors);
    expect(sorted.map((t) => t.id)).toEqual([ID2, ID1, loose.id]);
  });

  it("only highlights valid ids of open threads", () => {
    const css = highlightCss([ID1, 'x"]{}body{color:red'], ID1);
    expect(css).toContain(`span[data-comment-id="${ID1}"]`);
    expect(css).not.toContain("body{");
    expect(highlightCss([], null)).toBe("");
  });
});

describe("CommentsPanel", () => {
  it("adds a comment on the selected text and anchors it", async () => {
    const ed = makeEditor("<p>Hello brave new world</p>");
    api.comments.mockResolvedValue([]);
    api.addComment.mockResolvedValue(thread({ id: ID1, body: "Too bold?", quote: "brave" }));
    ed.commands.setTextSelection({ from: 7, to: 12 });
    const counts: number[] = [];
    render(<ToastProvider><CommentsPanel editor={ed as never} documentId="doc" open onClose={vi.fn()} canAnchor
      request={{ nonce: 1 }} onOpenCountChange={(n) => counts.push(n)} /></ToastProvider>);
    const input = await screen.findByTestId("comment-draft-input");
    fireEvent.change(input, { target: { value: "Too bold?" } });
    await act(async () => { fireEvent.click(screen.getByTestId("comment-post")); });
    expect(api.addComment).toHaveBeenCalledWith("doc", "Too bold?", "brave");
    expect(ed.getHTML()).toContain(`data-comment-id="${ID1}"`);
    await screen.findByText("Too bold?");
    expect(counts.at(-1)).toBe(1);
  });

  it("viewers comment without changing the document", async () => {
    const ed = makeEditor("<p>Hello world</p>");
    api.comments.mockResolvedValue([]);
    api.addComment.mockResolvedValue(thread({ id: ID1, body: "Hmm", quote: "world" }));
    ed.commands.setTextSelection({ from: 7, to: 12 });
    render(<ToastProvider><CommentsPanel editor={ed as never} documentId="doc" open onClose={vi.fn()} canAnchor={false}
      request={{ nonce: 1 }} /></ToastProvider>);
    fireEvent.change(await screen.findByTestId("comment-draft-input"), { target: { value: "Hmm" } });
    await act(async () => { fireEvent.click(screen.getByTestId("comment-post")); });
    expect(api.addComment).toHaveBeenCalledWith("doc", "Hmm", "world");
    expect(ed.getHTML()).not.toContain("data-comment-id");
  });

  it("replies, resolves and hides resolved threads", async () => {
    const ed = makeEditor(`<p><span data-comment-id="${ID1}">Hello</span> world</p>`);
    const t = thread({ id: ID1, body: "Check this" });
    api.comments.mockResolvedValue([t]);
    api.replyComment.mockResolvedValue({ ...t, id: ID2, parent: ID1, body: "Done" });
    api.updateComment.mockResolvedValue({ ...t, resolved: true, replies: [] });
    render(<ToastProvider><CommentsPanel editor={ed as never} documentId="doc" open onClose={vi.fn()} canAnchor request={null} /></ToastProvider>);
    fireEvent.click(await screen.findByText("Check this"));
    // Clicking a thread selects its anchored text.
    expect(ed.state.selection.from).toBe(1);
    expect(ed.state.selection.to).toBe(6);
    fireEvent.change(screen.getByTestId("comment-reply-input"), { target: { value: "Done" } });
    await act(async () => { fireEvent.click(screen.getByTestId("comment-reply-send")); });
    expect(api.replyComment).toHaveBeenCalledWith("doc", ID1, "Done");
    expect(await screen.findByText("Done")).toBeInTheDocument();
    await act(async () => { fireEvent.click(screen.getByTestId("comment-resolve")); });
    expect(api.updateComment).toHaveBeenCalledWith("doc", ID1, { resolved: true });
    await waitFor(() => expect(screen.queryByText("Check this")).not.toBeInTheDocument());
    expect(screen.getByText("All comments are resolved.")).toBeInTheDocument();
    expect(screen.getByTestId("comment-highlights").textContent).toBe("");
  });

  it("deleting a thread removes its anchor", async () => {
    const ed = makeEditor(`<p><span data-comment-id="${ID1}">Hello</span> world</p>`);
    api.comments.mockResolvedValue([thread({ id: ID1, body: "Remove me" })]);
    api.deleteComment.mockResolvedValue({});
    render(<ToastProvider><CommentsPanel editor={ed as never} documentId="doc" open onClose={vi.fn()} canAnchor request={null} /></ToastProvider>);
    await screen.findByText("Remove me");
    fireEvent.click(screen.getByTestId("comment-delete"));
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Delete" })); });
    expect(api.deleteComment).toHaveBeenCalledWith("doc", ID1);
    expect(ed.getHTML()).not.toContain("data-comment-id");
  });
});
