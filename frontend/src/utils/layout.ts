import type { Layout } from "../api/types";

export const MM_TO_PX = 96 / 25.4;
export const PAGE_GAP_PX = 24;

export const PAGE_SIZES: Record<Layout["pageSize"], [number, number]> = {
  A3: [297, 420],
  A4: [210, 297],
  A5: [148, 210],
  Letter: [215.9, 279.4],
  Legal: [215.9, 355.6],
  Executive: [184.2, 266.7],
  B5: [176, 250],
};

export const MARGIN_PRESETS: Record<string, Layout["margins"]> = {
  Normal: { top: 25.4, right: 25.4, bottom: 25.4, left: 25.4 },
  Narrow: { top: 12.7, right: 12.7, bottom: 12.7, left: 12.7 },
  Moderate: { top: 25.4, right: 19.05, bottom: 25.4, left: 19.05 },
  Wide: { top: 25.4, right: 50.8, bottom: 25.4, left: 50.8 },
};

export const DEFAULT_LAYOUT: Layout = {
  pageSize: "A4",
  orientation: "portrait",
  margins: { ...MARGIN_PRESETS.Normal },
  columns: 1,
  header: "",
  footer: "",
  pageNumbers: { enabled: false, position: "footer", alignment: "center", format: "Page {PAGE} of {PAGES}" },
  differentFirstPage: false,
  defaultFont: { family: "Calibri", size: 11 },
};

export function normalizeLayout(layout: Partial<Layout> | null | undefined): Layout {
  return {
    ...DEFAULT_LAYOUT,
    ...(layout || {}),
    margins: { ...DEFAULT_LAYOUT.margins, ...(layout?.margins || {}) },
    pageNumbers: { ...DEFAULT_LAYOUT.pageNumbers, ...(layout?.pageNumbers || {}) },
    defaultFont: { ...DEFAULT_LAYOUT.defaultFont!, ...(layout?.defaultFont || {}) },
  };
}

export interface PageMetrics {
  widthPx: number;
  heightPx: number;
  marginTop: number;
  marginRight: number;
  marginBottom: number;
  marginLeft: number;
  contentHeight: number;
  contentWidth: number;
}

export function pageMetrics(layout: Layout): PageMetrics {
  let [w, h] = PAGE_SIZES[layout.pageSize] || PAGE_SIZES.A4;
  if (layout.orientation === "landscape") [w, h] = [h, w];
  const m = layout.margins;
  const widthPx = w * MM_TO_PX;
  const heightPx = h * MM_TO_PX;
  const marginTop = m.top * MM_TO_PX;
  const marginBottom = m.bottom * MM_TO_PX;
  const marginLeft = m.left * MM_TO_PX;
  const marginRight = m.right * MM_TO_PX;
  return {
    widthPx, heightPx, marginTop, marginRight, marginBottom, marginLeft,
    contentHeight: heightPx - marginTop - marginBottom,
    contentWidth: widthPx - marginLeft - marginRight,
  };
}

export function fontStack(family: string): string {
  const map: Record<string, string> = {
    Calibri: "Calibri, Carlito, 'Segoe UI', Arial, sans-serif",
    Cambria: "Cambria, Caladea, Georgia, serif",
    Arial: "Arial, 'Liberation Sans', Helvetica, sans-serif",
    "Times New Roman": "'Times New Roman', 'Liberation Serif', Times, serif",
    "Courier New": "'Courier New', 'Liberation Mono', monospace",
  };
  return map[family] || `'${family}', Calibri, Arial, sans-serif`;
}

export function renderHeaderFooter(template: string, page: number, pages: number): string {
  return (template || "").replace(/\{PAGE\}/g, String(page)).replace(/\{PAGES\}/g, String(pages));
}

export const FONT_FAMILIES = ["Calibri", "Cambria", "Arial", "Times New Roman", "Georgia", "Verdana", "Tahoma", "Trebuchet MS",
  "Garamond", "Segoe UI", "Courier New", "Consolas"];
