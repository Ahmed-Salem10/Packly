import { describe, expect, it } from "vitest";
import styles from "../styles.css?raw";

/** iOS Safari zooms into a focused field whose text is under 16px. */
const sources = import.meta.glob<string>("../**/*.tsx", { query: "?raw", import: "default", eager: true });

describe("form field text size", () => {
  it("is at least 16px on touch screens", () => {
    expect(styles).toMatch(/@media \(pointer: coarse\) \{\s*:root \{\s*--text-field: max\(1rem, 16px\);/);
  });

  it("uses the field size, not the body size, on every bordered full-width control", () => {
    const controls = Object.entries(sources).flatMap(([file, text]) =>
      [...text.matchAll(/"[^"]*w-full rounded-control border [^"]*px-3[^"]*"/g)].map((m) => ({ file, classes: m[0] })),
    );
    expect(controls.length).toBeGreaterThanOrEqual(5);
    for (const { file, classes } of controls) {
      expect(classes, file).toContain("text-field");
      expect(classes, file).not.toContain("text-body");
    }
  });
});
