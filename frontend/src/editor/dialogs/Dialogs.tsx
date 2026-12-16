import { EditorContent, useEditor, type Editor } from "@tiptap/react";
import { useEffect, useMemo, useState } from "react";
import { errorMessage } from "../../api/client";
import { authApi, documentsApi } from "../../api/endpoints";
import type { ImportWarning, Layout, PageNumbers, Permission, Share, Version } from "../../api/types";
import { Modal, Spinner } from "../../components/Modal";
import { useToast } from "../../context/ToastContext";
import { formatBytes, formatDateTime } from "../../utils/format";
import { formattingExtensions } from "../extensions";
import { blockText } from "../extensions/AIUnderline";
import { countTrackedChanges } from "../extensions/TrackChanges";

interface Base {
  open: boolean;
  onClose: () => void;
}

// ------------------------------------------------------------------ link
export function LinkDialog({ open, onClose, editor }: Base & { editor: Editor }) {
  const [url, setUrl] = useState("");
  const [text, setText] = useState("");
  useEffect(() => {
    if (!open) return;
    setUrl((editor.getAttributes("link").href as string) || "");
    const { from, to } = editor.state.selection;
    setText(editor.state.doc.textBetween(from, to, " "));
  }, [open, editor]);
  const apply = () => {
    let href = url.trim();
    if (!href) return;
    if (!/^(https?:|mailto:|tel:|#|\/)/i.test(href)) href = `https://${href}`;
    const { empty } = editor.state.selection;
    if (empty) {
      editor.chain().focus().insertContent({ type: "text", text: text || href, marks: [{ type: "link", attrs: { href } }] }).run();
    } else {
      editor.chain().focus().extendMarkRange("link").setLink({ href }).run();
    }
    onClose();
  };
  return (
    <Modal open={open} onClose={onClose} title="Insert hyperlink" icon="link-45deg" footer={<>
      {editor.isActive("link") && <button className="btn btn-sm btn-outline-danger me-auto" onClick={() => { editor.chain().focus().extendMarkRange("link").unsetLink().run(); onClose(); }}>Remove link</button>}
      <button className="btn btn-sm btn-outline-secondary" onClick={onClose}>Cancel</button>
      <button className="btn btn-sm btn-primary" onClick={apply} disabled={!url.trim()}>Apply</button>
    </>}>
      <div className="mb-2">
        <label className="form-label small">Text to display</label>
        <input className="form-control form-control-sm" value={text} onChange={(e) => setText(e.target.value)}
          disabled={!editor.state.selection.empty} />
      </div>
      <label className="form-label small">Address</label>
      <input className="form-control form-control-sm" placeholder="https://intranet.example/page" value={url}
        onChange={(e) => setUrl(e.target.value)} onKeyDown={(e) => e.key === "Enter" && apply()} data-testid="link-url" />
    </Modal>
  );
}

// -------------------------------------------------------------- paragraph
export function ParagraphDialog({ open, onClose, editor }: Base & { editor: Editor }) {
  const attrs = editor.getAttributes(editor.isActive("heading") ? "heading" : "paragraph");
  const [before, setBefore] = useState("");
  const [after, setAfter] = useState("");
  const [line, setLine] = useState("");
  const [first, setFirst] = useState("");
  useEffect(() => {
    if (!open) return;
    setBefore(attrs.spacingBefore != null ? String(attrs.spacingBefore) : "");
    setAfter(attrs.spacingAfter != null ? String(attrs.spacingAfter) : "");
    setLine(attrs.lineHeight || "");
    setFirst(attrs.firstLineIndent != null ? String(attrs.firstLineIndent) : "");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  const num = (v: string) => (v === "" ? null : Math.max(0, Number(v)));
  const apply = () => {
    editor.chain().focus().setParagraphSpacing(num(before), num(after)).setLineHeight(line || null).setFirstLineIndent(num(first)).run();
    onClose();
  };
  return (
    <Modal open={open} onClose={onClose} title="Paragraph" icon="paragraph" footer={<>
      <button className="btn btn-sm btn-outline-secondary" onClick={onClose}>Cancel</button>
      <button className="btn btn-sm btn-primary" onClick={apply}>Apply</button>
    </>}>
      <div className="row g-2 small">
        <div className="col-6"><label className="form-label">Spacing before (pt)</label>
          <input type="number" min={0} className="form-control form-control-sm" value={before} onChange={(e) => setBefore(e.target.value)} placeholder="Auto" /></div>
        <div className="col-6"><label className="form-label">Spacing after (pt)</label>
          <input type="number" min={0} className="form-control form-control-sm" value={after} onChange={(e) => setAfter(e.target.value)} placeholder="Auto" /></div>
        <div className="col-6"><label className="form-label">Line spacing</label>
          <select className="form-select form-select-sm" value={line} onChange={(e) => setLine(e.target.value)}>
            <option value="">Default</option>{["1", "1.15", "1.5", "2", "2.5", "3"].map((v) => <option key={v}>{v}</option>)}
          </select></div>
        <div className="col-6"><label className="form-label">First line indent (pt)</label>
          <input type="number" min={0} className="form-control form-control-sm" value={first} onChange={(e) => setFirst(e.target.value)} placeholder="None" /></div>
      </div>
    </Modal>
  );
}

// ---------------------------------------------------------------- margins
export function MarginsDialog({ open, onClose, layout, setLayout }: Base & { layout: Layout; setLayout: (p: Partial<Layout>) => void }) {
  const [m, setM] = useState(layout.margins);
  useEffect(() => { if (open) setM(layout.margins); }, [open, layout.margins]);
  const valid = Object.values(m).every((v) => v >= 0 && v <= 100);
  return (
    <Modal open={open} onClose={onClose} title="Custom margins (mm)" icon="border-outer" size="sm" footer={<>
      <button className="btn btn-sm btn-outline-secondary" onClick={onClose}>Cancel</button>
      <button className="btn btn-sm btn-primary" disabled={!valid} onClick={() => { setLayout({ margins: m }); onClose(); }}>Apply</button>
    </>}>
      <div className="row g-2 small">
        {(["top", "bottom", "left", "right"] as const).map((k) => (
          <div className="col-6" key={k}><label className="form-label text-capitalize">{k}</label>
            <input type="number" step={0.1} min={0} max={100} className="form-control form-control-sm" value={m[k]}
              onChange={(e) => setM({ ...m, [k]: Number(e.target.value) })} /></div>
        ))}
      </div>
    </Modal>
  );
}

// ----------------------------------------------------------- page numbers
export function PageNumbersDialog({ open, onClose, layout, setLayout }: Base & { layout: Layout; setLayout: (p: Partial<Layout>) => void }) {
  const [pn, setPn] = useState<PageNumbers>(layout.pageNumbers);
  useEffect(() => { if (open) setPn(layout.pageNumbers); }, [open, layout.pageNumbers]);
  return (
    <Modal open={open} onClose={onClose} title="Page numbers" icon="123" footer={<>
      <button className="btn btn-sm btn-outline-secondary" onClick={onClose}>Cancel</button>
      <button className="btn btn-sm btn-primary" onClick={() => { setLayout({ pageNumbers: pn }); onClose(); }} data-testid="pn-apply">Apply</button>
    </>}>
      <div className="form-check form-switch mb-3">
        <input id="pn-enabled" className="form-check-input" type="checkbox" checked={pn.enabled} onChange={(e) => setPn({ ...pn, enabled: e.target.checked })} />
        <label htmlFor="pn-enabled" className="form-check-label">Show page numbers</label>
      </div>
      <div className="row g-2 small">
        <div className="col-6"><label className="form-label">Position</label>
          <select className="form-select form-select-sm" value={pn.position} onChange={(e) => setPn({ ...pn, position: e.target.value as PageNumbers["position"] })}>
            <option value="footer">Bottom of page (footer)</option><option value="header">Top of page (header)</option></select></div>
        <div className="col-6"><label className="form-label">Alignment</label>
          <select className="form-select form-select-sm" value={pn.alignment} onChange={(e) => setPn({ ...pn, alignment: e.target.value as PageNumbers["alignment"] })}>
            <option value="left">Left</option><option value="center">Center</option><option value="right">Right</option></select></div>
        <div className="col-12"><label className="form-label">Format</label>
          <select className="form-select form-select-sm" value={pn.format} onChange={(e) => setPn({ ...pn, format: e.target.value })}>
            <option value="{PAGE}">1</option><option value="Page {PAGE}">Page 1</option>
            <option value="Page {PAGE} of {PAGES}">Page 1 of 10</option><option value="{PAGE} / {PAGES}">1 / 10</option>
            <option value="- {PAGE} -">- 1 -</option></select></div>
      </div>
    </Modal>
  );
}

// --------------------------------------------------------- header/footer
export function HeaderFooterDialog({ open, onClose, part, layout, setLayout }: Base & { part: "header" | "footer"; layout: Layout; setLayout: (p: Partial<Layout>) => void }) {
  const mini = useEditor({ extensions: formattingExtensions(), content: layout[part] || "<p></p>", immediatelyRender: true }, [open, part]);
  const save = () => {
    if (!mini) return;
    const html = mini.isEmpty ? "" : mini.getHTML();
    setLayout({ [part]: html } as Partial<Layout>);
    onClose();
  };
  return (
    <Modal open={open} onClose={onClose} title={part === "header" ? "Edit header" : "Edit footer"} icon="layout-text-window" size="lg" footer={<>
      <button className="btn btn-sm btn-outline-danger me-auto" onClick={() => { setLayout({ [part]: "" } as Partial<Layout>); onClose(); }}>Remove {part}</button>
      <button className="btn btn-sm btn-outline-secondary" onClick={onClose}>Cancel</button>
      <button className="btn btn-sm btn-primary" onClick={save} data-testid="hf-save">Save</button>
    </>}>
      {mini && (<>
        <div className="btn-toolbar gap-1 mb-2">
          <button className="btn btn-sm btn-light" title="Bold" onClick={() => mini.chain().focus().toggleBold().run()}><i className="bi bi-type-bold" /></button>
          <button className="btn btn-sm btn-light" title="Italic" onClick={() => mini.chain().focus().toggleItalic().run()}><i className="bi bi-type-italic" /></button>
          <button className="btn btn-sm btn-light" title="Align left" onClick={() => mini.chain().focus().setTextAlign("left").run()}><i className="bi bi-text-left" /></button>
          <button className="btn btn-sm btn-light" title="Center" onClick={() => mini.chain().focus().setTextAlign("center").run()}><i className="bi bi-text-center" /></button>
          <button className="btn btn-sm btn-light" title="Align right" onClick={() => mini.chain().focus().setTextAlign("right").run()}><i className="bi bi-text-right" /></button>
          <button className="btn btn-sm btn-light" onClick={() => mini.chain().focus().insertContent("{PAGE}").run()}>Insert page number</button>
          <button className="btn btn-sm btn-light" onClick={() => mini.chain().focus().insertContent("{PAGES}").run()}>Insert total pages</button>
          <button className="btn btn-sm btn-light" onClick={() => mini.chain().focus().insertContent(new Date().toLocaleDateString()).run()}>Insert date</button>
        </div>
        <div className="hf-editor border rounded p-2"><EditorContent editor={mini} /></div>
        <div className="small text-body-secondary mt-2">{"{PAGE}"} and {"{PAGES}"} are replaced by the page number and total page count on every page and in Word/PDF exports.</div>
      </>)}
    </Modal>
  );
}

// ------------------------------------------------------------- word count
export function WordCountDialog({ open, onClose, editor, pages }: Base & { editor: Editor; pages: number }) {
  const stats = useMemo(() => {
    if (!open) return null;
    const text = editor.getText({ blockSeparator: "\n" });
    const words = (text.match(/[\p{L}\p{N}’'-]+/gu) || []).length;
    let paragraphs = 0;
    editor.state.doc.descendants((n) => { if (n.isTextblock && blockText(n).trim()) paragraphs++; return !n.isTextblock; });
    const { from, to, empty } = editor.state.selection;
    const sel = empty ? "" : editor.state.doc.textBetween(from, to, "\n");
    return {
      words, characters: text.replace(/\n/g, "").length, charactersNoSpaces: text.replace(/\s/g, "").length, paragraphs,
      lines: text.split("\n").filter((l) => l.trim()).length, selectionWords: (sel.match(/[\p{L}\p{N}’'-]+/gu) || []).length,
      selectionChars: sel.length, trackedChanges: countTrackedChanges(editor.state.doc), readingMinutes: Math.max(1, Math.round(words / 230)),
    };
  }, [open, editor]);
  return (
    <Modal open={open} onClose={onClose} title="Word count" icon="123" size="sm" footer={<button className="btn btn-sm btn-primary" onClick={onClose}>Close</button>}>
      {stats && (
        <table className="table table-sm small mb-0" data-testid="word-count-table">
          <tbody>
            <tr><td>Pages</td><td className="text-end">{pages}</td></tr>
            <tr><td>Words</td><td className="text-end" data-testid="wc-words">{stats.words.toLocaleString()}</td></tr>
            <tr><td>Characters (no spaces)</td><td className="text-end">{stats.charactersNoSpaces.toLocaleString()}</td></tr>
            <tr><td>Characters (with spaces)</td><td className="text-end" data-testid="wc-chars">{stats.characters.toLocaleString()}</td></tr>
            <tr><td>Paragraphs</td><td className="text-end">{stats.paragraphs}</td></tr>
            <tr><td>Lines</td><td className="text-end">{stats.lines}</td></tr>
            <tr><td>Reading time</td><td className="text-end">~{stats.readingMinutes} min</td></tr>
            <tr><td>Tracked changes</td><td className="text-end">{stats.trackedChanges}</td></tr>
            {stats.selectionChars > 0 && <tr><td>Selection</td><td className="text-end">{stats.selectionWords} words, {stats.selectionChars} chars</td></tr>}
          </tbody>
        </table>
      )}
    </Modal>
  );
}

// --------------------------------------------------------------- versions
export function VersionsDialog({ open, onClose, documentId, canEdit, onRestored }: Base & { documentId: string; canEdit: boolean; onRestored: () => void }) {
  const { notify } = useToast();
  const [versions, setVersions] = useState<Version[] | null>(null);
  const [preview, setPreview] = useState<Version | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!open) return;
    setVersions(null);
    setPreview(null);
    documentsApi.versions(documentId).then((r) => setVersions(r.results)).catch((e) => notify(errorMessage(e), "danger"));
  }, [open, documentId, notify]);
  const show = async (v: Version) => {
    try { setPreview(await documentsApi.version(documentId, v.id)); } catch (e) { notify(errorMessage(e), "danger"); }
  };
  const restore = async (v: Version) => {
    setBusy(true);
    try {
      await documentsApi.restoreVersion(documentId, v.id);
      notify(`Version ${v.version_number} restored. The previous content was kept as a version.`, "success");
      onRestored();
      onClose();
    } catch (e) { notify(errorMessage(e), "danger"); } finally { setBusy(false); }
  };
  return (
    <Modal open={open} onClose={onClose} title="Version history" icon="clock-history" size="xl">
      <div className="row g-3">
        <div className="col-md-5">
          {!versions ? <Spinner /> : (
            <div className="list-group list-group-flush small version-list">
              {versions.map((v) => (
                <button key={v.id} className={`list-group-item list-group-item-action ${preview?.id === v.id ? "active" : ""}`} onClick={() => show(v)}>
                  <div className="d-flex justify-content-between"><strong>Version {v.version_number}</strong><span>{formatDateTime(v.created_at)}</span></div>
                  <div>{v.label || v.kind} · {v.created_by?.name ?? "—"} · {v.word_count} words · {formatBytes(v.size)}</div>
                </button>
              ))}
            </div>
          )}
        </div>
        <div className="col-md-7">
          {preview ? (<>
            <div className="d-flex justify-content-between align-items-center mb-2">
              <strong className="small">Preview of version {preview.version_number}</strong>
              {canEdit && <button className="btn btn-sm btn-primary" disabled={busy} onClick={() => restore(preview)} data-testid="restore-version">Restore this version</button>}
            </div>
            <div className="version-preview border rounded p-3" dangerouslySetInnerHTML={{ __html: preview.html || "" }} />
          </>) : <div className="text-body-secondary small">Select a version to preview it.</div>}
        </div>
      </div>
    </Modal>
  );
}

// ------------------------------------------------------------------ share
export function ShareDialog({ open, onClose, documentId, permission }: Base & { documentId: string; permission: Permission }) {
  const { notify } = useToast();
  const [shares, setShares] = useState<Share[]>([]);
  const [query, setQuery] = useState("");
  const [matches, setMatches] = useState<{ username: string; full_display_name: string }[]>([]);
  const [perm, setPerm] = useState<"view" | "edit">("view");
  const isOwner = permission === "owner";
  const load = () => documentsApi.shares(documentId).then(setShares).catch(() => undefined);
  useEffect(() => { if (open) void load(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [open]);
  useEffect(() => {
    if (query.trim().length < 2) { setMatches([]); return; }
    const t = setTimeout(() => authApi.lookup(query.trim()).then(setMatches).catch(() => setMatches([])), 250);
    return () => clearTimeout(t);
  }, [query]);
  const add = async (username: string) => {
    try {
      await documentsApi.share(documentId, username, perm);
      setQuery("");
      setMatches([]);
      notify(`Shared with ${username}.`, "success");
      void load();
    } catch (e) { notify(errorMessage(e), "danger"); }
  };
  const remove = async (s: Share) => {
    try { await documentsApi.unshare(documentId, s.id); void load(); } catch (e) { notify(errorMessage(e), "danger"); }
  };
  return (
    <Modal open={open} onClose={onClose} title="Share document" icon="people">
      {isOwner && (
        <div className="mb-3 position-relative">
          <div className="input-group input-group-sm">
            <input className="form-control" placeholder="Search people by name or username" value={query} onChange={(e) => setQuery(e.target.value)} />
            <select className="form-select" style={{ maxWidth: 120 }} value={perm} onChange={(e) => setPerm(e.target.value as "view" | "edit")}>
              <option value="view">Can view</option><option value="edit">Can edit</option></select>
          </div>
          {matches.length > 0 && (
            <div className="list-group position-absolute w-100 shadow-sm" style={{ zIndex: 5 }}>
              {matches.map((m) => (
                <button key={m.username} className="list-group-item list-group-item-action small" onClick={() => add(m.username)}>
                  {m.full_display_name} <span className="text-body-secondary">@{m.username}</span></button>
              ))}
            </div>
          )}
        </div>
      )}
      <div className="small">
        {shares.length === 0 ? <div className="text-body-secondary">Only the owner can access this document.</div> : (
          <ul className="list-group list-group-flush">
            {shares.map((s) => (
              <li key={s.id} className="list-group-item d-flex justify-content-between align-items-center px-0">
                <span>{s.shared_with.name} <span className="text-body-secondary">@{s.shared_with.username}</span></span>
                <span className="d-flex align-items-center gap-2">
                  {isOwner ? (
                    <select className="form-select form-select-sm" value={s.permission} onChange={async (e) => {
                      await documentsApi.share(documentId, s.shared_with.username, e.target.value as "view" | "edit"); void load(); }}>
                      <option value="view">Can view</option><option value="edit">Can edit</option></select>
                  ) : <span className="badge text-bg-light">{s.permission}</span>}
                  {isOwner && <button className="btn btn-sm btn-outline-danger" title="Remove access" onClick={() => remove(s)}><i className="bi bi-x" /></button>}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Modal>
  );
}

// ----------------------------------------------------------- name prompt
export function NamePromptDialog({ open, onClose, title, initial, confirmLabel, onSubmit }: Base & { title: string; initial: string; confirmLabel: string; onSubmit: (name: string) => Promise<void> }) {
  const [name, setName] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { if (open) { setName(initial); setError(""); } }, [open, initial]);
  const submit = async () => {
    if (!name.trim()) return;
    setBusy(true);
    try { await onSubmit(name.trim()); onClose(); } catch (e) { setError(errorMessage(e)); } finally { setBusy(false); }
  };
  return (
    <Modal open={open} onClose={onClose} title={title} size="sm" footer={<>
      <button className="btn btn-sm btn-outline-secondary" onClick={onClose}>Cancel</button>
      <button className="btn btn-sm btn-primary" disabled={busy || !name.trim()} onClick={submit}>{confirmLabel}</button>
    </>}>
      <input className="form-control form-control-sm" value={name} maxLength={255} onChange={(e) => setName(e.target.value)}
        onKeyDown={(e) => e.key === "Enter" && submit()} aria-label="Document name" data-testid="name-input" />
      {error && <div className="text-danger small mt-2">{error}</div>}
    </Modal>
  );
}

// ------------------------------------------------------------ image props
export function ImagePropsDialog({ open, onClose, editor }: Base & { editor: Editor }) {
  const attrs = editor.getAttributes("image");
  const [width, setWidth] = useState("");
  const [alt, setAlt] = useState("");
  useEffect(() => { if (open) { setWidth(attrs.width ? String(attrs.width) : ""); setAlt(attrs.alt || ""); } /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [open]);
  return (
    <Modal open={open} onClose={onClose} title="Picture" icon="image" size="sm" footer={<>
      <button className="btn btn-sm btn-outline-secondary" onClick={onClose}>Cancel</button>
      <button className="btn btn-sm btn-primary" onClick={() => {
        editor.chain().focus().updateAttributes("image", { width: width ? Number(width) : null, height: null, alt }).run();
        onClose();
      }}>Apply</button>
    </>}>
      <label className="form-label small">Width (px, height keeps proportions)</label>
      <input type="number" min={16} max={2000} className="form-control form-control-sm mb-2" value={width} onChange={(e) => setWidth(e.target.value)} />
      <div className="btn-group btn-group-sm mb-2">{[25, 50, 75, 100].map((p) => (
        <button key={p} className="btn btn-outline-secondary" onClick={() => setWidth(String(Math.round(6.3 * p)))}>{p}%</button>))}</div>
      <label className="form-label small">Alternative text</label>
      <input className="form-control form-control-sm" value={alt} onChange={(e) => setAlt(e.target.value)} />
    </Modal>
  );
}

// ------------------------------------------------------------ find/replace
export function FindReplaceDialog({ open, onClose, editor }: Base & { editor: Editor }) {
  const [find, setFind] = useState("");
  const [replace, setReplace] = useState("");
  const [matchCase, setMatchCase] = useState(false);
  const [info, setInfo] = useState("");
  const matches = () => {
    const results: { from: number; to: number }[] = [];
    if (!find) return results;
    const needle = matchCase ? find : find.toLowerCase();
    editor.state.doc.descendants((node, pos) => {
      if (!node.isTextblock) return true;
      const text = blockText(node);
      const hay = matchCase ? text : text.toLowerCase();
      let i = hay.indexOf(needle);
      while (i !== -1) {
        results.push({ from: pos + 1 + i, to: pos + 1 + i + needle.length });
        i = hay.indexOf(needle, i + needle.length);
      }
      return false;
    });
    return results;
  };
  const next = () => {
    const all = matches();
    if (!all.length) { setInfo("No matches."); return; }
    const cur = editor.state.selection.to;
    const hit = all.find((m) => m.from >= cur) ?? all[0];
    editor.chain().focus().setTextSelection(hit).scrollIntoView().run();
    setInfo(`Match ${all.indexOf(hit) + 1} of ${all.length}`);
  };
  const replaceOne = () => {
    const { from, to } = editor.state.selection;
    const sel = editor.state.doc.textBetween(from, to);
    if (sel && (matchCase ? sel === find : sel.toLowerCase() === find.toLowerCase())) {
      editor.chain().focus().insertContentAt({ from, to }, replace).run();
    }
    next();
  };
  const replaceAll = () => {
    const all = matches().reverse();
    if (!all.length) { setInfo("No matches."); return; }
    const tr = editor.state.tr;
    all.forEach((m) => (replace ? tr.insertText(replace, m.from, m.to) : tr.delete(m.from, m.to)));
    editor.view.dispatch(tr);
    setInfo(`Replaced ${all.length} occurrence(s).`);
  };
  return (
    <Modal open={open} onClose={onClose} title="Find and replace" icon="search" footer={<>
      <span className="small text-body-secondary me-auto">{info}</span>
      <button className="btn btn-sm btn-outline-secondary" onClick={next} disabled={!find}>Find next</button>
      <button className="btn btn-sm btn-outline-primary" onClick={replaceOne} disabled={!find}>Replace</button>
      <button className="btn btn-sm btn-primary" onClick={replaceAll} disabled={!find}>Replace all</button>
    </>}>
      <input className="form-control form-control-sm mb-2" placeholder="Find" value={find} onChange={(e) => { setFind(e.target.value); setInfo(""); }}
        onKeyDown={(e) => e.key === "Enter" && next()} />
      <input className="form-control form-control-sm mb-2" placeholder="Replace with" value={replace} onChange={(e) => setReplace(e.target.value)} />
      <div className="form-check small"><input id="fr-case" type="checkbox" className="form-check-input" checked={matchCase} onChange={(e) => setMatchCase(e.target.checked)} />
        <label htmlFor="fr-case" className="form-check-label">Match case</label></div>
    </Modal>
  );
}

// -------------------------------------------------------- import warnings
export function ImportWarningsDialog({ open, onClose, warnings }: Base & { warnings: ImportWarning[] }) {
  return (
    <Modal open={open} onClose={onClose} title="Word features that need your attention" icon="exclamation-triangle" size="lg"
      footer={<button className="btn btn-sm btn-primary" onClick={onClose}>Got it</button>}>
      <p className="small">The document was imported. The following Word features are not fully supported in the browser editor.
        Placeholders (highlighted in yellow) mark where content could not be represented, so nothing is silently lost.</p>
      <table className="table table-sm small">
        <thead><tr><th>Feature</th><th className="text-end">Occurrences</th><th>How it was handled</th></tr></thead>
        <tbody>{warnings.map((w) => <tr key={w.feature}><td>{w.feature}</td><td className="text-end">{w.count}</td><td>{w.detail}</td></tr>)}</tbody>
      </table>
    </Modal>
  );
}
