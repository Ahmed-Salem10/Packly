/**
 * Step 5.5: the staff support page (PD5-14, PD5-56): staff only; no read
 * without a reason; every read carries the chosen reason; a search opens
 * the RFQ or the order; drafts and misses say so; quotation, order and file
 * reads from the RFQ; read-only (no write control); axe.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Me, Role, StaffOrder, StaffQuotation, StaffRfq } from "../../../api/http";
import { api } from "../../../api/http";
import { ME_KEY } from "../../../app/useMe";
import * as files from "../../../features/files/ProtectedImage";
import { expectNoSeriousAxeViolations } from "../../../test/axe";
import { expectLabelledRegion } from "../../../test/regions";
import { orderFixture } from "../../../test/orderFixture";
import { AdminSourcingSupportPage } from "./AdminSourcingSupportPage";

const STAFF_ORG = "0190f2b4-0000-7000-8000-000000000099";
const RFQ = "0190f2b4-0000-7000-8000-0000000000f1";
const QUOTE = "0190f2b4-0000-7000-8000-0000000000c1";
const ORDER = "0190f2b4-0000-7000-8000-0000000000e9";
const FILE = "0190f2b4-0000-7000-8000-0000000000aa";

const me = (staffRole: Role | null): Me => ({
  user: { id: "0190f2b4-0000-7000-8000-0000000000bb", name: "Ahmed", email: "ahmed@example.com", phone: null },
  memberships: [],
  staff: staffRole ? { role: staffRole, organization_id: STAFF_ORG } : null,
});

const rfq = {
  id: RFQ,
  number: 1001,
  status: "closed",
  effective_status: "closed",
  version: 3,
  title: "علب بيتزا",
  description: null,
  packaging_type: null,
  delivery_governorate: null,
  delivery_address: null,
  target_delivery_date: "2027-01-30",
  quote_deadline: "2026-12-12T10:00:00Z",
  quote_deadline_cairo: "2026-12-12T12:00:00",
  server_time: "2026-12-10T10:00:00Z",
  currency: "EGP",
  items: [],
  attachments: [
    { file_id: FILE, filename: "spec.pdf", content_type: "application/pdf", size_bytes: 10, scanned: true, item_position: null, position: 1 },
  ],
  published_at: "2026-12-09T10:00:00Z",
  closed_at: "2026-12-10T09:00:00Z",
  close_reason: "manual",
  cancelled_at: null,
  cancel_reason: null,
  cancel_note: null,
  created_at: "2026-12-09T09:00:00Z",
  updated_at: "2026-12-10T09:00:00Z",
  buyer: { organization_id: "0190f2b4-0000-7000-8000-000000000001", name: "شركة المشتري" },
  invitations: [
    {
      id: "0190f2b4-0000-7000-8000-0000000000b1",
      factory: { organization_id: "0190f2b4-0000-7000-8000-000000000002", name: "مصنع النور", verified: true, logo_file_id: null },
      status: "accepted",
      effective_status: "accepted",
      invited_at: "2026-12-09T10:00:00Z",
      viewed_at: null,
      responded_at: null,
      decline_reason: null,
      decline_note: null,
      revoke_reason: null,
      revoke_note: null,
      version: 2,
      quotation: { id: QUOTE, status: "submitted", current_revision_no: 1, submitted_at: "2026-12-09T12:00:00Z" },
    },
  ],
  orders: [{ id: ORDER, number: 1001, status: "pending_confirmation" }],
} as unknown as StaffRfq;

const quotation = {
  id: QUOTE,
  status: "submitted",
  withdraw_reason: null,
  factory: { organization_id: "0190f2b4-0000-7000-8000-000000000002", name: "مصنع النور", verified: true, logo_file_id: null },
  current_revision: {
    id: "0190f2b4-0000-7000-8000-0000000000d1",
    revision_no: 1,
    offer_state: "current",
    submitted_at: "2026-12-09T12:00:00Z",
    total: "3990.00",
    attachments: [],
  },
  history: [],
  rfq_id: RFQ,
} as unknown as StaffQuotation;

// OrderRead carries two more fields (role, actions); the page ignores them.
const order: StaffOrder = orderFixture("buyer");

afterEach(() => {
  vi.restoreAllMocks();
});

function show(staffRole: Role | null = "viewer") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(ME_KEY, me(staffRole));
  const view = render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/admin/sourcing"]}>
        <Routes>
          <Route path="/admin/sourcing" element={<AdminSourcingSupportPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { view, user: userEvent.setup() };
}

async function searchFor(user: ReturnType<typeof userEvent.setup>, number: string, by: "rfq" | "order" = "rfq") {
  await user.selectOptions(screen.getByLabelText("البحث برقم"), by);
  await user.type(screen.getByLabelText("الرقم"), number);
  await user.click(screen.getByRole("button", { name: "بحث" }));
}

describe("staff sourcing support", () => {
  it("is not shown to non-staff", () => {
    show(null);
    expect(screen.queryByRole("heading", { name: "دعم طلبات التسعير والأوامر" })).not.toBeInTheDocument();
  });

  it("reads nothing without a reason", async () => {
    const search = vi.spyOn(api.staffSourcing, "search");
    const { user } = show();
    await searchFor(user, "1001");
    expect(search).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent("اختر سبب الاطلاع قبل عرض البيانات.");
  });

  it("searches by RFQ number with the reason, then reads quotations, orders and files", async () => {
    const search = vi.spyOn(api.staffSourcing, "search").mockResolvedValue({ rfq_id: RFQ, order_id: null });
    const readRfq = vi.spyOn(api.staffSourcing, "rfq").mockResolvedValue(rfq);
    const readQuote = vi.spyOn(api.staffSourcing, "quotation").mockResolvedValue(quotation);
    const readOrder = vi.spyOn(api.staffSourcing, "order").mockResolvedValue(order);
    const file = vi.spyOn(api.staffSourcing, "file").mockResolvedValue(new Blob(["%PDF"]));
    const save = vi.spyOn(files, "saveBlob").mockImplementation(() => undefined);
    const { view, user } = show("viewer");
    await user.selectOptions(screen.getByLabelText("سبب الاطلاع"), "incident");
    await searchFor(user, "1001");
    expect(search).toHaveBeenCalledWith("incident", { rfq_number: 1001 });
    expect(readRfq).toHaveBeenCalledWith("incident", RFQ);
    expect(await screen.findByRole("heading", { name: "طلب تسعير رقم 1001: علب بيتزا" })).toBeInTheDocument();
    expect(screen.getByText("شركة المشتري")).toBeInTheDocument();
    // Read-only: no write control anywhere.
    for (const name of [/^ترسية/, /^إلغاء/, /^إغلاق/, /^تأكيد/, /^حفظ/, /^سحب/]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
    await expectNoSeriousAxeViolations(view.container);

    await user.click(screen.getByRole("button", { name: "تنزيل spec.pdf" }));
    expect(file).toHaveBeenCalledWith("incident", RFQ, FILE);
    expect(save).toHaveBeenCalledTimes(1);

    const invitations = screen.getByRole("list", { name: "الدعوات" });
    await user.click(within(invitations).getByRole("button", { name: "عرض مُرسل: عرض" }));
    expect(readQuote).toHaveBeenCalledWith("incident", RFQ, QUOTE);
    expect(await screen.findByRole("heading", { name: "عرض مصنع النور" })).toBeInTheDocument();
    expect(screen.getByText("المراجعة 1")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "العودة إلى طلب التسعير" }));
    await user.click(await screen.findByRole("button", { name: /أمر رقم 1001/ }));
    expect(readOrder).toHaveBeenCalledWith("incident", ORDER);
    expect(await screen.findByRole("heading", { name: "أمر شراء رقم 1001" })).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "سجل الأمر" })).toBeInTheDocument();
    await expectNoSeriousAxeViolations(view.container);
  });

  it("searches by order number and explains a miss", async () => {
    const search = vi
      .spyOn(api.staffSourcing, "search")
      .mockResolvedValueOnce({ rfq_id: null, order_id: ORDER })
      .mockResolvedValueOnce({ rfq_id: null, order_id: null });
    vi.spyOn(api.staffSourcing, "order").mockResolvedValue(order);
    const { user } = show("owner");
    await user.selectOptions(screen.getByLabelText("سبب الاطلاع"), "customer_request");
    await searchFor(user, "1001", "order");
    expect(search).toHaveBeenLastCalledWith("customer_request", { order_number: 1001 });
    expect(await screen.findByRole("heading", { name: "أمر شراء رقم 1001" })).toBeInTheDocument();
    await user.clear(screen.getByLabelText("الرقم"));
    await searchFor(user, "77", "order");
    expect(await screen.findByText("لا يوجد طلب أو أمر بهذا الرقم. المسودات لا تظهر هنا.")).toBeInTheDocument();
  });
});

// Firefox crash fix: the support page's sections are named by aria-label
// equal to their visible (level 3) headings.
describe("named regions (Firefox crash fix)", () => {
  it("invitations and orders of an RFQ, then the order's history", async () => {
    vi.spyOn(api.staffSourcing, "search").mockResolvedValue({ rfq_id: RFQ, order_id: null });
    vi.spyOn(api.staffSourcing, "rfq").mockResolvedValue(rfq);
    vi.spyOn(api.staffSourcing, "order").mockResolvedValue(order);
    const { user } = show("viewer");
    await user.selectOptions(screen.getByLabelText("سبب الاطلاع"), "incident");
    await searchFor(user, "1001");
    await screen.findByRole("heading", { name: "طلب تسعير رقم 1001: علب بيتزا" });
    expectLabelledRegion("الدعوات", 3);
    expectLabelledRegion("أوامر الشراء", 3);
    await user.click(screen.getByRole("button", { name: /أمر رقم 1001/ }));
    await screen.findByRole("heading", { name: "أمر شراء رقم 1001" });
    expectLabelledRegion("سجل الأمر", 3);
  });
});
