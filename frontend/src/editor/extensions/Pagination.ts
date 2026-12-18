import { Extension } from "@tiptap/core";
import { Plugin, PluginKey } from "@tiptap/pm/state";
import { Decoration, DecorationSet, type EditorView } from "@tiptap/pm/view";
import type { Layout } from "../../api/types";
import { PAGE_GAP_PX, pageMetrics, renderHeaderFooter } from "../../utils/layout";

/**
 * Word-like pagination on top of a single ProseMirror document.
 *
 * After each layout pass the top-level blocks are measured; when a block would
 * overflow the printable height of the current page a non-editable "page gap"
 * widget is inserted before it. The widget fills the rest of the page, draws the
 * footer of that page, the grey gap, and the header of the next page, so every
 * page has the exact physical size of the chosen paper. Hard page breaks force a
 * new page. Tables taller than the remaining space are split between rows: the
 * gap is then rendered as a table row so the table continues on the next page.
 * Measuring is throttled with requestAnimationFrame so typing stays fast even in
 * long documents.
 */

export interface PaginationOptions {
  getLayout: () => Layout;
  onPagesChange: (pages: number) => void;
  onHeaderFooterClick: (part: "header" | "footer") => void;
  /** In the continuous Normal view pages are still counted, but no page gaps are drawn. */
  isPageView: () => boolean;
}

interface Break {
  pos: number;
  fill: number;
  page: number; // page number that ends at this break
  tableColumns?: number; // set when the break falls between two rows of a table
}

interface PaginationState {
  breaks: Break[];
  pages: number;
  version: number;
  forced: boolean;
}

export const paginationKey = new PluginKey<PaginationState>("pagination");

function headerFooterHtml(layout: Layout, part: "header" | "footer", page: number, pages: number): string {
  let html = renderHeaderFooter(layout[part], page, pages);
  const pn = layout.pageNumbers;
  if (pn.enabled && pn.position === part) {
    const text = renderHeaderFooter(pn.format || "{PAGE}", page, pages).replace(/</g, "&lt;");
    html += `<p class="wp-page-number" style="text-align:${pn.alignment}">${text}</p>`;
  }
  return html;
}

function gapWidget(view: EditorView, br: Break, pages: number, options: PaginationOptions): HTMLElement {
  if (br.tableColumns) {
    // Inside a table the gap must itself be a row; the inner gap spans the whole page width.
    const row = document.createElement("tr");
    row.className = "wp-table-gap";
    row.contentEditable = "false";
    const cell = document.createElement("td");
    cell.colSpan = br.tableColumns;
    cell.appendChild(gapWidget(view, { ...br, tableColumns: undefined }, pages, options));
    row.appendChild(cell);
    return row;
  }
  const layout = options.getLayout();
  const m = pageMetrics(layout);
  const el = document.createElement("div");
  el.className = "wp-page-gap";
  el.contentEditable = "false";
  el.style.marginLeft = `-${m.marginLeft}px`;
  el.style.marginRight = `-${m.marginRight}px`;
  el.innerHTML = `
    <div class="wp-page-fill" style="height:${Math.max(0, br.fill)}px"></div>
    <div class="wp-page-footer" style="height:${m.marginBottom}px;padding:0 ${m.marginRight}px 0 ${m.marginLeft}px"></div>
    <div class="wp-page-separator" style="height:${PAGE_GAP_PX}px"><span>Page ${br.page + 1}</span></div>
    <div class="wp-page-header" style="height:${m.marginTop}px;padding:0 ${m.marginRight}px 0 ${m.marginLeft}px"></div>`;
  const footer = el.querySelector(".wp-page-footer") as HTMLElement;
  const header = el.querySelector(".wp-page-header") as HTMLElement;
  footer.innerHTML = `<div class="wp-hf-content">${headerFooterHtml(layout, "footer", br.page, pages)}</div>`;
  header.innerHTML = `<div class="wp-hf-content">${headerFooterHtml(layout, "header", br.page + 1, pages)}</div>`;
  footer.addEventListener("dblclick", () => options.onHeaderFooterClick("footer"));
  header.addEventListener("dblclick", () => options.onHeaderFooterClick("header"));
  el.addEventListener("mousedown", (e) => e.preventDefault());
  void view;
  return el;
}

function measure(view: EditorView, layout: Layout): { breaks: Break[]; pages: number } {
  const m = pageMetrics(layout);
  const columns = Math.max(1, layout.columns || 1);
  const capacity = m.contentHeight;
  const breaks: Break[] = [];
  let used = 0;
  let page = 1;
  let forceBreak = false;
  const doc = view.state.doc;
  doc.forEach((node, offset) => {
    const dom = view.nodeDOM(offset) as HTMLElement | null;
    if (!dom || !(dom instanceof HTMLElement)) return;
    if (node.type.name === "pageBreak") {
      forceBreak = true;
      used += dom.offsetHeight;
      return;
    }
    const style = window.getComputedStyle(dom);
    const height = (dom.offsetHeight + parseFloat(style.marginTop || "0") + parseFloat(style.marginBottom || "0")) / columns;
    if (node.type.name === "table" && columns === 1 && (forceBreak || used + height > capacity + 0.5)) {
      // Split the table between rows instead of pushing it whole to the next page or letting it overflow.
      const tableEl = (dom.matches("table") ? dom : dom.querySelector("table")) as HTMLElement | null;
      const tableStyle = tableEl ? window.getComputedStyle(tableEl) : style;
      const marginTop = parseFloat(style.marginTop || "0") + (tableEl !== dom ? parseFloat(tableStyle.marginTop || "0") : 0);
      const marginBottom = parseFloat(style.marginBottom || "0") + (tableEl !== dom ? parseFloat(tableStyle.marginBottom || "0") : 0);
      let tableColumns = 0;
      node.firstChild?.forEach((cell) => { tableColumns += Number(cell.attrs.colspan) || 1; });
      tableColumns = Math.max(1, tableColumns);
      if (forceBreak) {
        breaks.push({ pos: offset, fill: Math.max(0, capacity - used), page });
        page += 1;
        used = 0;
        forceBreak = false;
      }
      used += marginTop;
      let first = true;
      node.forEach((_row, rowOffset) => {
        const rowPos = offset + 1 + rowOffset;
        const rowDom = view.nodeDOM(rowPos) as HTMLElement | null;
        const rowHeight = rowDom instanceof HTMLElement ? rowDom.offsetHeight : 0;
        if (used > 0 && used + rowHeight > capacity + 0.5) {
          if (first) {
            // Not even the first row fits: start the whole table on the next page.
            breaks.push({ pos: offset, fill: Math.max(0, capacity - (used - marginTop)), page });
            used = marginTop;
          } else {
            breaks.push({ pos: rowPos, fill: Math.max(0, capacity - used), page, tableColumns });
            used = 0;
          }
          page += 1;
        }
        used += rowHeight;
        while (used > capacity + 0.5 && rowHeight > capacity) { // a single row taller than a page
          used -= capacity;
          page += 1;
        }
        first = false;
      });
      used += marginBottom;
      return;
    }
    if (forceBreak || (used > 0 && used + height > capacity + 0.5)) {
      breaks.push({ pos: offset, fill: Math.max(0, capacity - used), page });
      page += 1;
      used = 0;
      forceBreak = false;
    }
    used += height;
    // Blocks taller than a page (very large tables/images) overflow onto the following page(s).
    while (used > capacity + 0.5 && height > capacity) {
      used -= capacity;
      page += 1;
    }
  });
  if (forceBreak) {
    breaks.push({ pos: doc.content.size, fill: Math.max(0, capacity - used), page });
    page += 1;
    used = 0;
  }
  return { breaks, pages: page };
}

function sameBreaks(a: Break[], b: Break[]) {
  if (a.length !== b.length) return false;
  return a.every((x, i) => x.pos === b[i].pos && Math.abs(x.fill - b[i].fill) < 1 && x.page === b[i].page
    && x.tableColumns === b[i].tableColumns);
}

export const Pagination = Extension.create<PaginationOptions>({
  name: "pagination",

  addOptions() {
    return {
      getLayout: () => { throw new Error("getLayout not configured"); },
      onPagesChange: () => undefined,
      onHeaderFooterClick: () => undefined,
      isPageView: () => true,
    };
  },

  addProseMirrorPlugins() {
    const options = this.options;
    return [
      new Plugin<PaginationState>({
        key: paginationKey,
        state: {
          init: () => ({ breaks: [], pages: 1, version: 0, forced: false }),
          apply(tr, value) {
            const meta = tr.getMeta(paginationKey) as { breaks: Break[]; pages: number; forced?: boolean } | undefined;
            if (meta) return { breaks: meta.breaks, pages: meta.pages, version: value.version + 1, forced: !!meta.forced };
            if (tr.docChanged) {
              return { ...value, breaks: value.breaks.map((b) => ({ ...b, pos: tr.mapping.map(b.pos, -1) })) };
            }
            return value;
          },
        },
        props: {
          decorations(state) {
            const s = paginationKey.getState(state);
            if (!s || !s.breaks.length || !options.isPageView()) return null;
            const decos = s.breaks.map((br) =>
              Decoration.widget(br.pos, (view) => gapWidget(view, br, s.pages, options), {
                side: -1, key: `pg-${br.page}-${Math.round(br.fill)}-${s.pages}-${s.version}-${br.tableColumns ?? 0}`, ignoreSelection: true,
              }));
            return DecorationSet.create(state.doc, decos);
          },
        },
        view(editorView) {
          let frame = 0;
          let lastPages = 0;
          const schedule = () => {
            cancelAnimationFrame(frame);
            frame = requestAnimationFrame(() => {
              if (!editorView.dom.isConnected) return;
              const result = measure(editorView, options.getLayout());
              const current = paginationKey.getState(editorView.state);
              if (current && !current.forced && sameBreaks(current.breaks, result.breaks) && current.pages === result.pages) {
                if (lastPages !== result.pages) { lastPages = result.pages; options.onPagesChange(result.pages); }
                return;
              }
              editorView.dispatch(editorView.state.tr.setMeta(paginationKey, result).setMeta("addToHistory", false));
              if (lastPages !== result.pages) {
                lastPages = result.pages;
                options.onPagesChange(result.pages);
              }
            });
          };
          const resizeObserver = typeof ResizeObserver !== "undefined" ? new ResizeObserver(schedule) : null;
          resizeObserver?.observe(editorView.dom);
          schedule();
          // Images change height once loaded.
          const onLoad = (e: Event) => { if ((e.target as HTMLElement).tagName === "IMG") schedule(); };
          editorView.dom.addEventListener("load", onLoad, true);
          return {
            update(view, prevState) {
              const forced = paginationKey.getState(view.state)?.forced && !paginationKey.getState(prevState)?.forced;
              if (view.state.doc !== prevState.doc || forced) schedule();
            },
            destroy() {
              cancelAnimationFrame(frame);
              resizeObserver?.disconnect();
              editorView.dom.removeEventListener("load", onLoad, true);
            },
          };
        },
      }),
    ];
  },
});

/** Force a re-measure (e.g. after page size / margins change). */
export function relayout(view: EditorView) {
  view.dispatch(view.state.tr.setMeta(paginationKey, { breaks: [], pages: 1, forced: true }).setMeta("addToHistory", false));
}
