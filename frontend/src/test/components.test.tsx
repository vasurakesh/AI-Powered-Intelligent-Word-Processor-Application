import { Editor } from "@tiptap/core";
import { act, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AIIssue } from "../api/types";
import { SuggestionPopover } from "../editor/SuggestionPopover";
import { NextWordPopup } from "../editor/NextWordPopup";
import { editorExtensions } from "../editor/extensions";
import { DEFAULT_LAYOUT } from "../utils/layout";

const save = vi.fn();
const apiGet = vi.fn();
vi.mock("../api/endpoints", () => ({ documentsApi: { save: (...args: unknown[]) => save(...args) } }));
vi.mock("../api/client", async (orig) => {
  const actual = await orig<typeof import("../api/client")>();
  return { ...actual, api: { get: (...args: unknown[]) => apiGet(...args) } };
});

const { useAutosave } = await import("../editor/hooks/useAutosave");
const { downloadFile } = await import("../utils/download");

const ISSUE: AIIssue = {
  id: "1", start: 18, end: 23, type: "spelling", rule: "CONTEXT_SPELLING", original: "ofice",
  message: "Possible spelling mistake", explanation: "This word is not in the dictionary.",
  replacements: ["office", "officer"], sentence: "I am going to the ofice tommorow.",
  corrected_sentence: "I am going to the office tommorow.", source: "builtin",
};

function makeEditor(html: string) {
  const element = document.createElement("div");
  document.body.appendChild(element);
  return new Editor({
    element, content: html,
    extensions: editorExtensions({ getLayout: () => DEFAULT_LAYOUT, onPagesChange: vi.fn(), onHeaderFooterClick: vi.fn(), onIssueClick: vi.fn(), paginate: false }),
  });
}

afterEach(() => {
  vi.clearAllMocks();
  vi.useRealTimers();
});

describe("SuggestionPopover", () => {
  it("shows the original sentence, mistake, correction and explanation", () => {
    render(<SuggestionPopover issue={ISSUE} rect={new DOMRect(10, 10, 40, 16)} readOnly={false}
      onAccept={vi.fn()} onIgnore={vi.fn()} onClose={vi.fn()} />);
    expect(screen.getByText("Original sentence")).toBeInTheDocument();
    expect(screen.getByText("Identified mistake")).toBeInTheDocument();
    expect(screen.getByText("Recommended correction")).toBeInTheDocument();
    expect(screen.getByText("Explanation")).toBeInTheDocument();
    expect(screen.getByText("I am going to the office tommorow.")).toBeInTheDocument();
  });

  it("accepts a chosen replacement and ignores on request", () => {
    const onAccept = vi.fn();
    const onIgnore = vi.fn();
    render(<SuggestionPopover issue={ISSUE} rect={new DOMRect(10, 10, 40, 16)} readOnly={false}
      onAccept={onAccept} onIgnore={onIgnore} onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /Accept Suggestion/ }));
    expect(onAccept).toHaveBeenCalledWith("office");
    fireEvent.click(screen.getByRole("button", { name: "officer" }));
    expect(onAccept).toHaveBeenLastCalledWith("officer");
    fireEvent.click(screen.getByTestId("ignore-suggestion"));
    expect(onIgnore).toHaveBeenCalled();
  });

  it("disables accepting in read-only documents", () => {
    render(<SuggestionPopover issue={ISSUE} rect={new DOMRect(10, 10, 40, 16)} readOnly
      onAccept={vi.fn()} onIgnore={vi.fn()} onClose={vi.fn()} />);
    expect(screen.getByRole("button", { name: /Accept Suggestion/ })).toBeDisabled();
  });
});

describe("NextWordPopup", () => {
  it("lists suggestions and inserts the picked word", () => {
    const onPick = vi.fn();
    const words = [{ word: "attached", insert: " attached", score: 0.6 }, { word: "below", insert: " below", score: 0.2 }];
    render(<NextWordPopup words={words} left={0} top={0} onPick={onPick} />);
    fireEvent.mouseDown(screen.getByText("below"));
    fireEvent.click(screen.getByText("below"));
    expect(onPick).toHaveBeenCalledWith(words[1]);
  });
});

describe("keyboard shortcuts", () => {
  it("Ctrl+B, Ctrl+I and Ctrl+U toggle formatting; Ctrl+Z undoes", () => {
    const editor = makeEditor("<p>Shortcut</p>");
    editor.commands.setTextSelection({ from: 1, to: 9 });
    const press = (key: string) => editor.view.dom.dispatchEvent(new KeyboardEvent("keydown", { key, ctrlKey: true, bubbles: true, cancelable: true }));
    press("b");
    press("i");
    press("u");
    expect(editor.getHTML()).toContain("<strong><em><u>Shortcut</u></em></strong>");
    editor.commands.setTextSelection(9);
    editor.commands.insertContent("!");
    expect(editor.getText()).toBe("Shortcut!");
    press("z");
    expect(editor.getText()).toBe("Shortcut");
    editor.destroy();
  });
});

describe("saving", () => {
  it("tracks unsaved changes and saves with the current revision", async () => {
    const editor = makeEditor("<p>Draft</p>");
    save.mockResolvedValue({ revision: 6, current_version: 2, modified_at: new Date().toISOString(), file_size: 10, version_created: 2 });
    const onConflict = vi.fn();
    const { result } = renderHook(() => useAutosave(editor as never, {
      documentId: "doc-1", initialRevision: 5, canEdit: true, intervalSeconds: 30, getLayout: () => DEFAULT_LAYOUT, onConflict,
    }));
    expect(result.current.status).toBe("saved");
    act(() => { editor.commands.insertContent(" text"); });
    expect(result.current.status).toBe("unsaved");
    await act(async () => { await result.current.save(true); });
    expect(save).toHaveBeenCalledWith("doc-1", expect.objectContaining({ base_revision: 5, manual: true }));
    expect(result.current.status).toBe("saved");
    editor.destroy();
  });

  it("reports a conflict when the document was changed elsewhere", async () => {
    const editor = makeEditor("<p>Draft</p>");
    save.mockRejectedValue({ isAxiosError: true, response: { status: 409, data: { detail: "Changed by another user" } } });
    const onConflict = vi.fn();
    const { result } = renderHook(() => useAutosave(editor as never, {
      documentId: "doc-1", initialRevision: 1, canEdit: true, intervalSeconds: 30, getLayout: () => DEFAULT_LAYOUT, onConflict,
    }));
    act(() => { editor.commands.insertContent("x"); });
    await act(async () => { await result.current.save(true); });
    expect(result.current.status).toBe("failed");
    await waitFor(() => expect(onConflict).toHaveBeenCalled());
    editor.destroy();
  });

  it("autosaves after the configured interval", async () => {
    vi.useFakeTimers();
    const editor = makeEditor("<p>Draft</p>");
    save.mockResolvedValue({ revision: 2, current_version: 1, modified_at: new Date().toISOString(), file_size: 10, version_created: null });
    renderHook(() => useAutosave(editor as never, {
      documentId: "doc-2", initialRevision: 1, canEdit: true, intervalSeconds: 10, getLayout: () => DEFAULT_LAYOUT, onConflict: vi.fn(),
    }));
    act(() => { editor.commands.insertContent("y"); });
    await act(async () => { vi.advanceTimersByTime(10_500); });
    expect(save).toHaveBeenCalledWith("doc-2", expect.objectContaining({ manual: false }));
    editor.destroy();
  });
});

describe("downloads", () => {
  it("downloads a DOCX with the server-provided file name", async () => {
    apiGet.mockResolvedValue({
      data: new Blob(["PK"]),
      headers: { "content-disposition": "attachment; filename*=UTF-8''Quarterly%20report.docx" },
    });
    const created: HTMLAnchorElement[] = [];
    const origCreate = document.createElement.bind(document);
    vi.spyOn(document, "createElement").mockImplementation((tag: string, opts?: ElementCreationOptions) => {
      const el = origCreate(tag, opts);
      if (tag === "a") { created.push(el as HTMLAnchorElement); (el as HTMLAnchorElement).click = vi.fn(); }
      return el;
    });
    URL.createObjectURL = vi.fn(() => "blob:test");
    URL.revokeObjectURL = vi.fn();
    await downloadFile("/api/documents/abc/download/?format=docx", "fallback.docx");
    expect(apiGet).toHaveBeenCalledWith("/documents/abc/download/?format=docx", expect.objectContaining({ responseType: "blob" }));
    expect(created[0].download).toBe("Quarterly report.docx");
    expect(created[0].click).toHaveBeenCalled();
  });
});

describe("Dropdown", () => {
  it("positions its menu against the viewport so a scrolling ribbon cannot clip it", async () => {
    const { Dropdown } = await import("../components/Dropdown");
    render(
      <div style={{ overflowX: "auto" }}>
        <Dropdown title="Change tone" label="Tone">{() => <button className="dropdown-item">Formal</button>}</Dropdown>
      </div>,
    );
    fireEvent.click(screen.getByTitle("Change tone"));
    const menu = screen.getByText("Formal").closest(".dropdown-menu") as HTMLElement;
    expect(menu.style.position).toBe("fixed");
  });
});
