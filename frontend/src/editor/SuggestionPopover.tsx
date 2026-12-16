import { useEffect, useRef } from "react";
import type { AIIssue } from "../api/types";

const TYPE_LABEL = { spelling: "Spelling", grammar: "Grammar", style: "Style & clarity" } as const;

interface Props {
  issue: AIIssue;
  rect: DOMRect;
  readOnly: boolean;
  onAccept: (replacement: string) => void;
  onIgnore: () => void;
  onAddToDictionary?: () => void;
  onClose: () => void;
}

/** Card shown when the user clicks an underlined word: original, mistake, correction, explanation. */
export function SuggestionPopover({ issue, rect, readOnly, onAccept, onIgnore, onAddToDictionary, onClose }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const onDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node) && !(e.target as HTMLElement).closest?.(".wp-issue")) onClose();
    };
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [onClose]);
  const width = 340;
  const left = Math.min(Math.max(8, rect.left), window.innerWidth - width - 8);
  const below = rect.bottom + 8 + 260 < window.innerHeight;
  const style = below ? { left, top: rect.bottom + 6, width } : { left, bottom: window.innerHeight - rect.top + 6, width };
  return (
    <div ref={ref} className={`suggestion-card shadow border-${issue.type}`} style={style} role="dialog" aria-label="Writing suggestion" data-testid="suggestion-card">
      <div className="d-flex justify-content-between align-items-start mb-1">
        <span className={`badge issue-badge-${issue.type}`}>{TYPE_LABEL[issue.type]}</span>
        <button className="btn-close btn-sm" aria-label="Close" onClick={onClose} />
      </div>
      <div className="fw-semibold small mb-2">{issue.message}</div>
      {issue.sentence && (
        <div className="small mb-2">
          <div className="text-body-secondary text-uppercase sc-label">Original sentence</div>
          <div className="sc-sentence">{highlight(issue.sentence, issue.original)}</div>
        </div>
      )}
      <div className="small mb-2">
        <div className="text-body-secondary text-uppercase sc-label">Identified mistake</div>
        <span className="sc-mistake">{issue.original}</span>
      </div>
      {issue.replacements.length > 0 && (
        <div className="small mb-2">
          <div className="text-body-secondary text-uppercase sc-label">Recommended correction</div>
          <div className="d-flex flex-wrap gap-1">
            {issue.replacements.map((r, i) => (
              <button key={r + i} className={`btn btn-sm ${i === 0 ? "btn-success" : "btn-outline-success"}`} disabled={readOnly}
                onClick={() => onAccept(r)} data-testid={i === 0 ? "accept-suggestion" : undefined}>
                {r || <em>(remove)</em>}
              </button>
            ))}
          </div>
          {issue.corrected_sentence && <div className="sc-corrected mt-1">{issue.corrected_sentence}</div>}
        </div>
      )}
      {issue.explanation && (
        <div className="small mb-2">
          <div className="text-body-secondary text-uppercase sc-label">Explanation</div>
          <div>{issue.explanation}</div>
        </div>
      )}
      <div className="d-flex gap-2 mt-2">
        {issue.replacements.length > 0 && (
          <button className="btn btn-sm btn-primary" disabled={readOnly} onClick={() => onAccept(issue.replacements[0])}>
            <i className="bi bi-check2 me-1" />Accept Suggestion</button>
        )}
        <button className="btn btn-sm btn-outline-secondary" onClick={onIgnore} data-testid="ignore-suggestion"><i className="bi bi-eye-slash me-1" />Ignore</button>
        {issue.type === "spelling" && onAddToDictionary && (
          <button className="btn btn-sm btn-outline-secondary" onClick={onAddToDictionary} title="Add to my dictionary"><i className="bi bi-journal-plus" /></button>
        )}
      </div>
      <div className="sc-source text-body-secondary mt-1">Source: {issue.source === "builtin" ? "offline engine" : issue.source}</div>
    </div>
  );
}

function highlight(sentence: string, word: string) {
  const i = sentence.indexOf(word);
  if (i < 0 || !word) return sentence;
  return <>{sentence.slice(0, i)}<mark className="sc-mark">{word}</mark>{sentence.slice(i + word.length)}</>;
}
