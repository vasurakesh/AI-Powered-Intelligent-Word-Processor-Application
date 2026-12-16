import { useEffect, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { errorMessage } from "../api/client";
import { auditApi, authApi } from "../api/endpoints";
import type { AuditEntry, SessionInfo, UserSettings } from "../api/types";
import { AppNavbar } from "../components/AppNavbar";
import { Spinner } from "../components/Modal";
import { useAuth } from "../context/AuthContext";
import { useToast } from "../context/ToastContext";
import { formatDateTime } from "../utils/format";
import { FONT_FAMILIES } from "../utils/layout";

type Tab = "profile" | "preferences" | "password" | "dictionary" | "sessions" | "activity";

const TABS: { key: Tab; label: string; icon: string }[] = [
  { key: "profile", label: "Profile", icon: "person" },
  { key: "preferences", label: "Preferences", icon: "sliders" },
  { key: "password", label: "Password", icon: "key" },
  { key: "dictionary", label: "Personal dictionary", icon: "book" },
  { key: "sessions", label: "Sessions & API token", icon: "laptop" },
  { key: "activity", label: "My activity", icon: "clock-history" },
];

export default function ProfilePage() {
  const [params] = useSearchParams();
  const [tab, setTab] = useState<Tab>((params.get("tab") as Tab) || "profile");
  const { user } = useAuth();
  return (
    <div className="app-shell">
      <AppNavbar />
      <div className="container py-4">
        <h1 className="h4 mb-4">Profile &amp; preferences</h1>
        {user?.must_change_password && <div className="alert alert-warning">Your administrator requires you to choose a new password before continuing.</div>}
        <div className="row g-4">
          <div className="col-md-3">
            <div className="list-group" role="tablist">
              {TABS.map((t) => (
                <button key={t.key} role="tab" aria-selected={tab === t.key}
                  className={`list-group-item list-group-item-action ${tab === t.key ? "active" : ""}`} onClick={() => setTab(t.key)}>
                  <i className={`bi bi-${t.icon} me-2`} />{t.label}
                </button>
              ))}
            </div>
          </div>
          <div className="col-md-9">
            <div className="card shadow-sm"><div className="card-body">
              {tab === "profile" && <ProfileForm />}
              {tab === "preferences" && <PreferencesForm />}
              {tab === "password" && <PasswordForm />}
              {tab === "dictionary" && <DictionaryEditor />}
              {tab === "sessions" && <SessionsPanel />}
              {tab === "activity" && <ActivityPanel />}
            </div></div>
          </div>
        </div>
      </div>
    </div>
  );
}

function ProfileForm() {
  const { user, setUser } = useAuth();
  const { notify } = useToast();
  const [form, setForm] = useState({
    first_name: user?.first_name || "", last_name: user?.last_name || "", display_name: user?.display_name || "",
    email: user?.email || "", job_title: user?.job_title || "", department: user?.department || "",
  });
  const [busy, setBusy] = useState(false);
  if (!user) return null;
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      setUser(await authApi.updateMe(form));
      notify("Profile updated", "success");
    } catch (err) {
      notify(errorMessage(err), "danger");
    } finally {
      setBusy(false);
    }
  };
  const field = (key: keyof typeof form, label: string, type = "text") => (
    <div className="col-md-6">
      <label className="form-label small" htmlFor={`pf-${key}`}>{label}</label>
      <input id={`pf-${key}`} type={type} className="form-control" value={form[key]} maxLength={150}
        onChange={(e) => setForm({ ...form, [key]: e.target.value })} />
    </div>
  );
  return (
    <form onSubmit={submit}>
      <p className="text-body-secondary small">Signed in as <strong>{user.username}</strong> ({user.role === "administrator" ? "Administrator" : "User"}). Last login {formatDateTime(user.last_login)}.</p>
      <div className="row g-3">
        {field("first_name", "First name")}
        {field("last_name", "Last name")}
        {field("display_name", "Display name")}
        {field("email", "Email", "email")}
        {field("job_title", "Job title")}
        {field("department", "Department")}
      </div>
      <button className="btn btn-primary mt-3" disabled={busy}>{busy ? "Saving…" : "Save profile"}</button>
    </form>
  );
}

function PreferencesForm() {
  const { settings, updateSettings } = useAuth();
  const { notify } = useToast();
  const [form, setForm] = useState<UserSettings | null>(settings);
  useEffect(() => setForm(settings), [settings]);
  if (!form) return <Spinner />;
  const toggle = (key: keyof UserSettings, label: string, help?: string) => (
    <div className="form-check form-switch mb-2">
      <input className="form-check-input" type="checkbox" id={`pref-${key}`} checked={Boolean(form[key])}
        onChange={(e) => setForm({ ...form, [key]: e.target.checked })} />
      <label className="form-check-label" htmlFor={`pref-${key}`}>{label}{help && <span className="d-block small text-body-secondary">{help}</span>}</label>
    </div>
  );
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    try {
      const { personal_dictionary: _ignored, updated_at: _u, ...patch } = form;
      void _ignored; void _u;
      await updateSettings(patch);
      notify("Preferences saved", "success");
    } catch (err) {
      notify(errorMessage(err), "danger");
    }
  };
  return (
    <form onSubmit={submit}>
      <h2 className="h6">Appearance</h2>
      <div className="mb-3" style={{ maxWidth: 260 }}>
        <label className="form-label small" htmlFor="pref-theme">Theme</label>
        <select id="pref-theme" className="form-select" value={form.theme} onChange={(e) => setForm({ ...form, theme: e.target.value as UserSettings["theme"] })}>
          <option value="light">Light</option><option value="dark">Dark</option><option value="system">Follow system</option>
        </select>
      </div>
      <h2 className="h6 mt-4">Writing assistance</h2>
      {toggle("spell_check_enabled", "Spelling suggestions", "Red underlines for misspelled or contextually wrong words.")}
      {toggle("grammar_check_enabled", "Grammar suggestions", "Blue underlines for grammar problems.")}
      {toggle("style_suggestions_enabled", "Style & clarity suggestions", "Green underlines for wordiness, passive voice and tone.")}
      {toggle("sentence_prediction_enabled", "Sentence prediction (ghost text)", "Press Tab to accept, Esc to dismiss.")}
      {toggle("next_word_prediction_enabled", "Next-word suggestions", "Shows likely next words while you type.")}
      {toggle("show_ai_indicator", "Show AI activity indicator")}
      {toggle("ai_panel_open", "Open the AI assistant panel by default")}
      <h2 className="h6 mt-4">Editor defaults</h2>
      <div className="row g-3">
        <div className="col-md-5">
          <label className="form-label small" htmlFor="pref-font">Default font</label>
          <select id="pref-font" className="form-select" value={form.default_font_family} onChange={(e) => setForm({ ...form, default_font_family: e.target.value })}>
            {FONT_FAMILIES.map((f) => <option key={f}>{f}</option>)}
          </select>
        </div>
        <div className="col-md-3">
          <label className="form-label small" htmlFor="pref-size">Default size (pt)</label>
          <input id="pref-size" type="number" min={6} max={96} className="form-control" value={form.default_font_size}
            onChange={(e) => setForm({ ...form, default_font_size: Number(e.target.value) })} />
        </div>
        <div className="col-md-4">
          <label className="form-label small" htmlFor="pref-autosave">Autosave every (seconds)</label>
          <input id="pref-autosave" type="number" min={0} max={3600} className="form-control" placeholder="System default"
            value={form.autosave_interval_seconds ?? ""}
            onChange={(e) => setForm({ ...form, autosave_interval_seconds: e.target.value === "" ? null : Number(e.target.value) })} />
          <div className="form-text">Empty uses the system default; 0 turns autosave off.</div>
        </div>
      </div>
      <button className="btn btn-primary mt-4">Save preferences</button>
    </form>
  );
}

function PasswordForm() {
  const { notify } = useToast();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError("");
    if (next !== confirm) {
      setError("The new passwords do not match.");
      return;
    }
    setBusy(true);
    try {
      await authApi.changePassword(current, next);
      notify("Password changed. Other sessions were signed out.", "success");
      setCurrent(""); setNext(""); setConfirm("");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };
  return (
    <form onSubmit={submit} style={{ maxWidth: 420 }}>
      {error && <div className="alert alert-danger py-2 small">{error}</div>}
      <div className="mb-3">
        <label className="form-label small" htmlFor="pw-current">Current password</label>
        <input id="pw-current" type="password" className="form-control" autoComplete="current-password" required value={current} onChange={(e) => setCurrent(e.target.value)} />
      </div>
      <div className="mb-3">
        <label className="form-label small" htmlFor="pw-new">New password</label>
        <input id="pw-new" type="password" className="form-control" autoComplete="new-password" required minLength={10} value={next} onChange={(e) => setNext(e.target.value)} />
        <div className="form-text">At least 10 characters; avoid common or purely numeric passwords.</div>
      </div>
      <div className="mb-3">
        <label className="form-label small" htmlFor="pw-confirm">Confirm new password</label>
        <input id="pw-confirm" type="password" className="form-control" autoComplete="new-password" required value={confirm} onChange={(e) => setConfirm(e.target.value)} />
      </div>
      <button className="btn btn-primary" disabled={busy}>{busy ? "Changing…" : "Change password"}</button>
    </form>
  );
}

function DictionaryEditor() {
  const { settings, updateSettings } = useAuth();
  const { notify } = useToast();
  const [word, setWord] = useState("");
  const words = settings?.personal_dictionary || [];
  const save = async (list: string[]) => {
    try {
      await updateSettings({ personal_dictionary: list });
    } catch (err) {
      notify(errorMessage(err), "danger");
    }
  };
  const add = (e: FormEvent) => {
    e.preventDefault();
    const w = word.trim();
    if (!w || words.some((x) => x.toLowerCase() === w.toLowerCase())) return;
    setWord("");
    void save([...words, w].sort((a, b) => a.localeCompare(b)));
  };
  return (
    <div>
      <p className="small text-body-secondary">Words in your dictionary are never flagged as spelling mistakes. Use “Add to dictionary” on a suggestion card or add words here.</p>
      <form className="d-flex gap-2 mb-3" onSubmit={add} style={{ maxWidth: 420 }}>
        <input className="form-control" placeholder="Add a word" value={word} maxLength={64} onChange={(e) => setWord(e.target.value)} aria-label="Word" />
        <button className="btn btn-primary">Add</button>
      </form>
      {words.length === 0 ? <p className="text-body-secondary small">Your dictionary is empty.</p> : (
        <div className="d-flex flex-wrap gap-2">
          {words.map((w) => (
            <span key={w} className="badge text-bg-light border d-inline-flex align-items-center gap-1 fs-6 fw-normal">
              {w}
              <button className="btn-close" style={{ fontSize: "0.55rem" }} aria-label={`Remove ${w}`} onClick={() => void save(words.filter((x) => x !== w))} />
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

function SessionsPanel() {
  const { notify } = useToast();
  const [sessions, setSessions] = useState<SessionInfo[] | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const load = () => authApi.sessions().then(setSessions).catch((err) => notify(errorMessage(err), "danger"));
  useEffect(() => { void load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div>
      <div className="d-flex align-items-center mb-2">
        <h2 className="h6 mb-0 me-auto">Active sessions</h2>
        <button className="btn btn-sm btn-outline-danger" onClick={async () => {
          const r = await authApi.revokeOtherSessions();
          notify(`Signed out ${r.revoked} other session(s)`, "success");
          void load();
        }}>Sign out other sessions</button>
      </div>
      {!sessions ? <Spinner /> : (
        <table className="table table-sm align-middle small">
          <thead><tr><th>Device</th><th>IP address</th><th>Started</th><th>Last seen</th><th /></tr></thead>
          <tbody>
            {sessions.map((s) => (
              <tr key={s.id}>
                <td className="text-truncate" style={{ maxWidth: 260 }} title={s.user_agent}>{s.user_agent || "Unknown"} {s.current && <span className="badge text-bg-success ms-1">This session</span>}</td>
                <td>{s.ip_address || "—"}</td>
                <td>{formatDateTime(s.created_at)}</td>
                <td>{formatDateTime(s.last_seen)}</td>
                <td className="text-end">{!s.current && <button className="btn btn-sm btn-link text-danger" onClick={async () => { await authApi.revokeSession(s.id); void load(); }}>Sign out</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <h2 className="h6 mt-4">API token</h2>
      <p className="small text-body-secondary">A personal token lets scripts on your internal network call the API with the header <code>Authorization: Token &lt;token&gt;</code>. Creating a new token replaces the old one.</p>
      {token && <div className="alert alert-warning small">Copy this token now; it will not be shown again:<br /><code className="user-select-all">{token}</code></div>}
      <div className="d-flex gap-2">
        <button className="btn btn-sm btn-outline-primary" onClick={async () => setToken((await authApi.createToken()).token)}>Generate token</button>
        <button className="btn btn-sm btn-outline-secondary" onClick={async () => { await authApi.deleteToken(); setToken(null); notify("Token revoked", "success"); }}>Revoke token</button>
      </div>
    </div>
  );
}

function ActivityPanel() {
  const [items, setItems] = useState<AuditEntry[] | null>(null);
  useEffect(() => { auditApi.mine().then(setItems).catch(() => setItems([])); }, []);
  if (!items) return <Spinner />;
  if (items.length === 0) return <p className="text-body-secondary small">No activity recorded yet.</p>;
  return (
    <table className="table table-sm small">
      <thead><tr><th>When</th><th>Action</th><th>Details</th><th>IP</th></tr></thead>
      <tbody>
        {items.map((a) => (
          <tr key={a.id}><td className="text-nowrap">{formatDateTime(a.timestamp)}</td><td>{a.action_label}</td><td>{a.description}</td><td>{a.ip_address || "—"}</td></tr>
        ))}
      </tbody>
    </table>
  );
}
