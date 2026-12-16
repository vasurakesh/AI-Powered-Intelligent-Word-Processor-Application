"""Editor HTML -> PDF using WeasyPrint (fully offline).

Page size, orientation, margins, columns, headers, footers and page numbers are
mapped to CSS Paged Media. Remote resources are never fetched: only document
assets (resolved through the supplied callback) and data: URIs are allowed.
"""
from __future__ import annotations

import base64
import html as html_lib
import re
from typing import Callable

from .docx_import import PAGE_SIZES_MM

FONT_FALLBACKS = {
    "calibri": "Calibri, Carlito, 'Liberation Sans', Arial, sans-serif",
    "cambria": "Cambria, Caladea, 'Liberation Serif', serif",
    "arial": "Arial, 'Liberation Sans', sans-serif",
    "times new roman": "'Times New Roman', 'Liberation Serif', serif",
    "courier new": "'Courier New', 'Liberation Mono', monospace",
}

BASE_CSS = """
body { margin: 0; color: #000; }
p { margin: 0 0 8pt 0; line-height: 1.15; }
h1 { font-size: 20pt; margin: 12pt 0 6pt; } h2 { font-size: 16pt; margin: 10pt 0 6pt; }
h3 { font-size: 14pt; margin: 8pt 0 4pt; } h4, h5, h6 { font-size: 12pt; margin: 8pt 0 4pt; }
h1, h2, h3, h4, h5, h6 { color: #1f3864; font-weight: bold; break-after: avoid; }
table { border-collapse: collapse; width: 100%; margin: 6pt 0; table-layout: fixed; }
td, th { border: 1px solid #999; padding: 3pt 5pt; vertical-align: top; }
td p, th p { margin: 0; }
th { background: #f2f2f2; font-weight: bold; }
img { max-width: 100%; height: auto; }
blockquote { margin: 6pt 0 6pt 24pt; padding-left: 8pt; border-left: 3px solid #ccc; color: #444; }
pre, code { font-family: 'Courier New', 'Liberation Mono', monospace; font-size: 10pt; }
pre { background: #f5f5f5; padding: 6pt; white-space: pre-wrap; }
ul, ol { margin: 0 0 8pt 0; padding-left: 24pt; } li p { margin: 0; }
a { color: #0563c1; }
ins[data-type=insertion] { color: #1a7f37; text-decoration: underline; }
del[data-type=deletion] { color: #c62828; }
[data-unsupported] { background: #fff3cd; color: #7a5b00; }
.page-break { break-after: page; height: 0; }
.running-header { position: running(header); }
.running-footer { position: running(footer); }
.running-header p, .running-footer p { margin: 0; }
"""

_ASSET_RE = re.compile(r"^/api/documents/[0-9a-f-]{36}/assets/[0-9a-f-]{36}/?$")


def sniff_image_type(data: bytes) -> str:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:2] == b"BM":
        return "image/bmp"
    return "application/octet-stream"


def font_stack(family: str) -> str:
    return FONT_FALLBACKS.get(family.strip().lower(), f"'{family}', 'Liberation Sans', sans-serif")


def _hf_html(template: str, cls: str) -> str:
    # {PAGE}/{PAGES} become CSS counters via spans styled with ::after content.
    content = template.replace("{PAGE}", '<span class="pg"></span>').replace("{PAGES}", '<span class="pgs"></span>')
    return f'<div class="{cls}">{content}</div>'


def build_print_html(body_html: str, layout: dict | None, title: str = "") -> str:
    layout = layout or {}
    w, h = PAGE_SIZES_MM.get(layout.get("pageSize", "A4"), PAGE_SIZES_MM["A4"])
    if layout.get("orientation") == "landscape":
        w, h = h, w
    m = layout.get("margins") or {}
    top, right, bottom, left = (float(m.get(k, 25.4)) for k in ("top", "right", "bottom", "left"))
    font = layout.get("defaultFont") or {"family": "Calibri", "size": 11}
    cols = int(layout.get("columns") or 1)
    header = (layout.get("header") or "").strip()
    footer = (layout.get("footer") or "").strip()
    pn = layout.get("pageNumbers") or {}
    margin_boxes = []
    if header:
        margin_boxes.append("@top-center { content: element(header); width: 100%; vertical-align: bottom; }")
    if footer:
        margin_boxes.append("@bottom-center { content: element(footer); width: 100%; vertical-align: top; }")
    if pn.get("enabled"):
        position = "top" if pn.get("position") == "header" else "bottom"
        align = {"left": "left", "right": "right"}.get(pn.get("alignment"), "center")
        fmt = (pn.get("format") or "Page {PAGE} of {PAGES}")
        css_content = []
        for token in re.split(r"(\{PAGE\}|\{PAGES\})", fmt):
            if token == "{PAGE}":
                css_content.append("counter(page)")
            elif token == "{PAGES}":
                css_content.append("counter(pages)")
            elif token:
                css_content.append('"' + token.replace('"', '\\"') + '"')
        box = f"@{position}-{align}"
        if (position == "top" and header and align == "center") or (position == "bottom" and footer and align == "center"):
            box = f"@{position}-right"
        margin_boxes.append(f"{box} {{ content: {' '.join(css_content) or 'counter(page)'}; font-size: 9pt; }}")
    page_css = (
        f"@page {{ size: {w}mm {h}mm; margin: {top}mm {right}mm {bottom}mm {left}mm; "
        + " ".join(margin_boxes) + " }"
    )
    body_css = f"body {{ font-family: {font_stack(font.get('family', 'Calibri'))}; font-size: {float(font.get('size', 11))}pt; }}"
    if cols > 1:
        body_css += f" .content {{ column-count: {cols}; column-gap: 12mm; }}"
    counters = ".pg::after { content: counter(page); } .pgs::after { content: counter(pages); }"
    body = body_html.replace('data-type="page-break"', 'data-type="page-break" class="page-break"')
    running = (_hf_html(header, "running-header") if header else "") + (_hf_html(footer, "running-footer") if footer else "")
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        f"<title>{html_lib.escape(title)}</title>"
        f"<style>{BASE_CSS}{page_css}{body_css}{counters}</style></head>"
        f"<body>{running}<div class='content'>{body}</div></body></html>"
    )


def html_to_pdf(body_html: str, layout: dict | None, title: str = "",
                resolve_image: Callable[[str], "bytes | None"] | None = None) -> bytes:
    from weasyprint import HTML  # imported lazily: heavy
    from weasyprint.urls import URLFetcher, URLFetcherResponse

    class OfflineFetcher(URLFetcher):
        """Serves data: URIs and document assets only. Never contacts the network."""

        def fetch(self, url, headers=None):
            if url.startswith("data:"):
                header, _, payload = url.partition(",")
                mime = header[5:].split(";")[0] or "application/octet-stream"
                data = base64.b64decode(payload) if ";base64" in header else payload.encode()
                return URLFetcherResponse(url, data, {"Content-Type": mime})
            path = url
            if "://" in url:
                path = "/" + url.split("://", 1)[1].split("/", 1)[-1]
            if resolve_image and _ASSET_RE.match(path.split("?")[0]):
                data = resolve_image(path.split("?")[0])
                if data:
                    return URLFetcherResponse(url, data, {"Content-Type": sniff_image_type(data)})
            raise ValueError(f"Blocked external resource: {url[:100]}")

    document = HTML(string=build_print_html(body_html, layout, title), url_fetcher=OfflineFetcher(),
                    base_url="http://localhost/")
    return document.write_pdf()
