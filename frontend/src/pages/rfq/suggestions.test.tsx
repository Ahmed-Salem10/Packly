/**
 * Phase 6A.6: the "suggested factories" panel (decision record A-9: 3b, E7,
 * D6). The panel shows the server's answer only; these tests pin when it
 * calls the server, how it handles 404 (feature off), 503 (busy, with a
 * retry), 429 and an empty answer, that inviting goes through the existing
 * keyed invite call, and its accessibility. The D6 note on the factory form
 * is checked at the end.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Outlet, Route, Routes } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import type {
  BuyerInvitation,
  Capability,
  OrganizationDetail,
  Rfq,
  Suggestion,
  SuggestionPage,
  Vocabulary,
} from "../../api/http";
import { api, ApiError } from "../../api/http";
import { capabilitiesKey, profileKey } from "../../features/factory/queries";
import { VOCABULARY_KEY } from "../../features/vocabulary/queries";
import { expectNoSeriousAxeViolations } from "../../test/axe";
import { expectLabelledRegion } from "../../test/regions";
import { FactoryProductsPage, PRODUCT_TYPE_NOTE } from "../factory/FactoryProductsPage";
import { InvitationsSection } from "./InvitationsSection";
import { SUGGESTIONS_TITLE } from "./SuggestionsPanel";

const ORG = "0190f2b4-0000-7000-8000-000000000001";
const RFQ = "0190f2b4-0000-7000-8000-0000000000f1";
const ITEM_1 = "0190f2b4-0000-7000-8000-0000000000a1";
const ITEM_2 = "0190f2b4-0000-7000-8000-0000000000a2";
const F1 = "0190f2b4-0000-7000-8000-00000000c001";
const F2 = "0190f2b4-0000-7000-8000-00000000c002";

const value = (id: string, code: string, label: string) => ({ id, code, label_ar: label, active: true });
const BOX = value("00000000-0000-7000-8000-00000000b0c5", "box", "علب");
const CAIRO = value("00000000-0000-7000-8000-00000000ca10", "cairo", "القاهرة");
const KRAFT = value("00000000-0000-7000-8000-00000000c4af", "kraft", "كرافت");

const item = (id: string, position: number, name: string) => ({
  id,
  position,
  name,
  packaging_type: BOX,
  product_type: null,
  quantity: "1000",
  unit: "piece",
  length_mm: null,
  width_mm: null,
  height_mm: null,
  material: KRAFT,
  printing_method: null,
  colors_count: null,
  finishes: [],
  quality_requirements: null,
  notes: null,
  attributes: [],
});

const rfq = (patch: Partial<Rfq> = {}): Rfq =>
  ({
    id: RFQ,
    number: 1001,
    title: "علب بيتزا",
    description: "",
    status: "published",
    effective_status: "published",
    currency: "EGP",
    packaging_type: BOX,
    delivery_governorate: CAIRO,
    delivery_address: null,
    target_delivery_date: "2026-12-30",
    quote_deadline: "2026-12-20T10:00:00Z",
    quote_deadline_cairo: "2026-12-20T12:00:00+02:00",
    published_at: "2026-12-10T10:00:00Z",
    closed_at: null,
    close_reason: null,
    cancelled_at: null,
    cancel_reason: null,
    cancel_note: null,
    created_at: "2026-12-09T10:00:00Z",
    updated_at: "2026-12-10T10:00:00Z",
    server_time: "2026-12-10T10:00:00Z",
    version: 5,
    items: [item(ITEM_1, 1, "علبة كبيرة"), item(ITEM_2, 2, "علبة صغيرة")],
    attachments: [], designs: [],
    ...patch,
  });

const entry = (id: string, name: string) =>
  ({
    organization_id: id,
    name,
    governorate: CAIRO,
    city: "مدينة نصر",
    coverage_all: false,
    coverage: [],
    services: [],
    capabilities: [],
  }) as unknown as Suggestion["factory"];

const suggestion = (id: string, name: string, covered: number): Suggestion => ({
  factory: entry(id, name),
  summary: {
    rfq_items: 2,
    covered,
    specified_coverage: 0,
    untyped_coverage: covered,
    blank_coverage: 0,
    confirmed: covered === 2 ? 1 : 0,
    below_minimum: covered === 2 ? 0 : 1,
    not_matched: 0,
  },
  items: [
    {
      item_id: ITEM_1,
      fit: "confirmed",
      product_type: "not_applicable",
      material: "confirmed",
      moq: "meets_stated_minimum",
    },
    covered === 2
      ? {
          item_id: ITEM_2,
          fit: "possible",
          product_type: "not_applicable",
          material: "not_stated_by_factory",
          moq: "unverified",
        }
      : { item_id: ITEM_2, fit: "below_minimum", product_type: null, material: null, moq: null },
  ],
});

const page = (suggestions: Suggestion[]): SuggestionPage => ({
  rfq_version: 5,
  generated_at: "2026-12-10T10:00:00Z",
  suggestions,
});

const apiError = (status: number, code: string, retryAfter: number | null = null) =>
  new ApiError(status, code, "req-1", retryAfter);

function client() {
  return new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity }, mutations: { retry: false } },
  });
}

function mount(data: Rfq = rfq(), canWrite = true) {
  vi.spyOn(api.rfqs, "invitations").mockResolvedValue([]);
  vi.spyOn(api, "directory").mockResolvedValue({ items: [], next_cursor: null });
  render(
    <QueryClientProvider client={client()}>
      <InvitationsSection orgId={ORG} rfq={data} canWrite={canWrite} />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("when the panel calls the server (3b)", () => {
  it("a member of an open RFQ asks once", async () => {
    const spy = vi.spyOn(api.rfqs, "suggestions").mockResolvedValue(page([]));
    mount();
    await screen.findByText(/لا توجد مصانع مقترحة/);
    expect(spy).toHaveBeenCalledTimes(1);
    expect(spy).toHaveBeenCalledWith(ORG, RFQ);
  });

  it("a viewer never asks (the server would refuse with 403)", async () => {
    const spy = vi.spyOn(api.rfqs, "suggestions");
    mount(rfq(), false);
    await screen.findByText("لم تُرسل دعوات بعد.");
    expect(spy).not.toHaveBeenCalled();
    expect(screen.queryByRole("region", { name: SUGGESTIONS_TITLE })).not.toBeInTheDocument();
  });

  it.each(["closed", "awarded", "cancelled"] as const)("a %s RFQ never asks", async (status) => {
    const spy = vi.spyOn(api.rfqs, "suggestions");
    mount(rfq({ status, effective_status: status }));
    await screen.findByText("لم تُرسل دعوات بعد.");
    expect(spy).not.toHaveBeenCalled();
  });

  it("a published RFQ past its deadline (effective status closed) never asks", async () => {
    const spy = vi.spyOn(api.rfqs, "suggestions");
    mount(rfq({ status: "published", effective_status: "closed" }));
    await screen.findByText("لم تُرسل دعوات بعد.");
    expect(spy).not.toHaveBeenCalled();
  });
});

describe("answers", () => {
  it("404 (feature off): the panel disappears, the invitations stay", async () => {
    const spy = vi.spyOn(api.rfqs, "suggestions").mockRejectedValue(apiError(404, "not_found"));
    mount();
    await screen.findByText("لم تُرسل دعوات بعد.");
    await vi.waitFor(() => {
      expect(spy).toHaveBeenCalledTimes(1);
    });
    await vi.waitFor(() => {
      expect(screen.queryByRole("region", { name: SUGGESTIONS_TITLE })).not.toBeInTheDocument();
    });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expectLabelledRegion("المصانع المدعوة");
  });

  it("503 suggestions_unavailable: a retry state; retrying asks again, never by itself", async () => {
    const spy = vi
      .spyOn(api.rfqs, "suggestions")
      .mockRejectedValueOnce(apiError(503, "suggestions_unavailable", 2))
      .mockResolvedValueOnce(page([suggestion(F1, "مصنع النور", 2)]));
    mount();
    const region = await screen.findByRole("region", { name: SUGGESTIONS_TITLE });
    await within(region).findByText("الاقتراحات غير متاحة الآن لكثرة الطلبات. حاول مرة أخرى بعد لحظات.");
    expect(spy).toHaveBeenCalledTimes(1);
    await userEvent.setup().click(within(region).getByRole("button", { name: "إعادة المحاولة" }));
    await within(region).findByText("مصنع النور");
    expect(spy).toHaveBeenCalledTimes(2);
  });

  it("429 quota_exceeded: the quota message, not the busy state", async () => {
    vi.spyOn(api.rfqs, "suggestions").mockRejectedValue(apiError(429, "quota_exceeded", 1800));
    mount();
    const region = await screen.findByRole("region", { name: SUGGESTIONS_TITLE });
    await within(region).findByText("وصلت منشأتك إلى الحد المسموح لهذا النوع من العمليات. حاول لاحقاً.");
  });

  it("an empty answer offers the directory, filtered by the RFQ's packaging type and governorate", async () => {
    vi.spyOn(api.rfqs, "suggestions").mockResolvedValue(page([]));
    mount();
    const directory = vi.mocked(api.directory);
    const region = await screen.findByRole("region", { name: SUGGESTIONS_TITLE });
    await userEvent.setup().click(await within(region).findByRole("button", { name: "البحث في الدليل" }));
    const dialog = await screen.findByRole("dialog", { name: "دعوة مصانع" });
    await within(dialog).findByText("لا توجد مصانع مطابقة.");
    expect(directory).toHaveBeenLastCalledWith(ORG, { verified: true, packagingTypeId: BOX.id, governorateId: CAIRO.id });
  });
});

describe("the list and inviting", () => {
  it("shows the server's order and statuses as text, with no score", async () => {
    vi.spyOn(api.rfqs, "suggestions").mockResolvedValue(
      page([suggestion(F2, "مصنع الأمل", 1), suggestion(F1, "مصنع النور", 2)]),
    );
    mount();
    const list = await screen.findByRole("list", { name: "المصانع المقترحة" });
    const rows = within(list).getAllByRole("checkbox");
    expect(rows.map((r) => r.closest("label")?.textContent)).toEqual([
      expect.stringContaining("مصنع الأمل"),
      expect.stringContaining("مصنع النور"),
    ]);
    const first = within(list).getByRole("list", { name: "مطابقة البنود: مصنع الأمل" });
    expect(first).toHaveTextContent("البند 1: علبة كبيرة");
    expect(first).toHaveTextContent("مطابق");
    expect(first).toHaveTextContent("الخامة مطابقة");
    expect(first).toHaveTextContent("الكمية تفي بالحد الأدنى المذكور");
    expect(first).toHaveTextContent("البند 2: علبة صغيرة");
    expect(first).toHaveTextContent("الكمية أقل من حدّه الأدنى");
    const second = within(list).getByRole("list", { name: "مطابقة البنود: مصنع النور" });
    expect(second).toHaveTextContent("مطابقة محتملة");
    expect(second).toHaveTextContent("لم يذكر المصنع خاماته");
    expect(second).toHaveTextContent("الحد الأدنى غير مؤكد");
    expect(list).toHaveTextContent("يغطي 1 من 2 بنود");
    expect(list).not.toHaveTextContent("%");
  });

  it("invites the chosen factories once, with one Idempotency-Key, then asks again", async () => {
    const suggestions = vi
      .spyOn(api.rfqs, "suggestions")
      .mockResolvedValue(page([suggestion(F1, "مصنع النور", 2), suggestion(F2, "مصنع الأمل", 1)]));
    let finish!: (v: BuyerInvitation[]) => void;
    const invite = vi.spyOn(api.rfqs, "invite").mockImplementation(
      () =>
        new Promise((r) => {
          finish = r;
        }),
    );
    mount();
    const user = userEvent.setup();
    const list = await screen.findByRole("list", { name: "المصانع المقترحة" });
    const boxes = within(list).getAllByRole("checkbox");
    expect(boxes).toHaveLength(2);
    await user.click(boxes[1] as HTMLElement);
    await user.click(boxes[0] as HTMLElement);
    const button = screen.getByRole("button", { name: /دعوة المصانع المختارة/ });
    await user.click(button);
    await user.click(button);
    expect(invite).toHaveBeenCalledTimes(1);
    expect(invite).toHaveBeenCalledWith(ORG, RFQ, [F2, F1], expect.stringMatching(/\S{16,}/));
    finish([{ id: "inv-1" }, { id: "inv-2" }] as unknown as BuyerInvitation[]);
    await screen.findByText("أُرسلت 2 دعوة.");
    await vi.waitFor(() => {
      expect(suggestions).toHaveBeenCalledTimes(2);
    });
  });

  it("a refusal keeps the selection and names the factory's reason", async () => {
    vi.spyOn(api.rfqs, "suggestions").mockResolvedValue(page([suggestion(F1, "مصنع النور", 2)]));
    vi.spyOn(api.rfqs, "invite").mockRejectedValue(
      new ApiError(409, "invitation_exists", "req-2", null, { organization_ids: [F1] }),
    );
    mount();
    const user = userEvent.setup();
    const list = await screen.findByRole("list", { name: "المصانع المقترحة" });
    await user.click(within(list).getByRole("checkbox"));
    await user.click(screen.getByRole("button", { name: /دعوة المصانع المختارة/ }));
    await within(list).findByText("مصنع النور: مدعو بالفعل");
    expect(within(list).getByRole("checkbox")).toBeChecked();
  });

  it("is a named region with its heading and has no serious axe violations", async () => {
    vi.spyOn(api.rfqs, "suggestions").mockResolvedValue(
      page([suggestion(F1, "مصنع النور", 2), suggestion(F2, "مصنع الأمل", 1)]),
    );
    mount();
    await screen.findByRole("list", { name: "المصانع المقترحة" });
    expectLabelledRegion(SUGGESTIONS_TITLE, 3);
    await expectNoSeriousAxeViolations(document.body);
  });

  it("the busy state has no serious axe violations", async () => {
    vi.spyOn(api.rfqs, "suggestions").mockRejectedValue(apiError(503, "suggestions_unavailable", 2));
    mount();
    await screen.findByRole("button", { name: "إعادة المحاولة" });
    await expectNoSeriousAxeViolations(document.body);
  });
});

describe("D6: the factory form's product type note", () => {
  const detail = {
    organization: {
      id: ORG,
      name: "مصنع النور",
      type: "factory",
      verified: true, logo_file_id: null,
      address: null,
      created_at: "2026-12-05T10:00:00Z",
    },
    role: "owner",
    member_count: 1,
  } as OrganizationDetail;
  const vocabulary: Vocabulary = {
    lists: {
      packaging_type: [{ ...BOX, label_en: null, parent_code: null, sort_order: 0 }],
      product_type: [
        {
          id: "00000000-0000-7000-8000-00000000a1aa",
          code: "pizza",
          label_ar: "علبة بيتزا",
          label_en: null,
          parent_code: "box",
          active: true,
          sort_order: 0,
        },
      ],
      material: [],
      printing_method: [],
      finish: [],
      governorate: [],
    },
    units: {},
  };

  it("describes the optional product type field, which stays optional", async () => {
    const c = client();
    c.setQueryData(VOCABULARY_KEY, vocabulary);
    c.setQueryData(profileKey(ORG), { id: "p1" });
    c.setQueryData(capabilitiesKey(ORG), { items: [] as Capability[] });
    render(
      <QueryClientProvider client={c}>
        <MemoryRouter initialEntries={[`/o/${ORG}/factory/products`]}>
          <Routes>
            <Route path="/o/:orgId" element={<Outlet context={detail} />}>
              <Route path="factory/products" element={<FactoryProductsPage />} />
            </Route>
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await userEvent.setup().click(await screen.findByRole("button", { name: "إضافة منتج أو خدمة" }));
    const field = await screen.findByRole("combobox", { name: "نوع المنتج (اختياري)" });
    expect(field).toHaveAccessibleDescription(PRODUCT_TYPE_NOTE);
    expect(field).not.toBeRequired();
    expect(within(field).getByRole("option", { name: "غير محدد" })).toHaveValue("");
  });
});
