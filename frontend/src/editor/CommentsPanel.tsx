import type { Editor } from "@tiptap/react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { errorMessage } from "../api/client";
import { documentsApi } from "../api/endpoints";
import type { CommentThread, DocComment } from "../api/types";
import { ConfirmDialog, Spinner } from "../components/Modal";
import { useToast } from "../context/ToastContext";
import { formatDateTime, relativeTime } from "../utils/format";
import { COMMENT_ID_RE, commentAnchors, commentIdsAt, type CommentAnchor } from "./extensions/Comment";

/** A request from the ribbon / shortcut to start a new comment on the current selection. */
export interface NewCommentRequest {
  nonce: number;
}

interface Draft {
  from: number;
  to: number;
  quote: string;
}

const POLL_MS = 30_000;

export function sortThreads(threads: CommentThread[], anchors: Map<string, CommentAnchor>): CommentThread[] {
  return [...threads].sort((a, b) => {
    const pa = anchors.get(a.id)?.from ?? Number.MAX_SAFE_INTEGER;
    const pb = anchors.get(b.id)?.from ?? Number.MAX_SAFE_INTEGER;
    if (pa !== pb) return pa - pb;
    return a.created_at.localeCompare(b.created_at);
  });
}

/** CSS that highlights the anchors of open threads (and the active one more strongly). */
export function highlightCss(openIds: string[], activeId: string | null): string {
  const safe = openIds.filter((id) => COMMENT_ID_RE.test(id));
  let css = safe.length
    ? `${safe.map((id) => `.wp-document span[data-comment-id="${id}"]`).join(",")}{background-color:var(--wp-comment-bg);border-bottom:2px solid var(--wp-comment-line);}`
    : "";
  if (activeId && safe.includes(activeId)) {
    css += `.wp-document span[data-comment-id="${activeId}"]{background-color:var(--wp-comment-bg-active);}`;
  }
  return css;
}

export function CommentsPanel({ editor, documentId, open, onClose, canAnchor, request, onOpenCountChange }: {
  editor: Editor;
  documentId: string;
  open: boolean;
  onClose: () => void;
  /** True when the user can edit the document, so comments are anchored to the selected text. */
  canAnchor: boolean;
  request: NewCommentRequest | null;
  onOpenCountChange?: (count: number) => void;
}) {
  const { notify } = useToast();
  const [threads, setThreads] = useState<CommentThread[] | null>(null);
  const [loadError, setLoadError] = useState("");
  const [anchors, setAnchors] = useState<Map<string, CommentAnchor>>(() => commentAnchors(editor.state.doc));
  const [activeId, setActiveId] = useState<string | null>(null);
  const [showResolved, setShowResolved] = useState(false);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [draftText, setDraftText] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState<{ thread: CommentThread; reply?: DocComment } | null>(null);
  const listRef = useRef<HTMLDivElement>(null);

  // ------------------------------------------------------------- loading
  const load = useCallback(async () => {
    try {
      const data = await documentsApi.comments(documentId);
      setThreads(data);
      setLoadError("");
    } catch (e) {
      setLoadError(errorMessage(e, "Unable to load comments."));
    }
  }, [documentId]);

  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (!open) return;
    void load();
    const t = setInterval(() => { if (document.visibilityState === "visible") void load(); }, POLL_MS);
    return () => clearInterval(t);
  }, [open, load]);

  // ---------------------------------------------- anchors and active thread
  useEffect(() => {
    let t: ReturnType<typeof setTimeout>;
    const onUpdate = () => { clearTimeout(t); t = setTimeout(() => setAnchors(commentAnchors(editor.state.doc)), 250); };
    const onSelection = () => {
      const ids = commentIdsAt(editor.state.doc, editor.state.selection.from);
      if (ids.length) setActiveId(ids[ids.length - 1]);
    };
    editor.on("update", onUpdate);
    editor.on("selectionUpdate", onSelection);
    return () => { editor.off("update", onUpdate); editor.off("selectionUpdate", onSelection); clearTimeout(t); };
  }, [editor]);

  const openThreads = useMemo(() => (threads || []).filter((t) => !t.resolved), [threads]);
  useEffect(() => { onOpenCountChange?.(openThreads.length); }, [openThreads.length, onOpenCountChange]);

  useEffect(() => {
    if (!open || !activeId) return;
    listRef.current?.querySelector(`[data-thread-id="${activeId}"]`)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [activeId, open]);

  // ------------------------------------------------------- new comment
  useEffect(() => {
    if (!request) return;
    const { from, to, empty } = editor.state.selection;
    let quote = empty ? "" : editor.state.doc.textBetween(from, to, " ", " ");
    if (!quote) quote = window.getSelection()?.toString() || "";
    setDraft({ from, to: empty ? from : to, quote: quote.replace(/\s+/g, " ").trim() });
    setDraftText("");
    setActiveId(null);
    // `request` changes only when the user asks for a new comment.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [request]);

  const submitDraft = async () => {
    if (!draft || !draftText.trim()) return;
    setBusy(true);
    try {
      const thread = await documentsApi.addComment(documentId, draftText.trim(), draft.quote);
      const stillThere = draft.to > draft.from && draft.to <= editor.state.doc.content.size
        && editor.state.doc.textBetween(draft.from, draft.to, " ", " ").replace(/\s+/g, " ").trim() === draft.quote;
      if (canAnchor && stillThere) {
        editor.chain().setTextSelection({ from: draft.from, to: draft.to }).setComment(thread.id).run();
        setAnchors(commentAnchors(editor.state.doc));
      }
      setThreads((prev) => [...(prev || []), thread]);
      setActiveId(thread.id);
      setDraft(null);
      setDraftText("");
    } catch (e) {
      notify(errorMessage(e, "Could not add the comment."), "danger");
    } finally {
      setBusy(false);
    }
  };

  // ------------------------------------------------------- thread actions
  const replaceThread = (thread: CommentThread) =>
    setThreads((prev) => (prev || []).map((t) => (t.id === thread.id ? thread : t)));

  const reply = async (thread: CommentThread, body: string) => {
    const created = await documentsApi.replyComment(documentId, thread.id, body);
    replaceThread({ ...thread, resolved: false, resolved_by: null, resolved_at: null, replies: [...thread.replies, created] });
  };

  const setResolved = async (thread: CommentThread, resolved: boolean) => {
    try {
      replaceThread(await documentsApi.updateComment(documentId, thread.id, { resolved }) as CommentThread);
      if (resolved && activeId === thread.id) setActiveId(null);
    } catch (e) {
      notify(errorMessage(e), "danger");
    }
  };

  const editComment = async (thread: CommentThread, comment: DocComment, body: string) => {
    const updated = await documentsApi.updateComment(documentId, comment.id, { body });
    if (comment.id === thread.id) replaceThread(updated as CommentThread);
    else replaceThread({ ...thread, replies: thread.replies.map((r) => (r.id === comment.id ? updated as DocComment : r)) });
  };

  const doDelete = async () => {
    if (!confirmDelete) return;
    const { thread, reply: target } = confirmDelete;
    setConfirmDelete(null);
    try {
      await documentsApi.deleteComment(documentId, (target ?? thread).id);
      if (target) {
        replaceThread({ ...thread, replies: thread.replies.filter((r) => r.id !== target.id) });
      } else {
        setThreads((prev) => (prev || []).filter((t) => t.id !== thread.id));
        if (canAnchor) editor.commands.unsetComment(thread.id);
      }
    } catch (e) {
      notify(errorMessage(e), "danger");
    }
  };

  const select = (thread: CommentThread) => {
    setActiveId(thread.id);
    const anchor = anchors.get(thread.id);
    if (anchor && anchor.to <= editor.state.doc.content.size) {
      editor.chain().setTextSelection({ from: anchor.from, to: anchor.to }).scrollIntoView().run();
    }
  };

  const visible = sortThreads((threads || []).filter((t) => showResolved || !t.resolved), anchors);
  const css = highlightCss(openThreads.map((t) => t.id), activeId);

  return (
    <>
      <style data-testid="comment-highlights">{css}</style>
      {open && (
        <aside className="comments-panel" aria-label="Comments" data-testid="comments-panel">
          <div className="comments-panel-header">
            <i className="bi bi-chat-left-text" />
            <strong className="me-auto">Comments</strong>
            <div className="form-check form-switch mb-0 small" title="Show resolved comments">
              <input id="show-resolved" className="form-check-input" type="checkbox" checked={showResolved}
                onChange={(e) => setShowResolved(e.target.checked)} />
              <label className="form-check-label" htmlFor="show-resolved">Resolved</label>
            </div>
            <button className="btn btn-sm btn-link text-reset p-0 ms-2" aria-label="Close comments" onClick={onClose}><i className="bi bi-x-lg" /></button>
          </div>
          <div className="comments-panel-body" ref={listRef}>
            {draft && (
              <div className="comment-card active" data-testid="comment-draft">
                {draft.quote
                  ? <div className="comment-quote" title={draft.quote}>{draft.quote}</div>
                  : <div className="small text-body-secondary mb-1">Comment on the whole document. Select text first to comment on it.</div>}
                {draft.quote && !canAnchor && (
                  <div className="small text-body-secondary mb-1">You can view only, so the comment quotes the text without marking it.</div>
                )}
                <textarea className="form-control form-control-sm" rows={3} autoFocus placeholder="Write a comment…" value={draftText}
                  maxLength={5000} onChange={(e) => setDraftText(e.target.value)} data-testid="comment-draft-input"
                  onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); void submitDraft(); } }} />
                <div className="d-flex justify-content-end gap-2 mt-2">
                  <button className="btn btn-sm btn-light" onClick={() => setDraft(null)}>Cancel</button>
                  <button className="btn btn-sm btn-primary" disabled={busy || !draftText.trim()} onClick={() => void submitDraft()}
                    data-testid="comment-post">Comment</button>
                </div>
              </div>
            )}
            {threads === null && !loadError && <Spinner small label="Loading comments…" />}
            {loadError && <div className="alert alert-warning py-2 small">{loadError} <button className="btn btn-link btn-sm p-0" onClick={() => void load()}>Retry</button></div>}
            {threads !== null && visible.length === 0 && !draft && (
              <div className="text-body-secondary small text-center py-4">
                {threads.length ? "All comments are resolved." : "No comments yet. Select some text and choose New Comment."}
              </div>
            )}
            {visible.map((thread) => (
              <ThreadCard key={thread.id} thread={thread} anchor={anchors.get(thread.id)} active={activeId === thread.id}
                onSelect={() => select(thread)} onReply={(body) => reply(thread, body)} onResolve={(r) => void setResolved(thread, r)}
                onEdit={(c, body) => editComment(thread, c, body)}
                onDelete={(c) => setConfirmDelete(c.id === thread.id ? { thread } : { thread, reply: c })} />
            ))}
          </div>
        </aside>
      )}
      <ConfirmDialog open={confirmDelete !== null} danger confirmLabel="Delete"
        title={confirmDelete?.reply ? "Delete reply" : "Delete comment"}
        message={confirmDelete?.reply ? "Delete this reply?" : "Delete this comment and all of its replies?"}
        onConfirm={() => void doDelete()} onCancel={() => setConfirmDelete(null)} />
    </>
  );
}

function ThreadCard({ thread, anchor, active, onSelect, onReply, onResolve, onEdit, onDelete }: {
  thread: CommentThread;
  anchor?: CommentAnchor;
  active: boolean;
  onSelect: () => void;
  onReply: (body: string) => Promise<void>;
  onResolve: (resolved: boolean) => void;
  onEdit: (comment: DocComment, body: string) => Promise<void>;
  onDelete: (comment: DocComment) => void;
}) {
  const { notify } = useToast();
  const [replyText, setReplyText] = useState("");
  const [sending, setSending] = useState(false);
  const quote = anchor?.text.replace(/\s+/g, " ").trim() || thread.quote;
  const anchorMissing = !anchor && Boolean(thread.quote);

  const sendReply = async () => {
    if (!replyText.trim()) return;
    setSending(true);
    try {
      await onReply(replyText.trim());
      setReplyText("");
    } catch (e) {
      notify(errorMessage(e, "Could not send the reply."), "danger");
    } finally {
      setSending(false);
    }
  };

  return (
    <div className={`comment-card ${active ? "active" : ""} ${thread.resolved ? "resolved" : ""}`} data-thread-id={thread.id}
      data-testid="comment-thread" onClick={onSelect}>
      {quote && (
        <div className={`comment-quote ${anchorMissing ? "missing" : ""}`} title={anchorMissing ? "The commented text is no longer in the document" : quote}>
          {quote}
        </div>
      )}
      <CommentBody comment={thread} onEdit={(body) => onEdit(thread, body)} onDelete={() => onDelete(thread)}
        extra={thread.can_resolve && (
          <button className="btn btn-sm btn-link p-0 text-reset" title={thread.resolved ? "Reopen" : "Resolve"}
            aria-label={thread.resolved ? "Reopen comment" : "Resolve comment"} data-testid="comment-resolve"
            onClick={(e) => { e.stopPropagation(); onResolve(!thread.resolved); }}>
            <i className={`bi bi-${thread.resolved ? "arrow-counterclockwise" : "check2-circle"}`} />
          </button>
        )} />
      {thread.resolved && (
        <div className="small text-success mt-1"><i className="bi bi-check2-circle me-1" />
          Resolved{thread.resolved_by ? ` by ${thread.resolved_by.name}` : ""}{thread.resolved_at ? ` · ${relativeTime(thread.resolved_at)}` : ""}
        </div>
      )}
      {thread.replies.length > 0 && (
        <div className="comment-replies">
          {thread.replies.map((r) => (
            <CommentBody key={r.id} comment={r} onEdit={(body) => onEdit(r, body)} onDelete={() => onDelete(r)} />
          ))}
        </div>
      )}
      {active && (
        <div className="d-flex gap-1 mt-2" onClick={(e) => e.stopPropagation()}>
          <input className="form-control form-control-sm" placeholder={thread.resolved ? "Reply to reopen…" : "Reply…"} value={replyText}
            maxLength={5000} onChange={(e) => setReplyText(e.target.value)} data-testid="comment-reply-input"
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); void sendReply(); } }} />
          <button className="btn btn-sm btn-primary" disabled={sending || !replyText.trim()} aria-label="Send reply"
            onClick={() => void sendReply()} data-testid="comment-reply-send"><i className="bi bi-send" /></button>
        </div>
      )}
    </div>
  );
}

function CommentBody({ comment, onEdit, onDelete, extra }: {
  comment: DocComment;
  onEdit: (body: string) => Promise<void>;
  onDelete: () => void;
  extra?: React.ReactNode;
}) {
  const { notify } = useToast();
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(comment.body);
  const name = comment.author?.name || comment.author_name || "Unknown user";
  const initials = name.split(/\s+/).slice(0, 2).map((p) => p[0]?.toUpperCase() ?? "").join("");

  const save = async () => {
    if (!text.trim()) return;
    try {
      await onEdit(text.trim());
      setEditing(false);
    } catch (e) {
      notify(errorMessage(e, "Could not save the comment."), "danger");
    }
  };

  return (
    <div className="comment-item">
      <div className="d-flex align-items-center gap-2">
        <span className="comment-avatar" aria-hidden>{initials}</span>
        <div className="min-w-0 me-auto">
          <div className="comment-author text-truncate">{name}</div>
          <div className="comment-time" title={formatDateTime(comment.created_at)}>
            {relativeTime(comment.created_at)}{comment.edited ? " · edited" : ""}
          </div>
        </div>
        {extra}
        {comment.can_edit && !editing && (
          <button className="btn btn-sm btn-link p-0 text-reset" title="Edit" aria-label="Edit comment"
            onClick={(e) => { e.stopPropagation(); setText(comment.body); setEditing(true); }}><i className="bi bi-pencil" /></button>
        )}
        {comment.can_delete && (
          <button className="btn btn-sm btn-link p-0 text-reset" title="Delete" aria-label="Delete comment" data-testid="comment-delete"
            onClick={(e) => { e.stopPropagation(); onDelete(); }}><i className="bi bi-trash" /></button>
        )}
      </div>
      {editing ? (
        <div className="mt-1" onClick={(e) => e.stopPropagation()}>
          <textarea className="form-control form-control-sm" rows={3} value={text} maxLength={5000} autoFocus onChange={(e) => setText(e.target.value)} />
          <div className="d-flex justify-content-end gap-2 mt-1">
            <button className="btn btn-sm btn-light" onClick={() => setEditing(false)}>Cancel</button>
            <button className="btn btn-sm btn-primary" disabled={!text.trim()} onClick={() => void save()}>Save</button>
          </div>
        </div>
      ) : (
        <div className="comment-text">{comment.body}</div>
      )}
    </div>
  );
}
