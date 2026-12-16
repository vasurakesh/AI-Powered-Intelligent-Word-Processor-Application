import type { Editor } from "@tiptap/react";
import { useEffect, useMemo, useRef, useState } from "react";
import { AIRequestError, aiClient, CancelledError } from "../ai/aiClient";
import type { AIIssue, AssistOperation, AssistResult, UserSettings } from "../api/types";
import { useToast } from "../context/ToastContext";
import { allIssues } from "./extensions/AIUnderline";

export interface AIRequest {
  operation: AssistOperation;
  options?: Record<string, string>;
  nonce: number;
}

const OPERATIONS: { op: AssistOperation; label: string; icon: string; description: string; llm?: boolean }[] = [
  { op: "correct_grammar", label: "Correct Grammar", icon: "spellcheck", description: "Fix grammatical errors" },
  { op: "improve", label: "Improve Writing", icon: "stars", description: "Improve sentence quality" },
  { op: "rewrite", label: "Rewrite", icon: "arrow-repeat", description: "Rewrite selected content" },
  { op: "professional", label: "Professional Tone", icon: "briefcase", description: "Convert informal text into professional language" },
  { op: "simplify", label: "Simplify", icon: "text-paragraph", description: "Make complex sentences easier to understand" },
  { op: "expand", label: "Expand", icon: "arrows-angle-expand", description: "Expand short sentences into detailed content", llm: true },
  { op: "summarize", label: "Summarize", icon: "card-text", description: "Generate concise summaries" },
  { op: "continue", label: "Continue Writing", icon: "pencil", description: "Generate relevant continuation" },
  { op: "translate", label: "Translate", icon: "translate", description: "Translate into supported languages", llm: true },
  { op: "change_tone", label: "Change Tone", icon: "sliders", description: "Formal, informal, technical, conversational" },
  { op: "explain", label: "Explain", icon: "question-circle", description: "Explain the meaning of selected text", llm: true },
];
const TONES = ["formal", "informal", "technical", "conversational", "friendly", "persuasive", "confident"];
type Scope = "selection" | "paragraph" | "document";

interface Props {
  editor: Editor;
  open: boolean;
  onClose: () => void;
  request: AIRequest | null;
  llmAvailable: boolean;
  translationAvailable: boolean;
  languages: string[];
  readOnly: boolean;
  documentId: string;
  settings: UserSettings | null;
  onToggleSetting: (patch: Partial<UserSettings>) => void;
  onIssueSelect: (issue: AIIssue, from: number, to: number) => void;
  issuesVersion: number;
}

function escapeHtml(s: string) {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

/** Convert plain model output to editor HTML (paragraphs and simple lists). */
export function textToHtml(text: string): string {
  const lines = text.replace(/\r/g, "").split(/\n/);
  const out: string[] = [];
  let list: "ul" | "ol" | null = null;
  const closeList = () => { if (list) { out.push(`</${list}>`); list = null; } };
  for (const raw of lines) {
    const line = raw.trimEnd();
    const bullet = line.match(/^\s*[-*•]\s+(.*)$/);
    const numbered = line.match(/^\s*\d+[.)]\s+(.*)$/);
    if (bullet || numbered) {
      const kind = bullet ? "ul" : "ol";
      if (list !== kind) { closeList(); out.push(`<${kind}>`); list = kind; }
      out.push(`<li><p>${escapeHtml((bullet || numbered)![1])}</p></li>`);
      continue;
    }
    closeList();
    if (!line.trim()) continue;
    const heading = line.match(/^#{1,3}\s+(.*)$/);
    if (heading) out.push(`<h3>${escapeHtml(heading[1])}</h3>`);
    else out.push(`<p>${escapeHtml(line.replace(/\*\*(.+?)\*\*/g, "$1"))}</p>`);
  }
  closeList();
  return out.join("");
}

export function AIPanel({ editor, open, onClose, request, llmAvailable, translationAvailable, languages, readOnly, documentId,
  settings, onToggleSetting, onIssueSelect, issuesVersion }: Props) {
  const { notify } = useToast();
  const [tab, setTab] = useState<"assist" | "issues" | "settings">("assist");
  const [scope, setScope] = useState<Scope>("selection");
  const [operation, setOperation] = useState<AssistOperation>("improve");
  const [tone, setTone] = useState("formal");
  const [language, setLanguage] = useState(languages.find((l) => l !== "English") || "Hindi");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<AssistResult | null>(null);
  const [error, setError] = useState("");
  const [source, setSource] = useState<{ from: number; to: number; text: string; scope: Scope } | null>(null);
  const lastNonce = useRef(0);

  const hasSelection = !editor.state.selection.empty;

  const resolveRange = (wanted: Scope): { from: number; to: number; text: string; scope: Scope } => {
    const { state } = editor;
    const { from, to, empty } = state.selection;
    if (wanted === "selection" && !empty) return { from, to, text: state.doc.textBetween(from, to, "\n\n"), scope: "selection" };
    if (wanted === "document") {
      return { from: 0, to: state.doc.content.size, text: editor.getText({ blockSeparator: "\n\n" }), scope: "document" };
    }
    const $from = state.selection.$from;
    const depth = $from.depth > 0 ? $from.depth : 1;
    const start = $from.start(depth);
    const end = $from.end(depth);
    return { from: start, to: end, text: state.doc.textBetween(start, end, "\n"), scope: "paragraph" };
  };

  const contextFor = (range: { from: number; to: number }) => {
    const doc = editor.state.doc;
    const before = doc.textBetween(Math.max(0, range.from - 4000), range.from, "\n");
    const after = doc.textBetween(range.to, Math.min(doc.content.size, range.to + 1500), "\n");
    return `${before}\n[…]\n${after}`.slice(-5000);
  };

  const run = async (op: AssistOperation, opts?: Record<string, string>, wantedScope?: Scope) => {
    setTab("assist");
    setOperation(op);
    const effectiveScope = wantedScope ?? (editor.state.selection.empty ? (op === "summarize" || op === "explain" ? "document" : "paragraph") : "selection");
    setScope(effectiveScope);
    const range = resolveRange(effectiveScope);
    if (!range.text.trim()) {
      setError("There is no text to work with. Select text or place the cursor in a paragraph.");
      setResult(null);
      return;
    }
    const options: Record<string, string> = { ...opts };
    if (op === "change_tone") options.tone = opts?.tone || tone;
    if (op === "translate") options.language = opts?.language || language;
    if (opts?.tone) setTone(opts.tone);
    if (opts?.language) setLanguage(opts.language);
    setSource(range);
    setBusy(true);
    setError("");
    setResult(null);
    try {
      const res = await aiClient.assist(op, range.text, options, contextFor(range), documentId);
      setResult(res);
      if (res.notice) notify(res.notice, "warning", 7000);
    } catch (e) {
      if (e instanceof CancelledError) return;
      setError(e instanceof AIRequestError ? e.message : "The AI assistant failed. Please try again.");
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    if (request && request.nonce !== lastNonce.current) {
      lastNonce.current = request.nonce;
      void run(request.operation, request.options);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [request]);

  const sourceStillValid = () => {
    if (!source) return false;
    if (source.scope === "document") return true;
    const size = editor.state.doc.content.size;
    if (source.to > size) return false;
    const sep = source.scope === "selection" ? "\n\n" : "\n";
    return editor.state.doc.textBetween(source.from, source.to, sep) === source.text;
  };

  const replace = () => {
    if (!result || !source) return;
    if (!sourceStillValid()) {
      notify("The original text has changed since the suggestion was generated. Use Insert Below or Copy instead.", "warning");
      return;
    }
    const multi = /\n/.test(result.result.trim());
    if (source.scope === "document") {
      editor.chain().focus().setContent(textToHtml(result.result)).run();
      editor.view.dispatch(editor.state.tr.setMeta("forceUpdate", true));
    } else if (!multi) {
      const tr = editor.state.tr.insertText(result.result.trim(), source.from, source.to);
      editor.view.dispatch(tr);
      editor.commands.focus();
    } else {
      editor.chain().focus().insertContentAt({ from: source.from, to: source.to }, textToHtml(result.result)).run();
    }
    setResult(null);
    notify("Text replaced. Press Ctrl+Z to undo.", "success");
  };

  const insertBelow = () => {
    if (!result) return;
    const pos = source ? Math.min(source.to, editor.state.doc.content.size) : editor.state.selection.to;
    const $pos = editor.state.doc.resolve(pos);
    const after = $pos.depth > 0 ? $pos.after(1) : editor.state.doc.content.size;
    editor.chain().focus().insertContentAt(after, textToHtml(result.result)).run();
    setResult(null);
  };

  const suggestTracked = () => {
    if (!result || !source || source.scope === "document") return;
    if (!sourceStillValid()) {
      notify("The original text has changed since the suggestion was generated.", "warning");
      return;
    }
    editor.chain().focus().suggestReplacement(source.from, source.to, result.result.trim()).run();
    setResult(null);
    notify("Added as a tracked change. Accept or reject it from the Review tab.", "info");
  };

  const copy = async () => {
    if (!result) return;
    try {
      await navigator.clipboard.writeText(result.result);
      notify("Copied to clipboard.", "success");
    } catch {
      const area = document.createElement("textarea");
      area.value = result.result;
      document.body.appendChild(area);
      area.select();
      document.execCommand("copy");
      area.remove();
      notify("Copied to clipboard.", "success");
    }
  };

  const issues = useMemo(() => (tab === "issues" ? allIssues(editor.state) : []),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [tab, issuesVersion, editor]);
  const counts = useMemo(() => {
    const all = allIssues(editor.state);
    return { spelling: all.filter((i) => i.issue.type === "spelling").length, grammar: all.filter((i) => i.issue.type === "grammar").length,
      style: all.filter((i) => i.issue.type === "style").length };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [issuesVersion, editor]);

  if (!open) return null;
  const current = OPERATIONS.find((o) => o.op === operation)!;
  const needsLLM = (op: AssistOperation) => (op === "translate" ? !llmAvailable && !translationAvailable : !llmAvailable && !!OPERATIONS.find((o) => o.op === op)?.llm);

  return (
    <aside className="ai-panel" aria-label="AI Assistant" data-testid="ai-panel">
      <div className="ai-panel-header">
        <strong><i className="bi bi-stars me-1 text-primary" />AI Assistant</strong>
        <button className="btn btn-sm btn-link text-reset" onClick={onClose} title="Collapse AI Assistant" aria-label="Collapse AI Assistant"><i className="bi bi-chevron-double-right" /></button>
      </div>
      <ul className="nav nav-tabs nav-fill small px-2">
        <li className="nav-item"><button className={`nav-link ${tab === "assist" ? "active" : ""}`} onClick={() => setTab("assist")}>Assist</button></li>
        <li className="nav-item"><button className={`nav-link ${tab === "issues" ? "active" : ""}`} onClick={() => setTab("issues")} data-testid="issues-tab">
          Issues <span className="badge text-bg-secondary">{counts.spelling + counts.grammar + counts.style}</span></button></li>
        <li className="nav-item"><button className={`nav-link ${tab === "settings" ? "active" : ""}`} onClick={() => setTab("settings")}>Settings</button></li>
      </ul>
      <div className="ai-panel-body">
        {tab === "assist" && (<>
          <div className="mb-2">
            <div className="small text-body-secondary mb-1">Apply to</div>
            <div className="btn-group btn-group-sm w-100" role="group">
              {(["selection", "paragraph", "document"] as Scope[]).map((s) => (
                <button key={s} className={`btn ${scope === s ? "btn-primary" : "btn-outline-primary"}`} disabled={s === "selection" && !hasSelection && scope !== "selection"}
                  onMouseDown={(e) => e.preventDefault()} onClick={() => setScope(s)}>
                  {s === "selection" ? "Selection" : s === "paragraph" ? "Paragraph" : "Whole document"}
                </button>
              ))}
            </div>
          </div>
          <div className="ai-ops">
            {OPERATIONS.map((o) => (
              <button key={o.op} className={`ai-op ${operation === o.op ? "active" : ""}`} title={needsLLM(o.op) ? `${o.description}. Requires a local LLM.` : o.description}
                onMouseDown={(e) => e.preventDefault()} onClick={() => setOperation(o.op)} data-testid={`op-${o.op}`}>
                <i className={`bi bi-${o.icon}`} /><span>{o.label}</span>{needsLLM(o.op) && <i className="bi bi-lock-fill small ms-auto opacity-50" />}
              </button>
            ))}
          </div>
          {operation === "change_tone" && (
            <select className="form-select form-select-sm mt-2" value={tone} onChange={(e) => setTone(e.target.value)} aria-label="Tone">
              {TONES.map((t) => <option key={t} value={t}>{t[0].toUpperCase() + t.slice(1)}</option>)}
            </select>
          )}
          {operation === "translate" && (
            <select className="form-select form-select-sm mt-2" value={language} onChange={(e) => setLanguage(e.target.value)} aria-label="Language">
              {languages.map((l) => <option key={l}>{l}</option>)}
            </select>
          )}
          <button className="btn btn-primary btn-sm w-100 mt-2" disabled={busy || (readOnly && !["summarize", "explain", "translate"].includes(operation))}
            onMouseDown={(e) => e.preventDefault()} onClick={() => run(operation, undefined, scope === "selection" && !hasSelection ? "paragraph" : scope)} data-testid="ai-run">
            {busy ? <><span className="spinner-border spinner-border-sm me-2" />Working…</> : <><i className={`bi bi-${current.icon} me-1`} />{current.label}</>}
          </button>
          {busy && <button className="btn btn-link btn-sm w-100" onClick={() => { aiClient.cancel("assist"); setBusy(false); }}>Cancel</button>}
          {error && <div className="alert alert-warning small mt-2 mb-0" role="alert" data-testid="ai-error">{error}</div>}
          {result && (
            <div className="ai-result mt-3" data-testid="ai-result">
              <div className="small text-body-secondary d-flex justify-content-between">
                <span>Suggestion ({result.provider === "builtin" ? "offline engine" : result.provider})</span>
                {source && <span>{source.scope}</span>}
              </div>
              <div className="ai-result-text">{result.result}</div>
              {source && source.scope !== "document" && (
                <details className="small mt-1"><summary className="text-body-secondary">Original</summary><div className="ai-original">{source.text}</div></details>
              )}
              <div className="d-flex flex-wrap gap-1 mt-2">
                {!readOnly && !["summarize", "explain"].includes(result.operation) && (
                  <button className="btn btn-sm btn-success" onClick={replace} data-testid="ai-replace"><i className="bi bi-check2 me-1" />Replace Selected Text</button>
                )}
                {!readOnly && <button className="btn btn-sm btn-outline-primary" onClick={insertBelow} data-testid="ai-insert"><i className="bi bi-text-indent-left me-1" />Insert Below</button>}
                <button className="btn btn-sm btn-outline-secondary" onClick={copy}><i className="bi bi-clipboard me-1" />Copy</button>
                <button className="btn btn-sm btn-outline-danger" onClick={() => setResult(null)} data-testid="ai-reject"><i className="bi bi-x me-1" />Reject</button>
                {!readOnly && source && source.scope !== "document" && !["summarize", "explain", "continue"].includes(result.operation) && (
                  <button className="btn btn-sm btn-outline-secondary" onClick={suggestTracked} title="Insert as a tracked change to review later">
                    <i className="bi bi-pencil-square me-1" />As tracked change</button>
                )}
              </div>
            </div>
          )}
          <div className="small text-body-secondary mt-3">
            <i className="bi bi-shield-lock me-1" />All processing happens on your organisation's servers. Generated text is never applied until you choose.
          </div>
        </>)}

        {tab === "issues" && (
          <div>
            <div className="d-flex gap-2 small mb-2">
              <span className="issue-dot spelling" /> {counts.spelling} spelling
              <span className="issue-dot grammar ms-2" /> {counts.grammar} grammar
              <span className="issue-dot style ms-2" /> {counts.style} style
            </div>
            {issues.length === 0 ? <div className="text-body-secondary small">No issues found. 🎉</div> : (
              <div className="list-group list-group-flush small">
                {issues.slice(0, 300).map(({ issue, from, to }) => (
                  <button key={`${issue.id}-${from}`} className="list-group-item list-group-item-action px-1" onClick={() => onIssueSelect(issue, from, to)}>
                    <span className={`issue-dot ${issue.type} me-2`} />
                    <span className="text-decoration-line-through text-body-secondary">{issue.original}</span>
                    {issue.replacements[0] !== undefined && <> → <strong>{issue.replacements[0] || "(remove)"}</strong></>}
                    <div className="text-body-secondary">{issue.message}</div>
                  </button>
                ))}
              </div>
            )}
          </div>
        )}

        {tab === "settings" && settings && (
          <div className="small">
            <p className="text-body-secondary">Real-time assistance while you type:</p>
            {([
              ["spell_check_enabled", "Spelling (red underline)"],
              ["grammar_check_enabled", "Grammar (blue underline)"],
              ["style_suggestions_enabled", "Style & clarity (green underline)"],
              ["sentence_prediction_enabled", "Sentence prediction (ghost text, Tab to accept)"],
              ["next_word_prediction_enabled", "Next-word suggestions"],
              ["show_ai_indicator", "Show AI activity indicator"],
            ] as [keyof UserSettings, string][]).map(([key, label]) => (
              <div className="form-check form-switch mb-2" key={key}>
                <input id={`ai-${key}`} className="form-check-input" type="checkbox" checked={Boolean(settings[key])}
                  onChange={(e) => onToggleSetting({ [key]: e.target.checked } as Partial<UserSettings>)} />
                <label htmlFor={`ai-${key}`} className="form-check-label">{label}</label>
              </div>
            ))}
            <div className="mt-3 text-body-secondary">
              Personal dictionary: {settings.personal_dictionary.length} word(s). Manage it in your profile.
            </div>
          </div>
        )}
      </div>
    </aside>
  );
}
