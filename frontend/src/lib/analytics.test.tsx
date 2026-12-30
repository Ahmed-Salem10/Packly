import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "../auth/AuthProvider";
import { session } from "../auth/session";
import { WithHelp } from "../components/HelpButton";
import { actionOf, pageLocation, pagePath, track, trackRequest } from "./analytics";

const ID = "0198c1f2-7a3b-7c4d-8e5f-0a1b2c3d4e5f";
const events = () => (window.dataLayer ?? []).map((e) => e.event);

beforeEach(() => {
  window.dataLayer = [];
  window.history.replaceState(null, "", "/");
});

describe("what leaves the page", () => {
  it("replaces ids and keeps only campaign parameters", () => {
    expect(pagePath(`/o/${ID}/rfqs/${ID}/edit`)).toBe("/o/:id/rfqs/:id/edit");
    expect(pagePath("/someone@example.com")).toBe("/:id");
    expect(pageLocation(new URL(`https://packlyglobal.com/login?next=%2Fo%2F${ID}&utm_source=tiktok&email=a@b.c`)))
      .toBe("https://packlyglobal.com/login?utm_source=tiktok");
  });

  it("names finished actions, and says nothing of the rest", () => {
    expect(actionOf("POST", `/v1/organizations/${ID}/rfqs/${ID}/publish`)).toBe("rfq_published");
    expect(actionOf("POST", `/v1/organizations/${ID}/rfq-invitations/${ID}/quotation/submit`)).toBe("quotation_submitted");
    expect(actionOf("POST", `/v1/organizations/${ID}/orders/${ID}/request-completion`)).toBe("order_request_completion");
    expect(actionOf("POST", `/v1/organizations/${ID}/orders/${ID}/messages`)).toBe("order_message_sent");
    for (const [method, path] of [
      ["GET", `/v1/organizations/${ID}`],
      ["PUT", `/v1/organizations/${ID}/designs/${ID}`],
      ["POST", `/v1/organizations/${ID}/orders/${ID}/messages/seen`],
      ["PUT", `/v1/admin/organizations/${ID}/suspension`],
    ] as const) expect(actionOf(method, path), path).toBeNull();
  });

  it("never passes on what was typed", () => {
    const secret = { email: "a@b.c", code: "123456", name: "Mona", password: "hunter22", phone: "010", organization: { name: "X", type: "factory" } };
    trackRequest("POST", "/v1/auth/register", secret);
    trackRequest("POST", "/v1/auth/login", secret, "invalid_credentials");
    expect(window.dataLayer?.[0]).toMatchObject({ event: "sign_up", account_type: "factory", method: "email" });
    expect(window.dataLayer?.[1]).toMatchObject({ event: "action_failed", action: "login", error_code: "invalid_credentials" });
    expect(JSON.stringify(window.dataLayer)).not.toMatch(/a@b|123456|Mona|hunter|010/);
  });

  it("clears the previous event's values, which GTM would otherwise keep", () => {
    track("rfq_step", { step: "specs" });
    track("logout");
    expect(window.dataLayer?.[1]).toHaveProperty("step", undefined);
  });

  it("never breaks the page when the tag manager does", () => {
    window.dataLayer = { push: () => { throw new Error("blocked"); } } as never;
    expect(() => { track("logout"); }).not.toThrow();
  });
});

describe("page views", () => {
  function open(result: "ok" | "signed_out", start: string) {
    vi.spyOn(session, "refreshAccessToken").mockResolvedValue({ kind: result });
    const router = createMemoryRouter(
      [{ element: <WithHelp />, children: [{ path: "*", element: <p>page</p> }] }],
      { initialEntries: [start] },
    );
    render(
      <QueryClientProvider client={new QueryClient()}>
        <AuthProvider><RouterProvider router={router} /></AuthProvider>
      </QueryClientProvider>,
    );
    return router;
  }

  it("counts each page once, and again when it is opened again", async () => {
    const router = open("signed_out", "/");
    await waitFor(() => { expect(events()).toEqual(["page_view"]); });
    await act(() => router.navigate("/login?next=%2Fx"));
    await act(() => router.navigate("/login"));
    await act(() => router.navigate("/"));
    expect(events()).toEqual(["page_view", "page_view", "page_view"]);
  });

  it("does not count the stops of a redirect", async () => {
    const router = open("ok", "/");
    await act(async () => { await Promise.resolve(); });
    expect(events()).toEqual([]);
    await act(() => router.navigate("/welcome"));
    expect(events()).toEqual(["page_view"]);
  });

  it("reports the WhatsApp button", async () => {
    open("signed_out", "/start");
    const link = await screen.findByRole("link", { name: /واتساب/ });
    link.addEventListener("click", (e) => { e.preventDefault(); });
    act(() => { link.click(); });
    expect(events()).toContain("whatsapp_click");
  });
});
