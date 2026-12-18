import type { Editor } from "@tiptap/react";
import { useEditorState } from "@tiptap/react";
import { useRef, useState } from "react";
import type { AssistOperation, Layout } from "../../api/types";
import { Dropdown } from "../../components/Dropdown";
import { FONT_FAMILIES, MARGIN_PRESETS, PAGE_SIZES } from "../../utils/layout";
import { ColorPicker, RibbonButton, RibbonGroup } from "./controls";

export type DialogName =
  | "link" | "image" | "table" | "symbol" | "header" | "footer" | "pageNumbers" | "margins" | "paragraph"
  | "wordCount" | "versions" | "share" | "saveAs" | "rename" | "imageProps" | "find" | "saveTemplate" | "performance";

/** Dictation (speech to text) and Read Aloud buttons. */
export interface RibbonVoice {
  dictating: boolean;
  reading: boolean;
  dictationAvailable: boolean;
  dictationTitle: string;
  readAloudAvailable: boolean;
  onDictate: () => void;
  onReadAloud: () => void;
}

export interface RibbonActions {
  openDialog: (name: DialogName) => void;
  runAI: (operation: AssistOperation, options?: Record<string, string>) => void;
  insertImageFile: (file: File) => void;
  checkDocument: (kind: "spelling" | "grammar") => void;
  suggestAllAsTrackedChanges: () => void;
  newComment: () => void;
  toggleComments: () => void;
  copy: () => void;
  cut: () => void;
  paste: () => void;
}

const FONTS = FONT_FAMILIES;
const SIZES = [8, 9, 10, 10.5, 11, 12, 14, 16, 18, 20, 22, 24, 28, 32, 36, 48, 60, 72];
const LINE_SPACINGS = ["1", "1.15", "1.5", "2", "2.5", "3"];
const SYMBOLS = "© ® ™ § ¶ † ‡ • · … – — ‘ ’ “ ” « » ‹ › ° ± × ÷ ≈ ≠ ≤ ≥ ∞ √ ∑ ∏ ∆ π µ Ω α β γ δ λ σ θ € £ ¥ ₹ ¢ $ ← → ↑ ↓ ↔ ⇒ ⇔ ✓ ✗ ★ ☆ ♦ ♣ ♠ ♥ ½ ¼ ¾ ¹ ² ³".split(" ");
const TONES = ["formal", "informal", "technical", "conversational", "friendly", "persuasive", "confident"];
const TABS = ["File", "Home", "Insert", "Layout", "Review", "AI Assistant"] as const;
type Tab = (typeof TABS)[number];

interface RibbonProps {
  editor: Editor;
  layout: Layout;
  setLayout: (patch: Partial<Layout>) => void;
  actions: RibbonActions;
  languages: string[];
  llmAvailable: boolean;
  readOnly: boolean;
  fileMenu: React.ReactNode;
  viewMode: "page" | "normal";
  onViewMode: (mode: "page" | "normal") => void;
  commentsOpen?: boolean;
  voice: RibbonVoice;
}

export function Ribbon({ editor, layout, setLayout, actions, languages, llmAvailable, readOnly, fileMenu, viewMode, onViewMode, voice, commentsOpen }: RibbonProps) {
  const [tab, setTab] = useState<Tab>("Home");
  const fileInput = useRef<HTMLInputElement>(null);
  const s = useEditorState({
    editor,
    selector: ({ editor: e }) => ({
      bold: e.isActive("bold"), italic: e.isActive("italic"), underline: e.isActive("underline"), strike: e.isActive("strike"),
      sub: e.isActive("subscript"), sup: e.isActive("superscript"),
      bullet: e.isActive("bulletList"), ordered: e.isActive("orderedList"),
      left: e.isActive({ textAlign: "left" }), center: e.isActive({ textAlign: "center" }),
      right: e.isActive({ textAlign: "right" }), justify: e.isActive({ textAlign: "justify" }),
      font: (e.getAttributes("textStyle").fontFamily as string | undefined)?.split(",")[0].replace(/['"]/g, "") || "",
      size: (e.getAttributes("textStyle").fontSize as string | undefined) || "",
      color: (e.getAttributes("textStyle").color as string | undefined) || null,
      highlight: (e.getAttributes("highlight").color as string | undefined) || null,
      heading: [1, 2, 3, 4, 5, 6].find((l) => e.isActive("heading", { level: l })) || 0,
      blockquote: e.isActive("blockquote"), codeBlock: e.isActive("codeBlock"),
      inTable: e.isActive("table"), link: e.isActive("link"), image: e.isActive("image"),
      lineHeight: (e.getAttributes("paragraph").lineHeight as string | undefined) || (e.getAttributes("heading").lineHeight as string | undefined) || "",
      canUndo: e.can().undo(), canRedo: e.can().redo(),
      hasSelection: !e.state.selection.empty,
    }),
  });
  const chain = () => editor.chain().focus();
  const sizeLabel = s.size ? s.size.replace("pt", "") : "";
  const styleName = s.heading ? `Heading ${s.heading}` : s.blockquote ? "Quote" : s.codeBlock ? "Code" : "Normal";
  const disabled = readOnly;

  const setStyle = (name: string) => {
    const c = chain();
    if (name === "Normal") c.setParagraph().run();
    else if (name === "Quote") c.toggleBlockquote().run();
    else if (name === "Code") c.toggleCodeBlock().run();
    else c.setHeading({ level: Number(name.split(" ")[1]) as 1 | 2 | 3 | 4 | 5 | 6 }).run();
  };

  return (
    <div className="ribbon" data-testid="ribbon">
      <div className="ribbon-tabs" role="tablist">
        {TABS.map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} className={`ribbon-tab ${tab === t ? "active" : ""} ${t === "AI Assistant" ? "ai-tab" : ""}`}
            onClick={() => setTab(t)} data-testid={`tab-${t}`}>
            {t === "AI Assistant" && <i className="bi bi-stars me-1" />}{t}
          </button>
        ))}
      </div>
      <div className="ribbon-body" role="tabpanel">
        {tab === "File" && fileMenu}

        {tab === "Home" && (<>
          <RibbonGroup title="Clipboard">
            <RibbonButton icon="clipboard" title="Paste (Ctrl+V)" label="Paste" large onClick={actions.paste} disabled={disabled} />
            <div className="ribbon-stack">
              <RibbonButton icon="scissors" title="Cut (Ctrl+X)" onClick={actions.cut} disabled={disabled || !s.hasSelection} />
              <RibbonButton icon="copy" title="Copy (Ctrl+C)" onClick={actions.copy} disabled={!s.hasSelection} />
            </div>
          </RibbonGroup>
          <RibbonGroup title="Font">
            <div className="d-flex flex-column gap-1">
              <div className="d-flex gap-1">
                <select className="form-select form-select-sm ribbon-select" style={{ width: 150 }} aria-label="Font family" disabled={disabled}
                  value={s.font} onChange={(e) => e.target.value ? chain().setFontFamily(e.target.value).run() : chain().unsetFontFamily().run()}>
                  <option value="">{layout.defaultFont?.family || "Calibri"} (Body)</option>
                  {FONTS.map((f) => <option key={f} value={f} style={{ fontFamily: f }}>{f}</option>)}
                </select>
                <select className="form-select form-select-sm ribbon-select" style={{ width: 70 }} aria-label="Font size" disabled={disabled}
                  value={sizeLabel} onChange={(e) => e.target.value ? chain().setFontSize(`${e.target.value}pt`).run() : chain().unsetFontSize().run()}>
                  <option value="">{layout.defaultFont?.size || 11}</option>
                  {SIZES.map((n) => <option key={n} value={String(n)}>{n}</option>)}
                  {sizeLabel && !SIZES.map(String).includes(sizeLabel) && <option value={sizeLabel}>{sizeLabel}</option>}
                </select>
                <RibbonButton icon="fonts" title="Increase font size" disabled={disabled} onClick={() => {
                  const cur = parseFloat(sizeLabel) || layout.defaultFont?.size || 11;
                  const next = SIZES.find((n) => n > cur) || cur + 2;
                  chain().setFontSize(`${next}pt`).run();
                }}><sup>+</sup></RibbonButton>
                <RibbonButton icon="fonts" title="Decrease font size" disabled={disabled} onClick={() => {
                  const cur = parseFloat(sizeLabel) || layout.defaultFont?.size || 11;
                  const prev = [...SIZES].reverse().find((n) => n < cur) || Math.max(1, cur - 1);
                  chain().setFontSize(`${prev}pt`).run();
                }}><sup>−</sup></RibbonButton>
              </div>
              <div className="d-flex gap-1 align-items-center">
                <RibbonButton icon="type-bold" title="Bold (Ctrl+B)" active={s.bold} disabled={disabled} onClick={() => chain().toggleBold().run()} testId="btn-bold" />
                <RibbonButton icon="type-italic" title="Italic (Ctrl+I)" active={s.italic} disabled={disabled} onClick={() => chain().toggleItalic().run()} testId="btn-italic" />
                <RibbonButton icon="type-underline" title="Underline (Ctrl+U)" active={s.underline} disabled={disabled} onClick={() => chain().toggleUnderline().run()} testId="btn-underline" />
                <RibbonButton icon="type-strikethrough" title="Strikethrough" active={s.strike} disabled={disabled} onClick={() => chain().toggleStrike().run()} />
                <RibbonButton title="Subscript" active={s.sub} disabled={disabled} onClick={() => chain().toggleSubscript().run()}><span className="glyph">x<sub>2</sub></span></RibbonButton>
                <RibbonButton title="Superscript" active={s.sup} disabled={disabled} onClick={() => chain().toggleSuperscript().run()}><span className="glyph">x<sup>2</sup></span></RibbonButton>
                <ColorPicker icon="fonts" title="Font colour" value={s.color} testId="btn-font-color"
                  onPick={(c) => chain().setColor(c).run()} onClear={() => chain().unsetColor().run()} />
                <ColorPicker icon="highlighter" title="Highlight colour" value={s.highlight} clearLabel="No colour"
                  onPick={(c) => chain().setHighlight({ color: c }).run()} onClear={() => chain().unsetHighlight().run()} />
                <RibbonButton icon="eraser" title="Clear formatting" disabled={disabled}
                  onClick={() => chain().unsetAllMarks().clearNodes().clearParagraphFormat().unsetTextAlign().run()} testId="btn-clear-format" />
              </div>
            </div>
          </RibbonGroup>
          <RibbonGroup title="Paragraph">
            <div className="d-flex flex-column gap-1">
              <div className="d-flex gap-1">
                <RibbonButton icon="list-ul" title="Bullets" active={s.bullet} disabled={disabled} onClick={() => chain().toggleBulletList().run()} testId="btn-bullets" />
                <RibbonButton icon="list-ol" title="Numbering" active={s.ordered} disabled={disabled} onClick={() => chain().toggleOrderedList().run()} testId="btn-numbering" />
                <RibbonButton icon="text-indent-right" title="Decrease indent (Ctrl+[)" disabled={disabled} onClick={() => chain().decreaseIndent().run()} />
                <RibbonButton icon="text-indent-left" title="Increase indent (Ctrl+])" disabled={disabled} onClick={() => chain().increaseIndent().run()} />
                <Dropdown title="Line and paragraph spacing" buttonClass="ribbon-btn" label={<i className="bi bi-arrows-expand" />} disabled={disabled}>
                  {(close) => (<>
                    <div className="dropdown-header">Line spacing</div>
                    {LINE_SPACINGS.map((v) => (
                      <button key={v} className={`dropdown-item ${s.lineHeight === v ? "active" : ""}`} onClick={() => { chain().setLineHeight(v).run(); close(); }}>{v}</button>
                    ))}
                    <hr className="dropdown-divider" />
                    <button className="dropdown-item" onClick={() => { chain().setParagraphSpacing(12, null).run(); close(); }}>Add space before paragraph</button>
                    <button className="dropdown-item" onClick={() => { chain().setParagraphSpacing(null, 0).run(); close(); }}>Remove space after paragraph</button>
                    <button className="dropdown-item" onClick={() => { close(); actions.openDialog("paragraph"); }}>Paragraph options…</button>
                  </>)}
                </Dropdown>
              </div>
              <div className="d-flex gap-1">
                <RibbonButton icon="text-left" title="Align left" active={s.left} disabled={disabled} onClick={() => chain().setTextAlign("left").run()} />
                <RibbonButton icon="text-center" title="Center" active={s.center} disabled={disabled} onClick={() => chain().setTextAlign("center").run()} testId="btn-center" />
                <RibbonButton icon="text-right" title="Align right" active={s.right} disabled={disabled} onClick={() => chain().setTextAlign("right").run()} />
                <RibbonButton icon="justify" title="Justify" active={s.justify} disabled={disabled} onClick={() => chain().setTextAlign("justify").run()} />
                <RibbonButton icon="paragraph" title="Paragraph formatting" disabled={disabled} onClick={() => actions.openDialog("paragraph")} />
              </div>
            </div>
          </RibbonGroup>
          <RibbonGroup title="Styles">
            <div className="style-gallery">
              {["Normal", "Heading 1", "Heading 2", "Heading 3", "Heading 4", "Quote", "Code"].map((name) => (
                <button key={name} className={`style-chip ${styleName === name ? "active" : ""} style-${name.replace(" ", "").toLowerCase()}`}
                  disabled={disabled} onMouseDown={(e) => e.preventDefault()} onClick={() => setStyle(name)}>{name}</button>
              ))}
            </div>
          </RibbonGroup>
          <RibbonGroup title="Editing">
            <RibbonButton icon="search" title="Find and replace (Ctrl+F)" label="Find" large onClick={() => actions.openDialog("find")} />
          </RibbonGroup>
          <RibbonGroup title="Voice">
            <RibbonButton icon={voice.dictating ? "mic-fill" : "mic"} label="Dictate" large title={voice.dictationTitle}
              active={voice.dictating} disabled={disabled || !voice.dictationAvailable} onClick={voice.onDictate} testId="btn-dictate" />
            <RibbonButton icon={voice.reading ? "stop-circle" : "volume-up"} label={voice.reading ? "Stop" : "Read Aloud"} large
              title={voice.readAloudAvailable ? "Read aloud from the cursor or the selection (Ctrl+Alt+Space)" : "Read aloud is not supported by this browser"}
              active={voice.reading} disabled={!voice.readAloudAvailable} onClick={voice.onReadAloud} testId="btn-read-aloud" />
          </RibbonGroup>
        </>)}

        {tab === "Insert" && (<>
          <RibbonGroup title="Pages">
            <RibbonButton icon="file-break" title="Page break (Ctrl+Enter)" label="Page Break" large disabled={disabled}
              onClick={() => chain().setPageBreak().run()} testId="btn-page-break" />
          </RibbonGroup>
          <RibbonGroup title="Tables">
            <TablePicker disabled={disabled} onPick={(rows, cols) => chain().insertTable({ rows, cols, withHeaderRow: true }).run()} />
            {s.inTable && (
              <div className="ribbon-stack">
                <div className="d-flex gap-1">
                  <RibbonButton icon="arrow-bar-up" title="Insert row above" onClick={() => chain().addRowBefore().run()} />
                  <RibbonButton icon="arrow-bar-down" title="Insert row below" onClick={() => chain().addRowAfter().run()} />
                  <RibbonButton icon="arrow-bar-left" title="Insert column left" onClick={() => chain().addColumnBefore().run()} />
                  <RibbonButton icon="arrow-bar-right" title="Insert column right" onClick={() => chain().addColumnAfter().run()} />
                </div>
                <div className="d-flex gap-1">
                  <RibbonButton icon="dash-square" title="Delete row" onClick={() => chain().deleteRow().run()} />
                  <RibbonButton icon="layout-split" title="Delete column" onClick={() => chain().deleteColumn().run()} />
                  <RibbonButton icon="union" title="Merge or split cells" onClick={() => chain().mergeOrSplit().run()} />
                  <RibbonButton icon="table" title="Toggle header row" onClick={() => chain().toggleHeaderRow().run()} />
                  <RibbonButton icon="trash" title="Delete table" onClick={() => chain().deleteTable().run()} />
                </div>
              </div>
            )}
          </RibbonGroup>
          <RibbonGroup title="Illustrations">
            <RibbonButton icon="image" title="Insert picture from this computer" label="Pictures" large disabled={disabled}
              onClick={() => fileInput.current?.click()} testId="btn-image" />
            <input ref={fileInput} type="file" accept="image/png,image/jpeg,image/gif,image/webp,image/bmp" hidden
              onChange={(e) => { const f = e.target.files?.[0]; if (f) actions.insertImageFile(f); e.target.value = ""; }} />
            {s.image && <RibbonButton icon="aspect-ratio" title="Picture size" label="Size" large onClick={() => actions.openDialog("imageProps")} />}
          </RibbonGroup>
          <RibbonGroup title="Links">
            <RibbonButton icon="link-45deg" title="Hyperlink (Ctrl+K)" label="Link" large active={s.link} disabled={disabled}
              onClick={() => actions.openDialog("link")} testId="btn-link" />
          </RibbonGroup>
          <RibbonGroup title="Comments">
            <RibbonButton icon="chat-left-text" title="New comment on the selected text (Ctrl+Alt+M)" label="Comment" large
              onClick={actions.newComment} />
          </RibbonGroup>
          <RibbonGroup title="Header & Footer">
            <RibbonButton icon="layout-text-window" title="Edit header" label="Header" large disabled={disabled} onClick={() => actions.openDialog("header")} testId="btn-header" />
            <RibbonButton icon="layout-text-window-reverse" title="Edit footer" label="Footer" large disabled={disabled} onClick={() => actions.openDialog("footer")} testId="btn-footer" />
            <RibbonButton icon="123" title="Page numbers" label="Page Number" large disabled={disabled} onClick={() => actions.openDialog("pageNumbers")} testId="btn-page-number" />
          </RibbonGroup>
          <RibbonGroup title="Symbols">
            <Dropdown title="Insert symbol" buttonClass="ribbon-btn ribbon-btn-lg" disabled={disabled}
              label={<><i className="bi bi-omega" /><span className="ribbon-btn-label">Symbol</span></>}>
              {(close) => (
                <div className="symbol-grid p-2">
                  {SYMBOLS.map((sym) => (
                    <button key={sym} className="btn btn-sm btn-light" title={`Insert ${sym}`} onMouseDown={(e) => e.preventDefault()}
                      onClick={() => { chain().insertContent(sym).run(); close(); }}>{sym}</button>
                  ))}
                </div>
              )}
            </Dropdown>
            <RibbonButton icon="hr" title="Horizontal line" label="Line" large disabled={disabled} onClick={() => chain().setHorizontalRule().run()} />
          </RibbonGroup>
        </>)}

        {tab === "Layout" && (<>
          <RibbonGroup title="Page Setup">
            <Dropdown title="Margins" buttonClass="ribbon-btn ribbon-btn-lg" disabled={disabled}
              label={<><i className="bi bi-border-outer" /><span className="ribbon-btn-label">Margins</span></>}>
              {(close) => (<>
                {Object.entries(MARGIN_PRESETS).map(([name, m]) => (
                  <button key={name} className="dropdown-item" onClick={() => { setLayout({ margins: m }); close(); }}>
                    <strong>{name}</strong><div className="small text-body-secondary">Top {m.top} mm · Left {m.left} mm</div>
                  </button>
                ))}
                <hr className="dropdown-divider" />
                <button className="dropdown-item" onClick={() => { close(); actions.openDialog("margins"); }}>Custom margins…</button>
              </>)}
            </Dropdown>
            <Dropdown title="Orientation" buttonClass="ribbon-btn ribbon-btn-lg" disabled={disabled}
              label={<><i className={`bi bi-${layout.orientation === "portrait" ? "file-earmark" : "file-earmark-richtext"}`} /><span className="ribbon-btn-label">Orientation</span></>}>
              {(close) => (<>
                {(["portrait", "landscape"] as const).map((o) => (
                  <button key={o} className={`dropdown-item ${layout.orientation === o ? "active" : ""}`} onClick={() => { setLayout({ orientation: o }); close(); }}>
                    {o === "portrait" ? "Portrait" : "Landscape"}</button>
                ))}
              </>)}
            </Dropdown>
            <Dropdown title="Page size" buttonClass="ribbon-btn ribbon-btn-lg" disabled={disabled}
              label={<><i className="bi bi-file-ruled" /><span className="ribbon-btn-label">Size</span></>}>
              {(close) => (<>
                {(Object.keys(PAGE_SIZES) as Layout["pageSize"][]).map((size) => (
                  <button key={size} className={`dropdown-item ${layout.pageSize === size ? "active" : ""}`} onClick={() => { setLayout({ pageSize: size }); close(); }}>
                    <strong>{size}</strong> <span className="small text-body-secondary">{PAGE_SIZES[size][0]} × {PAGE_SIZES[size][1]} mm</span>
                  </button>
                ))}
              </>)}
            </Dropdown>
            <Dropdown title="Columns" buttonClass="ribbon-btn ribbon-btn-lg" disabled={disabled}
              label={<><i className="bi bi-layout-three-columns" /><span className="ribbon-btn-label">Columns</span></>}>
              {(close) => (<>
                {[1, 2, 3].map((n) => (
                  <button key={n} className={`dropdown-item ${layout.columns === n ? "active" : ""}`} onClick={() => { setLayout({ columns: n }); close(); }}>
                    {["One", "Two", "Three"][n - 1]}</button>
                ))}
              </>)}
            </Dropdown>
            <RibbonButton icon="file-break" title="Insert page break" label="Breaks" large disabled={disabled} onClick={() => chain().setPageBreak().run()} />
          </RibbonGroup>
          <RibbonGroup title="Paragraph Spacing">
            <div className="d-flex flex-column gap-1 small">
              <label className="d-flex align-items-center gap-1">Before
                <select className="form-select form-select-sm ribbon-select" style={{ width: 80 }} disabled={disabled}
                  onChange={(e) => chain().setParagraphSpacing(e.target.value === "" ? null : Number(e.target.value), (editor.getAttributes("paragraph").spacingAfter as number | null) ?? null).run()}
                  value={String(editor.getAttributes("paragraph").spacingBefore ?? "")}>
                  <option value="">Auto</option>{[0, 3, 6, 12, 18, 24].map((n) => <option key={n} value={n}>{n} pt</option>)}
                </select></label>
              <label className="d-flex align-items-center gap-1">After&nbsp;&nbsp;
                <select className="form-select form-select-sm ribbon-select" style={{ width: 80 }} disabled={disabled}
                  onChange={(e) => chain().setParagraphSpacing((editor.getAttributes("paragraph").spacingBefore as number | null) ?? null, e.target.value === "" ? null : Number(e.target.value)).run()}
                  value={String(editor.getAttributes("paragraph").spacingAfter ?? "")}>
                  <option value="">Auto</option>{[0, 3, 6, 8, 12, 18, 24].map((n) => <option key={n} value={n}>{n} pt</option>)}
                </select></label>
            </div>
          </RibbonGroup>
          <RibbonGroup title="Line Spacing">
            <div className="d-flex gap-1 flex-wrap" style={{ maxWidth: 160 }}>
              {LINE_SPACINGS.map((v) => (
                <button key={v} className={`btn btn-sm ${s.lineHeight === v ? "btn-primary" : "btn-light"}`} disabled={disabled}
                  onMouseDown={(e) => e.preventDefault()} onClick={() => chain().setLineHeight(v).run()}>{v}</button>
              ))}
            </div>
          </RibbonGroup>
          <RibbonGroup title="View">
            <RibbonButton large icon="file-earmark-text" label="Print layout" title="Print layout: separate pages as they will print"
              active={viewMode === "page"} onClick={() => onViewMode("page")} testId="view-page" />
            <RibbonButton large icon="text-paragraph" label="Normal" title="Normal: one continuous document without page breaks"
              active={viewMode === "normal"} onClick={() => onViewMode("normal")} testId="view-normal" />
          </RibbonGroup>
        </>)}

        {tab === "Review" && (<>
          <RibbonGroup title="Proofing">
            <RibbonButton icon="spellcheck" title="Check spelling" label="Spelling" large onClick={() => actions.checkDocument("spelling")} testId="btn-spelling" />
            <RibbonButton icon="check2-square" title="Check grammar" label="Grammar" large onClick={() => actions.checkDocument("grammar")} />
            <RibbonButton icon="123" title="Word count" label="Word Count" large onClick={() => actions.openDialog("wordCount")} testId="btn-word-count" />
            <RibbonButton icon="speedometer2" title="Writing score, readability and vocabulary" label="Performance" large
              onClick={() => actions.openDialog("performance")} testId="btn-performance" />
          </RibbonGroup>
          <RibbonGroup title="Speech">
            <RibbonButton icon={voice.reading ? "stop-circle" : "volume-up"} label={voice.reading ? "Stop" : "Read Aloud"} large
              title="Read aloud from the cursor or the selection (Ctrl+Alt+Space)" active={voice.reading}
              disabled={!voice.readAloudAvailable} onClick={voice.onReadAloud} />
            <RibbonButton icon={voice.dictating ? "mic-fill" : "mic"} label="Dictate" large title={voice.dictationTitle}
              active={voice.dictating} disabled={disabled || !voice.dictationAvailable} onClick={voice.onDictate} />
          </RibbonGroup>
          <RibbonGroup title="Comments">
            <RibbonButton icon="chat-left-text" title="New comment on the selected text (Ctrl+Alt+M)" label="New Comment" large
              onClick={actions.newComment} testId="btn-new-comment" />
            <RibbonButton icon="chat-square-dots" title="Show or hide the comments pane" label="Show Comments" large
              active={commentsOpen} onClick={actions.toggleComments} testId="btn-show-comments" />
          </RibbonGroup>
          <RibbonGroup title="AI">
            <RibbonButton icon="magic" title="Turn all writing suggestions into tracked changes for review" label="AI Suggestions" large
              disabled={disabled} onClick={actions.suggestAllAsTrackedChanges} testId="btn-ai-suggestions" />
          </RibbonGroup>
          <RibbonGroup title="Changes">
            <RibbonButton icon="check-circle" title="Accept change at cursor" label="Accept" large disabled={disabled} onClick={() => chain().acceptChange().run()} />
            <RibbonButton icon="x-circle" title="Reject change at cursor" label="Reject" large disabled={disabled} onClick={() => chain().rejectChange().run()} />
            <div className="ribbon-stack">
              <RibbonButton icon="check-all" title="Accept all changes" label="Accept All" disabled={disabled} onClick={() => chain().acceptAllChanges().run()} testId="btn-accept-all" />
              <RibbonButton icon="x-lg" title="Reject all changes" label="Reject All" disabled={disabled} onClick={() => chain().rejectAllChanges().run()} />
            </div>
          </RibbonGroup>
          <RibbonGroup title="History">
            <RibbonButton icon="clock-history" title="Version history" label="Versions" large onClick={() => actions.openDialog("versions")} />
            <RibbonButton icon="people" title="Share document" label="Share" large onClick={() => actions.openDialog("share")} />
          </RibbonGroup>
        </>)}

        {tab === "AI Assistant" && (<>
          <RibbonGroup title="Write">
            <RibbonButton icon="stars" title="Improve writing" label="Improve" large disabled={disabled} onClick={() => actions.runAI("improve")} testId="ai-improve" />
            <RibbonButton icon="arrow-repeat" title="Rewrite sentence" label="Rewrite" large disabled={disabled} onClick={() => actions.runAI("rewrite")} />
            <RibbonButton icon="briefcase" title="Make professional" label="Professional" large disabled={disabled} onClick={() => actions.runAI("professional")} />
            <RibbonButton icon="text-paragraph" title="Simplify sentence" label="Simplify" large disabled={disabled} onClick={() => actions.runAI("simplify")} />
            <RibbonButton icon="arrows-angle-expand" title={llmAvailable ? "Expand sentence" : "Expand needs a local LLM (see Settings)"} label="Expand" large disabled={disabled} onClick={() => actions.runAI("expand")} />
          </RibbonGroup>
          <RibbonGroup title="Transform">
            <RibbonButton icon="card-text" title="Summarize" label="Summarize" large onClick={() => actions.runAI("summarize")} />
            <Dropdown title="Change tone" buttonClass="ribbon-btn ribbon-btn-lg" disabled={disabled}
              label={<><i className="bi bi-sliders" /><span className="ribbon-btn-label">Tone</span></>}>
              {(close) => TONES.map((t) => (
                <button key={t} className="dropdown-item text-capitalize" onClick={() => { close(); actions.runAI("change_tone", { tone: t }); }}>{t}</button>
              ))}
            </Dropdown>
            <RibbonButton icon="spellcheck" title="Correct grammar" label="Correct" large disabled={disabled} onClick={() => actions.runAI("correct_grammar")} />
            <Dropdown title="Translate" buttonClass="ribbon-btn ribbon-btn-lg" menuClass="dropdown-scroll"
              label={<><i className="bi bi-translate" /><span className="ribbon-btn-label">Translate</span></>}>
              {(close) => languages.map((l) => (
                <button key={l} className="dropdown-item" onClick={() => { close(); actions.runAI("translate", { language: l }); }}>{l}</button>
              ))}
            </Dropdown>
          </RibbonGroup>
          <RibbonGroup title="Generate">
            <RibbonButton icon="pencil" title="Continue writing" label="Continue" large disabled={disabled} onClick={() => actions.runAI("continue")} />
            <RibbonButton icon="question-circle" title="Explain selected text" label="Explain" large onClick={() => actions.runAI("explain")} />
          </RibbonGroup>
          {!llmAvailable && (
            <div className="ribbon-note small text-body-secondary align-self-center px-2">
              <i className="bi bi-info-circle me-1" />Running on built-in offline engines. Expand, Explain and Translate need a local LLM, which an administrator can configure in Settings.
            </div>
          )}
        </>)}
      </div>
    </div>
  );
}

function TablePicker({ onPick, disabled }: { onPick: (rows: number, cols: number) => void; disabled?: boolean }) {
  const [hover, setHover] = useState<[number, number]>([0, 0]);
  return (
    <Dropdown title="Insert table" buttonClass="ribbon-btn ribbon-btn-lg" disabled={disabled} testId="btn-table"
      label={<><i className="bi bi-table" /><span className="ribbon-btn-label">Table</span></>}>
      {(close) => (
        <div className="p-2">
          <div className="small mb-1">{hover[0] ? `${hover[0]} × ${hover[1]} table` : "Insert table"}</div>
          <div className="table-picker" onMouseLeave={() => setHover([0, 0])}>
            {Array.from({ length: 8 }).map((_, r) => Array.from({ length: 10 }).map((__, c) => (
              <button key={`${r}-${c}`} className={`tp-cell ${r < hover[0] && c < hover[1] ? "on" : ""}`} aria-label={`${r + 1} by ${c + 1}`}
                onMouseEnter={() => setHover([r + 1, c + 1])} onMouseDown={(e) => e.preventDefault()}
                onClick={() => { onPick(r + 1, c + 1); close(); }} data-testid={`tp-${r + 1}-${c + 1}`} />
            )))}
          </div>
        </div>
      )}
    </Dropdown>
  );
}
