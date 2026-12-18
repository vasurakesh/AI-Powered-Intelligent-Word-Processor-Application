import type { Editor } from "@tiptap/react";
import { useMemo } from "react";
import { Modal } from "../../components/Modal";
import { allIssues } from "../extensions/AIUnderline";
import { formatDuration, readabilityLabel, textStats, writingScore } from "../../utils/writing";

interface Props {
  open: boolean;
  onClose: () => void;
  editor: Editor;
}

/** Grammarly-style performance report: score, word counts, readability and vocabulary. */
export function PerformanceDialog({ open, onClose, editor }: Props) {
  const data = useMemo(() => {
    if (!open) return null;
    const stats = textStats(editor.getText({ blockSeparator: "\n" }));
    const issues = allIssues(editor.state).map((i) => i.issue);
    return { stats, score: writingScore(issues, stats.words), issues: issues.length };
  }, [open, editor]);
  if (!data) return null;
  const { stats, score } = data;
  const ring = 2 * Math.PI * 26;
  return (
    <Modal open={open} onClose={onClose} title="Performance" icon="speedometer2"
      footer={<button className="btn btn-sm btn-primary" onClick={onClose}>Close</button>}>
      <div className="perf" data-testid="performance-dialog">
        <div className="d-flex align-items-center gap-3 mb-3">
          <div className="small text-body-secondary flex-grow-1">
            Text score: {score} out of 100. This score represents the quality of writing in this document. You can increase it
            by addressing the {data.issues} open suggestion{data.issues === 1 ? "" : "s"}.
          </div>
          <svg width="64" height="64" viewBox="0 0 64 64" aria-label={`Score ${score}`}>
            <circle cx="32" cy="32" r="26" fill="none" stroke="var(--bs-border-color)" strokeWidth="5" />
            <circle cx="32" cy="32" r="26" fill="none" stroke={score >= 85 ? "#15803d" : score >= 65 ? "#d97706" : "#dc2626"} strokeWidth="5"
              strokeDasharray={`${(ring * score) / 100} ${ring}`} transform="rotate(-90 32 32)" strokeLinecap="round" />
            <text x="32" y="37" textAnchor="middle" fontSize="16" fontWeight="600" fill="currentColor">{score}</text>
          </svg>
        </div>
        <h3 className="perf-h">Word count</h3>
        <div className="perf-grid">
          <span>Characters</span><strong data-testid="perf-chars">{stats.characters.toLocaleString()}</strong>
          <span>Reading time</span><strong>{formatDuration(stats.readingSeconds)}</strong>
          <span>Words</span><strong data-testid="perf-words">{stats.words.toLocaleString()}</strong>
          <span>Speaking time</span><strong>{formatDuration(stats.speakingSeconds)}</strong>
          <span>Sentences</span><strong data-testid="perf-sentences">{stats.sentences.toLocaleString()}</strong>
          <span>Long sentences (30+ words)</span><strong>{stats.longSentences}</strong>
        </div>
        <h3 className="perf-h">Readability</h3>
        <div className="perf-grid">
          <span>Word length</span><strong>{stats.wordLength}</strong>
          <span>Sentence length</span><strong>{stats.sentenceLength}</strong>
          <span>Readability score</span><strong data-testid="perf-readability">{stats.readability}</strong>
        </div>
        <div className="small text-body-secondary mt-1">{readabilityLabel(stats.readability)} (Flesch reading-ease score, 0 to 100; higher is easier.)</div>
        <h3 className="perf-h">Vocabulary</h3>
        <div className="perf-grid">
          <span>Unique words</span><strong>{stats.uniqueWords}%</strong>
        </div>
        <div className="small text-body-secondary mt-1">The share of different words in the text. A higher value means more varied vocabulary.</div>
      </div>
    </Modal>
  );
}
