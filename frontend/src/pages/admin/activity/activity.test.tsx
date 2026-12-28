import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { MemoryRouter, Route, Routes } from "react-router";
import { describe, expect, it, vi } from "vitest";
import type { OwnerActivity, OwnerOrder, OwnerOrderRow, OwnerOverview, Role } from "../../../api/http";
import { api } from "../../../api/http";
import { ME_KEY } from "../../../app/useMe";
import { daysSince } from "../../../features/admin/activity";
import { expectNoSeriousAxeViolations } from "../../../test/axe";
import { orderFixture } from "../../../test/orderFixture";
import { AdminActivityPage } from "./AdminActivityPage";
import { AdminOrderPage } from "./AdminOrderPage";
import { OrganizationActivity } from "./OrganizationActivity";

const AT = "2026-12-10T10:00:00Z";
const ORG = "0190f2b4-0000-7000-8000-0000000000b1";
const order = orderFixture("buyer", { status: "confirmed", confirmed_at: AT });
const row: OwnerOrderRow = {
  id: order.id,
  number: 1001,
  title: "علب بيتزا",
  buyer_org_id: ORG,
  buyer_name: "شركة المشتري",
  factory_org_id: ORG,
  factory_name: "مصنع 1",
  total: "2850.00",
  status: "confirmed",
  created_at: AT,
};
const overview: OwnerOverview = {
  period: "month",
  order_value: "2850.00",
  orders: 1,
  orders_completed: 0,
  orders_ended: 0,
  new_buyers: 2,
  new_factories: 1,
  funnel: { sent: 4, quoted: 2, ordered: 1, confirmed: 1, completed: 0 },
  waiting_orders: [{ ...row, waiting_for: "confirmation", since: "2026-12-07T10:00:00Z" }],
  waiting_rfqs: [{ number: 7, title: "أكياس", buyer_org_id: ORG, buyer_name: "شركة المشتري", since: "2026-12-08T10:00:00Z" }],
  server_time: AT,
};
const detail: OwnerOrder = {
  order,
  buyer_org_id: ORG,
  factory_org_id: ORG,
  path: {
    rfq_published_at: AT,
    invited_at: AT,
    factories_invited: 3,
    quotations: 2,
    lowest_total: "2850.00",
    highest_total: "3100.00",
    chosen_at: AT,
    last_quotation_at: AT,
    messages: 1,
  },
};

function show(ui: ReactNode, path: string, role: Role = "owner") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(ME_KEY, { user: {}, memberships: [], staff: { role, organization_id: "s" } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/admin/activity" element={ui} />
          <Route path="/admin/activity/orders/:orderId" element={ui} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return userEvent.setup();
}

describe("the Packly owner's follow-up", () => {
  it("counts days in words", () => {
    expect(daysSince("2026-12-08T10:00:00Z", AT)).toBe("يومين");
    expect(daysSince("2026-12-07T10:00:00Z", AT)).toBe("3 أيام");
    expect(daysSince("2026-11-20T10:00:00Z", AT)).toBe("20 يوم");
  });

  it("is not there for the rest of the team, and asks the server nothing", () => {
    const read = vi.spyOn(api.activity, "overview");
    show(<AdminActivityPage />, "/admin/activity", "member");
    expect(screen.queryByRole("heading", { name: "متابعة العمل" })).not.toBeInTheDocument();
    expect(read).not.toHaveBeenCalled();
  });

  it("shows the figures, what waits, and the path of a chosen order", async () => {
    const read = vi.spyOn(api.activity, "overview").mockResolvedValue(overview);
    vi.spyOn(api.activity, "orders").mockResolvedValue({ items: [row], next_cursor: null });
    vi.spyOn(api.activity, "order").mockResolvedValue(detail);
    const user = show(<AdminActivityPage />, "/admin/activity");
    const waiting = await screen.findByRole("list", { name: "محتاج متابعة" });
    expect(waiting).toHaveTextContent("أمر شراء رقم 1001 مستني تأكيد مصنع 1 من 3 أيام");
    expect(waiting).toHaveTextContent("طلب رقم 7 بقاله يومين من غير ولا عرض");
    await user.click(await screen.findByRole("button", { name: "رحلة أمر الشراء رقم 1001" }));
    const path = await screen.findByRole("list", { name: "رحلة أمر الشراء رقم 1001" });
    expect(path).toHaveTextContent("مصانع اتدعت: 3");
    expect(within(path).getAllByText("لسه")).toHaveLength(2);
    await expectNoSeriousAxeViolations(document.body);
    await user.click(screen.getByRole("button", { name: "الكل" }));
    expect(read).toHaveBeenLastCalledWith("all");
  });

  it("opens a conversation only when asked to", async () => {
    vi.spyOn(api.activity, "order").mockResolvedValue(detail);
    const messages = vi.spyOn(api.activity, "messages").mockResolvedValue({
      state: "open",
      can_send: false,
      has_older: false,
      read_by_other: 0,
      items: [{ seq: 1, side: "factory", sender_name: "كريم", body: "العينة جاهزة", file: null, sent_at: AT }],
    });
    const user = show(<AdminOrderPage />, `/admin/activity/orders/${order.id}`);
    const open = await screen.findByRole("button", { name: "افتح المحادثة" });
    expect(messages).not.toHaveBeenCalled();
    await user.click(open);
    expect(await screen.findByText("العينة جاهزة")).toBeInTheDocument();
    expect(screen.queryByLabelText("رسالتك")).not.toBeInTheDocument();
    await expectNoSeriousAxeViolations(document.body);
  });

  it("lists everything of a buyer, drafts by title and date", async () => {
    const data: OwnerActivity = {
      limit: 50,
      order_count: 1,
      order_value: "2850.00",
      orders: [row],
      rfq_counts: [{ status: "draft", count: 1 }],
      rfqs: [{ id: "r1", number: 9, title: "شنط ورق", status: "draft", created_at: AT, published_at: null, deadline_at: null, invited: 0, quotations: 0 } as OwnerActivity["rfqs"][number]],
      invitation_count: 0,
      invitations: [],
      design_count: 0,
      designs: [],
      has_brand_kit: false,
      file_count: 0,
      file_bytes: 0,
      files: [],
    };
    vi.spyOn(api.activity, "organization").mockResolvedValue(data);
    show(<OrganizationActivity orgId={ORG} type="buyer" />, "/admin/activity");
    const requests = await screen.findByRole("list", { name: "طلبات تسعير المنشأة" });
    expect(requests).toHaveTextContent("طلب رقم 9: شنط ورق");
    expect(requests).toHaveTextContent("ولسه ما اتبعتش");
    expect(screen.queryByRole("heading", { name: "الدعوات وعروض الأسعار" })).not.toBeInTheDocument();
    await expectNoSeriousAxeViolations(document.body);
  });
});
