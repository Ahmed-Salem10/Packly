/**
 * Step 5.3: F-05 (comparison, history, award dialog), F-06 (award one
 * request per click, actions by role), the read-only order page, and axe on
 * the new screens.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Outlet, Route, Routes } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import type {
  AwardResult,
  BuyerQuotation,
  Comparison,
  ComparisonColumn,
  Order,
  OrganizationDetail,
  QuotationRevision,
  Rfq,
} from "../../api/http";
import { api, ApiError } from "../../api/http";
import { expectNoSeriousAxeViolations } from "../../test/axe";
import { expectLabelledRegion } from "../../test/regions";
import { orderFixture } from "../../test/orderFixture";
import { OrderDetailPage } from "../orders/OrderDetailPage";
import { BuyerQuotationPage } from "./BuyerQuotationPage";
import { ComparisonPage } from "./ComparisonPage";

const BUYER = "0190f2b4-0000-7000-8000-000000000001";
const FACTORY = "0190f2b4-0000-7000-8000-000000000002";
const RFQ = "0190f2b4-0000-7000-8000-0000000000f1";
const A = "0190f2b4-0000-7000-8000-0000000000a1";
const B = "0190f2b4-0000-7000-8000-0000000000a2";
const ORDER = "0190f2b4-0000-7000-8000-0000000000e9";
type Role = OrganizationDetail["role"];

const detail = (role: Role, type: "buyer" | "factory" = "buyer"): OrganizationDetail => ({
  organization: {
    id: type === "buyer" ? BUYER : FACTORY,
    name: type === "buyer" ? "شركة المشتري" : "مصنع النور",
    type,
    verified: true, logo_file_id: null,
    address: null,
    created_at: "2026-12-05T10:00:00Z",
  },
  role,
  member_count: 3,
});

const line = (itemId: string, patch: object = {}) => ({
  rfq_item_id: itemId,
  position: itemId === A ? 1 : 2,
  name: itemId === A ? "علبة كبيرة" : "غطاء",
  requested_quantity: "1000",
  requested_unit: "piece",
  offered_quantity: "1000",
  unit: "piece",
  unit_price: "2.5000",
  line_total: "2500.00",
  moq: null,
  lead_days: 10,
  deviates: false,
  deviation_note: null,
  notes: null,
  quantity_differs: false,
  unit_differs: false,
  ...patch,
});

const column = (n: number, patch: Partial<ComparisonColumn> = {}): ComparisonColumn => ({
  quotation_id: `0190f2b4-0000-7000-8000-0000000000c${String(n)}`,
  status: "submitted",
  factory: { organization_id: FACTORY, name: `مصنع ${String(n)}`, verified: true, logo_file_id: null },
  revision: {
    id: `0190f2b4-0000-7000-8000-0000000000d${String(n)}`,
    revision_no: 1,
    submitted_at: "2026-12-09T12:00:00Z",
    valid_until: "2027-01-10",
    expired: false,
    expiring_soon: false,
    like_for_like: true,
    zero_price: false,
    payment_terms: "advance",
    deposit_percent: null,
    net_days: null,
    payment_note: null,
    delivery_method: "delivered",
    delivery_days: 14,
    estimated_days: 24,
    vat_treatment: "vat_added",
    tax_rate_percent: "14.00",
    charges: [],
    items_subtotal: "3500.00",
    charges_total: "0.00",
    total_excluding_vat: "3500.00",
    tax_amount: "490.00",
    total: "3990.00",
  },
  coverage: { quoted_items: 2, rfq_items: 2 },
  cells: [
    { rfq_item_id: A, not_quoted: false, line: line(A) },
    { rfq_item_id: B, not_quoted: false, line: line(B, { unit_price: "1.0000", line_total: "1000.00" }) },
  ],
  awardable: true,
  not_awardable_reason: null,
  ...patch,
});

const partial = column(2, {
  coverage: { quoted_items: 1, rfq_items: 2 },
  cells: [
    { rfq_item_id: A, not_quoted: false, line: line(A, { offered_quantity: "900", quantity_differs: true }) },
    { rfq_item_id: B, not_quoted: true, line: null },
  ],
});
partial.revision = { ...partial.revision, like_for_like: false, zero_price: true };

const comparison = (status: Comparison["rfq"]["status"], columns = [column(1), partial]): Comparison => ({
  rfq: {
    id: RFQ,
    number: 1001,
    title: "علب بيتزا",
    status,
    effective_status: status,
    currency: "EGP",
    version: 4,
    items: [
      { id: A, position: 1, name: "علبة كبيرة", quantity: "1000", unit: "piece" },
      { id: B, position: 2, name: "غطاء", quantity: "500", unit: "piece" },
    ],
  },
  columns: columns.map((c) =>
    status === "closed" ? c : { ...c, awardable: false, not_awardable_reason: "rfq_not_closed" },
  ),
  server_time: "2026-12-10T10:00:00Z",
});

function client() {
  return new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity }, mutations: { retry: false } },
  });
}

function mountComparison(role: Role, data: Comparison) {
  vi.spyOn(api.rfqs, "comparison").mockResolvedValue(data);
  return render(
    <QueryClientProvider client={client()}>
      <MemoryRouter initialEntries={[`/o/${BUYER}/rfqs/${RFQ}/compare`]}>
        <Routes>
          <Route path="/o/:orgId" element={<Outlet context={detail(role)} />}>
            <Route path="rfqs/:rfqId/compare" element={<ComparisonPage />} />
            <Route path="orders/:orderId" element={<p>صفحة الطلب</p>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.restoreAllMocks();
});

/** One card per quotation: the list's own items, not the items inside a card. */
const cardsOf = (list: HTMLElement) => Array.from(list.children) as HTMLElement[];

describe("F-05 comparison", () => {
  it("is available while published, with not-quoted cells, coverage and flags, and no award", async () => {
    const view = mountComparison("owner", comparison("published"));
    const cards = await screen.findByRole("list", { name: "العروض" });
    expect(screen.getByText(/الترسية بعد إغلاق الطلب فقط/)).toBeInTheDocument();
    const second = cardsOf(cards)[1];
    expect(second).toBeDefined();
    const card = within(second as HTMLElement);
    expect(card.getByText(/يسعّر 1 من 2 بنود/)).toBeInTheDocument();
    expect(card.getByText("غير مطابق للطلب")).toBeInTheDocument();
    expect(card.getByText("سعر صفري")).toBeInTheDocument();
    expect(card.getByText("كمية مختلفة")).toBeInTheDocument();
    expect(card.getByText("غير مُسعَّر")).toBeInTheDocument(); // never a zero price
    expect(screen.queryByRole("button", { name: /ترسية/ })).not.toBeInTheDocument();
    // No ranking or recommendation words anywhere.
    expect(view.container.textContent).not.toMatch(/الأفضل|موصى|ترتيب العرض الأول|نقاط/);
    // A wide table (sticky item column) and narrow cards both exist; CSS picks one.
    expect(screen.getByRole("table", { name: "مقارنة العروض بنداً بنداً" }).parentElement).toHaveClass(
      "hidden",
      "md:block",
    );
    expect(cards).toHaveClass("md:hidden");
    await expectNoSeriousAxeViolations(view.container);
  });

  it("sorting keeps each quotation's flags", async () => {
    mountComparison("owner", comparison("published"));
    const user = userEvent.setup();
    await screen.findByRole("list", { name: "العروض" });
    await user.selectOptions(screen.getByLabelText("ترتيب العروض"), "total_excluding_vat");
    const cards = cardsOf(screen.getByRole("list", { name: "العروض" }));
    // Equal totals keep invitation order; the partial one keeps its flag.
    expect(within(cards[1] as HTMLElement).getByText("غير مطابق للطلب")).toBeInTheDocument();
  });

  it("offers the award after close, listing the excluded items", async () => {
    mountComparison("owner", comparison("closed"));
    const user = userEvent.setup();
    const cards = cardsOf(await screen.findByRole("list", { name: "العروض" }));
    await user.click(within(cards[1] as HTMLElement).getByRole("button", { name: "ترسية على هذا العرض" }));
    const dialog = await screen.findByRole("dialog");
    const excluded = within(dialog).getByRole("list", { name: "بنود غير مشمولة" });
    expect(within(excluded).getByText(/غطاء/)).toBeInTheDocument();
    expect(within(dialog).getByText(/لا يغطي 1 من 2 بنود/)).toBeInTheDocument();
  });
});

describe("F-06 award actions", () => {
  it("sends one request per click and opens the order", async () => {
    let resolve: (r: AwardResult) => void = () => undefined;
    const spy = vi.spyOn(api.rfqs, "award").mockImplementation(
      () =>
        new Promise<AwardResult>((r) => {
          resolve = r;
        }),
    );
    mountComparison("owner", comparison("closed"));
    const user = userEvent.setup();
    const cards = cardsOf(await screen.findByRole("list", { name: "العروض" }));
    await user.click(within(cards[0] as HTMLElement).getByRole("button", { name: "ترسية على هذا العرض" }));
    const dialog = await screen.findByRole("dialog");
    const confirm = within(dialog).getByRole("button", { name: "ترسية وإصدار أمر الشراء" });
    await user.click(confirm);
    await user.click(confirm);
    expect(spy).toHaveBeenCalledTimes(1);
    const [, rfqId, body, key] = spy.mock.calls[0] ?? [];
    expect(rfqId).toBe(RFQ);
    expect(body).toEqual({
      quotation_id: column(1).quotation_id,
      revision_id: column(1).revision.id,
      version: 4,
    });
    expect(key).toMatch(/^[0-9a-f-]{36}$/);
    resolve({
      award_id: "x",
      order_id: ORDER,
      order_number: 1001,
      rfq: {} as Rfq,
    });
    expect(await screen.findByText("صفحة الطلب")).toBeInTheDocument();
  });

  it("explains a stale revision and keeps the dialog open", async () => {
    vi.spyOn(api.rfqs, "award").mockRejectedValue(
      new ApiError(409, "revision_superseded", null, null),
    );
    mountComparison("owner", comparison("closed"));
    const user = userEvent.setup();
    const cards = cardsOf(await screen.findByRole("list", { name: "العروض" }));
    await user.click(within(cards[0] as HTMLElement).getByRole("button", { name: "ترسية على هذا العرض" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "ترسية وإصدار أمر الشراء" }));
    expect(await within(dialog).findByText(/مراجعة أحدث/)).toBeInTheDocument();
  });

  it("shows members a disabled award with the owner hint, and viewers nothing", async () => {
    const view = mountComparison("member", comparison("closed"));
    const cards = cardsOf(await screen.findByRole("list", { name: "العروض" }));
    const button = within(cards[0] as HTMLElement).getByRole("button", { name: "ترسية" });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("aria-describedby", "award-owner-hint");
    expect(screen.getByText(/الترسية:/)).toBeInTheDocument();
    view.unmount();
    mountComparison("viewer", comparison("closed"));
    await screen.findByRole("list", { name: "العروض" });
    expect(screen.queryByRole("button", { name: /ترسية/ })).not.toBeInTheDocument();
  });
});

// ───────────────────────── history (F-05) ─────────────────────────

const revision = (patch: Partial<QuotationRevision>): QuotationRevision => ({
  id: "0190f2b4-0000-7000-8000-0000000000d1",
  revision_no: 1,
  status: "submitted",
  is_current: true,
  offer_state: "current",
  submitted_at: "2026-12-09T12:00:00Z",
  superseded_at: null,
  valid_until: "2027-01-10",
  expired: false,
  currency: "EGP",
  payment_terms: "advance",
  deposit_percent: null,
  net_days: null,
  payment_note: null,
  delivery_method: "delivered",
  delivery_days: 14,
  commercial_notes: "",
  lines: [line(A)],
  not_quoted: [B],
  charges: [],
  items_subtotal: "2500.00",
  charges_total: "0.00",
  total_excluding_vat: "2500.00",
  vat_treatment: "vat_added",
  tax_rate_percent: "14.00",
  tax_amount: "350.00",
  total: "2850.00",
  attachments: [],
  ...patch,
});

const rfq = {
  id: RFQ,
  number: 1001,
  title: "علب بيتزا",
  status: "closed",
  effective_status: "closed",
  items: [
    { id: A, position: 1, name: "علبة كبيرة", quantity: "1000", unit: "piece" },
    { id: B, position: 2, name: "غطاء", quantity: "500", unit: "piece" },
  ],
  attachments: [],
  award: null,
} as unknown as Rfq;

function mountQuotation(q: BuyerQuotation) {
  vi.spyOn(api.rfqs, "get").mockResolvedValue(rfq);
  vi.spyOn(api.rfqs, "quotation").mockResolvedValue(q);
  return render(
    <QueryClientProvider client={client()}>
      <MemoryRouter initialEntries={[`/o/${BUYER}/rfqs/${RFQ}/quotations/${q.id}`]}>
        <Routes>
          <Route path="/o/:orgId" element={<Outlet context={detail("viewer")} />}>
            <Route path="rfqs/:rfqId/quotations/:quotationId" element={<BuyerQuotationPage />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("F-05 negotiation history", () => {
  it("keeps superseded revisions apart and labelled", async () => {
    const view = mountQuotation({
      id: "0190f2b4-0000-7000-8000-0000000000c1",
      status: "submitted",
      withdraw_reason: null,
      factory: { organization_id: FACTORY, name: "مصنع 1", verified: true, logo_file_id: null },
      current_revision: revision({ id: "0190f2b4-0000-7000-8000-0000000000d2", revision_no: 2 }),
      history: [revision({ is_current: false, offer_state: "superseded", status: "superseded" })],
    });
    const current = await screen.findByRole("region", { name: "العرض الحالي" });
    expect(within(current).getByText("المراجعة 2")).toBeInTheDocument();
    expect(within(current).getByText("غير مُسعَّر")).toBeInTheDocument();
    const history = screen.getByRole("region", { name: /سجل التفاوض/ });
    expect(within(history).getByText("المراجعة 1")).toBeInTheDocument();
    expect(within(history).getByText("سابقة — ليست العرض الحالي")).toBeInTheDocument();
    await expectNoSeriousAxeViolations(view.container);
  });

  it("labels a withdrawn quotation's revisions", async () => {
    mountQuotation({
      id: "0190f2b4-0000-7000-8000-0000000000c1",
      status: "withdrawn",
      withdraw_reason: "capacity",
      factory: { organization_id: FACTORY, name: "مصنع 1", verified: true, logo_file_id: null },
      current_revision: null,
      history: [revision({ is_current: false, offer_state: "withdrawn" })],
    });
    expect(await screen.findByText(/لم يعد عرضاً سارياً/)).toBeInTheDocument();
    expect(screen.getByText("مسحوب — ليس عرضاً سارياً")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "العرض الحالي" })).not.toBeInTheDocument();
  });
});

// ───────────────────────── the order (read-only in 5.3) ─────────────────────────

const order = (role: "buyer" | "factory"): Order => orderFixture(role);

describe("orders", () => {
  it.each(["buyer", "factory"] as const)("the %s reads the agreed terms without actions", async (side) => {
    vi.spyOn(api.orders, "get").mockResolvedValue(order(side));
    const view = render(
      <QueryClientProvider client={client()}>
        <MemoryRouter initialEntries={[`/o/${side === "buyer" ? BUYER : FACTORY}/orders/${ORDER}`]}>
          <Routes>
            <Route path="/o/:orgId" element={<Outlet context={detail("owner", side)} />}>
              <Route path="orders/:orderId" element={<OrderDetailPage />} />
            </Route>
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByText("أمر شراء رقم 1001")).toBeInTheDocument();
    const excluded = screen.getByRole("list", { name: "بنود غير مشمولة" });
    expect(within(excluded).getByText(/غطاء/)).toBeInTheDocument();
    expect(screen.getByText("<b>كما هو</b>")).toBeInTheDocument(); // text, never HTML
    expect(screen.getByRole("button", { name: /^تنزيل spec\.pdf/ })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "طلب التسعير" }) !== null).toBe(side === "buyer");
    for (const name of [/تأكيد/, /اعتذار/, /إلغاء/]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
    await expectNoSeriousAxeViolations(view.container);
  });
});

// Firefox crash fix: the buyer's quotation sections are named by aria-label
// equal to their visible headings.
describe("named regions (Firefox crash fix)", () => {
  it("current offer and negotiation history", async () => {
    mountQuotation({
      id: "0190f2b4-0000-7000-8000-0000000000c1",
      status: "submitted",
      withdraw_reason: null,
      factory: { organization_id: FACTORY, name: "مصنع 1", verified: true, logo_file_id: null },
      current_revision: revision({ id: "0190f2b4-0000-7000-8000-0000000000d2", revision_no: 2 }),
      history: [revision({ is_current: false, offer_state: "superseded", status: "superseded" })],
    });
    await screen.findByRole("region", { name: "العرض الحالي" });
    expectLabelledRegion("العرض الحالي");
    expectLabelledRegion("سجل التفاوض (مراجعات سابقة)");
  });
});
