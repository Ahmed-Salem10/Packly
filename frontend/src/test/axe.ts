import axe from "axe-core";
import { expect } from "vitest";

/**
 * Fails on serious or critical axe violations (WCAG 2.0/2.1 A and AA rules),
 * the same bar as the browser tests (e2e/helpers.ts). jsdom has no layout, so
 * rules that need rendering (colour contrast) are covered by the browser tests.
 */
export async function expectNoSeriousAxeViolations(root: Element): Promise<void> {
  const result = await axe.run(root, {
    runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21aa"] },
    rules: { "color-contrast": { enabled: false } },
  });
  const serious = result.violations.filter(
    (v) => v.impact === "serious" || v.impact === "critical",
  );
  expect(serious.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
}
