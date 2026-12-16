"""DOCX -> editor HTML conversion.

Walks the WordprocessingML tree directly (via python-docx's parsed XML) so that
formatting which python-docx's high-level API hides can be preserved:
headings, paragraphs, run formatting (bold, italic, underline, strike, size,
colour, highlight, font family, super/subscript), alignment, indentation,
spacing, lists (bulleted / numbered, nested), tables (with merged cells and
shading), images, hyperlinks, page breaks, tracked changes, headers, footers,
page numbering fields and page setup.

Anything that cannot be represented in the editor is *not* silently dropped:
it is replaced with a visible placeholder and reported in ``warnings``.
"""
from __future__ import annotations

import html
import io
import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field

from docx import Document
from docx.oxml.ns import qn
from docx.opc.constants import RELATIONSHIP_TYPE as RT

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
EMU_PER_PX = 9525
TWIPS_PER_MM = 56.6929

HIGHLIGHT_COLORS = {
    "yellow": "#ffff00", "green": "#00ff00", "cyan": "#00ffff", "magenta": "#ff00ff", "blue": "#0000ff",
    "red": "#ff0000", "darkBlue": "#000080", "darkCyan": "#008080", "darkGreen": "#008000", "darkMagenta": "#800080",
    "darkRed": "#800000", "darkYellow": "#808000", "darkGray": "#808080", "lightGray": "#c0c0c0", "black": "#000000",
    "white": "#ffffff",
}
PAGE_SIZES_MM = {"A3": (297, 420), "A4": (210, 297), "A5": (148, 210), "Letter": (215.9, 279.4),
                 "Legal": (215.9, 355.6), "Executive": (184.2, 266.7), "B5": (176, 250)}
BULLET_FORMATS = {"bullet", "none"}
OL_TYPE = {"lowerLetter": "a", "upperLetter": "A", "lowerRoman": "i", "upperRoman": "I"}

MAX_UNCOMPRESSED_BYTES = 300 * 1024 * 1024
MAX_COMPRESSION_RATIO = 200


class DocxImportError(Exception):
    pass


@dataclass
class ImportedImage:
    key: str
    data: bytes
    content_type: str
    filename: str


@dataclass
class ImportResult:
    html: str
    layout: dict
    title: str = ""
    images: list[ImportedImage] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)


def validate_docx_bytes(data: bytes) -> None:
    """Basic structural and zip-bomb validation before parsing."""
    if not data.startswith(b"PK"):
        raise DocxImportError("The file is not a valid .docx document (legacy .doc files must be saved as .docx in Word first).")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = set(zf.namelist())
            if "word/document.xml" not in names:
                raise DocxImportError("The archive does not contain a Word document body.")
            if "word/vbaProject.bin" in names:
                raise DocxImportError("Macro-enabled documents are not accepted.")
            total = sum(info.file_size for info in zf.infolist())
            compressed = max(sum(info.compress_size for info in zf.infolist()), 1)
            if total > MAX_UNCOMPRESSED_BYTES or total / compressed > MAX_COMPRESSION_RATIO:
                raise DocxImportError("The document is too large when decompressed.")
    except zipfile.BadZipFile as exc:
        raise DocxImportError("The file is corrupted or not a .docx document.") from exc


def _esc(text: str) -> str:
    return html.escape(text, quote=False)


def _attr(text: str) -> str:
    return html.escape(text, quote=True)


def _val(el, tag, attr="val"):
    if el is None:
        return None
    child = el.find(qn(tag))
    if child is None:
        return None
    return child.get(qn(f"w:{attr}"))


def _on(el, tag) -> bool | None:
    """Toggle property: present without val (or val true/1/on) => True; val false/0 => False; absent => None."""
    if el is None:
        return None
    child = el.find(qn(tag))
    if child is None:
        return None
    v = child.get(qn("w:val"))
    return v is None or v.lower() not in {"0", "false", "off", "none"}


class DocxImporter:
    def __init__(self, data: bytes):
        validate_docx_bytes(data)
        try:
            self.doc = Document(io.BytesIO(data))
        except Exception as exc:  # python-docx raises a variety of errors on malformed packages
            raise DocxImportError(f"Unable to read the document: {exc.__class__.__name__}") from exc
        self.part = self.doc.part
        self.images: list[ImportedImage] = []
        self.warning_counter: Counter = Counter()
        self.warning_details: dict[str, str] = {}
        self.styles = {}
        self._load_styles()
        self.numbering = self._load_numbering()
        self.default_font = self._default_font()
        self._img_index = 0
        self._current_part = self.part
        self._in_field = []  # stack of field states for complex fields
        self._page_field_found = False

    # ------------------------------------------------------------------ setup
    def _warn(self, feature: str, detail: str):
        self.warning_counter[feature] += 1
        self.warning_details.setdefault(feature, detail)

    def _load_styles(self):
        try:
            styles_el = self.part.styles.element
        except Exception:
            return
        for st in styles_el.findall(qn("w:style")):
            sid = st.get(qn("w:styleId"))
            name_el = st.find(qn("w:name"))
            based = st.find(qn("w:basedOn"))
            self.styles[sid] = {
                "name": name_el.get(qn("w:val")) if name_el is not None else sid,
                "type": st.get(qn("w:type")),
                "basedOn": based.get(qn("w:val")) if based is not None else None,
                "rPr": st.find(qn("w:rPr")),
                "pPr": st.find(qn("w:pPr")),
                "default": st.get(qn("w:default")) in {"1", "true"},
            }

    def _style_chain(self, style_id):
        seen = set()
        while style_id and style_id in self.styles and style_id not in seen:
            seen.add(style_id)
            yield self.styles[style_id]
            style_id = self.styles[style_id]["basedOn"]

    def _default_font(self) -> dict:
        family, size = "Calibri", 11.0
        try:
            styles_el = self.part.styles.element
            rpr = styles_el.find(qn("w:docDefaults") + "/" + qn("w:rPrDefault") + "/" + qn("w:rPr"))
            if rpr is not None:
                fonts = rpr.find(qn("w:rFonts"))
                if fonts is not None and fonts.get(qn("w:ascii")):
                    family = fonts.get(qn("w:ascii"))
                sz = _val(rpr, "w:sz")
                if sz:
                    size = int(sz) / 2
        except Exception:
            pass
        normal = next((s for s in self.styles.values() if s["type"] == "paragraph" and s["default"]), None)
        if normal and normal["rPr"] is not None:
            fonts = normal["rPr"].find(qn("w:rFonts"))
            if fonts is not None and fonts.get(qn("w:ascii")):
                family = fonts.get(qn("w:ascii"))
            sz = _val(normal["rPr"], "w:sz")
            if sz:
                size = int(sz) / 2
        if family.startswith("+"):
            family = "Calibri"  # theme font reference
        return {"family": family, "size": size}

    def _load_numbering(self) -> dict:
        result = {"nums": {}, "abstract": {}}
        try:
            numbering_el = self.part.numbering_part.element
        except Exception:
            return result
        for absn in numbering_el.findall(qn("w:abstractNum")):
            aid = absn.get(qn("w:abstractNumId"))
            levels = {}
            for lvl in absn.findall(qn("w:lvl")):
                ilvl = int(lvl.get(qn("w:ilvl"), "0"))
                levels[ilvl] = {"fmt": _val(lvl, "w:numFmt") or "decimal", "start": int(_val(lvl, "w:start") or 1)}
            result["abstract"][aid] = levels
        for num in numbering_el.findall(qn("w:num")):
            nid = num.get(qn("w:numId"))
            absid = _val(num, "w:abstractNumId")
            overrides = {}
            for ov in num.findall(qn("w:lvlOverride")):
                start = _val(ov, "w:startOverride")
                if start:
                    overrides[int(ov.get(qn("w:ilvl"), "0"))] = int(start)
            result["nums"][nid] = {"abstract": absid, "overrides": overrides}
        return result

    def _list_info(self, ppr, style_id):
        num_id, ilvl = None, 0
        numpr = ppr.find(qn("w:numPr")) if ppr is not None else None
        if numpr is None:
            for st in self._style_chain(style_id):
                if st["pPr"] is not None and st["pPr"].find(qn("w:numPr")) is not None:
                    numpr = st["pPr"].find(qn("w:numPr"))
                    break
        if numpr is None:
            return None
        num_id = _val(numpr, "w:numId")
        ilvl = int(_val(numpr, "w:ilvl") or 0)
        if not num_id or num_id == "0":
            return None
        num = self.numbering["nums"].get(num_id)
        fmt, start = "bullet", 1
        if num:
            level = self.numbering["abstract"].get(num["abstract"], {}).get(ilvl)
            if level:
                fmt, start = level["fmt"], level["start"]
            start = num["overrides"].get(ilvl, start)
        tag = "ul" if fmt in BULLET_FORMATS else "ol"
        return {"num_id": num_id, "level": min(ilvl, 8), "tag": tag, "fmt": fmt, "start": start}

    # -------------------------------------------------------------- top-level
    def convert(self) -> ImportResult:
        self._scan_package_features()
        body = self.doc.element.body
        html_parts = self._convert_blocks(list(body.iterchildren()))
        layout = self._layout()
        title = ""
        try:
            title = (self.doc.core_properties.title or "").strip()
        except Exception:
            pass
        warnings = [{"feature": k, "count": v, "detail": self.warning_details[k]} for k, v in self.warning_counter.most_common()]
        return ImportResult(html="".join(html_parts) or "<p></p>", layout=layout, title=title, images=self.images,
                            warnings=warnings)

    def _scan_package_features(self):
        names = {p.partname for p in self.doc.part.package.iter_parts()}
        if any("/word/comments" in str(n) for n in names):
            self._warn("Comments", "Word comments are not imported; the commented text is kept.")
        if any("/word/footnotes" in str(n) for n in names):
            pass  # reported per reference below
        if any("/word/charts/" in str(n) for n in names):
            self._warn("Charts", "Charts cannot be edited in the browser editor; a placeholder marks their position.")
        if any("/word/diagrams/" in str(n) for n in names):
            self._warn("SmartArt", "SmartArt graphics are replaced with a placeholder.")
        if any("/word/embeddings/" in str(n) for n in names):
            self._warn("Embedded objects", "Embedded OLE objects (spreadsheets, files) are replaced with a placeholder.")
        sections = self.doc.sections
        if len(sections) > 1:
            self._warn("Multiple sections", "Only the first section's page setup is applied to the whole document.")
        for s in sections:
            try:
                if s.different_first_page_header_footer:
                    self._warn("Different first page", "A distinct first-page header/footer was found; the primary one is used.")
                    break
            except Exception:
                pass
        settings_el = None
        try:
            settings_el = self.doc.settings.element
        except Exception:
            pass
        if settings_el is not None and settings_el.find(qn("w:evenAndOddHeaders")) is not None:
            self._warn("Odd/even headers", "Separate odd and even page headers are merged into one.")

    def _layout(self) -> dict:
        layout = {
            "pageSize": "A4", "orientation": "portrait",
            "margins": {"top": 25.4, "right": 25.4, "bottom": 25.4, "left": 25.4},
            "columns": 1, "header": "", "footer": "",
            "pageNumbers": {"enabled": False, "position": "footer", "alignment": "center", "format": "Page {PAGE} of {PAGES}"},
            "differentFirstPage": False,
            "defaultFont": self.default_font,
        }
        try:
            section = self.doc.sections[0]
        except IndexError:
            return layout
        try:
            w_mm = section.page_width.mm if section.page_width else 210
            h_mm = section.page_height.mm if section.page_height else 297
            landscape = w_mm > h_mm
            short, long_ = sorted((w_mm, h_mm))
            best = min(PAGE_SIZES_MM.items(), key=lambda kv: abs(kv[1][0] - short) + abs(kv[1][1] - long_))
            if abs(best[1][0] - short) + abs(best[1][1] - long_) > 6:
                self._warn("Custom page size", f"Custom page size {w_mm:.0f}×{h_mm:.0f} mm mapped to {best[0]}.")
            layout["pageSize"] = best[0]
            layout["orientation"] = "landscape" if landscape else "portrait"
            layout["margins"] = {
                "top": round(section.top_margin.mm, 1) if section.top_margin is not None else 25.4,
                "right": round(section.right_margin.mm, 1) if section.right_margin is not None else 25.4,
                "bottom": round(section.bottom_margin.mm, 1) if section.bottom_margin is not None else 25.4,
                "left": round(section.left_margin.mm, 1) if section.left_margin is not None else 25.4,
            }
        except Exception:
            pass
        cols = section._sectPr.find(qn("w:cols"))
        if cols is not None and cols.get(qn("w:num")):
            layout["columns"] = max(1, min(3, int(cols.get(qn("w:num")))))
            if int(cols.get(qn("w:num"))) > 3:
                self._warn("Columns", "More than three text columns are reduced to three.")
        # Headers and footers
        for kind in ("header", "footer"):
            try:
                hf = getattr(section, kind)
                if hf.is_linked_to_previous:
                    continue
                part_el = hf._element
                self._current_part = hf.part
                self._page_field_found = False
                content = "".join(self._convert_blocks(list(part_el.iterchildren())))
                self._current_part = self.part
                if self._page_field_found:
                    layout["pageNumbers"]["enabled"] = False  # tokens already embedded in header/footer
                text_only = re.sub(r"<[^>]+>", "", content).strip()
                layout[kind] = content if text_only or "<img" in content else ""
            except Exception:
                self._current_part = self.part
        return layout

    # ---------------------------------------------------------------- blocks
    def _convert_blocks(self, elements) -> list[str]:
        out: list[str] = []
        list_stack: list[dict] = []  # each: {"tag", "level", "num_id"}

        def close_lists(to_depth: int):
            while len(list_stack) > to_depth:
                entry = list_stack.pop()
                out.append(f"</li></{entry['tag']}>")

        for el in elements:
            tag = el.tag
            if tag == qn("w:p"):
                info = self._list_info(el.find(qn("w:pPr")), self._p_style_id(el))
                if info:
                    level = info["level"]
                    # Close deeper levels
                    close_lists(level + 1)
                    if len(list_stack) == level + 1 and (list_stack[-1]["tag"] != info["tag"] or
                                                         (info["tag"] == "ol" and list_stack[-1]["num_id"] != info["num_id"]
                                                          and level == 0)):
                        close_lists(level)
                    if len(list_stack) == level + 1:
                        out.append("</li><li>")
                    else:
                        while len(list_stack) < level + 1:
                            depth = len(list_stack)
                            ltag = info["tag"]
                            attrs = ""
                            if ltag == "ol" and depth == level:
                                if info["start"] != 1:
                                    attrs += f' start="{info["start"]}"'
                                if info["fmt"] in OL_TYPE:
                                    attrs += f' type="{OL_TYPE[info["fmt"]]}"'
                            out.append(f"<{ltag}{attrs}><li>")
                            list_stack.append({"tag": ltag, "level": depth, "num_id": info["num_id"]})
                    out.append(self._paragraph(el, in_list=True))
                    continue
                close_lists(0)
                out.append(self._paragraph(el))
            elif tag == qn("w:tbl"):
                close_lists(0)
                out.append(self._table(el))
            elif tag == qn("w:sdt"):
                content = el.find(qn("w:sdtContent"))
                if content is not None:
                    close_lists(0)
                    out.extend(self._convert_blocks(list(content.iterchildren())))
            elif tag in (qn("w:sectPr"), qn("w:bookmarkStart"), qn("w:bookmarkEnd"), qn("w:proofErr"),
                         qn("w:permStart"), qn("w:permEnd")):
                continue
            elif tag == qn("w:customXml"):
                out.extend(self._convert_blocks(list(el.iterchildren())))
            else:
                local = el.tag.split("}")[-1]
                if local in {"altChunk"}:
                    self._warn("Embedded content", "Embedded alternative-format content (altChunk) is not supported.")
                    out.append('<p><span data-unsupported="embedded">[Embedded content not supported]</span></p>')
        close_lists(0)
        return out

    def _p_style_id(self, p_el):
        ppr = p_el.find(qn("w:pPr"))
        return _val(ppr, "w:pStyle") if ppr is not None else None

    def _paragraph(self, p_el, in_list: bool = False) -> str:
        ppr = p_el.find(qn("w:pPr"))
        style_id = self._p_style_id(p_el)
        style_name = (self.styles.get(style_id, {}).get("name") or style_id or "").lower()
        tag = "p"
        m = re.match(r"heading\s*([1-6])$", style_name)
        if m:
            tag = f"h{m.group(1)}"
        elif style_name == "title":
            tag = "h1"
        elif style_name == "subtitle":
            tag = "h2"
        elif style_name in {"quote", "intense quote"}:
            tag = "blockquote"
        if in_list and tag.startswith("h"):
            tag = "p"

        styles = []
        # alignment (direct, then style chain)
        jc = _val(ppr, "w:jc")
        if jc is None:
            for st in self._style_chain(style_id):
                jc = _val(st["pPr"], "w:jc")
                if jc:
                    break
        align = {"center": "center", "right": "right", "end": "right", "both": "justify", "distribute": "justify"}.get(jc or "")
        if align:
            styles.append(f"text-align: {align}")
        if ppr is not None and not in_list:
            ind = ppr.find(qn("w:ind"))
            if ind is not None:
                left = ind.get(qn("w:left")) or ind.get(qn("w:start"))
                if left and left.lstrip("-").isdigit() and int(left) > 0:
                    styles.append(f"margin-left: {int(left) / 20:.0f}pt")
                first = ind.get(qn("w:firstLine"))
                if first and first.isdigit() and int(first) > 0:
                    styles.append(f"text-indent: {int(first) / 20:.0f}pt")
        spacing = ppr.find(qn("w:spacing")) if ppr is not None else None
        if spacing is not None:
            before, after, line = spacing.get(qn("w:before")), spacing.get(qn("w:after")), spacing.get(qn("w:line"))
            rule = spacing.get(qn("w:lineRule")) or "auto"
            if before and before.isdigit():
                styles.append(f"margin-top: {int(before) / 20:.0f}pt")
            if after and after.isdigit():
                styles.append(f"margin-bottom: {int(after) / 20:.0f}pt")
            if line and line.isdigit() and rule == "auto":
                styles.append(f"line-height: {int(line) / 240:.2f}")
        if ppr is not None:
            shd = ppr.find(qn("w:shd"))
            if shd is not None and shd.get(qn("w:fill")) not in (None, "auto", "FFFFFF"):
                styles.append(f"background-color: #{shd.get(qn('w:fill')).lower()}")
            if ppr.find(qn("w:pBdr")) is not None:
                self._warn("Paragraph borders", "Paragraph borders are not displayed in the editor.")

        page_break_before = _on(ppr, "w:pageBreakBefore")
        inner, page_breaks_after = self._inline(p_el, para_style_id=style_id, heading=tag.startswith("h"))
        style_attr = f' style="{_attr("; ".join(styles))}"' if styles else ""
        result = ""
        if page_break_before:
            result += '<div data-type="page-break" data-page-break="true"></div>'
        if tag == "blockquote":
            result += f"<blockquote><p{style_attr}>{inner}</p></blockquote>"
        else:
            result += f"<{tag}{style_attr}>{inner}</{tag}>"
        # A page break inside a paragraph is emitted after the paragraph content.
        for _ in range(page_breaks_after):
            result += '<div data-type="page-break" data-page-break="true"></div>'
        return result

    # ---------------------------------------------------------------- inline
    def _inline(self, container, para_style_id=None, heading=False) -> tuple[str, int]:
        parts: list[str] = []
        page_breaks = 0

        def walk(node, wrapper=None):
            nonlocal page_breaks
            for child in node.iterchildren():
                t = child.tag
                if t == qn("w:r"):
                    html_run, pb = self._run(child, para_style_id, heading)
                    page_breaks += pb
                    if html_run:
                        parts.append(wrapper(html_run) if wrapper else html_run)
                elif t == qn("w:hyperlink"):
                    href = None
                    rid = child.get(qn("r:id"))
                    if rid:
                        try:
                            rel = self._current_part.rels[rid]
                            href = rel.target_ref if rel.is_external else None
                        except KeyError:
                            href = None
                    anchor = child.get(qn("w:anchor"))
                    if not href and anchor:
                        href = f"#{anchor}"
                        self._warn("Internal links", "Links to bookmarks inside the document are kept but may not navigate.")
                    start = len(parts)
                    walk(child, wrapper)
                    if href and len(parts) > start:
                        inner = "".join(parts[start:])
                        del parts[start:]
                        parts.append(f'<a href="{_attr(href)}" target="_blank" rel="noopener noreferrer">{inner}</a>')
                elif t == qn("w:ins"):
                    author = child.get(qn("w:author")) or ""
                    date = child.get(qn("w:date")) or ""
                    walk(child, lambda h, a=author, d=date: f'<ins data-type="insertion" data-author="{_attr(a)}" data-date="{_attr(d)}">{h}</ins>')
                elif t == qn("w:del"):
                    author = child.get(qn("w:author")) or ""
                    date = child.get(qn("w:date")) or ""
                    walk(child, lambda h, a=author, d=date: f'<del data-type="deletion" data-author="{_attr(a)}" data-date="{_attr(d)}">{h}</del>')
                elif t in (qn("w:smartTag"), qn("w:customXml"), qn("w:dir"), qn("w:bdo")):
                    walk(child, wrapper)
                elif t == qn("w:sdt"):
                    content = child.find(qn("w:sdtContent"))
                    if content is not None:
                        walk(content, wrapper)
                elif t == qn("w:fldSimple"):
                    instr = (child.get(qn("w:instr")) or "").strip().upper()
                    if instr.startswith("PAGE"):
                        self._page_field_found = True
                        parts.append("{PAGE}")
                    elif instr.startswith("NUMPAGES") or instr.startswith("SECTIONPAGES"):
                        self._page_field_found = True
                        parts.append("{PAGES}")
                    else:
                        walk(child, wrapper)
                elif t.endswith("}oMath") or t.endswith("}oMathPara"):
                    self._warn("Equations", "Equations are shown as plain text placeholders.")
                    text = "".join(child.itertext())
                    parts.append(f'<span data-unsupported="equation">[Equation: {_esc(text[:200])}]</span>')
                elif t in (qn("w:pPr"), qn("w:bookmarkStart"), qn("w:bookmarkEnd"), qn("w:proofErr"),
                           qn("w:commentRangeStart"), qn("w:commentRangeEnd"), qn("w:permStart"), qn("w:permEnd")):
                    continue
                elif t == qn("w:moveFrom"):
                    continue
                elif t == qn("w:moveTo"):
                    walk(child, wrapper)
        walk(container)
        return "".join(parts), page_breaks

    def _run_props(self, rpr, para_style_id, heading):
        """Effective run properties: direct -> character style -> paragraph style (non-default)."""
        chain = []
        if rpr is not None:
            chain.append(rpr)
            rstyle = _val(rpr, "w:rStyle")
            for st in self._style_chain(rstyle):
                if st["rPr"] is not None:
                    chain.append(st["rPr"])
        if not heading:
            for st in self._style_chain(para_style_id):
                if st["default"]:
                    break
                if st["rPr"] is not None:
                    chain.append(st["rPr"])

        def first(fn):
            for el in chain:
                v = fn(el)
                if v is not None:
                    return v
            return None

        props = {
            "b": first(lambda e: _on(e, "w:b")),
            "i": first(lambda e: _on(e, "w:i")),
            "strike": first(lambda e: _on(e, "w:strike")) or first(lambda e: _on(e, "w:dstrike")),
            "u": first(lambda e: _val(e, "w:u")),
            "sz": first(lambda e: _val(e, "w:sz")),
            "color": first(lambda e: _val(e, "w:color")),
            "highlight": first(lambda e: _val(e, "w:highlight")),
            "shd": first(lambda e: e.find(qn("w:shd")).get(qn("w:fill")) if e.find(qn("w:shd")) is not None else None),
            "font": first(lambda e: e.find(qn("w:rFonts")).get(qn("w:ascii")) if e.find(qn("w:rFonts")) is not None else None),
            "vert": first(lambda e: _val(e, "w:vertAlign")),
            "caps": first(lambda e: _on(e, "w:caps")),
            "smallCaps": first(lambda e: _on(e, "w:smallCaps")),
            "vanish": first(lambda e: _on(e, "w:vanish")),
        }
        return props

    def _run(self, r_el, para_style_id, heading) -> tuple[str, int]:
        rpr = r_el.find(qn("w:rPr"))
        props = self._run_props(rpr, para_style_id, heading)
        if props["vanish"]:
            self._warn("Hidden text", "Hidden text is not shown.")
            return "", 0
        pieces: list[str] = []
        page_breaks = 0
        for child in r_el.iterchildren():
            t = child.tag
            if t == qn("w:fldChar"):
                ftype = child.get(qn("w:fldCharType"))
                if ftype == "begin":
                    self._in_field.append({"instr": "", "phase": "instr"})
                elif ftype == "separate" and self._in_field:
                    state = self._in_field[-1]
                    state["phase"] = "result"
                    instr = state["instr"].strip().upper()
                    if instr.startswith("PAGE"):
                        self._page_field_found = True
                        pieces.append("{PAGE}")
                        state["phase"] = "skip"
                    elif instr.startswith("NUMPAGES") or instr.startswith("SECTIONPAGES"):
                        self._page_field_found = True
                        pieces.append("{PAGES}")
                        state["phase"] = "skip"
                    elif instr.startswith("TOC"):
                        self._warn("Table of contents", "The table of contents is imported as static text and will not update automatically.")
                elif ftype == "end" and self._in_field:
                    self._in_field.pop()
                continue
            if self._in_field:
                state = self._in_field[-1]
                if t == qn("w:instrText"):
                    state["instr"] += child.text or ""
                    continue
                if state["phase"] in ("instr", "skip"):
                    continue
            if t == qn("w:t") or t == qn("w:delText"):
                text = child.text or ""
                if props["caps"]:
                    text = text.upper()
                pieces.append(_esc(text))
            elif t == qn("w:tab"):
                pieces.append("&emsp;")
            elif t in (qn("w:br"), qn("w:cr")):
                if child.get(qn("w:type")) == "page":
                    page_breaks += 1
                elif child.get(qn("w:type")) == "column":
                    self._warn("Column breaks", "Column breaks are converted to line breaks.")
                    pieces.append("<br>")
                else:
                    pieces.append("<br>")
            elif t == qn("w:lastRenderedPageBreak"):
                continue
            elif t == qn("w:noBreakHyphen"):
                pieces.append("&#8209;")
            elif t == qn("w:softHyphen"):
                pieces.append("&shy;")
            elif t == qn("w:sym"):
                char = child.get(qn("w:char"))
                try:
                    code = int(char, 16)
                    if 0xF000 <= code <= 0xF0FF:
                        code -= 0xF000
                    pieces.append(f"&#{code};")
                except (TypeError, ValueError):
                    pass
            elif t == qn("w:drawing"):
                pieces.append(self._drawing(child))
            elif t == qn("w:pict"):
                pieces.append(self._vml(child))
            elif t == qn("w:object"):
                self._warn("Embedded objects", "Embedded OLE objects (spreadsheets, files) are replaced with a placeholder.")
                pieces.append('<span data-unsupported="object">[Embedded object]</span>')
            elif t in (qn("w:footnoteReference"), qn("w:endnoteReference")):
                kind = "Footnotes" if t == qn("w:footnoteReference") else "Endnotes"
                self._warn(kind, f"{kind} are not supported; their reference marks are kept as [n].")
                pieces.append(f'<sup data-unsupported="{kind.lower()}">[{_esc(child.get(qn("w:id")) or "*")}]</sup>')
            elif t == qn("w:commentReference"):
                continue
            elif t.endswith("}AlternateContent"):
                fallback = child.find("{http://schemas.openxmlformats.org/markup-compatibility/2006}Choice")
                if fallback is not None and fallback.find(qn("w:drawing")) is not None:
                    pieces.append(self._drawing(fallback.find(qn("w:drawing"))))
                else:
                    self._warn("Shapes / text boxes", "Shapes and text boxes are replaced with their text content.")
                    text = " ".join(x.strip() for x in child.itertext() if x.strip())
                    pieces.append(f'<span data-unsupported="shape">[Shape{": " + _esc(text[:300]) if text else ""}]</span>')
        content = "".join(pieces)
        if not content:
            return "", page_breaks
        if props["smallCaps"]:
            self._warn("Small caps", "Small caps are shown as regular text.")
        # Wrap with formatting
        style = []
        if props["sz"] and props["sz"].isdigit():
            size = int(props["sz"]) / 2
            if abs(size - self.default_font["size"]) > 0.01 or heading:
                style.append(f"font-size: {size:g}pt")
        if props["color"] and props["color"].lower() not in {"auto", "000000"}:
            style.append(f"color: #{props['color'].lower()}")
        if props["font"] and props["font"] != self.default_font["family"] and not props["font"].startswith("+"):
            style.append(f"font-family: {props['font']}")
        if style:
            content = f'<span style="{_attr("; ".join(style))}">{content}</span>'
        highlight = HIGHLIGHT_COLORS.get(props["highlight"] or "")
        if not highlight and props["shd"] and props["shd"] not in ("auto", "FFFFFF"):
            highlight = f"#{props['shd'].lower()}"
        if highlight:
            content = f'<mark data-color="{highlight}" style="background-color: {highlight}">{content}</mark>'
        if props["vert"] == "superscript":
            content = f"<sup>{content}</sup>"
        elif props["vert"] == "subscript":
            content = f"<sub>{content}</sub>"
        if props["strike"]:
            content = f"<s>{content}</s>"
        if props["u"] and props["u"] != "none":
            content = f"<u>{content}</u>"
        if props["i"]:
            content = f"<em>{content}</em>"
        if props["b"]:
            content = f"<strong>{content}</strong>"
        return content, page_breaks

    # ---------------------------------------------------------------- images
    def _image_from_rid(self, rid, width_px=None, height_px=None, alt=""):
        if not rid:
            return ""
        try:
            part = self._current_part.related_parts[rid]
        except KeyError:
            try:
                rel = self._current_part.rels[rid]
                if rel.is_external:
                    self._warn("Linked images", "Images linked to external files cannot be loaded offline.")
                    return f'<span data-unsupported="linked-image">[Linked image: {_esc(rel.target_ref[:120])}]</span>'
            except KeyError:
                pass
            return ""
        content_type = part.content_type
        if content_type not in {"image/png", "image/jpeg", "image/gif", "image/bmp", "image/webp"}:
            self._warn("Image formats", f"Images of type {content_type} (e.g. EMF/WMF) cannot be displayed in the browser.")
            return f'<span data-unsupported="image">[Image ({_esc(content_type)}) not supported]</span>'
        self._img_index += 1
        key = f"__IMPORTED_IMAGE_{self._img_index}__"
        ext = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/bmp": "bmp", "image/webp": "webp"}[content_type]
        self.images.append(ImportedImage(key=key, data=part.blob, content_type=content_type, filename=f"image{self._img_index}.{ext}"))
        size = ""
        if width_px:
            size += f' width="{int(width_px)}"'
        if height_px:
            size += f' height="{int(height_px)}"'
        return f'<img src="{key}" alt="{_attr(alt)}"{size}>'

    def _drawing(self, drawing_el) -> str:
        inline = None
        for child in drawing_el.iterchildren():
            inline = child
            break
        if inline is None:
            return ""
        if inline.tag.endswith("}anchor"):
            self._warn("Floating images", "Floating (wrapped) images are placed inline with the text.")
        extent = inline.find("{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}extent")
        w = h = None
        if extent is not None:
            try:
                w = int(extent.get("cx")) / EMU_PER_PX
                h = int(extent.get("cy")) / EMU_PER_PX
            except (TypeError, ValueError):
                pass
        doc_pr = inline.find("{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}docPr")
        alt = ""
        if doc_pr is not None:
            alt = doc_pr.get("descr") or doc_pr.get("title") or ""
        blip = inline.find(".//{http://schemas.openxmlformats.org/drawingml/2006/main}blip")
        if blip is not None:
            rid = blip.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed")
            return self._image_from_rid(rid, w, h, alt)
        graphic_data = inline.find(".//{http://schemas.openxmlformats.org/drawingml/2006/main}graphicData")
        uri = graphic_data.get("uri", "") if graphic_data is not None else ""
        if "chart" in uri:
            self._warn("Charts", "Charts cannot be edited in the browser editor; a placeholder marks their position.")
            return '<span data-unsupported="chart">[Chart]</span>'
        if "diagram" in uri:
            self._warn("SmartArt", "SmartArt graphics are replaced with a placeholder.")
            return '<span data-unsupported="smartart">[SmartArt diagram]</span>'
        self._warn("Shapes / text boxes", "Shapes and text boxes are replaced with their text content.")
        text = " ".join(x.strip() for x in inline.itertext() if x.strip())
        return f'<span data-unsupported="shape">[Shape{": " + _esc(text[:300]) if text else ""}]</span>'

    def _vml(self, pict_el) -> str:
        imagedata = pict_el.find(".//{urn:schemas-microsoft-com:vml}imagedata")
        if imagedata is not None:
            rid = imagedata.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
            return self._image_from_rid(rid)
        text = " ".join(x.strip() for x in pict_el.itertext() if x.strip())
        self._warn("Shapes / text boxes", "Shapes and text boxes are replaced with their text content.")
        return f'<span data-unsupported="shape">[Shape{": " + _esc(text[:300]) if text else ""}]</span>'

    # ---------------------------------------------------------------- tables
    def _table(self, tbl_el) -> str:
        grid = [int(gc.get(qn("w:w")) or 0) for gc in tbl_el.findall(qn("w:tblGrid") + "/" + qn("w:gridCol"))]
        rows = tbl_el.findall(qn("w:tr"))
        # First pass: compute grid positions and vertical merges
        layout_rows = []
        for tr in rows:
            col = 0
            cells = []
            for tc in tr.findall(qn("w:tc")):
                tcpr = tc.find(qn("w:tcPr"))
                span = int(_val(tcpr, "w:gridSpan") or 1)
                vmerge_el = tcpr.find(qn("w:vMerge")) if tcpr is not None else None
                vmerge = None
                if vmerge_el is not None:
                    vmerge = vmerge_el.get(qn("w:val")) or "continue"
                cells.append({"tc": tc, "col": col, "span": span, "vmerge": vmerge, "rowspan": 1})
                col += span
            is_header = tr.find(qn("w:trPr") + "/" + qn("w:tblHeader")) is not None
            layout_rows.append({"cells": cells, "header": is_header})
        for r_index, row in enumerate(layout_rows):
            for cell in row["cells"]:
                if cell["vmerge"] == "restart":
                    span = 1
                    for below in layout_rows[r_index + 1:]:
                        match = next((c for c in below["cells"] if c["col"] == cell["col"]), None)
                        if match and match["vmerge"] == "continue":
                            span += 1
                        else:
                            break
                    cell["rowspan"] = span
        out = ["<table>"]
        if grid:
            out.append("<colgroup>" + "".join(f'<col style="width: {w / 15:.0f}px">' for w in grid) + "</colgroup>")
        out.append("<tbody>")
        for row in layout_rows:
            out.append("<tr>")
            for cell in row["cells"]:
                if cell["vmerge"] == "continue":
                    continue
                tc = cell["tc"]
                tcpr = tc.find(qn("w:tcPr"))
                attrs = []
                if cell["span"] > 1:
                    attrs.append(f'colspan="{cell["span"]}"')
                if cell["rowspan"] > 1:
                    attrs.append(f'rowspan="{cell["rowspan"]}"')
                widths = grid[cell["col"]: cell["col"] + cell["span"]]
                if widths and all(widths):
                    attrs.append(f'colwidth="{",".join(str(round(w / 15)) for w in widths)}"')
                style = []
                shd = tcpr.find(qn("w:shd")) if tcpr is not None else None
                if shd is not None and shd.get(qn("w:fill")) not in (None, "auto", "FFFFFF"):
                    style.append(f"background-color: #{shd.get(qn('w:fill')).lower()}")
                valign = _val(tcpr, "w:vAlign")
                if valign in {"center", "bottom"}:
                    style.append(f"vertical-align: {'middle' if valign == 'center' else 'bottom'}")
                if style:
                    attrs.append(f'style="{_attr("; ".join(style))}"')
                ctag = "th" if row["header"] else "td"
                inner = "".join(self._convert_blocks(list(tc.iterchildren()))) or "<p></p>"
                out.append(f"<{ctag}{(' ' + ' '.join(attrs)) if attrs else ''}>{inner}</{ctag}>")
            out.append("</tr>")
        out.append("</tbody></table>")
        return "".join(out)


def docx_to_html(data: bytes) -> ImportResult:
    importer = DocxImporter(data)
    return importer.convert()
