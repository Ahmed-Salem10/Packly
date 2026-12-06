import { describe, expect, it } from "vitest";
import { buttonClass } from "../components/ui";
import css from "../styles.css?raw";

/**
 * WCAG AA text contrast (4.5:1 for normal-size text) for colour pairs that
 * only appear in an interaction state (hover, keyboard highlight). jsdom has
 * no layout, so axe's colour-contrast rule cannot run in unit tests, and the
 * browser tests only see a state when the pointer happens to rest on the
 * element: CI WebKit once caught the danger button's hover text at 4.41:1.
 * Each pair is read from the design tokens in `styles.css`, so changing a
 * token re-checks every state that uses it.
 */
function token(name: string): string {
  const match = new RegExp(`--color-${name}:\\s*(#[0-9a-fA-F]{6})\\s*;`).exec(css);
  if (!match?.[1]) throw new Error(`token --color-${name} not found`);
  return match[1];
}

function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  }) as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function ratio(fg: string, bg: string): number {
  const [hi, lo] = [luminance(fg), luminance(bg)].sort((a, b) => b - a) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
}

// [where, text token, background token]
const PAIRS: [string, string, string][] = [
  ["danger button", "error", "surface-lowest"],
  ["danger button, hover", "on-error-container", "error-container"],
  ["destructive menu item", "error", "surface-lowest"],
  ["destructive menu item, highlighted", "on-error-container", "surface-low"],
  ["secondary button, hover", "on-surface", "surface-low"],
  ["ghost button, hover", "on-surface", "surface-low"],
  ["neutral badge", "on-surface-variant", "surface-low"],
  ["warning badge", "on-warning-container", "warning-container"],
  ["success badge", "on-success-container", "success-container"],
  ["primary badge", "on-primary-container", "primary-container"],
  ["error notice", "on-error-container", "error-container"],
];

describe("state colour contrast", () => {
  it.each(PAIRS)("%s meets 4.5:1", (_where, fg, bg) => {
    expect(ratio(token(fg), token(bg))).toBeGreaterThanOrEqual(4.5);
  });

  it("the danger button darkens its text on hover", () => {
    expect(buttonClass("danger")).toContain("hover:text-on-error-container");
  });

  it("documents why the hover and highlight states change the text colour", () => {
    // The plain error red on the light error and surface backgrounds is
    // below AA, which is exactly what the two state classes avoid.
    expect(ratio(token("error"), token("error-container"))).toBeLessThan(4.5);
    expect(ratio(token("error"), token("surface-low"))).toBeLessThan(4.5);
  });
});
