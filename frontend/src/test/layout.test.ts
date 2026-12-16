import { describe, expect, it } from "vitest";
import { DEFAULT_LAYOUT, MM_TO_PX, normalizeLayout, pageMetrics, renderHeaderFooter } from "../utils/layout";
import { formatBytes } from "../utils/format";

describe("page layout", () => {
  it("computes A4 portrait metrics in pixels", () => {
    const m = pageMetrics(DEFAULT_LAYOUT);
    expect(Math.round(m.widthPx)).toBe(Math.round(210 * MM_TO_PX));
    expect(Math.round(m.heightPx)).toBe(Math.round(297 * MM_TO_PX));
    expect(m.contentHeight).toBeCloseTo(m.heightPx - m.marginTop - m.marginBottom, 3);
  });

  it("swaps dimensions for landscape", () => {
    const m = pageMetrics({ ...DEFAULT_LAYOUT, orientation: "landscape" });
    expect(m.widthPx).toBeGreaterThan(m.heightPx);
  });

  it("fills in missing layout fields", () => {
    const layout = normalizeLayout({ pageSize: "Letter" });
    expect(layout.pageSize).toBe("Letter");
    expect(layout.margins).toEqual(DEFAULT_LAYOUT.margins);
    expect(layout.pageNumbers.enabled).toBe(DEFAULT_LAYOUT.pageNumbers.enabled);
  });

  it("renders page number fields in headers and footers", () => {
    expect(renderHeaderFooter("<p>Page {PAGE} of {PAGES}</p>", 2, 5)).toBe("<p>Page 2 of 5</p>");
  });

  it("formats file sizes", () => {
    expect(formatBytes(1536)).toBe("1.5 KB");
  });
});
