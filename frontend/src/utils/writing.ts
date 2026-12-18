import type { AIIssue } from "../api/types";

/** A piece of a word-level diff: unchanged, removed from the original, or added by the suggestion. */
export interface DiffPart {
  kind: "same" | "del" | "ins";
  text: string;
}

const tokenize = (s: string) => s.match(/[\p{L}\p{N}’'-]+|\s+|[^\p{L}\p{N}\s]/gu) ?? [];

/** Word-level diff (longest common subsequence), used to show suggestions the way Grammarly does. */
export function wordDiff(before: string, after: string): DiffPart[] {
  const a = tokenize(before);
  const b = tokenize(after);
  if (a.length * b.length > 250_000) return [{ kind: "del", text: before }, { kind: "ins", text: after }];
  const dp: number[][] = Array.from({ length: a.length + 1 }, () => new Array(b.length + 1).fill(0));
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }
  const parts: DiffPart[] = [];
  const push = (kind: DiffPart["kind"], text: string) => {
    const last = parts[parts.length - 1];
    if (last && last.kind === kind) last.text += text;
    else parts.push({ kind, text });
  };
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) { push("same", a[i]); i++; j++; }
    else if (dp[i + 1][j] >= dp[i][j + 1]) push("del", a[i++]);
    else push("ins", b[j++]);
  }
  while (i < a.length) push("del", a[i++]);
  while (j < b.length) push("ins", b[j++]);
  return parts;
}

/** Card category, as in Grammarly's Proofread tab. */
export type IssueCategory = "spelling" | "grammar" | "clarity";

export const issueCategory = (issue: AIIssue): IssueCategory =>
  issue.type === "spelling" ? "spelling" : issue.type === "grammar" ? "grammar" : "clarity";

/**
 * Overall writing score (0-100): starts at 100 and drops with the number of open suggestions
 * relative to the length of the text, weighted by how serious they are.
 */
export function writingScore(issues: AIIssue[], words: number): number {
  if (words === 0) return 100;
  const weight = (i: AIIssue) => (i.rule === "LLM_REWRITE" ? 1.5 : i.type === "spelling" ? 3 : i.type === "grammar" ? 2.5 : 1);
  const penalty = issues.reduce((sum, i) => sum + weight(i), 0);
  return Math.max(0, Math.min(100, Math.round(100 - (penalty / Math.max(words, 50)) * 120)));
}

export interface TextStats {
  characters: number;
  words: number;
  sentences: number;
  readingSeconds: number;
  speakingSeconds: number;
  wordLength: number;
  sentenceLength: number;
  readability: number;
  uniqueWords: number;
  longSentences: number;
}

function syllables(word: string): number {
  const w = word.toLowerCase().replace(/[^a-z]/g, "");
  if (!w) return 0;
  if (w.length <= 3) return 1;
  const groups = w.replace(/(?:[^laeiouy]es|ed|[^laeiouy]e)$/, "").replace(/^y/, "").match(/[aeiouy]{1,2}/g);
  return Math.max(1, groups ? groups.length : 1);
}

/** Readability statistics like Grammarly's "Performance" report. */
export function textStats(text: string): TextStats {
  const words = text.match(/[\p{L}\p{N}][\p{L}\p{N}’'-]*/gu) ?? [];
  const sentenceList = text.split(/(?<=[.!?])\s+|\n+/).map((s) => s.trim()).filter((s) => /[\p{L}\p{N}]/u.test(s));
  const sentences = Math.max(sentenceList.length, words.length ? 1 : 0);
  const letters = words.reduce((n, w) => n + w.replace(/[’'-]/g, "").length, 0);
  const syl = words.reduce((n, w) => n + syllables(w), 0);
  const unique = new Set(words.map((w) => w.toLowerCase()));
  const wordsPerSentence = sentences ? words.length / sentences : 0;
  const readability = words.length ? Math.round(Math.max(0, Math.min(100, 206.835 - 1.015 * wordsPerSentence - 84.6 * (syl / words.length)))) : 0;
  return {
    characters: text.replace(/\n/g, "").length,
    words: words.length,
    sentences,
    readingSeconds: Math.round((words.length / 250) * 60),
    speakingSeconds: Math.round((words.length / 130) * 60),
    wordLength: words.length ? Math.round((letters / words.length) * 10) / 10 : 0,
    sentenceLength: Math.round(wordsPerSentence * 10) / 10,
    readability,
    uniqueWords: words.length ? Math.round((unique.size / words.length) * 100) : 0,
    longSentences: sentenceList.filter((s) => (s.match(/[\p{L}\p{N}]+/gu) ?? []).length > 30).length,
  };
}

export function formatDuration(seconds: number): string {
  if (seconds < 60) return `${seconds} sec`;
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return s ? `${m} min ${s} sec` : `${m} min`;
}

export function readabilityLabel(score: number): string {
  if (score >= 80) return "Very easy to read. Understood by an average 11-year-old.";
  if (score >= 60) return "Plain English. Easily understood by readers aged 13 to 15.";
  if (score >= 50) return "Fairly difficult. Best understood by readers with at least a 10th-grade education.";
  if (score >= 30) return "Difficult to read. Best understood by college-level readers.";
  return "Very difficult to read. Best understood by university graduates; consider shorter sentences.";
}
