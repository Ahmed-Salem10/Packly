/**
 * Phase 6A closure: expectAccessible names the offending element on failure.
 * Real axe on a fixed page (setContent; no app): the assertion still fails on
 * a serious violation, and its message carries the selector, the HTML and,
 * for color-contrast, the measured colours and ratio.
 *
 * The fixture page is LTR on purpose. With axe-core 4.14.1, Firefox does
 * not report low-contrast text in an RTL page as a violation: it marks it
 * "incomplete" (elmPartiallyObscured), or for Arabic text returns nothing,
 * while Chromium and WebKit report the violation (measured 2026-12-17). In
 * this RTL app, contrast is therefore effectively checked by the Chromium
 * and WebKit runs; this fixture is one all three browsers measure.
 */
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { formatViolations, reportViolations } from "./axeReport";
import { expectAccessible } from "./helpers";

const PAGE = (body: string) =>
  `<!doctype html><html lang="en" dir="ltr"><head><title>axe probe</title></head><body><main>${body}</main></body></html>`;

const LOW = `<h1>Title</h1><p id="faint" style="color:#aaaaaa;background:#ffffff">faint text</p>`;
const GOOD = `<h1>Title</h1><p style="color:#0f172a;background:#ffffff">clear text</p>`;

test("a contrast failure still fails, and names the element with its colours and ratio", async ({ page }) => {
  await page.setContent(PAGE(LOW));
  const error = await expectAccessible(page, "probe").then(
    () => null,
    (e: unknown) => e as Error,
  );
  expect(error, "expectAccessible must still fail on a serious violation").not.toBeNull();
  const message = error?.message ?? "";
  expect(message).toContain("color-contrast: Elements must meet minimum color contrast ratio thresholds");
  expect(message).toContain("#faint");
  expect(message).toContain('id="faint"');
  expect(message).toMatch(/contrast: #aaaaaa on #ffffff = [\d.]+:1 \(needs 4\.5:1; /);
});

test("the report for real axe output carries selector, HTML, summary and contrast data", async ({ page }) => {
  await page.setContent(PAGE(LOW));
  const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  const reports = reportViolations(result.violations.filter((v) => v.id === "color-contrast"));
  expect(reports).toHaveLength(1);
  const [node] = reports[0]?.nodes ?? [];
  expect(node?.target).toBe("#faint");
  expect(node?.html).toContain("faint text");
  expect(node?.summary).toContain("contrast");
  expect(node?.contrast?.fgColor).toBe("#aaaaaa");
  expect(node?.contrast?.bgColor).toBe("#ffffff");
  expect(node?.contrast?.contrastRatio).toBeLessThan(4.5);
  expect(formatViolations(reports)).toContain("• #faint");
});

test("a clean page still passes", async ({ page }) => {
  await page.setContent(PAGE(GOOD));
  await expectAccessible(page, "probe (clean)");
});
