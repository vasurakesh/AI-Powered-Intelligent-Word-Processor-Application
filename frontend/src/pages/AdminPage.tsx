import { useCallback, useEffect, useState, type FormEvent } from "react";
import { errorMessage } from "../api/client";
import { aiApi, auditApi, authApi } from "../api/endpoints";
import type { AdminSettings, AuditEntry, Paginated, Role, User } from "../api/types";
import { AppNavbar } from "../components/AppNavbar";
import { ConfirmDialog, Modal, Spinner } from "../components/Modal";
import { useAuth } from "../context/AuthContext";
import { useToast } from "../context/ToastContext";
import { formatDateTime } from "../utils/format";

type Tab = "ai" | "features" | "users" | "audit" | "usage";

export default function AdminPage() {
  const [tab, setTab] = useState<Tab>("ai");
  const tabs: { key: Tab; label: string; icon: string }[] = [
    { key: "ai", label: "AI providers", icon: "cpu" },
    { key: "features", label: "Features & limits", icon: "toggles" },
    { key: "users", label: "Users", icon: "people" },
    { key: "audit", label: "Audit log", icon: "journal-text" },
    { key: "usage", label: "AI usage", icon: "bar-chart" },
  ];
  return (
    <div className="app-shell">
      <AppNavbar />
      <div className="container-xl py-4">
        <h1 className="h4 mb-3">Administration</h1>
        <ul className="nav nav-tabs mb-3" role="tablist">
          {tabs.map((t) => (
            <li className="nav-item" key={t.key}>
              <button role="tab" aria-selected={tab === t.key} className={`nav-link ${tab === t.key ? "active" : ""}`} onClick={() => setTab(t.key)}>
                <i className={`bi bi-${t.icon} me-1`} />{t.label}
              </button>
            </li>
          ))}
        </ul>
        {(tab === "ai" || tab === "features") && <SettingsPanel section={tab} />}
        {tab === "users" && <UsersPanel />}
        {tab === "audit" && <AuditPanel />}
        {tab === "usage" && <UsagePanel />}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ settings */

function SettingsPanel({ section }: { section: "ai" | "features" }) {
  const { refreshConfig } = useAuth();
  const { notify } = useToast();
  const [form, setForm] = useState<AdminSettings | null>(null);
  const [apiKey, setApiKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [testResult, setTestResult] = useState<string | null>(null);
  const [models, setModels] = useState<string[] | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});

  useEffect(() => { aiApi.settings().then(setForm).catch((e) => notify(errorMessage(e), "danger")); }, [notify]);
  if (!form) return <Spinner />;

  const set = <K extends keyof AdminSettings>(key: K, value: AdminSettings[K]) => setForm({ ...form, [key]: value });

  const save = async (e?: FormEvent) => {
    e?.preventDefault();
    setBusy(true);
    setErrors({});
    try {
      const { has_api_key: _h, updated_at: _u, updated_by: _b, ...rest } = form;
      void _h; void _u; void _b;
      const payload: Partial<AdminSettings> = { ...rest };
      if (apiKey) payload.ai_api_key = apiKey;
      const updated = await aiApi.updateSettings(payload);
      setForm(updated);
      setApiKey("");
      await refreshConfig();
      notify("Settings saved", "success");
    } catch (err) {
      const data = (err as { response?: { data?: { errors?: Record<string, unknown> } } }).response?.data?.errors;
      if (data && typeof data === "object" && !Array.isArray(data)) {
        const fieldErrors: Record<string, string> = {};
        Object.entries(data).forEach(([k, v]) => { fieldErrors[k] = Array.isArray(v) ? v.join(" ") : String(v); });
        setErrors(fieldErrors);
      }
      notify(errorMessage(err), "danger");
    } finally {
      setBusy(false);
    }
  };

  const test = async () => {
    setTestResult("Testing…");
    try {
      const r = await aiApi.test();
      const lines = Object.entries(r.results).map(([name, res]) =>
        `${name}: ${res.ok ? "OK" : "FAILED"}${res.error ? ` – ${String(res.error)}` : ""}${res.detail ? ` – ${String(res.detail)}` : ""}`);
      setTestResult(`${r.ok ? "All checks passed" : "Some checks failed"} (${r.elapsed_ms} ms)\n${lines.join("\n")}`);
    } catch (err) {
      setTestResult(errorMessage(err));
    }
  };

  const loadModels = async () => {
    try {
      const r = await aiApi.models();
      setModels(r.models);
      if (!r.models.length) notify(r.detail || "The server reported no models.", "warning");
    } catch (err) {
      notify(errorMessage(err), "danger");
    }
  };

  const text = (key: keyof AdminSettings, label: string, help?: string, placeholder?: string) => (
    <div className="mb-3">
      <label className="form-label small" htmlFor={`as-${key}`}>{label}</label>
      <input id={`as-${key}`} className={`form-control ${errors[key] ? "is-invalid" : ""}`} value={String(form[key] ?? "")} placeholder={placeholder}
        onChange={(e) => set(key, e.target.value as never)} />
      {errors[key] && <div className="invalid-feedback">{errors[key]}</div>}
      {help && <div className="form-text">{help}</div>}
    </div>
  );
  const num = (key: keyof AdminSettings, label: string, step = 1, help?: string) => (
    <div className="col-md-4 mb-3">
      <label className="form-label small" htmlFor={`as-${key}`}>{label}</label>
      <input id={`as-${key}`} type="number" step={step} className={`form-control ${errors[key] ? "is-invalid" : ""}`} value={Number(form[key])}
        onChange={(e) => set(key, Number(e.target.value) as never)} />
      {errors[key] && <div className="invalid-feedback">{errors[key]}</div>}
      {help && <div className="form-text">{help}</div>}
    </div>
  );
  const toggle = (key: keyof AdminSettings, label: string) => (
    <div className="form-check form-switch mb-2">
      <input id={`as-${key}`} className="form-check-input" type="checkbox" checked={Boolean(form[key])} onChange={(e) => set(key, e.target.checked as never)} />
      <label className="form-check-label" htmlFor={`as-${key}`}>{label}</label>
    </div>
  );

  return (
    <form onSubmit={save}>
      <div className="alert alert-info small"><i className="bi bi-shield-lock me-1" />
        All AI runs on this server or on your internal network. Endpoints outside private networks are rejected unless the server is started with <code>AI_ALLOW_EXTERNAL_ENDPOINTS=true</code>.
      </div>
      {section === "ai" ? (
        <div className="row g-4">
          <div className="col-lg-6">
            <div className="card"><div className="card-body">
              <h2 className="h6">Language model (assistant and long predictions)</h2>
              <div className="mb-3">
                <label className="form-label small" htmlFor="as-provider">Provider</label>
                <select id="as-provider" className="form-select" value={form.ai_provider} onChange={(e) => set("ai_provider", e.target.value)}>
                  <option value="builtin">Built-in offline engine only (no LLM)</option>
                  <option value="ollama">Ollama (local)</option>
                  <option value="openai_compatible">OpenAI-compatible local server (llama.cpp, vLLM, LocalAI, LM Studio)</option>
                </select>
              </div>
              {form.ai_provider === "ollama" && text("ai_local_server_url", "Ollama server URL", undefined, "http://ollama:11434")}
              {form.ai_provider === "openai_compatible" && text("ai_api_endpoint", "API base URL", "For example http://llm:8080/v1", "http://llm:8080/v1")}
              {form.ai_provider !== "builtin" && (<>
                <div className="mb-3">
                  <label className="form-label small" htmlFor="as-model">Model</label>
                  <div className="input-group">
                    <input id="as-model" className="form-control" list="as-model-list" value={form.ai_model} onChange={(e) => set("ai_model", e.target.value)} placeholder="e.g. llama3.1:8b" />
                    <button type="button" className="btn btn-outline-secondary" onClick={loadModels}>List models</button>
                  </div>
                  <datalist id="as-model-list">{models?.map((m) => <option key={m} value={m} />)}</datalist>
                  {models && models.length > 0 && <div className="form-text">{models.length} model(s) available on the server.</div>}
                </div>
                <div className="mb-3">
                  <label className="form-label small" htmlFor="as-fast-model">Fast model for live checks (optional)</label>
                  <input id="as-fast-model" className="form-control" list="as-model-list" value={form.ai_fast_model ?? ""}
                    onChange={(e) => set("ai_fast_model", e.target.value)} placeholder="Same as the model above, e.g. qwen3:8b" />
                  <div className="form-text">A smaller model makes live grammar checking and sentence predictions faster.
                    The main model is still used for the AI Assistant.</div>
                </div>
                <div className="mb-3">
                  <label className="form-label small" htmlFor="as-key">API key {form.has_api_key && <span className="badge text-bg-success ms-1">stored</span>}</label>
                  <input id="as-key" type="password" autoComplete="off" className="form-control" value={apiKey} placeholder={form.has_api_key ? "Leave empty to keep the stored key" : "Optional"} onChange={(e) => setApiKey(e.target.value)} />
                  <div className="form-text">Stored encrypted on the server and never sent to browsers.</div>
                  {form.has_api_key && <button type="button" className="btn btn-sm btn-link text-danger px-0" onClick={async () => { setForm(await aiApi.updateSettings({ clear_api_key: true })); notify("API key removed", "success"); }}>Remove stored key</button>}
                </div>
                <div className="row">
                  {num("ai_temperature", "Temperature", 0.1)}
                  {num("ai_max_context_chars", "Max context (characters)")}
                  {num("ai_max_output_tokens", "Max output tokens")}
                  {num("ai_timeout_seconds", "Timeout (seconds)")}
                </div>
              </>)}
              <div className="mb-2">
                <label className="form-label small" htmlFor="as-pred">Prediction source</label>
                <select id="as-pred" className="form-select" value={form.prediction_source} onChange={(e) => set("prediction_source", e.target.value as AdminSettings["prediction_source"])}>
                  <option value="auto">Automatic (LLM when available, offline n-gram model otherwise)</option>
                  <option value="ngram">Offline n-gram model only (fastest)</option>
                  <option value="llm">LLM only</option>
                </select>
              </div>
            </div></div>
          </div>
          <div className="col-lg-6">
            <div className="card mb-4"><div className="card-body">
              <h2 className="h6">Grammar and spelling</h2>
              <select className="form-select mb-3" aria-label="Grammar provider" value={form.grammar_provider} onChange={(e) => set("grammar_provider", e.target.value)}>
                <option value="auto">Automatic: live proofreading by the local LLM when one is configured (recommended)</option>
                <option value="builtin">Built-in rule engine + contextual spell checker</option>
                <option value="languagetool">Self-hosted LanguageTool server (plus built-in)</option>
                <option value="llm">Local LLM proofreading (plus built-in)</option>
              </select>
              {form.grammar_provider === "languagetool" && text("languagetool_url", "LanguageTool URL", undefined, "http://languagetool:8010")}
            </div></div>
            <div className="card"><div className="card-body">
              <h2 className="h6">Translation</h2>
              <select className="form-select mb-3" aria-label="Translation provider" value={form.translation_provider} onChange={(e) => set("translation_provider", e.target.value)}>
                <option value="llm">Language model</option>
                <option value="libretranslate">Self-hosted LibreTranslate</option>
              </select>
              {form.translation_provider === "libretranslate" && text("libretranslate_url", "LibreTranslate URL", undefined, "http://libretranslate:5000")}
              <label className="form-label small" htmlFor="as-langs">Languages offered (comma separated)</label>
              <input id="as-langs" className="form-control" value={form.translation_languages.join(", ")}
                onChange={(e) => set("translation_languages", e.target.value.split(",").map((s) => s.trim()).filter(Boolean))} />
            </div></div>
          </div>
        </div>
      ) : (
        <div className="row g-4">
          <div className="col-lg-6"><div className="card"><div className="card-body">
            <h2 className="h6">Features (apply to every user)</h2>
            {toggle("spell_check_enabled", "Spelling suggestions")}
            {toggle("grammar_check_enabled", "Grammar suggestions")}
            {toggle("style_suggestions_enabled", "Style suggestions")}
            {toggle("sentence_prediction_enabled", "Sentence prediction")}
            {toggle("next_word_prediction_enabled", "Next-word suggestions")}
            {toggle("ai_assistant_enabled", "AI assistant panel")}
            {toggle("ai_indicator_enabled", "AI processing indicator")}
          </div></div></div>
          <div className="col-lg-6"><div className="card"><div className="card-body">
            <h2 className="h6">Timing and limits</h2>
            <div className="row">
              {num("ai_debounce_ms", "Grammar debounce (ms)")}
              {num("prediction_debounce_ms", "Prediction debounce (ms)")}
              {num("autosave_interval_seconds", "Autosave interval (s)")}
              {num("version_snapshot_minutes", "Autosave snapshot every (min)")}
              {num("max_upload_mb", "Max upload size (MB)")}
              {num("max_versions_per_document", "Versions kept per document")}
            </div>
          </div></div></div>
        </div>
      )}
      <div className="d-flex gap-2 mt-4 align-items-start">
        <button className="btn btn-primary" disabled={busy}>{busy ? "Saving…" : "Save settings"}</button>
        {section === "ai" && <button type="button" className="btn btn-outline-secondary" onClick={test}>Test connection</button>}
        <span className="small text-body-secondary ms-auto">Last updated {formatDateTime(form.updated_at)}{form.updated_by ? ` by ${form.updated_by}` : ""}</span>
      </div>
      {testResult && <pre className="mt-3 p-3 border rounded small bg-body-tertiary" data-testid="test-result">{testResult}</pre>}
    </form>
  );
}

/* --------------------------------------------------------------------- users */

interface UserForm {
  username: string; email: string; first_name: string; last_name: string; department: string; job_title: string;
  role: Role; password: string; must_change_password: boolean;
}
const EMPTY_USER: UserForm = { username: "", email: "", first_name: "", last_name: "", department: "", job_title: "", role: "user", password: "", must_change_password: true };

function UsersPanel() {
  const { user: me } = useAuth();
  const { notify } = useToast();
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<Paginated<User> | null>(null);
  const [editing, setEditing] = useState<User | "new" | null>(null);
  const [form, setForm] = useState<UserForm>(EMPTY_USER);
  const [confirm, setConfirm] = useState<User | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(() => authApi.users(q, page).then(setData).catch((e) => notify(errorMessage(e), "danger")), [q, page, notify]);
  useEffect(() => { const t = setTimeout(load, 250); return () => clearTimeout(t); }, [load]);

  const openEditor = (u: User | "new") => {
    setError("");
    setEditing(u);
    setForm(u === "new" ? EMPTY_USER : {
      username: u.username, email: u.email, first_name: u.first_name, last_name: u.last_name, department: u.department,
      job_title: u.job_title, role: u.role, password: "", must_change_password: u.must_change_password,
    });
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError("");
    try {
      if (editing === "new") {
        await authApi.createUser(form);
        notify(`User ${form.username} created`, "success");
      } else if (editing) {
        const { password, ...rest } = form;
        await authApi.updateUser(editing.id, password ? { ...rest, password } : rest);
        notify(`User ${form.username} updated`, "success");
      }
      setEditing(null);
      void load();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const f = (key: keyof UserForm, label: string, type = "text") => (
    <div className="col-md-6">
      <label className="form-label small" htmlFor={`uf-${key}`}>{label}</label>
      <input id={`uf-${key}`} type={type} className="form-control" value={String(form[key])} autoComplete="off"
        required={key === "username" || (key === "password" && editing === "new")}
        disabled={key === "username" && editing !== "new"}
        onChange={(e) => setForm({ ...form, [key]: e.target.value })} />
    </div>
  );

  return (
    <div>
      <div className="d-flex gap-2 mb-3">
        <input className="form-control" style={{ maxWidth: 320 }} placeholder="Search users" aria-label="Search users" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
        <button className="btn btn-primary ms-auto" onClick={() => openEditor("new")}><i className="bi bi-person-plus me-1" />New user</button>
      </div>
      {!data ? <Spinner /> : (<>
        <table className="table table-hover align-middle small">
          <thead><tr><th>User</th><th>Email</th><th>Role</th><th>Department</th><th>Last login</th><th>Status</th><th /></tr></thead>
          <tbody>
            {data.results.map((u) => (
              <tr key={u.id}>
                <td><strong>{u.username}</strong><div className="text-body-secondary">{u.full_display_name}</div></td>
                <td>{u.email || "—"}</td>
                <td>{u.role === "administrator" ? <span className="badge text-bg-primary">Administrator</span> : "User"}</td>
                <td>{u.department || "—"}</td>
                <td>{formatDateTime(u.last_login)}</td>
                <td>{u.is_active ? <span className="badge text-bg-success">Active</span> : <span className="badge text-bg-secondary">Inactive</span>}</td>
                <td className="text-end text-nowrap">
                  <button className="btn btn-sm btn-link" onClick={() => openEditor(u)}>Edit</button>
                  {u.id !== me?.id && (u.is_active
                    ? <button className="btn btn-sm btn-link text-danger" onClick={() => setConfirm(u)}>Deactivate</button>
                    : <button className="btn btn-sm btn-link" onClick={async () => { await authApi.activateUser(u.id); void load(); }}>Activate</button>)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <Pager count={data.count} page={page} pageSize={25} onPage={setPage} />
      </>)}
      <Modal open={editing !== null} onClose={() => setEditing(null)} title={editing === "new" ? "New user" : "Edit user"} size="lg"
        footer={<><button className="btn btn-light" onClick={() => setEditing(null)}>Cancel</button><button className="btn btn-primary" form="user-form">Save</button></>}>
        <form id="user-form" onSubmit={submit}>
          {error && <div className="alert alert-danger py-2 small">{error}</div>}
          <div className="row g-3">
            {f("username", "Username")}
            {f("email", "Email", "email")}
            {f("first_name", "First name")}
            {f("last_name", "Last name")}
            {f("department", "Department")}
            {f("job_title", "Job title")}
            <div className="col-md-6">
              <label className="form-label small" htmlFor="uf-role">Role</label>
              <select id="uf-role" className="form-select" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value as Role })}>
                <option value="user">Normal user</option><option value="administrator">Administrator</option>
              </select>
            </div>
            {f("password", editing === "new" ? "Initial password" : "New password (leave empty to keep)", "password")}
            <div className="col-12 form-check ms-2">
              <input id="uf-mcp" type="checkbox" className="form-check-input" checked={form.must_change_password} onChange={(e) => setForm({ ...form, must_change_password: e.target.checked })} />
              <label htmlFor="uf-mcp" className="form-check-label small">Require a password change at next sign-in</label>
            </div>
          </div>
        </form>
      </Modal>
      <ConfirmDialog open={confirm !== null} title="Deactivate user" danger confirmLabel="Deactivate"
        message={`${confirm?.username} will be signed out and can no longer sign in. Their documents are kept.`}
        onCancel={() => setConfirm(null)}
        onConfirm={async () => { if (confirm) await authApi.deactivateUser(confirm.id); setConfirm(null); void load(); }} />
    </div>
  );
}

function Pager({ count, page, pageSize, onPage }: { count: number; page: number; pageSize: number; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(count / pageSize));
  return (
    <div className="d-flex align-items-center gap-2 small">
      <span className="text-body-secondary me-auto">{count} item(s)</span>
      <button className="btn btn-sm btn-light" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</button>
      <span>Page {page} of {pages}</span>
      <button className="btn btn-sm btn-light" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next</button>
    </div>
  );
}

/* --------------------------------------------------------------------- audit */

function AuditPanel() {
  const { notify } = useToast();
  const [filters, setFilters] = useState({ user: "", action: "", q: "", from: "", to: "" });
  const [page, setPage] = useState(1);
  const [actions, setActions] = useState<{ value: string; label: string }[]>([]);
  const [data, setData] = useState<Paginated<AuditEntry> | null>(null);
  const [detail, setDetail] = useState<AuditEntry | null>(null);

  useEffect(() => { auditApi.actions().then(setActions).catch(() => undefined); }, []);
  useEffect(() => {
    const params: Record<string, string | number> = { page };
    Object.entries(filters).forEach(([k, v]) => { if (v) params[k] = v; });
    const t = setTimeout(() => auditApi.list(params).then(setData).catch((e) => notify(errorMessage(e), "danger")), 250);
    return () => clearTimeout(t);
  }, [filters, page, notify]);

  const setFilter = (k: keyof typeof filters, v: string) => { setFilters({ ...filters, [k]: v }); setPage(1); };
  return (
    <div>
      <div className="row g-2 mb-3">
        <div className="col-md-2"><input className="form-control form-control-sm" placeholder="Username" aria-label="Username" value={filters.user} onChange={(e) => setFilter("user", e.target.value)} /></div>
        <div className="col-md-3">
          <select className="form-select form-select-sm" aria-label="Action" value={filters.action} onChange={(e) => setFilter("action", e.target.value)}>
            <option value="">All actions</option>
            {actions.map((a) => <option key={a.value} value={a.value}>{a.label}</option>)}
          </select>
        </div>
        <div className="col-md-3"><input className="form-control form-control-sm" placeholder="Search description" aria-label="Search description" value={filters.q} onChange={(e) => setFilter("q", e.target.value)} /></div>
        <div className="col-md-2"><input type="date" className="form-control form-control-sm" aria-label="From" value={filters.from} onChange={(e) => setFilter("from", e.target.value)} /></div>
        <div className="col-md-2"><input type="date" className="form-control form-control-sm" aria-label="To" value={filters.to} onChange={(e) => setFilter("to", e.target.value)} /></div>
      </div>
      {!data ? <Spinner /> : (<>
        <table className="table table-sm table-hover small">
          <thead><tr><th>Time</th><th>User</th><th>Action</th><th>Description</th><th>IP</th></tr></thead>
          <tbody>
            {data.results.map((a) => (
              <tr key={a.id} role="button" onClick={() => setDetail(a)}>
                <td className="text-nowrap">{formatDateTime(a.timestamp)}</td><td>{a.username || "—"}</td><td>{a.action_label}</td>
                <td>{a.description}</td><td>{a.ip_address || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <Pager count={data.count} page={page} pageSize={25} onPage={setPage} />
      </>)}
      <Modal open={detail !== null} onClose={() => setDetail(null)} title="Audit entry">
        {detail && (
          <dl className="row small mb-0">
            <dt className="col-4">Time</dt><dd className="col-8">{formatDateTime(detail.timestamp)}</dd>
            <dt className="col-4">User</dt><dd className="col-8">{detail.username || "—"}</dd>
            <dt className="col-4">Action</dt><dd className="col-8">{detail.action_label}</dd>
            <dt className="col-4">Object</dt><dd className="col-8">{detail.object_type} {detail.object_id}</dd>
            <dt className="col-4">IP address</dt><dd className="col-8">{detail.ip_address || "—"}</dd>
            <dt className="col-4">User agent</dt><dd className="col-8 text-break">{detail.user_agent || "—"}</dd>
            <dt className="col-4">Details</dt><dd className="col-8"><pre className="small mb-0">{JSON.stringify(detail.metadata, null, 2)}</pre></dd>
          </dl>
        )}
      </Modal>
    </div>
  );
}

/* --------------------------------------------------------------------- usage */

function UsagePanel() {
  const [days, setDays] = useState(7);
  const [data, setData] = useState<Awaited<ReturnType<typeof aiApi.usage>> | null>(null);
  useEffect(() => { setData(null); aiApi.usage(days).then(setData).catch(() => undefined); }, [days]);
  const labels: Record<string, string> = { analyze: "Grammar & spelling analysis", predict: "Predictions", assist: "Assistant operations" };
  return (
    <div>
      <div className="d-flex align-items-center gap-2 mb-3">
        <label className="small" htmlFor="usage-days">Period</label>
        <select id="usage-days" className="form-select form-select-sm" style={{ width: 160 }} value={days} onChange={(e) => setDays(Number(e.target.value))}>
          <option value={1}>Last 24 hours</option><option value={7}>Last 7 days</option><option value={30}>Last 30 days</option><option value={90}>Last 90 days</option>
        </select>
      </div>
      {!data ? <Spinner /> : (
        <div className="row g-4">
          <div className="col-lg-7">
            <table className="table table-sm small">
              <thead><tr><th>Request type</th><th className="text-end">Requests</th><th className="text-end">Avg. latency</th><th className="text-end">Failures</th></tr></thead>
              <tbody>
                {data.by_type.map((r) => (
                  <tr key={r.request_type}><td>{labels[r.request_type] || r.request_type}</td><td className="text-end">{r.count}</td>
                    <td className="text-end">{Math.round(r.avg_latency || 0)} ms</td><td className="text-end">{r.failures}</td></tr>
                ))}
                {data.by_type.length === 0 && <tr><td colSpan={4} className="text-body-secondary">No AI requests in this period.</td></tr>}
              </tbody>
              <tfoot><tr><th>Total</th><th className="text-end">{data.total}</th><th colSpan={2} /></tr></tfoot>
            </table>
          </div>
          <div className="col-lg-5">
            <table className="table table-sm small">
              <thead><tr><th>Assistant operation</th><th className="text-end">Uses</th></tr></thead>
              <tbody>
                {data.by_operation.map((r) => <tr key={r.operation}><td>{r.operation.replace(/_/g, " ")}</td><td className="text-end">{r.count}</td></tr>)}
                {data.by_operation.length === 0 && <tr><td colSpan={2} className="text-body-secondary">None yet.</td></tr>}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
