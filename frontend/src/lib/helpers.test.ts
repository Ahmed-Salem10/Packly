import { describe, expect, it } from "vitest";
import { ApiError, SessionError } from "../api/http";
import { latinDigits } from "../auth/SignInFlow";
import { safeNext } from "../pages/AuthPage";
import { formatSeconds, messageFor, SIGNED_OUT_MESSAGE } from "./messages";

describe("safeNext", () => {
  it.each([
    [null, "/"],
    ["", "/"],
    ["/organizations/1", "/organizations/1"],
    ["https://evil.example", "/"],
    ["//evil.example", "/"],
    ["/\\evil.example", "/"],
    ["javascript:alert(1)", "/"],
  ])("%s → %s", (raw, expected) => {
    expect(safeNext(raw)).toBe(expected);
  });
});

describe("latinDigits", () => {
  it("converts Arabic-Indic and Persian digits", () => {
    expect(latinDigits("١٢٣٤٥٦")).toBe("123456");
    expect(latinDigits("۰۹")).toBe("09");
    expect(latinDigits("12a")).toBe("12a");
  });
});

describe("messageFor", () => {
  it("never shows server text", () => {
    const err = new ApiError(400, "weird_code", "rid", null, null);
    expect(messageFor(err)).not.toContain("weird_code");
  });
  it("uses Retry-After for rate limits", () => {
    expect(messageFor(new ApiError(429, "rate_limited", null, 120, null))).toContain("2 دقيقة");
  });
  it("maps a signed-out session", () => {
    expect(messageFor(new SessionError({ kind: "signed_out" }))).toBe(SIGNED_OUT_MESSAGE);
  });
  it("treats 503 as unavailable, not signed out", () => {
    expect(messageFor(new ApiError(503, "service_unavailable", null, null))).not.toBe(SIGNED_OUT_MESSAGE);
  });
  it("formats seconds", () => {
    expect(formatSeconds(1)).toBe("ثانية واحدة");
    expect(formatSeconds(45)).toBe("45 ثانية");
    expect(formatSeconds(60)).toBe("دقيقة واحدة");
  });
});
