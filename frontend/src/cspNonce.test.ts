import { afterEach, describe, expect, it } from "vitest";
import { styleNonce } from "./cspNonce";

function withMeta(content: string): Document {
  const doc = document.implementation.createHTMLDocument("t");
  const meta = doc.createElement("meta");
  meta.name = "packly-style-nonce";
  meta.content = content;
  doc.head.append(meta);
  return doc;
}

describe("style nonce (production CSP)", () => {
  afterEach(() => {
    document.head.replaceChildren();
  });

  it("accepts the UUID Caddy writes", () => {
    const uuid = "3f2b8c1e-9a4d-4e6f-8b7a-1c2d3e4f5a6b";
    expect(styleNonce(withMeta(uuid))).toBe(uuid);
  });

  it("ignores the unprocessed template text of the dev server", () => {
    expect(styleNonce(withMeta("{{placeholder `http.request.uuid`}}"))).toBeNull();
  });

  it("ignores a missing tag", () => {
    expect(styleNonce(document.implementation.createHTMLDocument("t"))).toBeNull();
  });
});
