import { describe, expect, it } from "vitest";
import { messageForCode, PHASE_4_CODES } from "./messages";

// The Phase 4 server modules, read as text at test time (Vite glob, raw).
const SOURCES = import.meta.glob<string>(
  [
    "../../../packly/src/packly/modules/catalog/**/*.py",
    "../../../packly/src/packly/modules/files/**/*.py",
    "../../../packly/src/packly/modules/verification/**/*.py",
  ],
  { query: "?raw", import: "default", eager: true },
);
// Codes a person never sees from these modules.
const INTERNAL = new Set(["dummy"]);
// Field names, not codes: `raise vocabulary.unknown("product_type")` raises
// `vocabulary_unknown` for that field.
const FIELD_ARGUMENTS = new Set(["product_type", "packaging_type"]);

/**
 * `AppError("code"` and `_refused("code"` anywhere, and the first string
 * argument of any `raise helper("code"` (for example `validation.invalid`),
 * also across a line break.
 */
function serverCodes(): Set<string> {
  const codes = new Set<string>();
  for (const source of Object.values(SOURCES)) {
    for (const m of source.matchAll(/(?:AppError|_refused)\(\s*"([a-z_]+)"/g)) codes.add(m[1] ?? "");
    for (const m of source.matchAll(/raise\s+[\w.]+\(\s*"([a-z]+_[a-z_]+)"/g)) codes.add(m[1] ?? "");
  }
  return codes;
}

describe("Phase 4 error messages", () => {
  it("reads the server modules (the scan is not empty)", () => {
    expect(Object.keys(SOURCES).length).toBeGreaterThan(10);
    const codes = serverCodes();
    expect(codes.has("scanner_unavailable")).toBe(true);
    expect(codes.has("verification_field_locked")).toBe(true);
    expect(codes.has("file_type_not_allowed")).toBe(true); // via validation.invalid
  });

  it("every code the Phase 4 server modules raise has an Arabic message", () => {
    const missing = [...serverCodes()].filter(
      (c) => !INTERNAL.has(c) && !FIELD_ARGUMENTS.has(c) && messageForCode(c) === undefined,
    );
    expect(missing).toEqual([]);
  });

  it.each(PHASE_4_CODES)("%s has a message", (code) => {
    expect(messageForCode(code)).toBeTruthy();
  });
});
