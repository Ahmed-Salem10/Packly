import { describe, expect, it } from "vitest";
import { messageForCode, PHASE_5_CODES } from "./messages";

// The Phase 5 server modules, read as text at test time (Vite glob, raw).
const SOURCES = import.meta.glob<string>(
  [
    "../../../packly/src/packly/modules/sourcing/**/*.py",
    "../../../packly/src/packly/modules/orders/**/*.py",
  ],
  { query: "?raw", import: "default", eager: true },
);

function serverCodes(): Set<string> {
  const codes = new Set<string>();
  for (const source of Object.values(SOURCES)) {
    // AppError(...) and the modules' small helpers (_error, _state).
    for (const m of source.matchAll(/(?:AppError|_error|_state)\(\s*"([a-z_]+)"/g))
      codes.add(m[1] ?? "");
  }
  return codes;
}

describe("Phase 5 error messages", () => {
  it("reads the server modules", () => {
    expect(serverCodes().has("rfq_not_editable")).toBe(true);
  });

  it("every code the sourcing and order modules raise has an Arabic message", () => {
    expect(
      [...serverCodes()].filter((c) => messageForCode(c) === undefined),
    ).toEqual([]);
  });

  it.each(PHASE_5_CODES)("%s has a message", (code) => {
    expect(messageForCode(code)).toBeTruthy();
  });
});
