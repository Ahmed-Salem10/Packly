import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter, Outlet, Route, Routes } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { BuyerDashboard, OrganizationDetail, RfqSummary, Role } from "../../api/http";
import { api, ApiError } from "../../api/http";
import { bottomNavFor, groupNav, navFor } from "../../app/nav";
import { expectNoSeriousAxeViolations } from "../../test/axe";
import { expectLabelledRegion } from "../../test/regions";
import { monthChange, waitLabel } from "./BuyerOverview";
import { OrgHomePage } from "./OrgHomePage";

vi.mock("../../app/useMe", () => ({ useMe: () => ({ data: { user: { name: "أحمد سالم" } } }) }));

const ORG = "0190f2b4-0000-7000-8000-000000000001";

const rfq = (n: number): RfqSummary => ({
  id: `rfq-${String(n)}`,
  number: n,
  title: `علب ${String(n)}`,
  status: "published",
  effective_status: "published",
  item_count: 1,
  quotation_count: 2,
  lowest_total: null,
  quote_deadline: "2026-12-30T10:00:00Z",
  quote_deadline_cairo: "2026-12-30 12:00",
  created_at: "2026-12-20T10:00:00Z",
  updated_at: "2026-12-20T10:00:00Z",
});

const months = (values: [number, number][]) =>
  values.map(([rfqs, quotations], i) => ({ month: `2026-${String(i + 7).padStart(2, "0")}`, rfqs, quotations }));

const dashboard: BuyerDashboard = {
  rfqs: 23,
  quotations: 15,
  active_orders: 8,
  first_quotation_hours: 57.6,
  months: months([[1, 0], [2, 1], [3, 2], [4, 4], [5, 4], [6, 5]]),
  activity: [
    { kind: "quotation_received", id: "rfq-1", number: 1, title: "علب 1", factory_name: "مصنع الدلتا", order_status: null, at: "2026-12-23T10:00:00Z" },
    { kind: "order", id: "order-1", number: 7, title: "أكياس", factory_name: "مصنع الدلتا", order_status: "in_progress", at: "2026-12-22T10:00:00Z" },
  ],
};

function renderHome(role: Role = "owner") {
  const detail: OrganizationDetail = {
    organization: { id: ORG, name: "شركة النيل", type: "buyer", verified: false, logo_file_id: null, address: null, created_at: "2026-12-05T10:00:00Z" },
    role,
    member_count: 3,
  };
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <Routes>
          <Route element={<Outlet context={detail} />}>
            <Route index element={<OrgHomePage />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const rfqPage = (items: RfqSummary[]) => ({ items, next_cursor: null, server_time: "2026-12-24T10:00:00Z" });

beforeEach(() => {
  vi.spyOn(api, "buyerDashboard").mockResolvedValue(dashboard);
  vi.spyOn(api, "directory").mockResolvedValue({ items: [], next_cursor: null });
  vi.spyOn(api.rfqs, "list").mockImplementation((_org, params) =>
    Promise.resolve(rfqPage(params?.withQuotations ? [rfq(1)] : [])),
  );
});

describe("buyer home", () => {
  it("shows the server's figures, the activity and what needs doing", async () => {
    const { container } = renderHome();
    expect(screen.getByText("مرحباً بك، أحمد سالم")).toBeVisible();
    const stats = screen.getByRole("list", { name: "أرقام المنشأة" });
    expect(await within(stats).findByText("23")).toBeVisible();
    expect(within(stats).getByText("2.4 يوم")).toBeVisible();
    expect(within(stats).getByText("+20%")).toBeVisible();
    expectLabelledRegion("النشاط الأخير");
    expect(screen.getByRole("link", { name: "عرض سعر من مصنع الدلتا على «علب 1»" })).toHaveAttribute("href", `/o/${ORG}/rfqs/rfq-1`);
    expect(screen.getByRole("link", { name: "أمر الشراء رقم 7: قيد التنفيذ" })).toHaveAttribute("href", `/o/${ORG}/orders/order-1`);
    expect(await screen.findByRole("link", { name: /^قارن الآن/ })).toHaveAttribute("href", `/o/${ORG}/rfqs/rfq-1/compare`);
    expect(screen.getByRole("link", { name: "إنشاء طلب جديد" })).toHaveAttribute("href", `/o/${ORG}/rfqs/new`);
    await expectNoSeriousAxeViolations(container);
  });

  it("offers viewers neither a new request nor the directory", async () => {
    renderHome("viewer");
    await screen.findByText("23");
    expect(screen.queryByRole("link", { name: "إنشاء طلب جديد" })).toBeNull();
    expect(api.directory).not.toHaveBeenCalled();
  });

  it("a failed dashboard offers a retry and leaves the rest", async () => {
    vi.spyOn(api, "buyerDashboard").mockRejectedValue(new ApiError(503, "service_unavailable", "r", null));
    renderHome();
    expect(await screen.findByRole("button", { name: "إعادة المحاولة" })).toBeVisible();
    expect(await screen.findByRole("link", { name: /^قارن الآن/ })).toBeVisible();
  });

  it("gives no percentage without a month to compare with", () => {
    expect(monthChange([0, 5])).toBeNull();
    expect(monthChange([4, 2])).toBe(-50);
    expect(waitLabel(null)).toBe("—");
    expect(waitLabel(5.2)).toBe("5 ساعة");
  });
});

describe("navigation groups and the bottom bar", () => {
  it("groups the buyer menu in order", () => {
    expect(groupNav(navFor(ORG, "owner", "buyer")).map((g) => [g.group, g.items.length])).toEqual([
      [undefined, 1],
      ["العمل", 6],
      ["المنشأة", 3],
    ]);
  });

  it("puts the new request in the bar for buyers who can create one", () => {
    const targets = (role: Role) => bottomNavFor(ORG, role, "buyer").map((i) => i.to);
    expect(targets("member")).toContain(`/o/${ORG}/rfqs/new`);
    expect(targets("viewer")).not.toContain(`/o/${ORG}/rfqs/new`);
    expect(bottomNavFor(ORG, "owner", "factory")).toHaveLength(5);
    expect(bottomNavFor(null)).toEqual([]);
  });
});
