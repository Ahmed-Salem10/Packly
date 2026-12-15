import { screen, within } from "@testing-library/react";
import { expect } from "vitest";

/**
 * Regression (Firefox page crash in the axe scan, Phase 5): a named page
 * section carries its visible heading text in `aria-label`, never
 * `aria-labelledby`. With `aria-labelledby` on these sections Playwright's
 * Firefox page process crashed during axe scans (rfq, quotations and award
 * specs: 9 of 9 runs, and 5 of 5 with Firefox accessibility disabled); with
 * `aria-label` carrying the same text, 15 of 15 runs passed with every axe
 * rule on. Same workaround as the Phase 4 factory dashboard (`f2d73d6`).
 *
 * Finds the region by its exact name and checks that it is a `<section>`
 * named by `aria-label` equal to that name, without `aria-labelledby`, and
 * that it contains its own visible heading with the same text.
 */
export function expectLabelledRegion(name: string, level: 2 | 3 = 2): HTMLElement {
  const region = screen.getByRole("region", { name });
  expect(region.tagName).toBe("SECTION");
  expect(region.getAttribute("aria-label")).toBe(name);
  expect(region.hasAttribute("aria-labelledby")).toBe(false);
  const heading = within(region).getByRole("heading", { level, name });
  expect(heading).toBeVisible();
  expect(heading.textContent.trim()).toBe(name);
  expect(heading.closest("section")).toBe(region);
  return region;
}
