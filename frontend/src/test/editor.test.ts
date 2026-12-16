import { Editor } from "@tiptap/core";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AIIssue } from "../api/types";
import { allIssues, removeIssue, setBlockIssues, textBlocks } from "../editor/extensions/AIUnderline";
import { editorExtensions } from "../editor/extensions";
import { acceptPrediction, clearPrediction, getPredictionState, insertNextWord, setPrediction } from "../editor/extensions/Prediction";
import { countTrackedChanges } from "../editor/extensions/TrackChanges";
import { DEFAULT_LAYOUT } from "../utils/layout";

let editor: Editor | null = null;

function makeEditor(html: string) {
  const element = document.createElement("div");
  document.body.appendChild(element);
  editor = new Editor({
    element,
    content: html,
    extensions: editorExtensions({
      getLayout: () => DEFAULT_LAYOUT, onPagesChange: vi.fn(), onHeaderFooterClick: vi.fn(), onIssueClick: vi.fn(), paginate: false,
    }),
  });
  return editor;
}

function issue(partial: Partial<AIIssue>): AIIssue {
  return {
    id: "i1", start: 0, end: 1, type: "spelling", rule: "SPELLING", original: "", message: "", explanation: "",
    replacements: [], sentence: "", corrected_sentence: "", source: "builtin", ...partial,
  };
}

afterEach(() => {
  editor?.destroy();
  editor = null;
  document.body.innerHTML = "";
});

describe("document editing and formatting", () => {
  it("applies bold, italic and underline", () => {
    const ed = makeEditor("<p>Hello world</p>");
    ed.commands.setTextSelection({ from: 1, to: 6 });
    ed.chain().toggleBold().toggleItalic().toggleUnderline().run();
    expect(ed.getHTML()).toContain("<strong><em><u>Hello</u></em></strong>");
  });

  it("supports headings, alignment, font size and colour", () => {
    const ed = makeEditor("<p>Title</p>");
    ed.chain().selectAll().setHeading({ level: 1 }).setTextAlign("center").setFontSize("18pt").setColor("#ff0000").run();
    const html = ed.getHTML();
    expect(html).toMatch(/<h1 style="text-align: center;?"/);
    expect(html).toContain("font-size: 18pt");
    expect(html).toMatch(/color: (#ff0000|rgb\(255, 0, 0\))/);
  });

  it("undoes and redoes changes", () => {
    const ed = makeEditor("<p>One</p>");
    ed.commands.setTextSelection(4);
    ed.commands.insertContent(" two");
    expect(ed.getText()).toBe("One two");
    ed.commands.undo();
    expect(ed.getText()).toBe("One");
    ed.commands.redo();
    expect(ed.getText()).toBe("One two");
  });

  it("inserts tables and page breaks", () => {
    const ed = makeEditor("<p>Intro</p>");
    ed.commands.setTextSelection(6);
    ed.chain().insertTable({ rows: 2, cols: 3, withHeaderRow: true }).run();
    expect(ed.getHTML()).toContain("<table");
    expect(ed.getHTML().match(/<th/g)?.length).toBe(3);
    ed.commands.setTextSelection(1);
    ed.commands.setPageBreak();
    expect(ed.getHTML()).toContain('data-page-break="true"');
  });

  it("counts words and characters", () => {
    const ed = makeEditor("<p>The quick brown fox</p><p>jumps</p>");
    expect(ed.storage.characterCount.words()).toBe(5);
  });
});

describe("AI underlines", () => {
  it("decorates issues with colour classes by type and removes them on accept/ignore", () => {
    const ed = makeEditor("<p>I am going to the ofice tommorow.</p>");
    const [block] = textBlocks(ed.state.doc);
    setBlockIssues(ed.view, [{
      pos: block.pos, text: block.text, issues: [
        issue({ id: "a", start: 18, end: 23, original: "ofice", replacements: ["office"] }),
        issue({ id: "b", start: 24, end: 32, original: "tommorow", replacements: ["tomorrow"] }),
      ],
    }]);
    const found = allIssues(ed.state);
    expect(found).toHaveLength(2);
    expect(ed.state.doc.textBetween(found[0].from, found[0].to)).toBe("ofice");
    expect(ed.view.dom.querySelectorAll(".wp-issue-spelling")).toHaveLength(2);

    // Accept the first suggestion: replace the text, the decoration disappears.
    ed.chain().insertContentAt({ from: found[0].from, to: found[0].to }, "office").run();
    removeIssue(ed.view, "a");
    expect(ed.getText()).toBe("I am going to the office tommorow.");
    const remaining = allIssues(ed.state);
    expect(remaining).toHaveLength(1);
    // The remaining underline was mapped through the edit.
    expect(ed.state.doc.textBetween(remaining[0].from, remaining[0].to)).toBe("tommorow");
  });

  it("drops an underline when the user edits inside it", () => {
    const ed = makeEditor("<p>She dont know.</p>");
    const [block] = textBlocks(ed.state.doc);
    setBlockIssues(ed.view, [{ pos: block.pos, text: block.text, issues: [issue({ id: "x", start: 4, end: 8, original: "dont", type: "grammar" })] }]);
    expect(allIssues(ed.state)).toHaveLength(1);
    ed.commands.insertContentAt(block.pos + 1 + 6, "'");
    expect(allIssues(ed.state)).toHaveLength(0);
  });
});

describe("predictions", () => {
  it("shows ghost text and accepts it", () => {
    const ed = makeEditor("<p>All departments are requested to submit</p>");
    const end = ed.state.doc.content.size - 1;
    ed.commands.setTextSelection(end);
    setPrediction(ed.view, end, " their respective reports before the stipulated deadline.", [], []);
    expect(getPredictionState(ed.state).text).toContain("their respective");
    expect(ed.view.dom.querySelector(".wp-ghost")?.textContent).toContain("their respective reports");
    expect(acceptPrediction(ed.view)).toBe(true);
    expect(ed.getText()).toBe("All departments are requested to submit their respective reports before the stipulated deadline.");
    expect(ed.view.dom.querySelector(".wp-ghost")).toBeNull();
  });

  it("dismisses ghost text without changing the document", () => {
    const ed = makeEditor("<p>Please find</p>");
    const end = ed.state.doc.content.size - 1;
    setPrediction(ed.view, end, " attached the report.", [], []);
    clearPrediction(ed.view);
    expect(getPredictionState(ed.state).pos).toBeNull();
    expect(ed.getText()).toBe("Please find");
  });

  it("inserts a next-word suggestion with spacing", () => {
    const ed = makeEditor("<p>Please find</p>");
    ed.commands.setTextSelection(ed.state.doc.content.size - 1);
    insertNextWord(ed.view, { word: "attached", insert: " attached", score: 1 });
    expect(ed.getText()).toBe("Please find attached ");
  });
});

describe("track changes", () => {
  it("suggests a replacement and accepts or rejects it", () => {
    const ed = makeEditor("<p>He have gone.</p>");
    ed.commands.suggestReplacement(4, 8, "has");
    expect(countTrackedChanges(ed.state.doc)).toBeGreaterThan(0);
    ed.commands.acceptAllChanges();
    expect(ed.getText()).toBe("He has gone.");
    expect(countTrackedChanges(ed.state.doc)).toBe(0);

    ed.commands.suggestReplacement(4, 7, "had");
    ed.commands.rejectAllChanges();
    expect(ed.getText()).toBe("He has gone.");
  });
});
