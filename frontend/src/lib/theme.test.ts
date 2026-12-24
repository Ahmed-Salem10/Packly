import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import css from "../styles.css?raw";
import { setTheme, startTheme, useLightOnly, useTheme } from "./theme";

const root = document.documentElement;

afterEach(() => {
  act(() => { setTheme("light"); });
  localStorage.clear();
});

describe("theme", () => {
  it("is dark until chosen, and is remembered", () => {
    startTheme();
    expect(root.dataset.theme).toBe("dark");
    const { result } = renderHook(() => useTheme());
    act(() => { setTheme("light"); });
    expect(result.current).toBe("light");
    expect(root.dataset.theme).toBe("light");
    expect(localStorage.getItem("packly-theme")).toBe("light");
  });

  it("keeps the landing page light and goes back after it", () => {
    act(() => { setTheme("dark"); });
    const landing = renderHook(() => { useLightOnly(); });
    expect(root.dataset.theme).toBe("light");
    landing.unmount();
    expect(root.dataset.theme).toBe("dark");
  });
});

/** The values of the dark block, read from the stylesheet itself. */
const dark = /:root\[data-theme="dark"\] \{([^}]*)\}/.exec(css)?.[1] ?? "";
const color = (name: string) => {
  const hex = new RegExp(`--color-${name}: #([0-9a-f]{6});`).exec(dark)?.[1];
  if (!hex) throw new Error(`no dark value for ${name}`);
  return hex;
};
function luminance(hex: string): number {
  const [r = 0, g = 0, b = 0] = [0, 2, 4].map((i) => {
    const v = parseInt(hex.slice(i, i + 2), 16) / 255;
    return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
function contrast(a: string, b: string): number {
  const [x, y] = [luminance(color(a)), luminance(color(b))];
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
}

describe("dark colours", () => {
  const surfaces = ["surface", "surface-lowest", "surface-low"];
  const text = ["on-surface", "on-surface-variant", "primary", "primary-hover", "navy", "success", "warning", "error"];
  it.each<[string, string]>([
    ...surfaces.flatMap((s) => text.map((t): [string, string] => [t, s])),
    ["on-primary", "primary"],
    ["on-primary", "primary-hover"],
    ["on-success", "success"],
    ...["primary", "success", "warning", "error"].map((c): [string, string] => [`on-${c}-container`, `${c}-container`]),
  ])("%s is readable on %s", (a, b) => {
    expect(contrast(a, b)).toBeGreaterThanOrEqual(4.5);
  });
  it.each(surfaces)("a field border is visible on %s", (s) => {
    expect(contrast("outline", s)).toBeGreaterThanOrEqual(3);
  });
});
