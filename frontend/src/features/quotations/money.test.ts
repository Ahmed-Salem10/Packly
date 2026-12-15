import { describe, expect, it } from "vitest";
import { formatMoney, formatUnitPrice, previewLineTotal, previewSum } from "./money";

describe("quotation money previews", () => {
  it.each([
    ["1", "0.005", "0.01"],
    ["1", "0.0049", "0.00"],
    ["1000", "2.5", "2500.00"],
    ["1.333", "1.2345", "1.65"],
    ["2", "0.0025", "0.01"],
  ])("line %s × %s = %s (half up, like the server)", (q, p, total) => {
    expect(previewLineTotal(q, p)).toBe(total);
  });

  it("refuses malformed or over-precise input", () => {
    expect(previewLineTotal("1.2345", "1")).toBeNull();
    expect(previewLineTotal("1", "1.00001")).toBeNull();
    expect(previewLineTotal("-1", "1")).toBeNull();
    expect(previewSum(["1.00", "x"])).toBeNull();
  });

  it("sums two-decimal strings exactly", () => {
    expect(previewSum(["0.10", "0.20"])).toBe("0.30");
  });

  it("formats in ar-EG with two or up to four decimals", () => {
    expect(formatMoney("2500")).toContain("٢٬٥٠٠٫٠٠");
    expect(formatUnitPrice("2.5")).toContain("٢٫٥٠");
    expect(formatUnitPrice("1.2345")).toContain("١٫٢٣٤٥");
    expect(formatMoney(null)).toBe("—");
  });
});
