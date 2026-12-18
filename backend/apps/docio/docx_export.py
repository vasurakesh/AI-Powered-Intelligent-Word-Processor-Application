"""Editor HTML -> DOCX generation with python-docx.

Supports headings, paragraphs (alignment, indentation, spacing, line height),
inline formatting (bold, italic, underline, strike, colour, highlight, font
family/size, sub/superscript), nested bulleted / numbered lists with correct
restarts, tables (colspan/rowspan, shading, header rows), images, hyperlinks,
page breaks, blockquotes, code blocks, tracked insertions/deletions, headers,
footers, page number fields, page size, orientation, margins and columns.
"""
from __future__ import annotations

import base64
import copy
import io
import re
from datetime import datetime, timezone
from typing import Callable

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_COLOR_INDEX
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Emu, Mm, Pt, RGBColor
from lxml import html as lxml_html

from .docx_import import PAGE_SIZES_MM

ImageResolver = Callable[[str], "bytes | None"]

ALIGN = {"left": WD_ALIGN_PARAGRAPH.LEFT, "center": WD_ALIGN_PARAGRAPH.CENTER, "right": WD_ALIGN_PARAGRAPH.RIGHT,
         "justify": WD_ALIGN_PARAGRAPH.JUSTIFY}
HIGHLIGHT_MAP = {
    "#ffff00": WD_COLOR_INDEX.YELLOW, "#00ff00": WD_COLOR_INDEX.BRIGHT_GREEN, "#00ffff": WD_COLOR_INDEX.TURQUOISE,
    "#ff00ff": WD_COLOR_INDEX.PINK, "#0000ff": WD_COLOR_INDEX.BLUE, "#ff0000": WD_COLOR_INDEX.RED,
    "#000080": WD_COLOR_INDEX.DARK_BLUE, "#008080": WD_COLOR_INDEX.TEAL, "#008000": WD_COLOR_INDEX.GREEN,
    "#800080": WD_COLOR_INDEX.VIOLET, "#800000": WD_COLOR_INDEX.DARK_RED, "#808000": WD_COLOR_INDEX.DARK_YELLOW,
    "#808080": WD_COLOR_INDEX.GRAY_50, "#c0c0c0": WD_COLOR_INDEX.GRAY_25, "#000000": WD_COLOR_INDEX.BLACK,
}
NAMED_COLORS = {"red": "ff0000", "blue": "0000ff", "green": "008000", "black": "000000", "white": "ffffff",
                "yellow": "ffff00", "orange": "ffa500", "purple": "800080", "gray": "808080", "grey": "808080"}
BLOCK_TAGS = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "table", "blockquote", "pre", "hr", "div", "figure", "img"}
PX_TO_EMU = 9525


def parse_style(value: str | None) -> dict[str, str]:
    result = {}
    for decl in (value or "").split(";"):
        if ":" in decl:
            k, v = decl.split(":", 1)
            result[k.strip().lower()] = v.strip()
    return result


def parse_color(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip().lower()
    if value.startswith("#"):
        hexv = value[1:]
        if len(hexv) == 3:
            hexv = "".join(c * 2 for c in hexv)
        return hexv if re.fullmatch(r"[0-9a-f]{6}", hexv) else None
    m = re.match(r"rgba?\((\d+),\s*(\d+),\s*(\d+)", value)
    if m:
        return "".join(f"{int(x):02x}" for x in m.groups())
    return NAMED_COLORS.get(value)


def parse_length_pt(value: str | None) -> float | None:
    if not value:
        return None
    m = re.match(r"(-?[\d.]+)\s*(pt|px|em|rem|mm|cm|in)?", value.strip())
    if not m:
        return None
    num = float(m.group(1))
    unit = m.group(2) or "px"
    return {"pt": num, "px": num * 0.75, "em": num * 11, "rem": num * 11, "mm": num * 2.835, "cm": num * 28.35,
            "in": num * 72}[unit]


class Fmt:
    """Inline formatting state."""

    __slots__ = ("bold", "italic", "underline", "strike", "color", "highlight", "font", "size", "sup", "sub", "code",
                 "link", "track", "comments")

    def __init__(self):
        self.bold = self.italic = self.underline = self.strike = self.sup = self.sub = self.code = False
        self.color = self.highlight = self.font = self.link = None
        self.size = None
        self.track = None  # ("ins"|"del", author, date)
        self.comments = ()  # ids of the review comments this text is anchored to

    def copy(self):
        new = Fmt()
        for slot in self.__slots__:
            setattr(new, slot, getattr(self, slot))
        return new


class DocxExporter:
    def __init__(self, html: str, layout: dict | None, title: str = "", author: str = "",
                 resolve_image: ImageResolver | None = None, comments: dict | None = None):
        self.html = html or "<p></p>"
        # Open review comments keyed by thread id: {"author", "body", "created_at", "replies": [...]}
        self.comments = comments or {}
        self._comment_runs: dict[str, list] = {}
        self.layout = layout or {}
        self.title = title
        self.author = author or "Word Processor"
        self.resolve_image = resolve_image or (lambda src: None)
        self.doc = Document()
        self._abstract_bullet = None
        self._abstract_decimal = None
        self._rev_id = 1000

    # ----------------------------------------------------------- numbering
    def _numbering_el(self):
        return self.doc.part.numbering_part.element

    def _make_abstract(self, ordered: bool) -> int:
        numbering = self._numbering_el()
        existing = [int(a.get(qn("w:abstractNumId"))) for a in numbering.findall(qn("w:abstractNum"))]
        aid = (max(existing) + 1) if existing else 0
        absn = OxmlElement("w:abstractNum")
        absn.set(qn("w:abstractNumId"), str(aid))
        mlt = OxmlElement("w:multiLevelType")
        mlt.set(qn("w:val"), "hybridMultilevel")
        absn.append(mlt)
        bullets = ["•", "◦", "▪"]
        formats = ["decimal", "lowerLetter", "lowerRoman"]
        for lvl in range(9):
            lvl_el = OxmlElement("w:lvl")
            lvl_el.set(qn("w:ilvl"), str(lvl))
            start = OxmlElement("w:start")
            start.set(qn("w:val"), "1")
            lvl_el.append(start)
            fmt = OxmlElement("w:numFmt")
            fmt.set(qn("w:val"), formats[lvl % 3] if ordered else "bullet")
            lvl_el.append(fmt)
            text = OxmlElement("w:lvlText")
            text.set(qn("w:val"), f"%{lvl + 1}." if ordered else bullets[lvl % 3])
            lvl_el.append(text)
            jc = OxmlElement("w:lvlJc")
            jc.set(qn("w:val"), "left")
            lvl_el.append(jc)
            ppr = OxmlElement("w:pPr")
            ind = OxmlElement("w:ind")
            ind.set(qn("w:left"), str(720 * (lvl + 1)))
            ind.set(qn("w:hanging"), "360")
            ppr.append(ind)
            lvl_el.append(ppr)
            if not ordered:
                rpr = OxmlElement("w:rPr")
                fonts = OxmlElement("w:rFonts")
                fonts.set(qn("w:ascii"), "Calibri")
                fonts.set(qn("w:hAnsi"), "Calibri")
                rpr.append(fonts)
                lvl_el.append(rpr)
            absn.append(lvl_el)
        # abstractNum elements must precede num elements
        first_num = numbering.find(qn("w:num"))
        if first_num is not None:
            first_num.addprevious(absn)
        else:
            numbering.append(absn)
        return aid

    def _new_num(self, ordered: bool, start: int = 1, level: int = 0) -> int:
        if ordered and self._abstract_decimal is None:
            self._abstract_decimal = self._make_abstract(True)
        if not ordered and self._abstract_bullet is None:
            self._abstract_bullet = self._make_abstract(False)
        numbering = self._numbering_el()
        existing = [int(n.get(qn("w:numId"))) for n in numbering.findall(qn("w:num"))]
        nid = (max(existing) + 1) if existing else 1
        num = OxmlElement("w:num")
        num.set(qn("w:numId"), str(nid))
        aref = OxmlElement("w:abstractNumId")
        aref.set(qn("w:val"), str(self._abstract_decimal if ordered else self._abstract_bullet))
        num.append(aref)
        if ordered:
            ov = OxmlElement("w:lvlOverride")
            ov.set(qn("w:ilvl"), str(level))
            so = OxmlElement("w:startOverride")
            so.set(qn("w:val"), str(start))
            ov.append(so)
            num.append(ov)
        numbering.append(num)
        return nid

    @staticmethod
    def _apply_numbering(paragraph, num_id: int, level: int):
        ppr = paragraph._p.get_or_add_pPr()
        numpr = OxmlElement("w:numPr")
        ilvl = OxmlElement("w:ilvl")
        ilvl.set(qn("w:val"), str(level))
        nid = OxmlElement("w:numId")
        nid.set(qn("w:val"), str(num_id))
        numpr.append(ilvl)
        numpr.append(nid)
        ppr.append(numpr)

    # ---------------------------------------------------------------- setup
    def _setup_document(self):
        lay = self.layout
        section = self.doc.sections[0]
        w, h = PAGE_SIZES_MM.get(lay.get("pageSize", "A4"), PAGE_SIZES_MM["A4"])
        if lay.get("orientation") == "landscape":
            section.orientation = WD_ORIENT.LANDSCAPE
            w, h = h, w
        section.page_width, section.page_height = Mm(w), Mm(h)
        margins = lay.get("margins") or {}
        section.top_margin = Mm(float(margins.get("top", 25.4)))
        section.bottom_margin = Mm(float(margins.get("bottom", 25.4)))
        section.left_margin = Mm(float(margins.get("left", 25.4)))
        section.right_margin = Mm(float(margins.get("right", 25.4)))
        section.header_distance = Mm(12.7)
        section.footer_distance = Mm(12.7)
        cols = int(lay.get("columns") or 1)
        if cols > 1:
            cols_el = section._sectPr.find(qn("w:cols"))
            if cols_el is None:
                cols_el = OxmlElement("w:cols")
                section._sectPr.append(cols_el)
            cols_el.set(qn("w:num"), str(cols))
            cols_el.set(qn("w:space"), "720")
        font = lay.get("defaultFont") or {}
        normal = self.doc.styles["Normal"]
        normal.font.name = font.get("family") or "Calibri"
        normal.font.size = Pt(float(font.get("size") or 11))
        rpr = normal.element.get_or_add_rPr()
        rfonts = rpr.find(qn("w:rFonts"))
        if rfonts is not None:
            rfonts.set(qn("w:eastAsia"), normal.font.name)
        normal.paragraph_format.space_after = Pt(8)
        normal.paragraph_format.line_spacing = 1.08
        props = self.doc.core_properties
        props.title = self.title[:255]
        props.author = self.author[:255]
        props.last_modified_by = self.author[:255]
        props.created = datetime.now(timezone.utc).replace(tzinfo=None)
        props.modified = props.created

    def _header_footer(self):
        lay = self.layout
        section = self.doc.sections[0]
        pn = lay.get("pageNumbers") or {}
        for kind in ("header", "footer"):
            content = (lay.get(kind) or "").strip()
            add_numbers = pn.get("enabled") and pn.get("position", "footer") == kind
            if not content and not add_numbers:
                continue
            hf = getattr(section, kind)
            hf.is_linked_to_previous = False
            container = hf
            # Remove the default empty paragraph
            for p in list(hf.paragraphs):
                p._p.getparent().remove(p._p)
            if content:
                self._render_blocks(lxml_html.fragment_fromstring(content, create_parent="div"), container)
            if add_numbers:
                p = container.add_paragraph()
                p.alignment = ALIGN.get(pn.get("alignment", "center"), WD_ALIGN_PARAGRAPH.CENTER)
                self._add_text_with_fields(p, pn.get("format") or "Page {PAGE} of {PAGES}", Fmt())

    # ------------------------------------------------------------- export
    def export(self) -> bytes:
        self._setup_document()
        # Remove the default empty paragraph from the template body.
        body = self.doc.element.body
        for p in body.findall(qn("w:p")):
            body.remove(p)
        root = lxml_html.fragment_fromstring(self.html, create_parent="div")
        self._render_blocks(root, self.doc)
        if not body.findall(qn("w:p")) and not body.findall(qn("w:tbl")):
            self.doc.add_paragraph()
        self._add_comments()
        self._header_footer()
        out = io.BytesIO()
        self.doc.save(out)
        return out.getvalue()

    # ------------------------------------------------------------- comments
    def _note_run(self, run, fmt: Fmt):
        for comment_id in fmt.comments:
            self._comment_runs.setdefault(comment_id, []).append(run)

    def _add_comments(self):
        """Turn the anchored review comments into Word comments (replies become extra paragraphs)."""
        for comment_id, runs in self._comment_runs.items():
            thread = self.comments.get(comment_id)
            if not thread or not runs:
                continue
            author = thread.get("author") or self.author
            initials = "".join(part[0] for part in author.split()[:3]).upper() or None
            try:
                comment = self.doc.add_comment([runs[0], runs[-1]], text=thread.get("body", ""), author=author,
                                               initials=initials)
                for reply in thread.get("replies", []):
                    para = comment.add_paragraph()
                    para.add_run(f"{reply.get('author') or 'Reply'}: ").bold = True
                    para.add_run(reply.get("body", ""))
            except Exception:  # never let a comment break the export
                continue

    # -------------------------------------------------------------- blocks
    def _render_blocks(self, parent_el, container, list_ctx=None):
        """Render children of parent_el into container (Document, _Cell, header/footer)."""
        pending_inline = []

        def flush_inline():
            if pending_inline:
                p = container.add_paragraph()
                for node, tail_only in pending_inline:
                    if tail_only:
                        self._add_text(p, node, Fmt())
                    else:
                        self._render_inline(node, p, Fmt())
                pending_inline.clear()

        if parent_el.text and parent_el.text.strip():
            pending_inline.append((parent_el.text, True))
        for child in parent_el:
            if not isinstance(child.tag, str):
                continue
            tag = child.tag.lower()
            if tag in BLOCK_TAGS:
                flush_inline()
                self._render_block(child, container, list_ctx)
            else:
                pending_inline.append((child, False))
            if child.tail and child.tail.strip():
                pending_inline.append((child.tail, True))
        flush_inline()

    def _render_block(self, el, container, list_ctx=None):
        tag = el.tag.lower()
        if tag in {"p", "h1", "h2", "h3", "h4", "h5", "h6"}:
            p = container.add_paragraph()
            if tag.startswith("h"):
                try:
                    p.style = self.doc.styles[f"Heading {tag[1]}"]
                except KeyError:
                    pass
            self._paragraph_format(p, el)
            self._render_inline_children(el, p, Fmt())
            return p
        if tag in {"ul", "ol"}:
            level = (list_ctx or {}).get("level", -1) + 1
            ordered = tag == "ol" or el.get("data-type") == "orderedList"
            try:
                start = int(el.get("start") or 1)
            except ValueError:
                start = 1
            num_id = self._new_num(ordered, start, min(level, 8))
            for li in el:
                if not isinstance(li.tag, str) or li.tag.lower() != "li":
                    continue
                self._render_list_item(li, container, num_id, min(level, 8))
            return None
        if tag == "table":
            self._render_table(el, container)
            return None
        if tag == "blockquote":
            for child in el:
                if isinstance(child.tag, str):
                    p = self._render_block(child, container, list_ctx)
                    if p is not None:
                        try:
                            p.style = self.doc.styles["Quote"]
                        except KeyError:
                            p.paragraph_format.left_indent = Pt(36)
            if el.text and el.text.strip():
                p = container.add_paragraph(el.text.strip())
                p.paragraph_format.left_indent = Pt(36)
            return None
        if tag == "pre":
            text = el.text_content()
            for line in text.split("\n"):
                p = container.add_paragraph()
                p.paragraph_format.space_after = Pt(0)
                run = p.add_run(line)
                run.font.name = "Courier New"
                run.font.size = Pt(10)
            return None
        if tag == "hr":
            p = container.add_paragraph()
            ppr = p._p.get_or_add_pPr()
            pbdr = OxmlElement("w:pBdr")
            bottom = OxmlElement("w:bottom")
            for k, v in (("w:val", "single"), ("w:sz", "6"), ("w:space", "1"), ("w:color", "auto")):
                bottom.set(qn(k), v)
            pbdr.append(bottom)
            ppr.append(pbdr)
            return p
        if tag == "div":
            if el.get("data-type") == "page-break" or el.get("data-page-break"):
                if hasattr(container, "add_page_break"):
                    container.add_page_break()
                else:
                    p = container.add_paragraph()
                    p.add_run().add_break(WD_BREAK.PAGE)
                return None
            self._render_blocks(el, container, list_ctx)
            return None
        if tag == "figure":
            self._render_blocks(el, container, list_ctx)
            return None
        if tag == "img":
            p = container.add_paragraph()
            self._add_image(p, el)
            return p
        return None

    def _render_list_item(self, li, container, num_id, level):
        paragraph_made = False
        p = None
        inline_nodes = []
        if li.text and li.text.strip():
            inline_nodes.append((li.text, True))
        for child in li:
            if not isinstance(child.tag, str):
                continue
            ctag = child.tag.lower()
            if ctag in {"ul", "ol"}:
                if inline_nodes and not paragraph_made:
                    p = container.add_paragraph()
                    self._apply_numbering(p, num_id, level)
                    for node, is_text in inline_nodes:
                        self._add_text(p, node, Fmt()) if is_text else self._render_inline(node, p, Fmt())
                    inline_nodes = []
                    paragraph_made = True
                self._render_block(child, container, {"level": level})
            elif ctag in {"p", "h1", "h2", "h3", "h4", "h5", "h6"}:
                p = container.add_paragraph()
                if not paragraph_made:
                    self._apply_numbering(p, num_id, level)
                    paragraph_made = True
                else:
                    p.paragraph_format.left_indent = Pt(36 * (level + 1))
                self._paragraph_format(p, child, in_list=True)
                self._render_inline_children(child, p, Fmt())
            elif ctag in BLOCK_TAGS:
                self._render_block(child, container, {"level": level})
            else:
                inline_nodes.append((child, False))
            if child.tail and child.tail.strip():
                inline_nodes.append((child.tail, True))
        if inline_nodes or not paragraph_made:
            p = container.add_paragraph()
            if not paragraph_made:
                self._apply_numbering(p, num_id, level)
            for node, is_text in inline_nodes:
                self._add_text(p, node, Fmt()) if is_text else self._render_inline(node, p, Fmt())

    def _paragraph_format(self, p, el, in_list=False):
        style = parse_style(el.get("style"))
        align = style.get("text-align") or el.get("data-text-align")
        if align in ALIGN:
            p.alignment = ALIGN[align]
        fmt = p.paragraph_format
        if not in_list:
            ml = parse_length_pt(style.get("margin-left"))
            if ml:
                fmt.left_indent = Pt(ml)
            indent = el.get("data-indent")
            if indent and indent.isdigit() and int(indent) > 0:
                fmt.left_indent = Pt(36 * int(indent))
        ti = parse_length_pt(style.get("text-indent"))
        if ti:
            fmt.first_line_indent = Pt(ti)
        mt = parse_length_pt(style.get("margin-top"))
        if mt is not None:
            fmt.space_before = Pt(mt)
        mb = parse_length_pt(style.get("margin-bottom"))
        if mb is not None:
            fmt.space_after = Pt(mb)
        lh = style.get("line-height") or el.get("data-line-height")
        if lh:
            try:
                fmt.line_spacing = float(lh)
            except ValueError:
                pt = parse_length_pt(lh)
                if pt:
                    fmt.line_spacing = Pt(pt)
        bg = parse_color(style.get("background-color"))
        if bg:
            ppr = p._p.get_or_add_pPr()
            shd = OxmlElement("w:shd")
            shd.set(qn("w:val"), "clear")
            shd.set(qn("w:color"), "auto")
            shd.set(qn("w:fill"), bg.upper())
            ppr.append(shd)

    # --------------------------------------------------------------- tables
    def _render_table(self, table_el, container):
        rows = [tr for tr in table_el.iter("tr")]
        if not rows:
            return
        # Build an occupancy grid to place cells respecting colspan / rowspan.
        occupied: dict[tuple[int, int], bool] = {}
        placements = []
        max_cols = 0
        for r, tr in enumerate(rows):
            c = 0
            for cell in tr:
                if not isinstance(cell.tag, str) or cell.tag.lower() not in {"td", "th"}:
                    continue
                while occupied.get((r, c)):
                    c += 1
                cs = max(1, int(cell.get("colspan") or 1))
                rs = max(1, int(cell.get("rowspan") or 1))
                for dr in range(rs):
                    for dc in range(cs):
                        occupied[(r + dr, c + dc)] = True
                placements.append((r, c, rs, cs, cell))
                c += cs
                max_cols = max(max_cols, c)
        n_rows = max(len(rows), max((r + rs for r, _, rs, _, _ in placements), default=0))
        table = container.add_table(rows=n_rows, cols=max(max_cols, 1))
        try:
            table.style = self.doc.styles["Table Grid"]
        except KeyError:
            pass
        table.alignment = WD_TABLE_ALIGNMENT.LEFT
        # Column widths from colgroup / colwidth
        widths = []
        for col in table_el.iter("col"):
            px = parse_length_pt(parse_style(col.get("style")).get("width") or col.get("width"))
            widths.append(px)
        for r, c, rs, cs, cell_el in placements:
            cell = table.cell(r, c)
            if rs > 1 or cs > 1:
                cell = cell.merge(table.cell(min(r + rs - 1, n_rows - 1), min(c + cs - 1, max_cols - 1)))
            # Clear default paragraph
            for p in list(cell.paragraphs):
                p._p.getparent().remove(p._p)
            self._render_blocks(cell_el, cell)
            if not cell.paragraphs and not cell.tables:
                cell.add_paragraph()
            if cell_el.tag.lower() == "th":
                for p in cell.paragraphs:
                    for run in p.runs:
                        run.bold = True
                if r == 0:
                    trpr = table.rows[0]._tr.get_or_add_trPr()
                    if trpr.find(qn("w:tblHeader")) is None:
                        trpr.append(OxmlElement("w:tblHeader"))
            style = parse_style(cell_el.get("style"))
            bg = parse_color(style.get("background-color"))
            if bg:
                tcpr = cell._tc.get_or_add_tcPr()
                shd = OxmlElement("w:shd")
                shd.set(qn("w:val"), "clear")
                shd.set(qn("w:color"), "auto")
                shd.set(qn("w:fill"), bg.upper())
                tcpr.append(shd)
            colwidth = cell_el.get("colwidth")
            if colwidth:
                try:
                    total_px = sum(int(x) for x in colwidth.split(",") if x)
                    cell.width = Emu(total_px * PX_TO_EMU)
                except ValueError:
                    pass
        for idx, w in enumerate(widths[:max_cols]):
            if w:
                for row in table.rows:
                    try:
                        row.cells[idx].width = Pt(w)
                    except IndexError:
                        pass
        # A paragraph after a table keeps Word from merging adjacent tables.
        return table

    # --------------------------------------------------------------- inline
    def _render_inline_children(self, el, p, fmt: Fmt):
        if el.text:
            self._add_text(p, el.text, fmt)
        for child in el:
            if isinstance(child.tag, str):
                self._render_inline(child, p, fmt)
            if child.tail:
                self._add_text(p, child.tail, fmt)

    def _render_inline(self, el, p, fmt: Fmt):
        tag = el.tag.lower() if isinstance(el.tag, str) else ""
        f = fmt.copy()
        style = parse_style(el.get("style"))
        if tag in {"strong", "b"}:
            f.bold = True
        elif tag in {"em", "i"}:
            f.italic = True
        elif tag == "u":
            f.underline = True
        elif tag in {"s", "strike"}:
            f.strike = True
        elif tag == "sup":
            f.sup = True
        elif tag == "sub":
            f.sub = True
        elif tag == "code":
            f.code = True
        elif tag == "mark":
            f.highlight = parse_color(el.get("data-color") or style.get("background-color")) or "ffff00"
        elif tag == "ins":
            f.track = ("ins", el.get("data-author") or self.author, el.get("data-date") or "")
        elif tag == "del":
            if el.get("data-type") == "deletion":
                f.track = ("del", el.get("data-author") or self.author, el.get("data-date") or "")
            else:
                f.strike = True
        elif tag == "span" and el.get("data-comment-id") in self.comments:
            f.comments = f.comments + (el.get("data-comment-id"),)
        elif tag == "br":
            run = p.add_run()
            run.add_break()
            return
        elif tag == "img":
            self._add_image(p, el)
            return
        elif tag == "a":
            href = el.get("href") or ""
            if href and not href.startswith("#"):
                f.link = href
        if style.get("font-weight") in {"bold", "700", "800", "900"}:
            f.bold = True
        if style.get("font-style") == "italic":
            f.italic = True
        deco = style.get("text-decoration", "") + style.get("text-decoration-line", "")
        if "underline" in deco:
            f.underline = True
        if "line-through" in deco:
            f.strike = True
        color = parse_color(style.get("color"))
        if color:
            f.color = color
        bg = parse_color(style.get("background-color"))
        if bg and tag != "mark":
            f.highlight = bg
        size = parse_length_pt(style.get("font-size"))
        if size:
            f.size = size
        family = style.get("font-family")
        if family:
            f.font = family.split(",")[0].strip().strip("'\"")
        if f.link and tag == "a":
            self._add_hyperlink(p, el, f)
            return
        self._render_inline_children(el, p, f)

    def _add_text_with_fields(self, p, text: str, fmt: Fmt):
        for token in re.split(r"(\{PAGE\}|\{PAGES\})", text):
            if token == "{PAGE}":
                self._add_field(p, "PAGE", fmt)
            elif token == "{PAGES}":
                self._add_field(p, "NUMPAGES", fmt)
            elif token:
                self._style_run(p.add_run(token), fmt)

    def _add_field(self, p, instr: str, fmt: Fmt):
        run = p.add_run()
        self._style_run(run, fmt)
        begin = OxmlElement("w:fldChar")
        begin.set(qn("w:fldCharType"), "begin")
        run._r.append(begin)
        run2 = p.add_run()
        self._style_run(run2, fmt)
        it = OxmlElement("w:instrText")
        it.set(qn("xml:space"), "preserve")
        it.text = f" {instr} "
        run2._r.append(it)
        run3 = p.add_run()
        sep = OxmlElement("w:fldChar")
        sep.set(qn("w:fldCharType"), "separate")
        run3._r.append(sep)
        run4 = p.add_run("1")
        self._style_run(run4, fmt)
        run5 = p.add_run()
        end = OxmlElement("w:fldChar")
        end.set(qn("w:fldCharType"), "end")
        run5._r.append(end)

    def _add_text(self, p, text: str, fmt: Fmt):
        if not text:
            return
        text = text.replace(" ", "\t").replace(" ", " ")
        if "{PAGE}" in text or "{PAGES}" in text:
            self._add_text_with_fields(p, text, fmt)
            return
        if fmt.track:
            self._add_tracked(p, text, fmt)
            return
        run = p.add_run(text)
        self._style_run(run, fmt)
        self._note_run(run, fmt)

    def _add_tracked(self, p, text: str, fmt: Fmt):
        kind, author, date = fmt.track
        self._rev_id += 1
        wrapper = OxmlElement("w:ins" if kind == "ins" else "w:del")
        wrapper.set(qn("w:id"), str(self._rev_id))
        wrapper.set(qn("w:author"), author or self.author)
        wrapper.set(qn("w:date"), date or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        plain = copy.copy(fmt)
        plain.track = None
        run = p.add_run()
        self._style_run(run, plain)
        t = OxmlElement("w:t" if kind == "ins" else "w:delText")
        t.set(qn("xml:space"), "preserve")
        t.text = text
        run._r.append(t)
        p._p.remove(run._r)
        wrapper.append(run._r)
        p._p.append(wrapper)
        self._note_run(run, fmt)

    def _style_run(self, run, fmt: Fmt):
        if fmt.bold:
            run.bold = True
        if fmt.italic:
            run.italic = True
        if fmt.underline or fmt.link:
            run.underline = True
        if fmt.strike:
            run.font.strike = True
        if fmt.sup:
            run.font.superscript = True
        if fmt.sub:
            run.font.subscript = True
        if fmt.code:
            run.font.name = "Courier New"
        if fmt.color:
            run.font.color.rgb = RGBColor.from_string(fmt.color.upper())
        elif fmt.link:
            run.font.color.rgb = RGBColor(0x05, 0x63, 0xC1)
        if fmt.size:
            run.font.size = Pt(round(fmt.size * 2) / 2)
        if fmt.font:
            run.font.name = fmt.font
            rpr = run._r.get_or_add_rPr()
            rfonts = rpr.find(qn("w:rFonts"))
            if rfonts is not None:
                rfonts.set(qn("w:eastAsia"), fmt.font)
        if fmt.highlight:
            mapped = HIGHLIGHT_MAP.get(f"#{fmt.highlight}")
            if mapped is not None:
                run.font.highlight_color = mapped
            else:
                rpr = run._r.get_or_add_rPr()
                shd = OxmlElement("w:shd")
                shd.set(qn("w:val"), "clear")
                shd.set(qn("w:color"), "auto")
                shd.set(qn("w:fill"), fmt.highlight.upper())
                rpr.append(shd)

    def _add_hyperlink(self, p, el, fmt: Fmt):
        href = fmt.link
        r_id = p.part.relate_to(href, RT.HYPERLINK, is_external=True)
        hyperlink = OxmlElement("w:hyperlink")
        hyperlink.set(qn("r:id"), r_id)
        # Render the link text into a scratch paragraph, then move its runs.
        scratch = self.doc.add_paragraph()
        inner_fmt = fmt.copy()
        self._render_inline_children(el, scratch, inner_fmt)
        for r in list(scratch._p.findall(qn("w:r"))):
            hyperlink.append(r)
        scratch._p.getparent().remove(scratch._p)
        p._p.append(hyperlink)

    def _add_image(self, p, img_el):
        src = img_el.get("src") or ""
        data = None
        if src.startswith("data:image/"):
            try:
                data = base64.b64decode(src.split(",", 1)[1])
            except Exception:
                data = None
        else:
            data = self.resolve_image(src)
        if not data:
            alt = img_el.get("alt") or "image"
            p.add_run(f"[{alt}]")
            return
        width = img_el.get("width")
        style = parse_style(img_el.get("style"))
        width_px = None
        try:
            width_px = float(width) if width else None
        except ValueError:
            width_px = None
        if not width_px and style.get("width", "").endswith("px"):
            width_px = float(style["width"][:-2])
        run = p.add_run()
        try:
            section = self.doc.sections[0]
            max_width = section.page_width - section.left_margin - section.right_margin
            if width_px:
                w = Emu(int(width_px * PX_TO_EMU))
                run.add_picture(io.BytesIO(data), width=min(w, max_width))
            else:
                pic = run.add_picture(io.BytesIO(data))
                if pic.width > max_width:
                    ratio = max_width / pic.width
                    pic.width = int(pic.width * ratio)
                    pic.height = int(pic.height * ratio)
        except Exception:
            run.text = f"[{img_el.get('alt') or 'image'}]"


def html_to_docx(html: str, layout: dict | None = None, title: str = "", author: str = "",
                 resolve_image: ImageResolver | None = None, comments: dict | None = None) -> bytes:
    return DocxExporter(html, layout, title=title, author=author, resolve_image=resolve_image,
                        comments=comments).export()
