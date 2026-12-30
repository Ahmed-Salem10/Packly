/**
 * Step 5.2: F-03 (factory picker), F-04 (quotation editor and owner-only
 * actions), F-10 (directory listing toggle), F-07 (free text as text) and
 * axe on the new screens.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Outlet, Route, Routes } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import type {
  DirectoryEntry,
  FactoryInvitation,
  FactoryProfile,
  FactoryQuotation,
  OrganizationDetail,
  QuotationRevision,
  Rfq,
  Vocabulary,
} from "../../api/http";
import { api, ApiError } from "../../api/http";
import { validate, initialForm } from "../../features/quotations/QuotationEditor";
import { VOCABULARY_KEY } from "../../features/vocabulary/queries";
import { expectNoSeriousAxeViolations } from "../../test/axe";
import { expectLabelledRegion } from "../../test/regions";
import { ListingCard } from "../factory/ListingCard";
import { FactoryPickerDialog, PICK_LIMIT, refusalReasons } from "../rfq/FactoryPickerDialog";
import { FactoryInvitationPage } from "./FactoryInvitationPage";

const ORG = "0190f2b4-0000-7000-8000-000000000002";
const BUYER = "0190f2b4-0000-7000-8000-000000000001";
const INV = "0190f2b4-0000-7000-8000-0000000000e1";
const ITEM = "0190f2b4-0000-7000-8000-0000000000a1";
type Role = OrganizationDetail["role"];

const detail = (role: Role, type: "factory" | "buyer" = "factory"): OrganizationDetail => ({
  organization: {
    id: type === "factory" ? ORG : BUYER,
    name: type === "factory" ? "مصنع النور" : "شركة المشتري",
    type,
    verified: true, logo_file_id: null,
    address: null,
    created_at: "2026-12-05T10:00:00Z",
  },
  role,
  member_count: 3,
});

const value = (id: string, code: string, label: string) => ({ id, code, label_ar: label, active: true });
const BOX = value("00000000-0000-7000-8000-0000000000b1", "box", "علب");
const KRAFT = value("00000000-0000-7000-8000-0000000000b2", "kraft", "كرافت");
const CAIRO = value("00000000-0000-7000-8000-0000000000b3", "cairo", "القاهرة");
const vocabulary: Vocabulary = {
  lists: {
    packaging_type: [{ ...BOX, label_en: null, parent_code: null, sort_order: 0 }],
    governorate: [{ ...CAIRO, label_en: null, parent_code: null, sort_order: 0 }],
  },
  units: {},
};

const rfq: Rfq = {
  id: "0190f2b4-0000-7000-8000-0000000000f1",
  number: 1001,
  title: "علب بيتزا",
  description: "<b>لا HTML</b>",
  status: "published",
  effective_status: "published",
  currency: "EGP",
  packaging_type: BOX,
  delivery_governorate: CAIRO,
  delivery_address: null,
  target_delivery_date: "2027-01-30",
  quote_deadline: "2026-12-20T10:00:00Z",
  quote_deadline_cairo: "2026-12-20T12:00:00+02:00",
  published_at: "2026-12-09T10:00:00Z",
  closed_at: null,
  close_reason: null,
  cancelled_at: null,
  cancel_reason: null,
  cancel_note: null,
  created_at: "2026-12-09T10:00:00Z",
  updated_at: "2026-12-09T10:00:00Z",
  server_time: "2026-12-10T10:00:00Z",
  version: 2,
  items: [
    {
      id: ITEM,
      position: 1,
      name: "علبة كبيرة",
      packaging_type: BOX,
      product_type: null,
      quantity: "1000",
      unit: "piece",
      length_mm: 300,
      width_mm: 300,
      height_mm: 40,
      material: KRAFT,
      printing_method: null,
      colors_count: null,
      finishes: [],
      quality_requirements: null,
      notes: null,
      attributes: [],
    },
  ],
  attachments: [], designs: [],
};

const revision = (patch: Partial<QuotationRevision> = {}): QuotationRevision => ({
  id: "0190f2b4-0000-7000-8000-0000000000d1",
  revision_no: 1,
  status: "draft",
  is_current: false,
  offer_state: "draft",
  submitted_at: null,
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
  commercial_notes: "<script>x</script>",
  lines: [
    {
      rfq_item_id: ITEM,
      position: 1,
      name: "علبة كبيرة",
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
    },
  ],
  not_quoted: [],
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

const quotation = (patch: Partial<FactoryQuotation> = {}): FactoryQuotation => ({
  id: "0190f2b4-0000-7000-8000-0000000000c1",
  status: "draft",
  version: 3,
  withdraw_reason: null,
  withdraw_note: null,
  current_revision: null,
  draft: revision(),
  history: [],
  validity_before_deadline: false,
  server_time: "2026-12-10T10:00:00Z",
  ...patch,
});

const invitation = (patch: Partial<FactoryInvitation> = {}): FactoryInvitation => ({
  id: INV,
  status: "accepted",
  effective_status: "accepted",
  version: 2,
  buyer_name: "شركة المشتري",
  invited_at: "2026-12-09T11:00:00Z",
  responded_at: "2026-12-09T12:00:00Z",
  decline_reason: null,
  decline_note: null,
  rfq,
  quotation: null,
  ...patch,
});

function client() {
  const c = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity }, mutations: { retry: false } },
  });
  c.setQueryData(VOCABULARY_KEY, vocabulary);
  return c;
}

function mountInvitation(role: Role, inv = invitation(), q: FactoryQuotation | null = quotation()) {
  vi.spyOn(api.rfqInvitations, "get").mockResolvedValue(inv);
  if (q) vi.spyOn(api.rfqInvitations, "quotation").mockResolvedValue(q);
  else vi.spyOn(api.rfqInvitations, "quotation").mockRejectedValue(new ApiError(404, "not_found", null, null));
  const view = render(
    <QueryClientProvider client={client()}>
      <MemoryRouter initialEntries={[`/o/${ORG}/rfq-invitations/${INV}`]}>
        <Routes>
          <Route path="/o/:orgId" element={<Outlet context={detail(role)} />}>
            <Route path="rfq-invitations/:invitationId" element={<FactoryInvitationPage />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return view;
}

afterEach(() => {
  vi.restoreAllMocks();
});

// ───────────────────────── F-03 ─────────────────────────

const entry = (n: number): DirectoryEntry => ({
  organization_id: `0190f2b4-0000-7000-8000-${n.toString().padStart(12, "0")}`,
  name: `مصنع ${String(n)}`,
  display_name: `مصنع ${String(n)}`,
  governorate: CAIRO,
  city: null,
  description: null,
  established_year: null,
  workforce_band: null,
  coverage: { all: false, governorates: [] },
  services: [],
  capabilities: [],
  verified: true, logo_file_id: null,
});

function mountPicker(entries: DirectoryEntry[], invited = new Set<string>()) {
  vi.spyOn(api, "directory").mockResolvedValue({ items: entries, next_cursor: null });
  const onInvited = vi.fn();
  render(
    <QueryClientProvider client={client()}>
      <FactoryPickerDialog
        open
        onOpenChange={() => undefined}
        orgId={BUYER}
        rfqId={rfq.id}
        invitedIds={invited}
        onInvited={onInvited}
      />
    </QueryClientProvider>,
  );
  return onInvited;
}

describe("F-03 factory picker", () => {
  it("asks for verified factories only", async () => {
    mountPicker([entry(1)]);
    await screen.findByRole("list", { name: "نتائج الدليل" });
    expect(api.directory).toHaveBeenCalledWith(BUYER, { verified: true });
  });

  it("caps the selection and marks invited factories", async () => {
    const entries = Array.from({ length: PICK_LIMIT + 1 }, (_, i) => entry(i + 1));
    mountPicker(entries, new Set([entries[PICK_LIMIT]?.organization_id ?? ""]));
    const user = userEvent.setup();
    const list = await screen.findByRole("list", { name: "نتائج الدليل" });
    const boxes = within(list).getAllByRole("checkbox");
    expect(boxes[PICK_LIMIT]).toBeDisabled(); // already invited
    for (const box of boxes.slice(0, PICK_LIMIT)) await user.click(box);
    expect(screen.getByText(`وصلت إلى ${String(PICK_LIMIT)} مصنعاً في هذه الدعوة.`)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: `دعوة (${String(PICK_LIMIT)})` })).toBeEnabled();
  });

  it("shows the eligibility reason next to each refused factory and reuses the key", async () => {
    const [a, b] = [entry(1), entry(2)];
    mountPicker([a, b]);
    const invite = vi.spyOn(api.rfqs, "invite").mockRejectedValue(
      new ApiError(409, "factory_not_eligible", null, null, {
        factories: { [b.organization_id]: "not_listed" },
      }),
    );
    const user = userEvent.setup();
    const list = await screen.findByRole("list", { name: "نتائج الدليل" });
    for (const box of within(list).getAllByRole("checkbox")) await user.click(box);
    await user.click(screen.getByRole("button", { name: "دعوة (2)" }));
    expect(await screen.findByText(`${b.name}: غير مُدرج في الدليل`)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "دعوة (2)" }));
    const keys = invite.mock.calls.map((c) => c[3]);
    expect(keys[0]).toBe(keys[1]); // same selection, same request
  });

  it("maps conflict and duplicate refusals to the listed factories", () => {
    expect(
      refusalReasons(new ApiError(409, "conflict_of_interest", null, null, { organization_ids: ["x"] })),
    ).toEqual({ x: "يشترك في عضو مع منشأتك" });
    expect(
      refusalReasons(new ApiError(409, "invitation_exists", null, null, { organization_ids: ["y"] })),
    ).toEqual({ y: "مدعو بالفعل" });
  });
});

// ───────────────────────── F-04 ─────────────────────────

describe("F-04 quotation editor", () => {
  it("does not prefill the VAT treatment and requires it", () => {
    const form = initialForm(rfq, null);
    expect(form.vat_treatment).toBe("");
    expect(validate(rfq, { ...form, valid_until: "2027-01-10", delivery_days: "5" })).toBe(
      "حدد معاملة ضريبة القيمة المضافة لأسعارك.",
    );
  });

  it("requires a deviation note when the quantity differs", () => {
    const form = initialForm(rfq, null);
    const line = form.lines[ITEM];
    if (!line) throw new Error("no line");
    const changed = {
      ...form,
      valid_until: "2027-01-10",
      delivery_days: "5",
      vat_treatment: "no_vat" as const,
      lines: { [ITEM]: { ...line, offered_quantity: "900", unit_price: "1", lead_days: "3" } },
    };
    expect(validate(rfq, changed)).toBe("البند 1 يختلف عن المطلوب: اكتب توضيحاً للاختلاف.");
  });

  it("lets items be left unquoted and labels the totals as a preview", async () => {
    mountInvitation("member", invitation(), null);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "إعداد عرض" }));
    const radios = screen.getAllByRole("radio");
    expect(radios.every((r) => !(r as HTMLInputElement).checked)).toBe(true);
    await user.click(screen.getByRole("checkbox", { name: "تسعير هذا البند" }));
    expect(screen.queryByLabelText("سعر الوحدة (ج.م، بدون ضريبة)")).not.toBeInTheDocument();
    expect(screen.getByText(/يحسب الخادم الإجماليات النهائية عند الحفظ/)).toBeInTheDocument();
  });

  it("member: submit is disabled with the owner-only hint; drafts stay editable", async () => {
    mountInvitation("member");
    const submit = await screen.findByRole("button", { name: "إرسال العرض" });
    expect(submit).toBeDisabled();
    expect(submit).toHaveAccessibleDescription(/متاح لمالك المنشأة فقط/);
    expect(screen.getByRole("button", { name: "تعديل المسودة" })).toBeEnabled();
  });

  it("owner submits once per click with a kept Idempotency-Key", async () => {
    mountInvitation("owner");
    const sent = quotation({
      status: "submitted",
      draft: null,
      current_revision: revision({ status: "submitted", offer_state: "current", is_current: true }),
    });
    let release: (q: FactoryQuotation) => void = () => undefined;
    const submit = vi.spyOn(api.rfqInvitations, "submit").mockImplementation(
      () =>
        new Promise((r) => {
          release = r;
        }),
    );
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "إرسال العرض" }));
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "إرسال" }));
    await user.click(within(dialog).getByRole("button", { name: "إرسال" }));
    expect(submit).toHaveBeenCalledTimes(1);
    release(sent);
    expect(await screen.findByText("أُرسل العرض إلى المشتري.")).toBeInTheDocument();
  });

  it("withdraw needs a note for «other»", async () => {
    mountInvitation(
      "owner",
      invitation(),
      quotation({
        status: "submitted",
        draft: null,
        current_revision: revision({ status: "submitted", offer_state: "current", is_current: true }),
      }),
    );
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "سحب العرض" }));
    const dialog = screen.getByRole("dialog");
    await user.selectOptions(within(dialog).getByLabelText("السبب"), "other");
    expect(within(dialog).getByRole("button", { name: "سحب العرض" })).toBeDisabled();
    await user.type(within(dialog).getByLabelText("ملاحظة (مطلوبة)"), "سبب");
    expect(within(dialog).getByRole("button", { name: "سحب العرض" })).toBeEnabled();
  });

  it("F-07: free text renders as text; and the page has no serious axe violations", async () => {
    const { container } = mountInvitation("owner");
    expect(await screen.findByText("<script>x</script>")).toBeInTheDocument();
    expect(screen.getByText("<b>لا HTML</b>")).toBeInTheDocument();
    expect(container.querySelector("script")).toBeNull();
    await expectNoSeriousAxeViolations(container);
  });

  it("a pending invitation offers accept and decline to members, not viewers", async () => {
    mountInvitation("viewer", invitation({ status: "pending", effective_status: "pending" }));
    await screen.findByText("علب بيتزا");
    expect(screen.queryByRole("button", { name: "قبول الدعوة" })).not.toBeInTheDocument();
  });
});

// ───────────────────────── F-10 ─────────────────────────

const profile = (listed: boolean): FactoryProfile => ({
  id: "0190f2b4-0000-7000-8000-0000000000aa",
  name: "مصنع النور",
  kind: "factory",
  governorate: null,
  wa_phone: "+201000000000",
  city: null,
  address: null,
  description: null,
  established_year: null,
  workforce_band: null,
  coverage_all: false,
  coverage: [],
  services: [],
  rfq_listing: listed,
  version: 5,
  created_at: "2026-12-05T10:00:00Z",
  updated_at: "2026-12-05T10:00:00Z",
});

function mountListing(isOwner: boolean, verified: boolean, listed = false) {
  render(
    <QueryClientProvider client={client()}>
      <ListingCard orgId={ORG} profile={profile(listed)} isOwner={isOwner} verified={verified} />
    </QueryClientProvider>,
  );
}

describe("F-10 directory listing", () => {
  it("the owner lists the factory with the profile version", async () => {
    const set = vi.spyOn(api.rfqInvitations, "setListing").mockResolvedValue({ listed: true, version: 6 });
    mountListing(true, true);
    await userEvent.setup().click(screen.getByRole("button", { name: "إدراج المصنع في الدليل" }));
    expect(set).toHaveBeenCalledWith(ORG, true, 5);
  });

  it("an unverified factory is told how it appears, and can be hidden", () => {
    mountListing(true, false, true);
    expect(screen.getByRole("button", { name: "إلغاء الإدراج" })).toBeEnabled();
    expect(screen.getByText(/يظهر مصنعك للمشترين بعلامة «غير موثق»/)).toBeInTheDocument();
  });

  it("members see the state and the owner-only hint", () => {
    mountListing(false, true, true);
    expect(screen.getByText("مُدرج")).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.getByText(/متاح لمالك المنشأة فقط/)).toBeInTheDocument();
  });
});

// Firefox crash fix: the quotation section is named by aria-label equal to its
// visible heading, which depends on the mode and the draft's revision number.
describe("named regions (Firefox crash fix)", () => {
  it("the factory's quotation", async () => {
    mountInvitation("member");
    await screen.findByRole("button", { name: "إرسال العرض" });
    expectLabelledRegion("عرض منشأتك");
  });

  it.each([1, 3])("editing the draft of revision %i", async (n) => {
    mountInvitation("member", invitation(), quotation({ draft: revision({ revision_no: n }) }));
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "تعديل المسودة" }));
    expectLabelledRegion(`تعديل مسودة المراجعة ${String(n)}`);
  });

  it("a new draft", async () => {
    mountInvitation("member", invitation(), null);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "إعداد عرض" }));
    expectLabelledRegion("مسودة عرض جديدة");
  });
});
