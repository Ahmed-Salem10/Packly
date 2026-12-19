import { describe, expect, it } from "vitest";
import { z } from "zod";
import "./zodConfig";

describe("zod configuration (production CSP)", () => {
  it("runs jitless, so the browser is never asked to evaluate code", () => {
    expect(z.config().jitless).toBe(true);
  });
});
