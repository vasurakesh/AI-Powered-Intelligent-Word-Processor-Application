import type { Editor } from "@tiptap/react";
import { useEffect, useMemo, useState } from "react";
import type { AIIssue } from "../api/types";
import { allIssues } from "./extensions/AIUnderline";
import { isRewrite, type ProofreadStatus } from "./hooks/useRealtimeGrammar";
import { issueCategory, textStats, wordDiff, writingScore, type IssueCategory } from "../utils/writing";

type Filter = "all" | IssueCategory;
type Placed = { issue: AIIssue; from: number; to: number };

const CHIPS: { key: Filter; label: string }[] = [
  { key: "all", label: "All" },
  { key: "spelling", label: "Spelling" },
  { key: "grammar", label: "Grammar" },
  { key: "clarity", label: "Clarity" },
];

const ICON: Record<IssueCategory, string> = { spelling: "spellcheck", grammar: "type", clarity: "magic" };

interface Props {
  editor: Editor;
  issuesVersion: number;
  readOnly: boolean;
  liveProofread: boolean;
  llmConfigured: boolean;
  model: string;
  status: ProofreadStatus;
  onSelect: (issue: AIIssue, from: number, to: number) => void;
  onDismiss: (issue: AIIssue) => void;
  onAddToDictionary: (issue: AIIssue) => void;
  onOpenPerformance: () => void;
}

/** Grammarly-style review pane: writing score, category chips and one card per suggestion. */
export function SuggestionsPane({ editor, issuesVersion, readOnly, liveProofread, llmConfigured, model, status, onSelect, onDismiss,
  onAddToDictionary, onOpenPerformance }: Props) {
  const [filter, setFilter] = useState<Filter>("all");
  const [activeKey, setActiveKey] = useState<string | null>(null);

  const items = useMemo(() => {
    const seen = new Set<string>();
    return allIssues(editor.state).filter(({ issue, from }) => {
      const key = `${issue.id}@${from}`;
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    }).sort((a, b) => a.from - b.from || Number(isRewrite(a.issue)) - Number(isRewrite(b.issue)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [issuesVersion, editor]);

  const words = useMemo(() => textStats(editor.getText({ blockSeparator: "\n" })).words,
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [issuesVersion, editor]);
  const score = writingScore(items.map((i) => i.issue), words);
  const counts = useMemo(() => {
    const c: Record<Filter, number> = { all: items.length, spelling: 0, grammar: 0, clarity: 0 };
    items.forEach(({ issue }) => { c[issueCategory(issue)]++; });
    return c;
  }, [items]);
  const visible = filter === "all" ? items : items.filter(({ issue }) => issueCategory(issue) === filter);
  const keyOf = (p: Placed) => `${p.issue.id}@${p.from}`;
  const active = visible.find((p) => keyOf(p) === activeKey) ?? visible[0];

  useEffect(() => {
    if (activeKey && !visible.some((p) => keyOf(p) === activeKey)) setActiveKey(null);
  }, [visible, activeKey]);

  const apply = (placed: Placed[]) => {
    const tr = editor.state.tr;
    let applied = 0;
    [...placed].sort((a, b) => b.from - a.from).forEach(({ issue, from, to }) => {
      const replacement = issue.replacements[0];
      if (replacement === undefined || editor.state.doc.textBetween(from, to) !== issue.original) return;
      tr.insertText(replacement, from, to);
      applied++;
    });
    if (applied) editor.view.dispatch(tr);
    return applied;
  };

  const accept = (p: Placed) => {
    apply([p]);
    setActiveKey(null);
  };

  const fixes = items.filter(({ issue }) => !isRewrite(issue) && issue.type !== "style" && issue.replacements.length > 0);

  return (
    <div className="gr-pane" data-testid="suggestions-pane">
      <button className="gr-score" onClick={onOpenPerformance} title="See performance and readability" data-testid="writing-score">
        <span className="d-flex justify-content-between align-items-baseline">
          <span className="fw-semibold">Writing quality <i className="bi bi-info-circle small text-body-secondary" /></span>
          <span className={`gr-score-value ${score >= 85 ? "good" : score >= 65 ? "ok" : "low"}`}>{score}</span>
        </span>
        <span className="gr-score-bar"><span style={{ width: `${score}%` }} className={score >= 85 ? "good" : score >= 65 ? "ok" : "low"} /></span>
      </button>

      <div className={`gr-status small ${status.error ? "text-warning-emphasis" : "text-body-secondary"}`} data-testid="proofread-status">
        {liveProofread ? (
          status.error ? <><i className="bi bi-exclamation-triangle me-1" />Local AI check unavailable ({status.error}). Instant checks still work.</>
            : status.running || status.pending > 0 ? <><span className="spinner-border spinner-border-sm me-1" style={{ width: 10, height: 10 }} />
              Local AI is checking your text{status.pending > 1 ? ` (${status.pending} paragraphs left)` : ""}…</>
              : <><i className="bi bi-patch-check me-1 text-success" />Checked by local AI{model ? ` (${model})` : ""}</>
        ) : (
          <><i className="bi bi-lightning-charge me-1" />Instant offline checks only.{" "}
            {llmConfigured ? "Turn on local-AI proofreading in Administration › AI providers." : "Configure a local LLM for full, context-aware proofreading."}</>
        )}
      </div>

      <div className="gr-chips" role="tablist" aria-label="Suggestion types">
        {CHIPS.map((c) => (
          <button key={c.key} role="tab" aria-selected={filter === c.key} className={`gr-chip ${filter === c.key ? "active" : ""}`}
            onClick={() => setFilter(c.key)} data-testid={`chip-${c.key}`}>
            {c.label} <span className="gr-chip-count">{counts[c.key]}</span>
          </button>
        ))}
      </div>

      {!readOnly && fixes.length > 1 && (filter === "all" || filter === "spelling" || filter === "grammar") && (
        <button className="btn btn-sm btn-outline-success w-100 mb-2" onClick={() => apply(filter === "all" ? fixes : fixes.filter((p) => issueCategory(p.issue) === filter))}
          data-testid="accept-all">
          <i className="bi bi-check2-all me-1" />Accept all {filter === "all" ? fixes.length : fixes.filter((p) => issueCategory(p.issue) === filter).length} corrections
        </button>
      )}

      {visible.length === 0 ? (
        <div className="gr-empty text-center text-body-secondary small py-4">
          <i className="bi bi-emoji-smile fs-3 d-block mb-1" />
          {items.length === 0 ? "No issues found. Your text looks great!" : "Nothing in this category."}
        </div>
      ) : (
        <div className="gr-cards">
          {visible.slice(0, 300).map((p) => (
            <SuggestionCard key={keyOf(p)} placed={p} editor={editor} open={p === active} readOnly={readOnly}
              onOpen={() => { setActiveKey(keyOf(p)); onSelect(p.issue, p.from, p.to); }}
              onAccept={() => accept(p)} onDismiss={() => onDismiss(p.issue)} onAddToDictionary={() => onAddToDictionary(p.issue)} />
          ))}
        </div>
      )}
    </div>
  );
}

function context(editor: Editor, from: number, to: number) {
  const doc = editor.state.doc;
  const $from = doc.resolve(Math.min(from, doc.content.size));
  const start = $from.start();
  const end = $from.end();
  let before = doc.textBetween(Math.max(start, from - 45), from, " ", " ");
  let after = doc.textBetween(to, Math.min(end, to + 45), " ", " ");
  if (from - 45 > start) before = "…" + before.replace(/^\S*\s/, "");
  if (to + 45 < end) after = after.replace(/\s\S*$/, "") + "…";
  return { before, after };
}

function Diff({ before, after }: { before: string; after: string }) {
  return <>{wordDiff(before, after).map((part, i) => part.kind === "same" ? <span key={i}>{part.text}</span>
    : part.kind === "del" ? <del key={i} className="gr-del">{part.text}</del> : <ins key={i} className="gr-ins">{part.text}</ins>)}</>;
}

interface CardProps {
  placed: Placed;
  editor: Editor;
  open: boolean;
  readOnly: boolean;
  onOpen: () => void;
  onAccept: () => void;
  onDismiss: () => void;
  onAddToDictionary: () => void;
}

function SuggestionCard({ placed, editor, open, readOnly, onOpen, onAccept, onDismiss, onAddToDictionary }: CardProps) {
  const { issue, from, to } = placed;
  const category = issueCategory(issue);
  const rewrite = isRewrite(issue);
  const title = issue.title || issue.message;
  const replacement = issue.replacements[0];
  const ctx = open && !rewrite ? context(editor, from, to) : null;
  return (
    <div className={`gr-card ${open ? "open" : ""} gr-${category}`} data-testid="suggestion-item">
      <button className="gr-card-head" onClick={onOpen} aria-expanded={open}>
        <span className={`gr-icon gr-icon-${category}`}><i className={`bi bi-${rewrite ? "stars" : ICON[category]}`} /></span>
        <span className="gr-title">{title}</span>
        {!open && !rewrite && replacement !== undefined && (
          <span className="gr-mini text-truncate"><Diff before={issue.original} after={replacement} /></span>
        )}
      </button>
      {!open && rewrite && <div className="gr-preview text-truncate" onClick={onOpen}>{issue.original}</div>}
      {open && (
        <div className="gr-card-body">
          <div className="gr-snippet">
            {rewrite ? (replacement !== undefined ? <Diff before={issue.original} after={replacement} /> : issue.original)
              : <>{ctx?.before}{replacement !== undefined ? <Diff before={issue.original} after={replacement} /> : <mark>{issue.original}</mark>}{ctx?.after}</>}
          </div>
          {issue.explanation && <div className="gr-explain small text-body-secondary">{issue.explanation}</div>}
          {issue.replacements.length > 1 && (
            <div className="small text-body-secondary mt-1">Also: {issue.replacements.slice(1).map((r) => r || "(remove)").join(", ")}</div>
          )}
          <div className="d-flex align-items-center gap-2 mt-2">
            {replacement !== undefined && (
              <button className="btn btn-sm btn-success gr-accept" disabled={readOnly} onClick={onAccept} data-testid="card-accept">Accept</button>
            )}
            <button className="btn btn-sm btn-link text-body-secondary text-decoration-none" onClick={onDismiss} data-testid="card-dismiss">Dismiss</button>
            {issue.type === "spelling" && (
              <button className="btn btn-sm btn-link text-body-secondary text-decoration-none ms-auto" onClick={onAddToDictionary} title="Add to my dictionary">
                <i className="bi bi-journal-plus" /></button>
            )}
          </div>
          <div className="gr-source">{issue.source === "llm" ? "Local AI" : issue.source === "builtin" ? "Offline engine" : issue.source}</div>
        </div>
      )}
    </div>
  );
}
