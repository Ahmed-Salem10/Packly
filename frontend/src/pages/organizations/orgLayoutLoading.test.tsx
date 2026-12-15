/**
 * Phase 5, Step 5.5 regression: the organization loading placeholder names
 * itself as a status region. An `aria-label` on a role-less `div` is
 * prohibited (axe `aria-prohibited-attr`); the browser suite met it when a
 * page was audited while its organization was still loading.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api/http";
import { expectNoSeriousAxeViolations } from "../../test/axe";
import { OrgLayout } from "./OrgLayout";

const ORG = "01a2619f-ff91-788b-8fe2-5b315970a873";

afterEach(() => {
  vi.restoreAllMocks();
});

describe("organization loading placeholder", () => {
  it("is a named status region without axe violations", async () => {
    // The organization never arrives: the placeholder stays on screen.
    vi.spyOn(api.organizations, "get").mockReturnValue(new Promise(() => undefined));
    const { container } = render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={[`/o/${ORG}`]}>
          <Routes>
            <Route path="/o/:orgId" element={<OrgLayout />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const placeholder = await screen.findByRole("status", { name: "جارٍ تحميل المنشأة" });
    expect(placeholder).toHaveAttribute("aria-busy", "true");
    await expectNoSeriousAxeViolations(container);
  });
});
