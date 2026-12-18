import { Editor } from "@tiptap/core";
import type { Editor as ReactEditor } from "@tiptap/react";
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AIIssue } from "../api/types";
import { allIssues, setBlockIssues, textBlocks } from "../editor/extensions/AIUnderline";
import { editorExtensions } from "../editor/extensions";
import { mergeIssues } from "../editor/hooks/useRealtimeGrammar";
import { SuggestionsPane } from "../editor/SuggestionsPane";
import { DEFAULT_LAYOUT } from "../utils/layout";
import { textStats, wordDiff, writingScore } from "../utils/writing";

let editor: Editor | null = null;
afterEach(() => { editor?.destroy(); editor = null; });

function makeEditor(html: string) {
  const element = document.createElement("div");
  document.body.appendChild(element);
  editor = new Editor({
    element, content: html,
    extensions: editorExtensions({ getLayout: () => DEFAULT_LAYOUT, onPagesChange: vi.fn(), onHeaderFooterClick: vi.fn(), onIssueClick: vi.fn(), paginate: false }),
  });
  return editor;
}

function issue(partial: Partial<AIIssue>): AIIssue {
  return { id: "i1", start: 0, end: 1, type: "grammar", rule: "LLM_PROOFREAD", original: "", message: "", explanation: "",
    replacements: [], sentence: "", corrected_sentence: "", source: "llm", ...partial };
}

describe("merging instant and local-AI results", () => {
  it("prefers the language model where both flag the same words and keeps the rest", () => {
    const builtin = [issue({ id: "b1", start: 0, end: 2, rule: "AGREEMENT", source: "builtin" }),
      issue({ id: "b2", start: 10, end: 14, rule: "PASSIVE", type: "style", source: "builtin" })];
    const llm = [issue({ id: "l1", start: 0, end: 5 }), issue({ id: "r1", start: 0, end: 20, rule: "LLM_REWRITE", type: "style" })];
    const merged = mergeIssues(builtin, llm);
    expect(merged.map((i) => i.id)).toEqual(["l1", "r1", "b2"]);
    expect(mergeIssues(builtin, undefined)).toBe(builtin);
  });
});

describe("writing utilities", () => {
  it("diffs words like Grammarly cards", () => {
    expect(wordDiff("SFT", "the SFT")).toEqual([{ kind: "ins", text: "the " }, { kind: "same", text: "SFT" }]);
    expect(wordDiff("He go home", "He goes home")).toEqual([
      { kind: "same", text: "He " }, { kind: "del", text: "go" }, { kind: "ins", text: "goes" }, { kind: "same", text: " home" }]);
  });

  it("computes statistics and a score", () => {
    const s = textStats("The cat sat on the mat. It was happy!\nNew line here.");
    expect(s.words).toBe(12);
    expect(s.sentences).toBe(3);
    expect(s.readability).toBeGreaterThan(80);
    expect(writingScore([], 100)).toBe(100);
    expect(writingScore([issue({}), issue({ rule: "LLM_REWRITE", type: "style" })], 132)).toBe(96);
    expect(writingScore(Array.from({ length: 40 }, () => issue({ type: "spelling" })), 50)).toBe(0);
    expect(mergeIssues([issue({ id: "sp", type: "spelling", source: "builtin", start: 30, end: 35 })], [])).toEqual([]);
  });
});

describe("Proofread pane", () => {
  it("shows the score, category chips and cards, and Accept fixes the text", () => {
    const ed = makeEditor("<p>CDR and Sandbox implementation in SFT web Application.</p>");
    const [block] = textBlocks(ed.state.doc);
    setBlockIssues(ed.view, [{ pos: block.pos, text: block.text, issues: [
      issue({ id: "a", start: 34, end: 37, original: "SFT", replacements: ["the SFT"], title: "Add an article", explanation: "Needs an article." }),
      issue({ id: "s", start: 8, end: 15, original: "Sandbox", replacements: ["sandbox"], type: "spelling", title: "Correct the spelling" }),
    ] }]);
    const onSelect = vi.fn();
    const onDismiss = vi.fn();
    const { rerender } = render(<SuggestionsPane editor={ed as unknown as ReactEditor} issuesVersion={1} readOnly={false} liveProofread llmConfigured
      model="qwen3:14b" status={{ pending: 0, running: false, error: "" }} onSelect={onSelect} onDismiss={onDismiss}
      onAddToDictionary={vi.fn()} onOpenPerformance={vi.fn()} />);
    expect(screen.getByTestId("proofread-status").textContent).toContain("Checked by local AI (qwen3:14b)");
    expect(screen.getByTestId("chip-all").textContent).toContain("2");
    expect(screen.getByTestId("chip-spelling").textContent).toContain("1");
    expect(screen.getAllByTestId("suggestion-item")).toHaveLength(2);
    fireEvent.click(screen.getByText("Add an article"));
    expect(onSelect).toHaveBeenCalled();
    expect(screen.getByText("Needs an article.")).toBeTruthy();
    fireEvent.click(screen.getByTestId("card-accept"));
    expect(ed.getText()).toContain("in the SFT web");

    rerender(<SuggestionsPane editor={ed as unknown as ReactEditor} issuesVersion={2} readOnly={false} liveProofread llmConfigured
      model="" status={{ pending: 3, running: true, error: "" }} onSelect={onSelect} onDismiss={onDismiss}
      onAddToDictionary={vi.fn()} onOpenPerformance={vi.fn()} />);
    expect(screen.getByTestId("proofread-status").textContent).toContain("3 paragraphs left");
    expect(allIssues(ed.state)).toHaveLength(1);
    fireEvent.click(screen.getByTestId("card-dismiss"));
    expect(onDismiss).toHaveBeenCalledWith(expect.objectContaining({ id: "s" }));
  });
});
