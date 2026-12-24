/**
 * Step 4.8 regression: each verification mutation is sent exactly once (also
 * on a double click), its success message survives the panel the action
 * replaces, and the caches that depend on it are refreshed.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Outlet, Route, Routes } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Me, OrganizationDetail, StaffRequest, Verification } from "../../api/http";
import { api } from "../../api/http";
import { ME_KEY } from "../../app/useMe";
import { adminOrgKey } from "../../features/admin/queries";
import { overviewKey } from "../../features/factory/queries";
import { staffOrgKey, verificationKey } from "../../features/verification/queries";
import { AdminVerificationRequestPage } from "../admin/verification/AdminVerificationRequestPage";
import { FactoryVerificationPage } from "./FactoryVerificationPage";

const ORG = "0190f2b4-0000-7000-8000-000000000001";
const REQ = "0190f2b4-0000-7000-8000-0000000000f1";

const detail: OrganizationDetail = {
  organization: { id: ORG, name: "مصنع النيل", type: "factory", verified: false, logo_file_id: null, address: null, created_at: "2026-12-05T10:00:00Z" },
  role: "owner",
  member_count: 1,
};
const me: Me = {
  user: { id: "0190f2b4-0000-7000-8000-0000000000aa", name: "Ahmed", email: "ahmed@example.com", phone: null },
  memberships: [],
  staff: { role: "member", organization_id: "0190f2b4-0000-7000-8000-0000000000ee" },
};

const accepted = (type: string) => ({ document_type: type, file_id: `f-${type}`, review_status: "accepted", review_reason: null });
const request = (status: string): Verification["history"][number] => ({
  id: REQ,
  kind: "review",
  status,
  submitted_at: "2026-12-01T00:00:00Z",
  decided_at: status === "submitted" ? null : "2026-12-02T00:00:00Z",
  reasons: [],
  staff_note: null,
  version: 1,
  documents: [accepted("commercial_register"), accepted("tax_card")],
});
const base: Verification = {
  state: "unverified",
  required_documents: ["commercial_register", "tax_card"],
  optional_documents: [],
  grant: null,
  open_request: null,
  history: [],
  revocations: [],
};
// After "changes requested" with both documents accepted: they are reused, so
// the owner can send again without uploading.
const readyToResend: Verification = { ...base, state: "action_needed", history: [request("changes_requested")] };
const underReview: Verification = { ...base, state: "under_review", open_request: request("submitted"), history: [request("submitted")] };

function client() {
  const c = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity }, mutations: { retry: false } } });
  c.setQueryData(ME_KEY, me);
  return c;
}

function renderFactory(c: QueryClient, data: Verification) {
  c.setQueryData(verificationKey(ORG), data);
  c.setQueryData(overviewKey(ORG), { ready_to_submit: true });
  const get = vi.spyOn(api.verification, "get").mockResolvedValue(data);
  render(
    <QueryClientProvider client={c}>
      <MemoryRouter initialEntries={[`/o/${ORG}/factory/verification`]}>
        <Routes>
          <Route path="/o/:orgId" element={<Outlet context={detail} />}>
            <Route path="factory/verification" element={<FactoryVerificationPage />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return get;
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("factory verification mutations", () => {
  it("submits once on a double click, reusing the accepted documents, and keeps the message", async () => {
    const c = client();
    const get = renderFactory(c, readyToResend);
    // The server's state after the submit (a refetch must not bring back the old one).
    const submit = vi.spyOn(api.verification, "submit").mockImplementation(() => {
      get.mockResolvedValue(underReview);
      return Promise.resolve(underReview);
    });
    const user = userEvent.setup();
    await user.dblClick(screen.getByRole("button", { name: "إرسال الطلب" }));
    expect(await screen.findByText("أُرسل طلب التوثيق. سيراجعه فريق Packly.")).toBeInTheDocument();
    expect(submit).toHaveBeenCalledTimes(1);
    expect(submit).toHaveBeenCalledWith(ORG, [
      { document_type: "commercial_register", file_id: "f-commercial_register" },
      { document_type: "tax_card", file_id: "f-tax_card" },
    ]);
    // The open-request panel replaced the submit panel.
    expect(screen.getByRole("button", { name: "سحب الطلب" })).toBeInTheDocument();
  });

  it("withdraws once and shows the message after the panel is replaced", async () => {
    const c = client();
    renderFactory(c, underReview);
    const withdraw = vi.spyOn(api.verification, "withdraw").mockResolvedValue({ ...base, history: [request("withdrawn")] });
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "سحب الطلب" }));
    const dialog = await screen.findByRole("dialog", { name: "سحب طلب التوثيق؟" });
    await user.dblClick(within(dialog).getByRole("button", { name: "سحب الطلب" }));
    expect(await screen.findByText("سُحب الطلب.")).toBeInTheDocument();
    expect(withdraw).toHaveBeenCalledTimes(1);
    expect(withdraw).toHaveBeenCalledWith(ORG, REQ, 1);
  });
});

const staffRequest: StaffRequest = {
  id: REQ,
  organization_id: ORG,
  organization_name: "مصنع النيل",
  kind: "review",
  status: "submitted",
  state: "under_review",
  grant_kind: null,
  conflict_of_interest: false,
  submitted_at: "2026-12-01T00:00:00Z",
  submitted_by: null,
  decided_at: null,
  decided_by: null,
  reasons: [],
  staff_note: null,
  internal_note: null,
  required_documents: ["commercial_register"],
  profile_snapshot: {},
  version: 3,
  documents: [
    {
      document_type: "commercial_register",
      file_id: "f-commercial_register",
      filename: "cr.pdf",
      size_bytes: 77,
      content_type: "application/pdf",
      scanned: false,
      review_status: "accepted",
      review_reason: null,
    },
  ],
};

describe("staff decision", () => {
  it("approves once on a double click and refreshes the organization's staff caches", async () => {
    const c = client();
    c.setQueryData(staffOrgKey(ORG), { stale: true });
    c.setQueryData(adminOrgKey(ORG), { stale: true });
    vi.spyOn(api.staffVerification, "request").mockResolvedValue(staffRequest);
    const approve = vi.spyOn(api.staffVerification, "approve").mockResolvedValue({ ...staffRequest, status: "approved", state: "verified" });
    const invalidate = vi.spyOn(c, "invalidateQueries");
    render(
      <QueryClientProvider client={c}>
        <MemoryRouter initialEntries={[`/admin/verification/${REQ}`]}>
          <Routes>
            <Route path="/admin/verification/:requestId" element={<AdminVerificationRequestPage />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const user = userEvent.setup();
    // Not gated on `scanned` (the server decides when a scanner is required).
    expect(await screen.findByRole("button", { name: /تنزيل/ })).toBeEnabled();
    await user.dblClick(screen.getByRole("button", { name: "اعتماد التوثيق" }));
    expect(await screen.findByText("تم تسجيل القرار وإبلاغ المصنع.")).toBeInTheDocument();
    expect(approve).toHaveBeenCalledTimes(1);
    expect(approve).toHaveBeenCalledWith(REQ, { version: 3, staff_note: null, internal_note: null, evidence_exception: false });
    const keys = invalidate.mock.calls.map(([filters]) => JSON.stringify(filters?.queryKey));
    expect(keys).toContain(JSON.stringify(staffOrgKey(ORG)));
    expect(keys).toContain(JSON.stringify(adminOrgKey(ORG)));
    expect(c.getQueryState(staffOrgKey(ORG))?.isInvalidated).toBe(true);
  });
});
