import { Editor } from "@tiptap/core";
import { afterEach, describe, expect, it, vi } from "vitest";
import { editorExtensions } from "../editor/extensions";
import { readAloudKey } from "../editor/extensions/ReadAloudHighlight";
import { collectChunks } from "../speech/readAloud";
import { applyUtterance } from "../speech/useDictation";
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

afterEach(() => { editor?.destroy(); editor = null; });

describe("dictation into the editor", () => {
  it("inserts formatted text at the cursor and keeps going across utterances", () => {
    const ed = makeEditor("<p></p>");
    const last = { current: null };
    ed.commands.focus("end");
    applyUtterance(ed, "hello comma how are you question mark", false, last);
    applyUtterance(ed, "i am fine end this sentence and start new sentence thanks", false, last);
    expect(ed.getText()).toBe("Hello, how are you? I am fine. Thanks");
  });

  it("makes paragraphs, pipes, deletes the last word and scratches the last utterance", () => {
    const ed = makeEditor("<p>Start</p>");
    const last = { current: null };
    ed.commands.focus("end");
    applyUtterance(ed, "new paragraph name pipe symbol age", false, last);
    expect(ed.getHTML()).toBe("<p>Start</p><p>Name | age</p>");
    applyUtterance(ed, "and some mistake", false, last);
    applyUtterance(ed, "scratch that", false, last);
    expect(ed.getText({ blockSeparator: "\n" })).toBe("Start\nName | age");
    applyUtterance(ed, "delete last word", false, last);
    expect(ed.getText({ blockSeparator: "\n" })).toBe("Start\nName | ");
  });

  it("returns false on stop dictation", () => {
    const ed = makeEditor("<p></p>");
    expect(applyUtterance(ed, "stop dictation", false, { current: null })).toBe(false);
    expect(ed.getText()).toBe("");
  });

  it("replaces selected text", () => {
    const ed = makeEditor("<p>Hello world</p>");
    ed.commands.setTextSelection({ from: 7, to: 12 });
    applyUtterance(ed, "there", false, { current: null });
    expect(ed.getText()).toBe("Hello there");
  });
});

describe("read aloud", () => {
  it("splits paragraphs into sentences with document positions", () => {
    const ed = makeEditor("<p>First one. Second <strong>bold</strong> one!</p><p>Next paragraph</p>");
    const chunks = collectChunks(ed.state.doc);
    expect(chunks.map((c) => c.text)).toEqual(["First one.", "Second bold one!", "Next paragraph"]);
    const second = chunks[1];
    expect(ed.state.doc.textBetween(second.positions[0], second.positions[second.positions.length - 1] + 1)).toBe("Second bold one!");
  });

  it("reads only the selection or from the cursor", () => {
    const ed = makeEditor("<p>One. Two. Three.</p>");
    expect(collectChunks(ed.state.doc, 6).map((c) => c.text)).toEqual(["Two.", "Three."]);
    expect(collectChunks(ed.state.doc, 6, 10).map((c) => c.text)).toEqual(["Two."]);
  });

  it("highlights the sentence and word being read", () => {
    const ed = makeEditor("<p>Hello world.</p>");
    ed.view.dispatch(ed.state.tr.setMeta(readAloudKey, { sentence: { from: 1, to: 13 }, word: { from: 7, to: 12 } }));
    expect(ed.view.dom.querySelectorAll(".wp-read-sentence").length).toBeGreaterThan(0);
    expect(ed.view.dom.querySelector(".wp-read-word")?.textContent).toBe("world");
    ed.view.dispatch(ed.state.tr.setMeta(readAloudKey, { sentence: null, word: null }));
    expect(ed.view.dom.querySelector(".wp-read-word")).toBeNull();
  });
});

describe("speech bars", async () => {
  const { render, screen, fireEvent } = await import("@testing-library/react");
  const { createElement } = await import("react");
  const { DictationBar } = await import("../speech/SpeechBars");
  const base = { state: "idle" as const, partial: "", level: 0, error: "", lastHeard: "", streaming: true, toggle: vi.fn(), stop: vi.fn(), clearError: vi.fn() };
  const status = { engine: "vosk", available: true, streaming: true, language: "en", detail: "", https_port: "8443" };

  it("explains how to reach the HTTPS address when the page is not secure", () => {
    render(createElement(DictationBar, { dictation: { ...base, error: "insecure" }, status }));
    expect(screen.getByTestId("dictation-insecure").textContent).toContain(":8443");
  });

  it("shows live text, the command list and a stop button", () => {
    const stop = vi.fn();
    render(createElement(DictationBar, { dictation: { ...base, state: "listening", partial: "hello wor", stop }, status }));
    expect(screen.getByTestId("dictation-partial").textContent).toBe("hello wor");
    fireEvent.click(screen.getByText("Commands"));
    expect(screen.getByTestId("dictation-help").textContent).toContain("pipe symbol");
    fireEvent.click(screen.getByTestId("dictation-stop"));
    expect(stop).toHaveBeenCalled();
  });
});
