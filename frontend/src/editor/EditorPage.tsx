import { EditorContent, useEditor, useEditorState } from "@tiptap/react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { aiClient } from "../ai/aiClient";
import { errorMessage } from "../api/client";
import { aiApi, documentsApi, templatesApi } from "../api/endpoints";
import type { AIIssue, AssistOperation, DocumentDetail, Layout, NextWord, SpeechStatus, UserSettings } from "../api/types";
import { Logo, UserMenu } from "../components/AppNavbar";
import { Dropdown } from "../components/Dropdown";
import { ConfirmDialog, Spinner } from "../components/Modal";
import { useAuth } from "../context/AuthContext";
import { useToast } from "../context/ToastContext";
import { DictationBar, ReadAloudBar } from "../speech/SpeechBars";
import { useDictation } from "../speech/useDictation";
import { useReadAloud } from "../speech/useReadAloud";
import { downloadFile } from "../utils/download";
import { relativeTime } from "../utils/format";
import { fontStack, normalizeLayout, pageMetrics, PAGE_GAP_PX, renderHeaderFooter } from "../utils/layout";
import { AIPanel, type AIRequest } from "./AIPanel";
import { CommentsPanel, type NewCommentRequest } from "./CommentsPanel";
import {
  FindReplaceDialog, HeaderFooterDialog, ImagePropsDialog, ImportWarningsDialog, LinkDialog, MarginsDialog, NamePromptDialog,
  PageNumbersDialog, ParagraphDialog, ShareDialog, VersionsDialog, WordCountDialog,
} from "./dialogs/Dialogs";
import { editorExtensions } from "./extensions";
import { allIssues, removeIssue, type IssueClick } from "./extensions/AIUnderline";
import { relayout } from "./extensions/Pagination";
import { insertNextWord } from "./extensions/Prediction";
import { useAutosave, type SaveStatus } from "./hooks/useAutosave";
import { usePrediction } from "./hooks/usePrediction";
import { ignoreKey, useRealtimeGrammar } from "./hooks/useRealtimeGrammar";
import { NextWordPopup } from "./NextWordPopup";
import { Ribbon, type DialogName } from "./ribbon/Ribbon";
import { SuggestionPopover } from "./SuggestionPopover";
import { PerformanceDialog } from "./dialogs/PerformanceDialog";

const STATUS_LABEL: Record<SaveStatus, { text: string; icon: string; cls: string }> = {
  saved: { text: "Saved", icon: "cloud-check", cls: "text-success" },
  unsaved: { text: "Unsaved Changes", icon: "pencil", cls: "text-warning" },
  saving: { text: "Saving...", icon: "arrow-repeat spin", cls: "text-primary" },
  failed: { text: "Save Failed", icon: "exclamation-triangle", cls: "text-danger" },
};

export default function EditorPage() {
  const { id } = useParams<{ id: string }>();
  const [doc, setDoc] = useState<DocumentDetail | null>(null);
  const [loadError, setLoadError] = useState("");
  const [reloadKey, setReloadKey] = useState(0);
  useEffect(() => {
    if (!id) return;
    setDoc(null);
    setLoadError("");
    documentsApi.get(id, true).then(setDoc).catch((e) => setLoadError(errorMessage(e, "Unable to open the document.")));
  }, [id, reloadKey]);
  if (loadError) {
    return (
      <div className="container py-5 text-center">
        <h4>Cannot open document</h4>
        <p className="text-body-secondary">{loadError}</p>
        <a className="btn btn-primary" href="/">Back to documents</a>
      </div>
    );
  }
  if (!doc) return <div className="d-flex vh-100 align-items-center justify-content-center"><Spinner label="Opening document…" /></div>;
  return <DocumentEditor key={`${doc.id}-${reloadKey}`} doc={doc} reload={() => setReloadKey((k) => k + 1)} />;
}

type ViewMode = "page" | "normal";
const VIEW_MODE_KEY = "wp-view-mode";

function readViewMode(): ViewMode {
  try { return localStorage.getItem(VIEW_MODE_KEY) === "normal" ? "normal" : "page"; } catch { return "page"; }
}

function DocumentEditor({ doc, reload }: { doc: DocumentDetail; reload: () => void }) {
  const navigate = useNavigate();
  const { notify } = useToast();
  const { settings, config, updateSettings } = useAuth();
  const [name, setName] = useState(doc.name);
  const [layout, setLayoutState] = useState<Layout>(() => normalizeLayout(doc.layout));
  const layoutRef = useRef(layout);
  layoutRef.current = layout;
  const [pages, setPages] = useState(1);
  const [dialog, setDialog] = useState<DialogName | null>(null);
  const [hfPart, setHfPart] = useState<"header" | "footer">("header");
  const [issueClick, setIssueClick] = useState<IssueClick | null>(null);
  const [panelOpen, setPanelOpen] = useState(settings?.ai_panel_open ?? true);
  const [aiRequest, setAiRequest] = useState<AIRequest | null>(null);
  const [zoom, setZoom] = useState(100);
  const [aiBusy, setAiBusy] = useState(0);
  const [aiStatus, setAiStatus] = useState(aiClient.status);
  const [ignored, setIgnored] = useState<Set<string>>(new Set());
  const [conflict, setConflict] = useState<string | null>(null);
  const [warningsOpen, setWarningsOpen] = useState(doc.import_warnings.length > 0 && doc.current_version <= 1);
  const [issuesVersion, setIssuesVersion] = useState(0);
  const [commentsOpen, setCommentsOpen] = useState(false);
  const [commentRequest, setCommentRequest] = useState<NewCommentRequest | null>(null);
  const [openComments, setOpenComments] = useState(0);
  const [viewMode, setViewModeState] = useState<ViewMode>(readViewMode);
  const viewModeRef = useRef(viewMode);
  viewModeRef.current = viewMode;
  const readOnly = doc.permission === "view";
  const canEdit = !readOnly;

  const onIssueClick = useCallback((click: IssueClick) => setIssueClick(click), []);
  const extensions = useMemo(() => editorExtensions({
    getLayout: () => layoutRef.current,
    onPagesChange: setPages,
    onHeaderFooterClick: (part) => { if (canEdit) { setHfPart(part); setDialog(part); } },
    onIssueClick,
    isPageView: () => viewModeRef.current === "page",
  }), [onIssueClick, canEdit]);

  const editor = useEditor({
    extensions,
    content: doc.html || "<p></p>",
    editable: canEdit,
    immediatelyRender: true,
    shouldRerenderOnTransaction: false,
    editorProps: {
      attributes: { class: "wp-document", spellcheck: "false", "data-testid": "editor", "aria-label": "Document body" },
      handlePaste: (view, event) => {
        const files = Array.from(event.clipboardData?.files || []).filter((f) => f.type.startsWith("image/"));
        if (!files.length || !canEdit) return false;
        files.forEach((f) => void insertImage(f));
        void view;
        return true;
      },
      handleDrop: (_view, event) => {
        const files = Array.from((event as DragEvent).dataTransfer?.files || []).filter((f) => f.type.startsWith("image/"));
        if (!files.length || !canEdit) return false;
        event.preventDefault();
        files.forEach((f) => void insertImage(f));
        return true;
      },
    },
  });

  // Put the cursor in the document as soon as it opens, so the user can start typing without clicking first.
  useEffect(() => {
    if (!editor || !canEdit) return;
    const frame = requestAnimationFrame(() => {
      if (editor.isDestroyed || editor.isFocused) return;
      editor.commands.focus("start", { scrollIntoView: false });
    });
    return () => cancelAnimationFrame(frame);
  }, [editor, canEdit]);

  const setViewMode = useCallback((mode: ViewMode) => {
    setViewModeState(mode);
    viewModeRef.current = mode;
    try { localStorage.setItem(VIEW_MODE_KEY, mode); } catch { /* private mode */ }
    requestAnimationFrame(() => editor && !editor.isDestroyed && relayout(editor.view));
  }, [editor]);

  // A click on the page outside the text (margins, below the last line) places the cursor at the nearest text,
  // as in Word, instead of doing nothing.
  const placeCaretFromPage = useCallback((e: React.MouseEvent<HTMLDivElement>) => {
    if (!editor || e.target !== e.currentTarget || e.button !== 0) return;
    e.preventDefault();
    const rect = editor.view.dom.getBoundingClientRect();
    const left = Math.min(Math.max(e.clientX, rect.left + 2), rect.right - 2);
    const top = Math.min(Math.max(e.clientY, rect.top + 2), rect.bottom - 2);
    const hit = editor.view.posAtCoords({ left, top });
    if (hit) editor.chain().focus().setTextSelection(hit.pos).run();
    else editor.commands.focus(e.clientY < rect.top ? "start" : "end");
  }, [editor]);

  // ------------------------------------------------------------ autosave
  // 0 in the user's preferences turns autosave off; empty uses the administrator's default.
  const autosaveInterval = settings?.autosave_interval_seconds ?? config?.autosave_interval_seconds ?? 30;
  const { status, lastSaved, error: saveError, save, markDirty } = useAutosave(editor, {
    documentId: doc.id,
    initialRevision: doc.revision,
    canEdit,
    intervalSeconds: autosaveInterval,
    getLayout: () => layoutRef.current,
    onConflict: (message) => setConflict(message),
    onSaved: (result, manual) => { if (manual) notify(result.version_created ? `Saved as version ${result.version_created}.` : "Saved.", "success", 2500); },
  });
  const [, forceTick] = useState(0);
  useEffect(() => {
    const t = setInterval(() => forceTick((n) => n + 1), 30_000);
    return () => clearInterval(t);
  }, []);

  const setLayout = useCallback((patch: Partial<Layout>) => {
    setLayoutState((prev) => {
      const next = normalizeLayout({ ...prev, ...patch });
      layoutRef.current = next;
      return next;
    });
    markDirty();
    requestAnimationFrame(() => editor && !editor.isDestroyed && relayout(editor.view));
  }, [editor, markDirty]);

  // ------------------------------------------------------------ AI hooks
  const personalWords = useMemo(() => new Set((settings?.personal_dictionary || []).map((w) => w.toLowerCase())), [settings?.personal_dictionary]);
  const grammarEnabled = Boolean(config && settings && (
    (config.grammar_check_enabled && settings.grammar_check_enabled) || (config.spell_check_enabled && settings.spell_check_enabled) ||
    (config.style_suggestions_enabled && settings.style_suggestions_enabled)));
  const { reanalyze, clearCache, proofreadStatus } = useRealtimeGrammar(editor, {
    enabled: grammarEnabled, debounceMs: config?.ai_debounce_ms ?? 600, documentId: doc.id, ignored, personalWords,
    llmProofread: Boolean(config?.live_proofread) && canEdit,
  });
  const { popup, closePopup } = usePrediction(canEdit ? editor : null, {
    completionEnabled: Boolean(config?.sentence_prediction_enabled && settings?.sentence_prediction_enabled),
    nextWordEnabled: Boolean(config?.next_word_prediction_enabled && settings?.next_word_prediction_enabled),
    debounceMs: config?.prediction_debounce_ms ?? 350,
    documentId: doc.id,
  });
  useEffect(() => aiClient.onBusy(setAiBusy), []);
  useEffect(() => aiClient.onStatus(setAiStatus), []);
  useEffect(() => {
    if (!editor) return;
    const bump = () => setIssuesVersion((v) => v + 1);
    let t: ReturnType<typeof setTimeout>;
    const onTr = () => { clearTimeout(t); t = setTimeout(bump, 300); };
    editor.on("transaction", onTr);
    return () => { editor.off("transaction", onTr); clearTimeout(t); };
  }, [editor]);

  const stats = useEditorState({
    editor,
    selector: ({ editor: e }) => {
      if (!e) return { words: 0, chars: 0, canUndo: false, canRedo: false, page: 1 };
      return {
        words: e.storage.characterCount?.words?.() ?? 0,
        chars: e.storage.characterCount?.characters?.() ?? 0,
        canUndo: e.can().undo(),
        canRedo: e.can().redo(),
      };
    },
  });

  // ------------------------------------------------ voice: dictation + read aloud (both offline)
  const [speechStatus, setSpeechStatus] = useState<SpeechStatus | null>(null);
  useEffect(() => {
    aiApi.speech().then(setSpeechStatus).catch(() => setSpeechStatus(null));
  }, []);
  const dictation = useDictation(editor, canEdit && Boolean(speechStatus?.available), speechStatus?.engine || "");
  const reader = useReadAloud(editor);
  const dictating = dictation.state !== "idle";
  const toggleDictation = useCallback(() => {
    if (!dictating) reader.stop();  // the microphone would hear the voice
    dictation.toggle();
  }, [dictating, dictation, reader]);
  const toggleReadAloud = useCallback(() => {
    if (!reader.active) dictation.stop();
    reader.toggle();
  }, [reader, dictation]);
  const voiceRef = useRef({ toggleDictation, toggleReadAloud });
  voiceRef.current = { toggleDictation, toggleReadAloud };

  // ------------------------------------------------------------- actions
  const insertImage = useCallback(async (file: File) => {
    if (!editor) return;
    if (file.size > 15 * 1024 * 1024) { notify("Images must be smaller than 15 MB.", "danger"); return; }
    try {
      const asset = await documentsApi.uploadImage(doc.id, file, file.name);
      const img = new Image();
      img.onload = () => {
        const max = pageMetrics(layoutRef.current).contentWidth;
        const width = Math.min(img.naturalWidth, Math.round(max));
        editor.chain().focus().setImage({ src: asset.url, alt: file.name }).updateAttributes("image", { width }).run();
      };
      img.onerror = () => editor.chain().focus().setImage({ src: asset.url, alt: file.name }).run();
      img.src = asset.url;
    } catch (e) {
      notify(errorMessage(e, "Image upload failed."), "danger");
    }
  }, [editor, doc.id, notify]);

  const runAI = useCallback((operation: AssistOperation, options?: Record<string, string>) => {
    setPanelOpen(true);
    setAiRequest({ operation, options, nonce: Date.now() });
  }, []);

  const download = useCallback(async (format: "docx" | "pdf" | "html" | "txt") => {
    if (canEdit) await save(false);
    try {
      notify(`Preparing ${format.toUpperCase()}…`, "info", 2000);
      await downloadFile(documentsApi.downloadUrl(doc.id, format), `${name}.${format}`);
    } catch (e) {
      notify(errorMessage(e, "Download failed."), "danger");
    }
  }, [canEdit, save, doc.id, name, notify]);

  const print = useCallback(async () => {
    // Printing uses the server-rendered PDF so headers, footers, page numbers and
    // page breaks are exactly what Word/PDF exports contain.
    const win = window.open("", "_blank");
    if (canEdit) await save(false);
    const url = documentsApi.downloadUrl(doc.id, "pdf") + "&inline=1";
    if (win) win.location.href = url;
    else window.location.href = url;
  }, [canEdit, save, doc.id]);

  const clipboard = useMemo(() => ({
    copy: () => { editor?.commands.focus(); document.execCommand("copy"); },
    cut: () => { editor?.commands.focus(); document.execCommand("cut"); },
    paste: async () => {
      if (!editor) return;
      try {
        const text = await navigator.clipboard.readText();
        editor.chain().focus().insertContent(text).run();
      } catch {
        notify("Your browser blocks clipboard access from buttons. Use Ctrl+V to paste.", "info");
      }
    },
  }), [editor, notify]);

  const checkDocument = useCallback((kind: "spelling" | "grammar") => {
    clearCache();
    reanalyze();
    setPanelOpen(true);
    setTimeout(() => {
      if (!editor) return;
      const issues = allIssues(editor.state).filter((i) => (kind === "spelling" ? i.issue.type === "spelling" : i.issue.type !== "spelling"));
      if (!issues.length) notify(kind === "spelling" ? "No spelling mistakes found." : "No grammar issues found.", "success");
      else {
        const first = issues[0];
        editor.chain().focus().setTextSelection({ from: first.from, to: first.to }).scrollIntoView().run();
        const el = editor.view.domAtPos(first.from).node as HTMLElement;
        const rect = (el.nodeType === 3 ? el.parentElement : el)?.getBoundingClientRect();
        if (rect) setIssueClick({ issue: first.issue, from: first.from, to: first.to, rect });
        notify(`${issues.length} ${kind} issue(s) found.`, "info");
      }
      setIssuesVersion((v) => v + 1);
    }, 1500);
  }, [clearCache, reanalyze, editor, notify]);

  const suggestAllAsTrackedChanges = useCallback(() => {
    if (!editor) return;
    const issues = allIssues(editor.state).filter((i) => i.issue.replacements.length > 0).sort((a, b) => b.from - a.from);
    if (!issues.length) { notify("There are no suggestions to review. Keep typing or run a spelling/grammar check.", "info"); return; }
    const chain = editor.chain();
    issues.forEach(({ issue, from, to }) => chain.suggestReplacement(from, to, issue.replacements[0], "AI Writing Suggestions"));
    chain.run();
    notify(`${issues.length} suggestion(s) added as tracked changes. Use Accept / Reject in the Review tab.`, "success", 6000);
  }, [editor, notify]);

  const acceptIssue = useCallback((replacement: string) => {
    if (!editor || !issueClick) return;
    const { from, to, issue } = issueClick;
    if (editor.state.doc.textBetween(from, to) !== issue.original) {
      notify("The text changed; the suggestion no longer applies.", "warning");
    } else {
      const tr = editor.state.tr.insertText(replacement, from, to);
      editor.view.dispatch(tr);
      editor.commands.focus();
    }
    setIssueClick(null);
  }, [editor, issueClick, notify]);

  const dismissIssue = useCallback((issue: AIIssue) => {
    if (!editor) return;
    setIgnored((prev) => new Set(prev).add(ignoreKey(issue)));
    removeIssue(editor.view, issue.id);
    setIssueClick(null);
  }, [editor]);

  const addIssueToDictionary = useCallback(async (issue: AIIssue) => {
    if (!settings || !editor) return;
    const word = issue.original;
    try {
      await updateSettings({ personal_dictionary: [...settings.personal_dictionary, word] });
      removeIssue(editor.view, issue.id);
      notify(`"${word}" added to your dictionary.`, "success");
    } catch (e) {
      notify(errorMessage(e), "danger");
    }
    setIssueClick(null);
  }, [settings, editor, updateSettings, notify]);

  const ignoreIssue = useCallback(() => { if (issueClick) dismissIssue(issueClick.issue); }, [issueClick, dismissIssue]);
  const addToDictionary = useCallback(() => { if (issueClick) void addIssueToDictionary(issueClick.issue); }, [issueClick, addIssueToDictionary]);

  const rename = useCallback(async (newName: string) => {
    const updated = await documentsApi.rename(doc.id, newName);
    setName(updated.name);
    notify("Document renamed.", "success");
  }, [doc.id, notify]);

  const saveAs = useCallback(async (newName: string) => {
    if (!editor) return;
    const created = await documentsApi.saveAs(doc.id, { name: newName, html: editor.getHTML(), layout: layoutRef.current });
    notify(`Saved as "${created.name}".`, "success");
    navigate(`/documents/${created.id}`);
  }, [editor, doc.id, navigate, notify]);

  const newComment = useCallback(() => {
    setCommentsOpen(true);
    setCommentRequest({ nonce: Date.now() });
  }, []);

  const togglePanel = useCallback(() => {
    setPanelOpen((open) => {
      if (settings) void updateSettings({ ai_panel_open: !open }).catch(() => undefined);
      return !open;
    });
  }, [settings, updateSettings]);

  // ----------------------------------------------------- keyboard shortcuts
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      // Word's shortcuts: Alt+` dictate, Ctrl+Alt+Space read aloud
      if (e.altKey && !e.ctrlKey && !e.metaKey && (e.key === "`" || e.code === "Backquote")) {
        e.preventDefault(); voiceRef.current.toggleDictation(); return;
      }
      if (e.altKey && (e.ctrlKey || e.metaKey) && e.code === "Space") { e.preventDefault(); voiceRef.current.toggleReadAloud(); return; }
      const mod = e.ctrlKey || e.metaKey;
      if (!mod) return;
      const key = e.key.toLowerCase();
      if ((key === "m" || e.code === "KeyM") && e.altKey) { e.preventDefault(); newComment(); }
      else if (key === "s") { e.preventDefault(); if (canEdit) void save(true); }
      else if (key === "p") { e.preventDefault(); void print(); }
      else if (key === "k" && canEdit) { e.preventDefault(); setDialog("link"); }
      else if (key === "f") { e.preventDefault(); setDialog("find"); }
      else if (key === "y" && editor) { e.preventDefault(); editor.commands.redo(); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [save, print, editor, canEdit, newComment]);

  const toggleSetting = useCallback((patch: Partial<UserSettings>) => {
    void updateSettings(patch).catch((e) => notify(errorMessage(e), "danger"));
  }, [updateSettings, notify]);

  const pickNextWord = useCallback((w: NextWord) => {
    if (editor) insertNextWord(editor.view, w);
    closePopup();
  }, [editor, closePopup]);

  if (!editor) return null;
  const m = pageMetrics(layout);
  const font = layout.defaultFont || { family: "Calibri", size: 11 };
  const pageView = viewMode === "page";
  const totalHeight = pageView ? pages * m.heightPx + (pages - 1) * PAGE_GAP_PX : m.heightPx;
  const st = STATUS_LABEL[status];
  const showIndicator = (config?.ai_indicator_enabled ?? true) && (settings?.show_ai_indicator ?? true);
  const firstHeader = renderHeaderFooter(layout.header, 1, pages)
    + (layout.pageNumbers.enabled && layout.pageNumbers.position === "header"
      ? `<p class="wp-page-number" style="text-align:${layout.pageNumbers.alignment}">${renderHeaderFooter(layout.pageNumbers.format, 1, pages)}</p>` : "");
  const lastFooter = renderHeaderFooter(layout.footer, pages, pages)
    + (layout.pageNumbers.enabled && layout.pageNumbers.position === "footer"
      ? `<p class="wp-page-number" style="text-align:${layout.pageNumbers.alignment}">${renderHeaderFooter(layout.pageNumbers.format, pages, pages)}</p>` : "");

  const fileMenu = (
    <div className="d-flex gap-1 flex-wrap align-items-stretch">
      <FileAction icon="file-earmark-plus" label="New" onClick={async () => {
        const created = await documentsApi.create({ name: "Untitled document" });
        window.open(`/documents/${created.id}`, "_blank");
      }} />
      <FileAction icon="folder2-open" label="Open" onClick={() => navigate("/")} />
      <FileAction icon="save" label="Save" disabled={!canEdit} onClick={() => save(true)} />
      <FileAction icon="files" label="Save As" onClick={() => setDialog("saveAs")} />
      <FileAction icon="file-earmark-richtext" label="Save as template" onClick={() => setDialog("saveTemplate")} />
      <FileAction icon="input-cursor-text" label="Rename" disabled={doc.permission === "view"} onClick={() => setDialog("rename")} />
      <FileAction icon="file-earmark-word" label="Download .docx" onClick={() => download("docx")} />
      <FileAction icon="file-earmark-pdf" label="Export PDF" onClick={() => download("pdf")} />
      <FileAction icon="printer" label="Print" onClick={print} />
      <FileAction icon="clock-history" label="Versions" onClick={() => setDialog("versions")} />
      <FileAction icon="people" label="Share" onClick={() => setDialog("share")} />
      {doc.import_warnings.length > 0 && <FileAction icon="exclamation-triangle" label="Import report" onClick={() => setWarningsOpen(true)} />}
    </div>
  );

  return (
    <div className="editor-shell" data-testid="editor-shell">
      {/* ---------------------------------------------------------- top bar */}
      <header className="topbar">
        <Logo compact />
        <div className="d-flex flex-column ms-2 me-3 min-w-0">
          <button className="doc-title btn btn-link p-0 text-start text-reset text-decoration-none text-truncate" title="Rename document"
            onClick={() => canEdit && setDialog("rename")} data-testid="doc-title">{name}</button>
          <span className={`small save-status ${st.cls}`} data-testid="save-status" title={saveError || (lastSaved ? `Last saved ${lastSaved.toLocaleTimeString()}` : "")}>
            <i className={`bi bi-${st.icon} me-1`} />{st.text}
            {status === "saved" && lastSaved && <span className="text-body-secondary ms-1">· {relativeTime(lastSaved)}</span>}
            {status === "failed" && saveError && saveError !== "Conflict" && <span className="ms-1">· {saveError}</span>}
            {readOnly && <span className="badge text-bg-secondary ms-2">Read only</span>}
          </span>
        </div>
        <div className="topbar-actions d-flex align-items-center gap-1">
          <button className="btn btn-sm btn-light" title="Undo (Ctrl+Z)" aria-label="Undo" disabled={!stats?.canUndo}
            onClick={() => editor.chain().focus().undo().run()} data-testid="btn-undo"><i className="bi bi-arrow-counterclockwise" /></button>
          <button className="btn btn-sm btn-light" title="Redo (Ctrl+Y)" aria-label="Redo" disabled={!stats?.canRedo}
            onClick={() => editor.chain().focus().redo().run()} data-testid="btn-redo"><i className="bi bi-arrow-clockwise" /></button>
          <button className="btn btn-sm btn-primary" disabled={!canEdit || status === "saving"} onClick={() => save(true)} title="Save (Ctrl+S)" data-testid="btn-save">
            <i className="bi bi-save me-1" />Save</button>
          <Dropdown title="Download" align="end" buttonClass="btn btn-sm btn-light" testId="btn-download" label={<><i className="bi bi-download me-1" />Download</>}>
            {(close) => (<>
              <button className="dropdown-item" onClick={() => { close(); void download("docx"); }}><i className="bi bi-file-earmark-word me-2 text-primary" />Word document (.docx)</button>
              <button className="dropdown-item" onClick={() => { close(); void download("pdf"); }}><i className="bi bi-file-earmark-pdf me-2 text-danger" />PDF document (.pdf)</button>
              <button className="dropdown-item" onClick={() => { close(); void download("html"); }}><i className="bi bi-filetype-html me-2" />Web page (.html)</button>
              <button className="dropdown-item" onClick={() => { close(); void download("txt"); }}><i className="bi bi-filetype-txt me-2" />Plain text (.txt)</button>
            </>)}
          </Dropdown>
          <button className="btn btn-sm btn-light" title="Print (Ctrl+P)" aria-label="Print" onClick={print}><i className="bi bi-printer" /></button>
          <button className={`btn btn-sm ${commentsOpen ? "btn-secondary" : "btn-light"} position-relative`} title="Comments"
            aria-label="Comments" onClick={() => setCommentsOpen((o) => !o)} data-testid="btn-comments">
            <i className="bi bi-chat-left-text" />
            {openComments > 0 && <span className="badge rounded-pill text-bg-warning ms-1" data-testid="comments-count">{openComments}</span>}
          </button>
          <button className={`btn btn-sm ${panelOpen ? "btn-primary" : "btn-outline-primary"}`} title="AI Assistant" onClick={togglePanel} data-testid="btn-ai-panel">
            <i className="bi bi-stars me-1" />AI Assistant</button>
          <button className="btn btn-sm btn-light" title="Settings" aria-label="Settings" onClick={() => navigate("/profile")}><i className="bi bi-gear" /></button>
          <UserMenu />
        </div>
      </header>

      <Ribbon editor={editor} layout={layout} setLayout={setLayout} languages={config?.languages || []}
        llmAvailable={Boolean(config?.llm_configured)} readOnly={readOnly} fileMenu={fileMenu} viewMode={viewMode} onViewMode={setViewMode} commentsOpen={commentsOpen}
        voice={{
          dictating, reading: reader.active, onDictate: toggleDictation, onReadAloud: toggleReadAloud,
          dictationAvailable: Boolean(speechStatus?.available),
          dictationTitle: !speechStatus ? "Dictation is not available"
            : speechStatus.available ? "Dictate with your voice (Alt+`). Speech is recognised on this server, offline."
            : speechStatus.detail || "Dictation is not available",
          readAloudAvailable: reader.supported,
        }}
        actions={{
          newComment, toggleComments: () => setCommentsOpen((o) => !o),
          openDialog: (n) => { if (n === "header" || n === "footer") setHfPart(n); setDialog(n); },
          runAI, insertImageFile: (f) => void insertImage(f), checkDocument, suggestAllAsTrackedChanges,
          copy: clipboard.copy, cut: clipboard.cut, paste: () => void clipboard.paste(),
        }} />

      <div className="workspace">
        <div className="canvas" onMouseDown={(e) => {
          if (e.target === e.currentTarget) { e.preventDefault(); editor.commands.focus("end"); }
        }}>
          <div className="page-zoom" style={{ zoom: zoom / 100 }}>
            <div className={`page-stack ${pageView ? "" : "normal-view"}`} data-testid="page-stack" onMouseDown={placeCaretFromPage} style={{
              width: m.widthPx, minHeight: totalHeight, paddingTop: pageView ? m.marginTop : 48, paddingBottom: pageView ? m.marginBottom : 96,
              paddingLeft: m.marginLeft, paddingRight: m.marginRight, fontFamily: fontStack(font.family), fontSize: `${font.size}pt`,
              ["--page-height" as string]: `${m.heightPx}px`, ["--page-gap" as string]: `${PAGE_GAP_PX}px`,
            }}>
              {pageView && <div className="wp-first-header" style={{ height: m.marginTop, left: m.marginLeft, right: m.marginRight }}
                onDoubleClick={() => { if (canEdit) { setHfPart("header"); setDialog("header"); } }}>
                <div className="wp-hf-content" dangerouslySetInnerHTML={{ __html: firstHeader }} />
              </div>}
              <div className={layout.columns > 1 ? "wp-columns" : undefined}
                style={layout.columns > 1 ? { columnCount: layout.columns, columnGap: "12mm" } : undefined}>
                <EditorContent editor={editor} />
              </div>
              {pageView && <div className="wp-last-footer" style={{ height: m.marginBottom, left: m.marginLeft, right: m.marginRight }}
                onDoubleClick={() => { if (canEdit) { setHfPart("footer"); setDialog("footer"); } }}>
                <div className="wp-hf-content" dangerouslySetInnerHTML={{ __html: lastFooter }} />
              </div>}
            </div>
          </div>
        </div>
        <CommentsPanel editor={editor} documentId={doc.id} open={commentsOpen} onClose={() => setCommentsOpen(false)}
          canAnchor={canEdit} request={commentRequest} onOpenCountChange={setOpenComments} />
        <AIPanel editor={editor} open={panelOpen} onClose={togglePanel} request={aiRequest} llmAvailable={Boolean(config?.llm_configured)}
          translationAvailable={config?.translation_provider === "libretranslate"} languages={config?.languages || []} readOnly={readOnly}
          documentId={doc.id} settings={settings} onToggleSetting={toggleSetting} issuesVersion={issuesVersion}
          liveProofread={Boolean(config?.live_proofread) && canEdit} model={config?.ai_model || ""} proofreadStatus={proofreadStatus}
          onDismissIssue={dismissIssue} onAddToDictionary={(issue) => void addIssueToDictionary(issue)}
          onOpenPerformance={() => setDialog("performance")}
          onIssueSelect={(_issue: AIIssue, from, to) => {
            // Highlight the words in the document; the card in the panel shows the suggestion (like Grammarly).
            editor.chain().setTextSelection({ from, to }).scrollIntoView().run();
            setIssueClick(null);
          }} />
      </div>

      <div className="speech-bars">
        <DictationBar dictation={dictation} status={speechStatus} />
        <ReadAloudBar reader={reader} />
      </div>

      {/* -------------------------------------------------------- status bar */}
      <footer className="statusbar" data-testid="statusbar">
        <span>{pages} page{pages > 1 ? "s" : ""}</span>
        <span data-testid="status-words">{(stats?.words ?? 0).toLocaleString()} words</span>
        <span data-testid="status-chars">{(stats?.chars ?? 0).toLocaleString()} characters</span>
        <span>{layout.pageSize} · {layout.orientation}</span>
        {showIndicator && (
          <span className={`ai-indicator ${aiBusy ? "busy" : ""}`} title={`AI connection: ${aiStatus}`} data-testid="ai-indicator">
            <i className={`bi bi-${aiBusy ? "stars" : aiStatus === "connected" ? "lightning-charge" : "lightning"}`} />
            {aiBusy ? "AI is analysing…" : aiStatus === "connected" ? "AI ready" : "AI (HTTP mode)"}
          </span>
        )}
        <span className="ms-auto d-flex align-items-center gap-2">
          <span className="btn-group btn-group-sm view-switch" role="group" aria-label="View">
            <button className={`btn btn-sm btn-link p-0 px-1 text-reset ${pageView ? "active" : ""}`} title="Print layout" aria-pressed={pageView}
              onClick={() => setViewMode("page")}><i className="bi bi-file-earmark-text" /></button>
            <button className={`btn btn-sm btn-link p-0 px-1 text-reset ${pageView ? "" : "active"}`} title="Normal view (no page breaks)" aria-pressed={!pageView}
              onClick={() => setViewMode("normal")}><i className="bi bi-text-paragraph" /></button>
          </span>
          <button className="btn btn-sm btn-link p-0 text-reset" aria-label="Zoom out" onClick={() => setZoom((z) => Math.max(50, z - 10))}><i className="bi bi-dash" /></button>
          <input type="range" min={50} max={200} step={10} value={zoom} onChange={(e) => setZoom(Number(e.target.value))} aria-label="Zoom" style={{ width: 100 }} />
          <button className="btn btn-sm btn-link p-0 text-reset" aria-label="Zoom in" onClick={() => setZoom((z) => Math.min(200, z + 10))}><i className="bi bi-plus" /></button>
          <span style={{ width: 40 }}>{zoom}%</span>
        </span>
      </footer>

      {issueClick && (
        <SuggestionPopover issue={issueClick.issue} rect={issueClick.rect} readOnly={readOnly} onAccept={acceptIssue} onIgnore={ignoreIssue}
          onAddToDictionary={addToDictionary} onClose={() => setIssueClick(null)} />
      )}
      {popup && canEdit && <NextWordPopup words={popup.words} left={popup.left} top={popup.top} onPick={pickNextWord} />}

      <LinkDialog open={dialog === "link"} onClose={() => setDialog(null)} editor={editor} />
      <ParagraphDialog open={dialog === "paragraph"} onClose={() => setDialog(null)} editor={editor} />
      <MarginsDialog open={dialog === "margins"} onClose={() => setDialog(null)} layout={layout} setLayout={setLayout} />
      <PageNumbersDialog open={dialog === "pageNumbers"} onClose={() => setDialog(null)} layout={layout} setLayout={setLayout} />
      {(dialog === "header" || dialog === "footer") && (
        <HeaderFooterDialog open onClose={() => setDialog(null)} part={hfPart} layout={layout} setLayout={setLayout} />
      )}
      <WordCountDialog open={dialog === "wordCount"} onClose={() => setDialog(null)} editor={editor} pages={pages} />
      <PerformanceDialog open={dialog === "performance"} onClose={() => setDialog(null)} editor={editor} />
      <VersionsDialog open={dialog === "versions"} onClose={() => setDialog(null)} documentId={doc.id} canEdit={canEdit}
        onRestored={async () => { reload(); }} />
      <ShareDialog open={dialog === "share"} onClose={() => setDialog(null)} documentId={doc.id} permission={doc.permission} />
      <NamePromptDialog open={dialog === "rename"} onClose={() => setDialog(null)} title="Rename document" initial={name} confirmLabel="Rename" onSubmit={rename} />
      <NamePromptDialog open={dialog === "saveAs"} onClose={() => setDialog(null)} title="Save As" initial={`${name} (copy)`} confirmLabel="Save" onSubmit={saveAs} />
      <NamePromptDialog open={dialog === "saveTemplate"} onClose={() => setDialog(null)} title="Save as template" initial={name}
        confirmLabel="Save template" onSubmit={async (templateName) => {
          await templatesApi.saveFromDocument({ name: templateName, html: editor.getHTML(), layout: layoutRef.current });
          notify(`Saved as template “${templateName}”. It is now under “Start a new document”.`, "success");
        }} />
      <ImagePropsDialog open={dialog === "imageProps"} onClose={() => setDialog(null)} editor={editor} />
      <FindReplaceDialog open={dialog === "find"} onClose={() => setDialog(null)} editor={editor} />
      <ImportWarningsDialog open={warningsOpen} onClose={() => setWarningsOpen(false)} warnings={doc.import_warnings} />
      <ConfirmDialog open={conflict !== null} title="Document changed by someone else" danger confirmLabel="Overwrite with my version"
        message={<>{conflict}<br /><br />Overwrite their changes with yours, or cancel and reload to get the latest version (your unsaved edits will be lost).</>}
        onConfirm={() => { setConflict(null); void save(true, true); }}
        onCancel={() => { setConflict(null); reload(); }} />
    </div>
  );
}

function FileAction({ icon, label, onClick, disabled }: { icon: string; label: string; onClick: () => void; disabled?: boolean }) {
  return (
    <button className="ribbon-btn ribbon-btn-lg" disabled={disabled} onMouseDown={(e) => e.preventDefault()} onClick={onClick} title={label}>
      <i className={`bi bi-${icon}`} /><span className="ribbon-btn-label">{label}</span>
    </button>
  );
}
