import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { errorMessage } from "../api/client";
import { documentsApi, type DocScope } from "../api/endpoints";
import type { DocumentSummary, Paginated } from "../api/types";
import { AppNavbar } from "../components/AppNavbar";
import { Dropdown } from "../components/Dropdown";
import { ConfirmDialog, Spinner } from "../components/Modal";
import { useAuth } from "../context/AuthContext";
import { useToast } from "../context/ToastContext";
import { NamePromptDialog } from "../editor/dialogs/Dialogs";
import { TemplateGallery } from "../components/TemplateGallery";
import { downloadFile } from "../utils/download";
import { formatBytes, formatDate } from "../utils/format";

const SCOPES: { key: DocScope; label: string; icon: string }[] = [
  { key: "recent", label: "Recent", icon: "clock" },
  { key: "mine", label: "My documents", icon: "folder" },
  { key: "shared", label: "Shared with me", icon: "people" },
  { key: "trash", label: "Trash", icon: "trash" },
];

export default function DashboardPage() {
  const navigate = useNavigate();
  const { notify } = useToast();
  const { config } = useAuth();
  const [scope, setScope] = useState<DocScope>("recent");
  const [query, setQuery] = useState("");
  const [ordering, setOrdering] = useState("-modified_at");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<Paginated<DocumentSummary> | null>(null);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState<number | null>(null);
  const [renaming, setRenaming] = useState<DocumentSummary | null>(null);
  const [deleting, setDeleting] = useState<DocumentSummary | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      // Searching from "Recent" looks through every document the user can open.
      const effective: DocScope = query && scope === "recent" ? "all" : scope;
      setData(await documentsApi.list({ scope: effective, q: query || undefined, ordering: effective === "recent" || effective === "trash" ? undefined : ordering, page }));
    } catch (e) {
      notify(errorMessage(e), "danger");
    } finally {
      setLoading(false);
    }
  }, [scope, query, ordering, page, notify]);

  useEffect(() => {
    const t = setTimeout(load, query ? 300 : 0);
    return () => clearTimeout(t);
  }, [load, query]);

  useEffect(() => {
    // An empty "Recent" list on first visit is unhelpful; show all documents instead.
    if (scope === "recent" && data && data.count === 0 && !query && page === 1) setScope("mine");
  }, [scope, data, query, page]);

  const upload = async (file: File) => {
    const max = (config?.max_upload_mb ?? 25) * 1024 * 1024;
    if (!file.name.toLowerCase().endsWith(".docx")) { notify("Only Word .docx files can be uploaded.", "danger"); return; }
    if (file.size > max) { notify(`The file is larger than the ${config?.max_upload_mb ?? 25} MB limit.`, "danger"); return; }
    setUploading(0);
    try {
      const doc = await documentsApi.upload(file, setUploading);
      notify(`Imported "${doc.name}".`, "success");
      navigate(`/documents/${doc.id}`);
    } catch (e) {
      notify(errorMessage(e, "Upload failed."), "danger", 8000);
    } finally {
      setUploading(null);
    }
  };

  const act = async (fn: () => Promise<unknown>, message: string) => {
    try {
      await fn();
      notify(message, "success");
      void load();
    } catch (e) {
      notify(errorMessage(e), "danger");
    }
  };

  return (
    <div className="dashboard min-vh-100 d-flex flex-column">
      <AppNavbar />
      <section className="template-strip border-bottom">
        <div className="container-xl py-3">
          <div className="d-flex justify-content-between align-items-center mb-2">
            <h2 className="h6 mb-0">Start a new document</h2>
            <div className="d-flex gap-2">
              <button className="btn btn-sm btn-outline-primary" onClick={() => fileInput.current?.click()} disabled={uploading !== null} data-testid="upload-btn">
                {uploading !== null ? <><span className="spinner-border spinner-border-sm me-1" />Uploading {uploading}%</> : <><i className="bi bi-upload me-1" />Upload .docx</>}
              </button>
              <input ref={fileInput} type="file" hidden accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                onChange={(e) => { const f = e.target.files?.[0]; if (f) void upload(f); e.target.value = ""; }} data-testid="upload-input" />
            </div>
          </div>
          <TemplateGallery />
        </div>
      </section>
      <main className="container-xl py-3 flex-grow-1"
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => { e.preventDefault(); const f = e.dataTransfer.files?.[0]; if (f) void upload(f); }}>
        <div className="d-flex flex-wrap gap-2 align-items-center mb-3">
          <ul className="nav nav-pills small">
            {SCOPES.map((s) => (
              <li className="nav-item" key={s.key}>
                <button className={`nav-link py-1 ${scope === s.key ? "active" : ""}`} onClick={() => { setScope(s.key); setPage(1); }}>
                  <i className={`bi bi-${s.icon} me-1`} />{s.label}</button>
              </li>
            ))}
          </ul>
          <div className="ms-auto d-flex gap-2">
            <input className="form-control form-control-sm" style={{ width: 240 }} placeholder="Search name or content…" value={query}
              onChange={(e) => { setQuery(e.target.value); setPage(1); }} aria-label="Search documents" />
            {scope !== "recent" && scope !== "trash" && (
              <select className="form-select form-select-sm" style={{ width: 170 }} value={ordering} onChange={(e) => setOrdering(e.target.value)} aria-label="Sort">
                <option value="-modified_at">Last modified</option><option value="name">Name A–Z</option>
                <option value="-name">Name Z–A</option><option value="-created_at">Newest</option><option value="-file_size">Largest</option>
              </select>
            )}
          </div>
        </div>
        {loading && !data ? <Spinner /> : data && data.results.length === 0 ? (
          <div className="text-center text-body-secondary py-5">
            <i className="bi bi-folder2-open fs-1 d-block mb-2" />
            {scope === "trash" ? "Trash is empty." : query ? "No documents match your search." : "No documents yet. Create one above or drop a .docx file here."}
          </div>
        ) : data && (
          <div className="table-responsive">
            <table className="table table-hover align-middle small doc-table" data-testid="doc-table">
              <thead><tr><th>Name</th><th>Owner</th><th>{scope === "recent" ? "Opened" : scope === "trash" ? "Deleted" : "Modified"}</th><th>Size</th><th>Version</th><th /></tr></thead>
              <tbody>
                {data.results.map((d) => (
                  <tr key={d.id} className={d.is_deleted ? "" : "clickable"} onDoubleClick={() => !d.is_deleted && navigate(`/documents/${d.id}`)}>
                    <td>
                      <button className="btn btn-link p-0 text-reset text-decoration-none text-start" disabled={d.is_deleted}
                        onClick={() => navigate(`/documents/${d.id}`)}>
                        <i className="bi bi-file-earmark-word-fill text-primary me-2" />{d.name}
                      </button>
                      {d.shared && <i className="bi bi-people ms-2 text-body-secondary" title="Shared" />}
                      {d.permission !== "owner" && <span className="badge text-bg-light ms-2">{d.permission}</span>}
                    </td>
                    <td>{d.created_by.name}</td>
                    <td title={d.modified_at}>{formatDate(scope === "recent" ? d.last_opened_at : scope === "trash" ? d.deleted_at : d.modified_at)}</td>
                    <td>{formatBytes(d.file_size)}</td>
                    <td>v{d.current_version}</td>
                    <td className="text-end">
                      <Dropdown align="end" title="Actions" buttonClass="btn btn-sm btn-light" label={<i className="bi bi-three-dots" />}>
                        {(close) => d.is_deleted ? (<>
                          <button className="dropdown-item" onClick={() => { close(); void act(() => documentsApi.restore(d.id), "Document restored."); }}><i className="bi bi-arrow-counterclockwise me-2" />Restore</button>
                          <button className="dropdown-item text-danger" onClick={() => { close(); setDeleting(d); }}><i className="bi bi-x-octagon me-2" />Delete forever</button>
                        </>) : (<>
                          <button className="dropdown-item" onClick={() => { close(); navigate(`/documents/${d.id}`); }}><i className="bi bi-pencil me-2" />Open</button>
                          {d.permission !== "view" && <button className="dropdown-item" onClick={() => { close(); setRenaming(d); }}><i className="bi bi-input-cursor-text me-2" />Rename</button>}
                          <button className="dropdown-item" onClick={() => { close(); void act(() => documentsApi.duplicate(d.id), "Document duplicated."); }}><i className="bi bi-files me-2" />Duplicate</button>
                          <button className="dropdown-item" onClick={() => { close(); void downloadFile(documentsApi.downloadUrl(d.id, "docx"), `${d.name}.docx`).catch((e) => notify(errorMessage(e), "danger")); }}><i className="bi bi-file-earmark-word me-2" />Download .docx</button>
                          <button className="dropdown-item" onClick={() => { close(); void downloadFile(documentsApi.downloadUrl(d.id, "pdf"), `${d.name}.pdf`).catch((e) => notify(errorMessage(e), "danger")); }}><i className="bi bi-file-earmark-pdf me-2" />Export PDF</button>
                          {d.permission === "owner" && <><hr className="dropdown-divider" />
                            <button className="dropdown-item text-danger" onClick={() => { close(); void act(() => documentsApi.remove(d.id), "Moved to trash."); }}><i className="bi bi-trash me-2" />Move to trash</button></>}
                        </>)}
                      </Dropdown>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {data.count > 25 && (
              <div className="d-flex justify-content-between small">
                <span>{data.count} documents</span>
                <div className="btn-group btn-group-sm">
                  <button className="btn btn-outline-secondary" disabled={!data.previous} onClick={() => setPage((p) => p - 1)}>Previous</button>
                  <button className="btn btn-outline-secondary" disabled={!data.next} onClick={() => setPage((p) => p + 1)}>Next</button>
                </div>
              </div>
            )}
          </div>
        )}
      </main>
      <NamePromptDialog open={renaming !== null} onClose={() => setRenaming(null)} title="Rename document" initial={renaming?.name || ""}
        confirmLabel="Rename" onSubmit={async (name) => { await documentsApi.rename(renaming!.id, name); void load(); }} />
      <ConfirmDialog open={deleting !== null} title="Delete permanently?" danger confirmLabel="Delete forever"
        message={<>“{deleting?.name}” and all its versions will be permanently deleted. This cannot be undone.</>}
        onCancel={() => setDeleting(null)}
        onConfirm={() => { const d = deleting!; setDeleting(null); void act(() => documentsApi.remove(d.id, true), "Document deleted."); }} />
    </div>
  );
}
