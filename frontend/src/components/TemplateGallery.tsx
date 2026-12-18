import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { errorMessage } from "../api/client";
import { documentsApi, templatesApi } from "../api/endpoints";
import type { DocTemplate } from "../api/types";
import { useAuth } from "../context/AuthContext";
import { useToast } from "../context/ToastContext";
import { NamePromptDialog } from "../editor/dialogs/Dialogs";
import { Dropdown } from "./Dropdown";
import { ConfirmDialog, Modal } from "./Modal";

// Signature blocks sit in the right half of the page (indent 7 x 36 pt) with centred lines, the usual layout
// for Indian government and office correspondence. Each line is its own paragraph so Word keeps the alignment.
const SIGNATURE =
  '<p style="margin-left: 252pt; text-align: center"><br></p>'
  + '<p style="margin-left: 252pt; text-align: center">[Name of the signing officer]</p>'
  + '<p style="margin-left: 252pt; text-align: center">[Designation]</p>';

const HEADING =
  '<p style="text-align: center"><strong>[NAME OF THE ORGANISATION]</strong></p>'
  + '<p style="text-align: center">[Department / Section]</p>'
  + '<p style="text-align: center">[Address]</p>';

const NUMBER_DATE =
  '<p>No.: [File / Reference number]</p>'
  + '<p style="text-align: right">Dated: [DD.MM.YYYY]</p>';

export const BUILTIN_TEMPLATES: { name: string; icon: string; html: string; docName?: string }[] = [
  { name: "Blank document", icon: "file-earmark", html: "<p></p>", docName: "Untitled document" },
  { name: "Business letter", icon: "envelope-paper", html: "<p>[Your organisation]<br>[Address]</p><p>[Date]</p><p>[Recipient name]<br>[Recipient address]</p><p><strong>Subject: [Subject]</strong></p><p>Dear [Name],</p><p>I am writing to </p><p>Yours sincerely,</p><p>[Your name]<br>[Designation]</p>" },
  { name: "Meeting minutes", icon: "journal-text", html: "<h1>Minutes of the Meeting</h1><p><strong>Date:</strong> <br><strong>Venue:</strong> <br><strong>Chaired by:</strong> </p><h2>Attendees</h2><ul><li><p></p></li></ul><h2>Agenda</h2><ol><li><p></p></li></ol><h2>Discussion</h2><p></p><h2>Action items</h2><table><tbody><tr><th><p>Action</p></th><th><p>Owner</p></th><th><p>Due date</p></th></tr><tr><td><p></p></td><td><p></p></td><td><p></p></td></tr></tbody></table>" },
  { name: "Report", icon: "file-earmark-bar-graph", html: "<h1>Report Title</h1><p><em>Prepared by [Name], [Department]</em></p><h2>1. Executive summary</h2><p></p><h2>2. Background</h2><p></p><h2>3. Findings</h2><p></p><h2>4. Recommendations</h2><p></p><h2>5. Conclusion</h2><p></p>" },
  {
    name: "Circular", icon: "megaphone",
    html: HEADING + NUMBER_DATE
      + '<p style="text-align: center"><strong><u>CIRCULAR</u></strong></p>'
      + '<p><strong>Subject: [Subject of the circular]</strong></p>'
      + '<p style="text-align: justify">All Heads of Departments / Sections are hereby informed that [text of the circular].</p>'
      + '<p style="text-align: justify">This issues with the approval of the competent authority.</p>'
      + SIGNATURE
      + "<p>To:</p><ol><li><p>All Heads of Departments / Sections</p></li><li><p>Notice board</p></li></ol>",
  },
  {
    name: "Office order", icon: "file-earmark-ruled",
    html: HEADING + NUMBER_DATE
      + '<p style="text-align: center"><strong><u>OFFICE ORDER</u></strong></p>'
      + '<p style="text-align: justify">In exercise of the powers vested in [authority], [text of the order].</p>'
      + '<p style="text-align: justify">This order comes into force with immediate effect.</p>'
      + '<p style="margin-left: 252pt; text-align: center">By order,</p>'
      + SIGNATURE
      + "<p>Copy to:</p><ol><li><p>The officer concerned</p></li><li><p>Personal file</p></li><li><p>Office copy</p></li></ol>",
  },
];

/** "Start a new document": built-in templates, the user's own and shared templates, and template upload. */
export function TemplateGallery() {
  const navigate = useNavigate();
  const { notify } = useToast();
  const { user, config } = useAuth();
  const [custom, setCustom] = useState<DocTemplate[]>([]);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [renaming, setRenaming] = useState<DocTemplate | null>(null);
  const [deleting, setDeleting] = useState<DocTemplate | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    templatesApi.list().then(setCustom).catch((e) => notify(errorMessage(e), "danger"));
  }, [notify]);
  useEffect(load, [load]);

  const run = async (fn: () => Promise<{ id: string }>) => {
    if (busy) return;
    setBusy(true);
    try {
      const doc = await fn();
      navigate(`/documents/${doc.id}`);
    } catch (e) {
      notify(errorMessage(e), "danger");
    } finally {
      setBusy(false);
    }
  };

  const act = async (fn: () => Promise<unknown>, message: string) => {
    try {
      await fn();
      notify(message, "success");
      load();
    } catch (e) {
      notify(errorMessage(e), "danger");
    }
  };

  return (
    <>
      <div className="d-flex gap-3 overflow-auto pb-1" data-testid="template-gallery">
        {BUILTIN_TEMPLATES.map((t) => (
          <button key={t.name} className="template-card" disabled={busy} data-testid={`template-${t.name}`}
            onClick={() => run(() => documentsApi.create({ name: t.docName || t.name, html: t.html }))}>
            <div className="template-thumb"><i className={`bi bi-${t.icon}`} /></div>
            <div className="small mt-1">{t.name}</div>
          </button>
        ))}
        {custom.length > 0 && <div className="template-divider" aria-hidden />}
        {custom.map((t) => (
          <div key={t.id} className="template-card template-card-custom" data-testid={`custom-template-${t.name}`}>
            <button className="template-thumb custom" disabled={busy} title={t.description || `Create a document from “${t.name}”`}
              onClick={() => run(() => templatesApi.use(t.id))}>
              <i className="bi bi-file-earmark-richtext" />
              {t.shared && <span className="template-badge" title="Shared with everyone"><i className="bi bi-people-fill" /></span>}
            </button>
            <div className="d-flex align-items-center justify-content-center small mt-1 gap-1">
              <span className="text-truncate" style={{ maxWidth: 92 }} title={t.name}>{t.name}</span>
              {t.can_edit && (
                <Dropdown title={`Template actions for ${t.name}`} buttonClass="btn btn-link btn-sm p-0 template-menu" label={<i className="bi bi-three-dots-vertical" />}>
                  {(close) => (<>
                    <button className="dropdown-item" onClick={() => { close(); setRenaming(t); }}><i className="bi bi-input-cursor-text me-2" />Rename</button>
                    {user?.is_administrator && (
                      <button className="dropdown-item" onClick={() => { close(); void act(() => templatesApi.update(t.id, { shared: !t.shared }), t.shared ? "Template is now private." : "Template shared with everyone."); }}>
                        <i className={`bi bi-${t.shared ? "lock" : "people"} me-2`} />{t.shared ? "Make private" : "Share with everyone"}</button>
                    )}
                    <hr className="dropdown-divider" />
                    <button className="dropdown-item text-danger" onClick={() => { close(); setDeleting(t); }}><i className="bi bi-trash me-2" />Delete template</button>
                  </>)}
                </Dropdown>
              )}
            </div>
          </div>
        ))}
        <button className="template-card" onClick={() => setUploadOpen(true)} data-testid="template-upload-btn">
          <div className="template-thumb add"><i className="bi bi-plus-lg" /></div>
          <div className="small mt-1">Upload template</div>
        </button>
      </div>

      <UploadTemplateDialog open={uploadOpen} onClose={() => setUploadOpen(false)} canShare={Boolean(user?.is_administrator)}
        maxMb={config?.max_upload_mb ?? 25} onUploaded={(t) => { notify(`Template “${t.name}” added.`, "success"); load(); }} />
      <NamePromptDialog open={renaming !== null} onClose={() => setRenaming(null)} title="Rename template" initial={renaming?.name || ""}
        confirmLabel="Rename" onSubmit={async (name) => { await templatesApi.update(renaming!.id, { name }); load(); }} />
      <ConfirmDialog open={deleting !== null} title="Delete template?" danger confirmLabel="Delete"
        message={<>The template “{deleting?.name}” will be deleted. Documents already created from it are not affected.</>}
        onCancel={() => setDeleting(null)}
        onConfirm={() => { const t = deleting!; setDeleting(null); void act(() => templatesApi.remove(t.id), "Template deleted."); }} />
    </>
  );
}

function UploadTemplateDialog({ open, onClose, canShare, maxMb, onUploaded }: {
  open: boolean; onClose: () => void; canShare: boolean; maxMb: number; onUploaded: (t: DocTemplate) => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState("");
  const [shared, setShared] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (open) { setFile(null); setName(""); setShared(false); setError(""); }
  }, [open]);

  const submit = async () => {
    if (!file) { setError("Choose a Word .docx file."); return; }
    if (!file.name.toLowerCase().endsWith(".docx")) { setError("Templates must be Word .docx files."); return; }
    if (file.size > maxMb * 1024 * 1024) { setError(`The file is larger than the ${maxMb} MB limit.`); return; }
    setBusy(true);
    setError("");
    try {
      const t = await templatesApi.upload(file, name.trim() || file.name.replace(/\.docx$/i, ""), shared);
      onUploaded(t);
      onClose();
    } catch (e) {
      setError(errorMessage(e, "Upload failed."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal open={open} onClose={onClose} title="Upload a template" icon="file-earmark-plus"
      footer={<>
        <button className="btn btn-light" onClick={onClose}>Cancel</button>
        <button className="btn btn-primary" disabled={busy || !file} onClick={submit} data-testid="template-upload-submit">
          {busy && <span className="spinner-border spinner-border-sm me-1" />}Add template</button>
      </>}>
      <p className="small text-body-secondary">
        Upload a Word (.docx) file, such as a letterhead, circular or form. Its text, formatting, images, page size, margins,
        header and footer are kept, and it appears under “Start a new document”.
      </p>
      <div className="mb-3">
        <label className="form-label small">Word file</label>
        <input ref={input} type="file" className="form-control form-control-sm" data-testid="template-file"
          accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
          onChange={(e) => { const f = e.target.files?.[0] || null; setFile(f); if (f && !name) setName(f.name.replace(/\.docx$/i, "")); }} />
      </div>
      <div className="mb-3">
        <label className="form-label small" htmlFor="template-name">Template name</label>
        <input id="template-name" className="form-control form-control-sm" value={name} maxLength={120}
          onChange={(e) => setName(e.target.value)} placeholder="e.g. Department letterhead" />
      </div>
      {canShare && (
        <div className="form-check">
          <input id="template-shared" type="checkbox" className="form-check-input" checked={shared} onChange={(e) => setShared(e.target.checked)} />
          <label className="form-check-label small" htmlFor="template-shared">Share with everyone (all users can start documents from it)</label>
        </div>
      )}
      {error && <div className="alert alert-danger small py-2 mt-3 mb-0">{error}</div>}
    </Modal>
  );
}
