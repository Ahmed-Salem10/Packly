/**
 * Regression (Firefox page crash): the six dashboard sections are named with
 * `aria-label`, not `aria-labelledby`. With `aria-labelledby` on these
 * sections, Playwright's Firefox page process crashed during the axe scan of
 * the factory home (E2, J1 in CI run 48176720934 and locally; a controlled
 * experiment crashed 8 of 8 with the attribute and 0 of 8 without it). Each
 * section must keep its visible heading text as its region name.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter, Outlet, Route, Routes } from "react-router";
import { describe, expect, it } from "vitest";
import type { FactoryOverview, OrganizationDetail, Verification } from "../../api/http";
import { overviewKey } from "../../features/factory/queries";
import { verificationKey } from "../../features/verification/queries";
import { VOCABULARY_KEY } from "../../features/vocabulary/queries";
import { FactoryDashboard } from "./FactoryDashboard";

const ORG = "0190f2b4-0000-7000-8000-000000000001";

const detail: OrganizationDetail = {
  organization: { id: ORG, name: "مصنع النيل", type: "factory", verified: false, logo_file_id: null, address: null, created_at: "2026-12-05T10:00:00Z" },
  role: "owner",
  member_count: 2,
};
const verification: Verification = {
  state: "unverified",
  required_documents: ["commercial_register", "tax_card"],
  optional_documents: [],
  grant: null,
  open_request: null,
  history: [],
  revocations: [],
};
const overview: FactoryOverview = {
  actions: [],
  capabilities: {
    count: 0,
    inactive_value_entries: [],
    lead_days_max: null,
    lead_days_min: null,
    moq_ranges: [],
    needs_mapping_entries: [],
    packaging_types: [],
  },
  completeness: [{ item: "profile", done: false, required: true }],
  profile_exists: false,
  ready_to_submit: false,
  required_done: 0,
  required_total: 1,
};

// The six sections of the fix, by the stable id of each section's heading,
// with that heading's visible text, which is also the section's region name.
const SECTIONS = [
  { heading: "card-verification", name: "التوثيق" },
  { heading: "card-completeness", name: "اكتمال الملف" },
  { heading: "card-capabilities", name: "المنتجات والخدمات" },
  { heading: "card-documents", name: "المستندات المطلوبة" },
  { heading: "card-actions", name: "الإجراءات المطلوبة" },
  { heading: "card-team", name: "الفريق" },
] as const;

/** A section's heading, found by its stable id. */
function headingById(container: HTMLElement, id: string): HTMLElement {
  const h2 = container.querySelector<HTMLElement>(`h2#${id}`);
  if (!h2) throw new Error(`no heading #${id}`);
  return h2;
}

/** The dashboard section around a heading: Card renders its own unnamed
 *  <section>, so the target is the next <section> outside the card's. */
function sectionOf(heading: HTMLElement): HTMLElement {
  const card = heading.closest("section");
  const section = card?.parentElement?.closest("section");
  if (!(section instanceof HTMLElement)) throw new Error(`no dashboard section around #${heading.id}`);
  return section;
}

function renderDashboard() {
  const c = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  c.setQueryData(verificationKey(ORG), verification);
  c.setQueryData(overviewKey(ORG), overview);
  c.setQueryData(VOCABULARY_KEY, { lists: {}, units: {} });
  return render(
    <QueryClientProvider client={c}>
      <MemoryRouter initialEntries={[`/o/${ORG}`]}>
        <Routes>
          <Route path="/o/:orgId" element={<Outlet context={detail} />}>
            <Route index element={<FactoryDashboard created={false} />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("factory dashboard sections (Firefox crash fix)", () => {
  it.each(SECTIONS)("#$heading: named by aria-label, not aria-labelledby", ({ heading, name }) => {
    const { container } = renderDashboard();
    const h2 = headingById(container, heading);
    expect(h2.textContent.trim()).toBe(name);
    const section = sectionOf(h2);
    expect(section.getAttribute("aria-label")).toBe(name);
    expect(section.hasAttribute("aria-labelledby")).toBe(false);
  });

  it.each(SECTIONS)("#$heading: its region name is its visible heading", ({ heading, name }) => {
    const { container } = renderDashboard();
    const region = screen.getByRole("region", { name });
    expect(region).toBe(sectionOf(headingById(container, heading)));
    expect(within(region).getByRole("heading", { level: 2, name })).toBeVisible();
  });
});
