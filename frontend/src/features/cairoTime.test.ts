import { describe, expect, it } from "vitest";
import {
  cairoInputs,
  cairoWallToInstant,
  remaining,
  toCairoIso,
} from "./cairoTime";

// U-06 (frontend half): the same fixtures the backend checks in PostgreSQL
// (tests/phase5/test_rfq_constraints.py::test_u06_*).
describe("Cairo wall time", () => {
  it.each([
    ["2026-01-10", "23:59", "2026-01-10T21:59:00.000Z"],
    ["2026-07-10", "23:59", "2026-07-10T20:59:00.000Z"],
    ["2026-04-23", "23:59", "2026-04-23T21:59:00.000Z"],
    ["2026-04-24", "01:00", "2026-04-23T22:00:00.000Z"],
    ["2026-10-29", "23:59", "2026-10-29T21:59:00.000Z"],
  ])("%s %s → %s", (date, time, iso) => {
    expect(cairoWallToInstant(date, time)?.toISOString()).toBe(iso);
  });

  it("refuses a wall time skipped by the spring change", () => {
    expect(cairoWallToInstant("2026-04-24", "00:30")).toBeNull();
  });

  it("maps an ambiguous autumn time to its second occurrence", () => {
    expect(cairoWallToInstant("2026-10-29", "23:30")?.toISOString()).toBe(
      "2026-10-29T21:30:00.000Z",
    );
  });

  it("refuses malformed input", () => {
    expect(cairoWallToInstant("2026-13-01", "10:00")).toBeNull();
    expect(cairoWallToInstant("2026-01-01", "25:00")).toBeNull();
    expect(cairoWallToInstant("", "")).toBeNull();
  });

  it("writes RFC 3339 with Cairo's explicit offset", () => {
    expect(toCairoIso(new Date("2026-04-23T22:00:00Z"))).toBe(
      "2026-04-24T01:00:00+03:00",
    );
    expect(toCairoIso(new Date("2026-10-29T21:00:00Z"))).toBe(
      "2026-10-29T23:00:00+02:00",
    );
  });

  it("round-trips the inputs", () => {
    expect(cairoInputs("2026-07-10T09:15:00Z")).toEqual({
      date: "2026-07-10",
      time: "12:15",
    });
    expect(cairoInputs(null)).toEqual({ date: "", time: "" });
  });

  it("counts down against the server clock", () => {
    expect(remaining("2026-05-01T12:00:00Z", "2026-05-01T12:00:00Z")).toBe(
      "انتهى الموعد",
    );
    expect(remaining("2026-05-01T12:00:00Z", "2026-05-01T11:30:00Z")).toBe(
      "متبقٍ 30 دقيقة",
    );
    expect(remaining("2026-05-04T12:00:00Z", "2026-05-01T12:00:00Z")).toBe(
      "متبقٍ 3 يوم",
    );
  });
});
