import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { describe, expect, it, vi } from "vitest";
import type { AdminOrganizationDetail, Me, Role } from "../../api/http";
import { api } from "../../api/http";
import { navFor, staffNav } from "../../app/nav";
import { ME_KEY } from "../../app/useMe";
import { expectNoSeriousAxeViolations } from "../../test/axe";
import { AdminOrganizationPage } from "./AdminOrganizationPage";
import { AdminOrganizationsPage } from "./AdminOrganizationsPage";

const ORG = "0190f2b4-0000-7000-8000-000000000001";
const STAFF_ORG = "0190f2b4-0000-7000-8000-000000000099";

function me(staffRole: Role | null): Me {
  return {
    user: { id: "0190f2b4-0000-7000-8000-0000000000aa", name: "Ahmed", email: "ahmed@example.com", phone: null },
    memberships: [],
    staff: staffRole ? { role: staffRole, organization_id: STAFF_ORG } : null,
  };
}

const NO_CONTROLS = { suspended_at: null, rfq_blocked_at: null, subscription_ends_at: null };

const detail: AdminOrganizationDetail = {
  organization: {
    id: ORG,
    name: "شركة النيل",
    type: "buyer",
    verified: false, logo_file_id: null,
    address: "القاهرة",
    created_at: "2026-12-05T10:00:00Z",
  },
  member_count: 2,
  owner_count: 1,
};

function renderAt(path: string, staffRole: Role | null) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(ME_KEY, me(staffRole));
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/admin/organizations" element={<AdminOrganizationsPage />} />
          <Route path="/admin/organizations/:orgId" element={<AdminOrganizationPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return userEvent.setup();
}

function mockDetail() {
  vi.spyOn(api.admin, "organization").mockResolvedValue(detail);
  vi.spyOn(api.admin, "members").mockResolvedValue({
    items: [{ user: { id: "u1", name: "Sara", email: "sara@example.com" }, role: "owner", joined_at: "2026-12-05T10:00:00Z" }],
    next_cursor: null,
  });
  return vi.spyOn(api.admin, "auditEvents").mockResolvedValue({ items: [], next_cursor: null });
}

describe("staff navigation", () => {
  it("lists the directory and the team for staff", () => {
    expect(staffNav(STAFF_ORG).map((i) => i.to)).toEqual([
      "/admin/organizations",
      "/admin/verification",
      "/admin/sourcing", // Step 5.5: audited staff support reads
      "/admin/vocabulary",
      "/admin/vocabulary/unmapped",
      `/o/${STAFF_ORG}/members`,
    ]);
  });

  it("shows only team pages inside the staff organization", () => {
    expect(navFor(STAFF_ORG, "owner", "staff").map((i) => i.to)).toEqual([
      `/o/${STAFF_ORG}/members`,
      `/o/${STAFF_ORG}/invitations`,
    ]);
    expect(navFor(STAFF_ORG, "viewer", "staff").map((i) => i.to)).toEqual([`/o/${STAFF_ORG}/members`]);
  });
});

describe("staff pages", () => {
  it("non-staff see the not-found page and nothing is requested", () => {
    const list = vi.spyOn(api.admin, "organizations");
    renderAt("/admin/organizations", null);
    expect(screen.queryByRole("heading", { name: "المنشآت" })).toBeNull();
    expect(list).not.toHaveBeenCalled();
  });

  it("the directory filters by type and verification", async () => {
    const list = vi.spyOn(api.admin, "organizations").mockResolvedValue({
      items: [{ ...detail.organization, ...NO_CONTROLS, member_count: 2 }],
      next_cursor: null,
    });
    const user = renderAt("/admin/organizations", "viewer");
    const items = await screen.findByRole("list", { name: "المنشآت" });
    expect(within(items).getByText("شركة النيل")).toBeInTheDocument();
    await expectNoSeriousAxeViolations(document.body);
    await user.selectOptions(screen.getByLabelText("النوع"), "factory");
    await user.selectOptions(screen.getByLabelText("التوثيق"), "true");
    await waitFor(() => {
      expect(list).toHaveBeenLastCalledWith({ type: "factory", verified: true }, null);
    });
  });

  it("a staff viewer sees the organization but no verification control", async () => {
    mockDetail();
    renderAt(`/admin/organizations/${ORG}`, "viewer");
    expect(await screen.findByRole("heading", { level: 1, name: "شركة النيل" })).toBeInTheDocument();
    expect(screen.getByText(/يُسجَّل اطلاعك/)).toBeInTheDocument();
    expect(await screen.findByText("sara@example.com")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "توثيق المنشأة" })).toBeNull();
    await expectNoSeriousAxeViolations(document.body);
  });

  it("a staff member verifies and the events are refreshed", async () => {
    const events = mockDetail();
    const verify = vi
      .spyOn(api.admin, "setVerification")
      .mockResolvedValue({ ...detail.organization, ...NO_CONTROLS, verified: true, logo_file_id: null, member_count: 2 });
    const user = renderAt(`/admin/organizations/${ORG}`, "member");
    await user.click(await screen.findByRole("button", { name: "توثيق المنشأة" }));
    expect(verify).toHaveBeenCalledWith(ORG, true);
    expect(await screen.findByText("تم توثيق المنشأة.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "إلغاء التوثيق" })).toBeInTheDocument();
    await waitFor(() => {
      expect(events).toHaveBeenCalledTimes(2);
    });
  });
});
