/**
 * Step 5.1: F-01 (RFQ editor), F-02 (publish, close, cancel dialogs by role)
 * and F-09 (axe) for the new RFQ pages.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Outlet, Route, Routes } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { OrganizationDetail, Rfq, Vocabulary } from "../../api/http";
import { api, ApiError } from "../../api/http";
import { rfqKey } from "../../features/rfq/queries";
import { VOCABULARY_KEY } from "../../features/vocabulary/queries";
import { expectNoSeriousAxeViolations } from "../../test/axe";
import { expectLabelledRegion } from "../../test/regions";
import { RfqDetailPage } from "./RfqDetailPage";
import { RfqEditorPage } from "./RfqEditorPage";
import { RfqListPage } from "./RfqListPage";
import { fromRfq, toWrite } from "./requestForm";

const ORG = "0190f2b4-0000-7000-8000-000000000001";
const RFQ = "0190f2b4-0000-7000-8000-0000000000f1";
type Role = OrganizationDetail["role"];

const detail = (role: Role): OrganizationDetail => ({
  organization: {
    id: ORG,
    name: "شركة المشتري",
    type: "buyer",
    verified: false, logo_file_id: null,
    address: null,
    created_at: "2026-12-05T10:00:00Z",
  },
  role,
  member_count: 3,
});

const v = (
  list: string,
  code: string,
  label: string,
  parent: string | null = null,
) => ({
  id: `00000000-0000-7000-8000-${list.length.toString().padStart(4, "0")}${code
    .padEnd(8, "0")
    .slice(0, 8)
    .replace(/[^0-9a-f]/g, "a")}`,
  code,
  label_ar: label,
  label_en: null,
  parent_code: parent,
  active: true,
  sort_order: 0,
});
const BOX = v("packaging_type", "box", "علب");
const KRAFT = v("material", "kraft", "كرافت");
const NOT_SURE = v("material", "not_sure", "مش متأكد، محتاج مساعدة من المصنع");
const CAIRO = v("governorate", "cairo", "القاهرة");
const vocabulary: Vocabulary = {
  lists: {
    packaging_type: [BOX],
    product_type: [v("product_type", "pizza", "علبة بيتزا", "box")],
    material: [KRAFT, NOT_SURE],
    printing_method: [],
    finish: [],
    governorate: [CAIRO],
  },
  units: {},
};
const value = (x: typeof BOX) => ({
  id: x.id,
  code: x.code,
  label_ar: x.label_ar,
  active: true,
});

const rfq = (patch: Partial<Rfq> = {}): Rfq => ({
  id: RFQ,
  number: 1001,
  title: "علب بيتزا",
  description: "",
  status: "draft",
  effective_status: "draft",
  currency: "EGP",
  packaging_type: value(BOX),
  delivery_governorate: value(CAIRO),
  delivery_address: null,
  target_delivery_date: "2026-12-30",
  quote_deadline: "2026-12-20T10:00:00Z",
  quote_deadline_cairo: "2026-12-20T12:00:00+02:00",
  published_at: null,
  closed_at: null,
  close_reason: null,
  cancelled_at: null,
  cancel_reason: null,
  cancel_note: null,
  created_at: "2026-12-09T10:00:00Z",
  updated_at: "2026-12-09T10:00:00Z",
  server_time: "2026-12-09T10:00:00Z",
  version: 4,
  items: [
    {
      id: "0190f2b4-0000-7000-8000-0000000000a1",
      position: 1,
      name: "علبة كبيرة",
      packaging_type: value(BOX),
      product_type: null,
      quantity: "1000",
      unit: "piece",
      length_mm: 300,
      width_mm: 300,
      height_mm: 40,
      material: value(KRAFT),
      printing_method: null,
      colors_count: null,
      finishes: [],
      quality_requirements: null,
      notes: null,
      attributes: [],
    },
  ],
  attachments: [], designs: [],
  ...patch,
});

function client() {
  const c = new QueryClient({
    defaultOptions: {
      queries: { retry: false, staleTime: Infinity },
      mutations: { retry: false },
    },
  });
  c.setQueryData(VOCABULARY_KEY, vocabulary);
  return c;
}

function mount(role: Role, path: string, c = client()) {
  render(
    <QueryClientProvider client={c}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/o/:orgId" element={<Outlet context={detail(role)} />}>
            <Route path="rfqs" element={<RfqListPage />} />
            <Route path="rfqs/new" element={<RfqEditorPage />} />
            <Route path="rfqs/:rfqId" element={<RfqDetailPage />} />
            <Route path="rfqs/:rfqId/edit" element={<RfqEditorPage />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return c;
}

function withRfq(data: Rfq) {
  const c = client();
  c.setQueryData(rfqKey(ORG, data.id), data);
  vi.spyOn(api.rfqs, "get").mockResolvedValue(data);
  return c;
}

const deferred = <T,>() => {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((r) => {
    resolve = r;
  });
  return { promise, resolve };
};

beforeEach(() => {
  vi.spyOn(api.designs, "list").mockResolvedValue({ items: [], next_cursor: null });
});
afterEach(() => {
  vi.restoreAllMocks();
});

const press = (user: ReturnType<typeof userEvent.setup>, name: string) => user.click(screen.getByRole("button", { name }));
const now = (days: number) => new Date(Date.now() + days * 86_400_000).toISOString().slice(0, 10);

/** Steps 1 to 3 of a new request; ends on the review. */
async function fill(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole("radio", { name: "علب" }));
  await user.type(screen.getByLabelText("اسم المنتج"), "علبة برجر");
  await user.type(screen.getByLabelText("مجال النشاط (اختياري)"), "مطعم");
  await press(user, "التالي");
  await user.type(screen.getByLabelText("الكمية"), "٢٥٠");
  await user.click(screen.getByLabelText("مش متأكد، محتاج مساعدة من المصنع"));
  await press(user, "التالي");
  await user.selectOptions(screen.getByLabelText("محافظة التسليم"), CAIRO.id);
  await user.type(screen.getByLabelText("تاريخ التسليم المطلوب"), now(20));
  await press(user, "التالي");
}

describe("F-01 RFQ editor", () => {
  it("an empty form says what is missing and sends nothing", async () => {
    const create = vi.spyOn(api.rfqs, "create");
    mount("member", `/o/${ORG}/rfqs/new`);
    const user = userEvent.setup();
    await press(user, "حفظ المسودة");
    expect(screen.getByText("اكتب اسم المنتج.")).toBeInTheDocument();
    expect(screen.getByText("اختر نوع التغليف.")).toBeInTheDocument();
    await press(user, "التالي");
    expect(screen.getByRole("heading", { level: 2, name: "المنتج" })).toBeInTheDocument();
    expect(create).not.toHaveBeenCalled();
  });

  it("goes through the four steps and sends once, with what was typed", async () => {
    const create = vi.spyOn(api.rfqs, "create").mockResolvedValue(rfq({ version: 1 }));
    const replace = vi.spyOn(api.rfqs, "replace").mockResolvedValue(rfq({ version: 2 }));
    const publish = vi
      .spyOn(api.rfqs, "publish")
      .mockRejectedValueOnce(new ApiError(503, "unavailable", null, null))
      .mockResolvedValueOnce(rfq({ status: "published", effective_status: "published", version: 3 }));
    vi.spyOn(api.rfqs, "invitations").mockResolvedValue([]);
    vi.spyOn(api.rfqs, "quotations").mockResolvedValue([]);
    vi.spyOn(api, "directory").mockResolvedValue({ items: [], next_cursor: null });
    mount("owner", `/o/${ORG}/rfqs/new`);
    const user = userEvent.setup();
    await fill(user);
    expect(screen.getByLabelText("اسم الشركة")).toHaveValue("شركة المشتري");
    await user.type(screen.getByLabelText("رقم الموبايل (اختياري)"), "0123");
    await press(user, "إرسال الطلب");
    expect(screen.getByText(/اكتب رقم موبايل مصري صحيح/)).toBeInTheDocument();
    await user.clear(screen.getByLabelText("رقم الموبايل (اختياري)"));
    await user.type(screen.getByLabelText("رقم الموبايل (اختياري)"), "01012345678");
    await press(user, "إرسال الطلب");
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "إرسال" }));
    // Publishing failed after the draft was made: the next try is the same draft.
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    await press(user, "إرسال الطلب");
    await user.dblClick(within(screen.getByRole("dialog")).getByRole("button", { name: "إرسال" }));
    expect(await screen.findByRole("dialog", { name: "دعوة مصانع" })).toBeInTheDocument();
    expect(create).toHaveBeenCalledTimes(1);
    expect(replace).toHaveBeenCalledTimes(1);
    expect(replace.mock.calls[0]?.[3]).toBe(1);
    expect(publish.mock.calls).toEqual([[ORG, RFQ, 1], [ORG, RFQ, 2]]);
    expect(create.mock.calls[0]?.[1]).toMatchObject({
      title: "علب - علبة برجر",
      packaging_type_id: BOX.id,
      contact_phone: "01012345678",
      items: [
        {
          name: "علبة برجر",
          quantity: "250",
          material_id: NOT_SURE.id,
          attributes: [{ name: "مجال النشاط", value: "مطعم" }],
        },
      ],
    });
  }, 20_000);

  it("a member saves a draft; sending is the owner's", async () => {
    mount("member", `/o/${ORG}/rfqs/new`);
    await fill(userEvent.setup());
    expect(screen.queryByRole("button", { name: "إرسال الطلب" })).not.toBeInTheDocument();
    expect(screen.getByText(/متاح لمالك المنشأة فقط/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "حفظ المسودة" })).toBeEnabled();
  }, 20_000);

  it("refuses a Cairo time skipped by the spring change", async () => {
    mount("member", `/o/${ORG}/rfqs/${RFQ}/edit`, withRfq(rfq()));
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /الملفات والتسليم/ }));
    await user.type(screen.getByLabelText("آخر موعد لاستلام العروض"), "2026-04-24");
    await user.type(screen.getByLabelText("الساعة"), "00:30");
    await press(user, "حفظ المسودة");
    expect(screen.getByText(/هذا الوقت غير موجود في توقيت القاهرة/)).toBeInTheDocument();
  });

  it("creates with an Idempotency-Key and a Cairo offset, and reuses the key on retry", async () => {
    const create = vi
      .spyOn(api.rfqs, "create")
      .mockRejectedValueOnce(new ApiError(503, "unavailable", null, null))
      .mockResolvedValueOnce(rfq());
    mount("member", `/o/${ORG}/rfqs/new`);
    const user = userEvent.setup();
    await fill(user);
    await press(user, "السابق");
    await user.type(screen.getByLabelText("آخر موعد لاستلام العروض"), "2026-07-10");
    await user.type(screen.getByLabelText("الساعة"), "23:59");
    await press(user, "حفظ المسودة");
    await screen.findByRole("alert");
    await press(user, "حفظ المسودة");
    expect(create).toHaveBeenCalledTimes(2);
    const [first, second] = create.mock.calls;
    expect(first?.[1]).toMatchObject({ quote_deadline: "2026-07-10T23:59:00+03:00" });
    expect(first?.[2]).toBe(second?.[2]);
  }, 20_000);

  it("adds, reorders and removes products, then saves with the version", async () => {
    const replace = vi
      .spyOn(api.rfqs, "replace")
      .mockResolvedValue(rfq({ version: 5 }));
    mount("member", `/o/${ORG}/rfqs/${RFQ}/edit`, withRfq(rfq()));
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "إضافة منتج آخر" }));
    await user.type(screen.getAllByLabelText("اسم المنتج")[1] as HTMLElement, "علبة صغيرة");
    await press(user, "تحريك المنتج 2 لأعلى");
    expect(screen.getAllByLabelText("اسم المنتج")[0]).toHaveValue("علبة صغيرة");
    await press(user, "حذف المنتج 2");
    expect(screen.getAllByLabelText("اسم المنتج")).toHaveLength(1);
    // The remaining product is the new one, still incomplete.
    await press(user, "حفظ المسودة");
    expect(replace).not.toHaveBeenCalled();
    await user.click(screen.getByRole("radio", { name: "علب" }));
    await press(user, "حفظ المسودة");
    // The rest of what is missing is on the next step, which opens.
    await user.selectOptions(screen.getByLabelText("الخامة"), KRAFT.id);
    await user.type(screen.getByLabelText("الكمية"), "250.5");
    await press(user, "حفظ المسودة");
    expect(replace).toHaveBeenCalledTimes(1);
    expect(replace.mock.calls[0]?.[3]).toBe(4);
    expect(replace.mock.calls[0]?.[2].items).toEqual([
      expect.objectContaining({
        name: "علبة صغيرة",
        quantity: "250.5",
        material_id: KRAFT.id,
        packaging_type_id: BOX.id,
      }),
    ]);
  });

  it("reloads the RFQ after a version conflict", async () => {
    vi.spyOn(api.rfqs, "replace").mockRejectedValue(
      new ApiError(409, "version_mismatch", null, null),
    );
    mount("member", `/o/${ORG}/rfqs/${RFQ}/edit`, withRfq(rfq()));
    const get = vi.mocked(api.rfqs.get);
    await userEvent.setup().click(await screen.findByRole("button", { name: "حفظ المسودة" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(get).toHaveBeenCalled();
  });

  it("the details with their own field are read back from a saved draft", () => {
    const item = rfq().items[0];
    if (!item) throw new Error("no item");
    const attributes = [{ name: "السمك", value: "350 جرام" }, { name: "نافذة", value: "شفافة" }];
    const form = fromRfq(rfq({ items: [{ ...item, attributes }] }));
    expect(form.items[0]).toMatchObject({ thickness: "350 جرام", attributes: [{ name: "نافذة", value: "شفافة" }] });
    expect(toWrite(form, form.title).items?.[0]?.attributes).toEqual(attributes);
  });

  it("starts from a saved design", async () => {
    vi.spyOn(api.designs, "list").mockResolvedValue({ items: [{ id: "d1", name: "علبة وهج" } as never], next_cursor: null });
    mount("owner", `/o/${ORG}/rfqs/new`);
    expect(await screen.findByRole("link", { name: "علبة وهج" })).toHaveAttribute("href", `/o/${ORG}/tools/designs/d1`);
    expect(screen.getByRole("link", { name: "شكّل براندك" })).toHaveAttribute("href", "/start");
  });

  it("a shape picked from the pictures fills what is still empty", async () => {
    const create = vi.spyOn(api.rfqs, "create").mockResolvedValue(rfq());
    mount("member", `/o/${ORG}/rfqs/new`);
    const user = userEvent.setup();
    // Picking a shape chooses its type too.
    await user.click(await screen.findByRole("button", { name: "علبة بيتزا" }));
    expect(screen.getByRole("radio", { name: "علب" })).toBeChecked();
    await user.click(screen.getByRole("button", { name: "علبة برجر" }));
    expect(screen.getByLabelText("اسم المنتج")).toHaveValue("علبة برجر");
    // Another one replaces what the first filled, not what the buyer wrote.
    await user.click(screen.getByRole("button", { name: "علبة تورتة" }));
    expect(screen.getByLabelText("اسم المنتج")).toHaveValue("علبة تورتة");
    await user.type(screen.getByLabelText("اسم المنتج"), " صغيرة");
    await user.click(screen.getByRole("button", { name: "علبة بيتزا" }));
    expect(screen.getByLabelText("اسم المنتج")).toHaveValue("علبة تورتة صغيرة");
    // Every shape is one press away.
    await user.click(screen.getByRole("button", { name: /^كل الأشكال/ }));
    await user.click(screen.getByRole("button", { name: "علبة مغناطيس" }));
    await press(user, "التالي");
    expect(screen.getByLabelText("الطول (مم)")).toHaveValue("230");
    expect(screen.getByText(/ده مقاس معتاد/)).toBeInTheDocument();
    await user.type(screen.getByLabelText("الكمية"), "100");
    await user.selectOptions(screen.getByLabelText("الخامة"), KRAFT.id);
    await press(user, "حفظ المسودة");
    expect(create.mock.calls[0]?.[1].items?.[0]).toMatchObject({
      packaging_type_id: BOX.id, length_mm: 230, width_mm: 170, height_mm: 85, attributes: [{ name: "الشكل", value: "علبة مغناطيس" }],
    });
  }, 20_000);

  it("no step has serious axe violations", async () => {
    mount("owner", `/o/${ORG}/rfqs/new`);
    const user = userEvent.setup();
    await expectNoSeriousAxeViolations(document.body);
    await fill(user);
    await expectNoSeriousAxeViolations(document.body);
    await press(user, "السابق");
    await expectNoSeriousAxeViolations(document.body);
    await press(user, "السابق");
    await expectNoSeriousAxeViolations(document.body);
  }, 20_000);
});

describe("F-02 lifecycle dialogs by role", () => {
  it("owner publishes once on a double click", async () => {
    const pending = deferred<Rfq>();
    const publish = vi
      .spyOn(api.rfqs, "publish")
      .mockReturnValue(pending.promise);
    mount("owner", `/o/${ORG}/rfqs/${RFQ}`, withRfq(rfq()));
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "نشر الطلب" }));
    const dialog = screen.getByRole("dialog", { name: "نشر طلب التسعير" });
    expect(
      within(dialog).getByText(/لا يمكن تعديل المواصفات/),
    ).toBeInTheDocument();
    await user.dblClick(within(dialog).getByRole("button", { name: "نشر" }));
    expect(publish).toHaveBeenCalledTimes(1);
    expect(publish).toHaveBeenCalledWith(ORG, RFQ, 4);
    pending.resolve(
      rfq({ status: "published", effective_status: "published", version: 5 }),
    );
    expect(
      await screen.findByRole("button", { name: "إغلاق الطلب الآن" }),
    ).toBeInTheDocument();
  });

  it("member sees owner actions disabled with the owner-only hint", async () => {
    mount(
      "member",
      `/o/${ORG}/rfqs/${RFQ}`,
      withRfq(rfq({ status: "published", effective_status: "published" })),
    );
    const close = await screen.findByRole("button", {
      name: "إغلاق الطلب الآن",
    });
    expect(close).toBeDisabled();
    expect(screen.getByRole("button", { name: "إلغاء الطلب" })).toBeDisabled();
    expect(close).toHaveAccessibleDescription(/متاح لمالك المنشأة فقط/);
    // Members may extend the deadline.
    expect(
      screen.getByRole("button", { name: "تمديد آخر موعد" }),
    ).toBeEnabled();
  });

  it("viewer sees no actions", async () => {
    mount(
      "viewer",
      `/o/${ORG}/rfqs/${RFQ}`,
      withRfq(rfq({ status: "published", effective_status: "published" })),
    );
    await screen.findByText("البنود");
    expect(
      screen.queryByRole("group", { name: "إجراءات الطلب" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "إغلاق الطلب الآن" }),
    ).not.toBeInTheDocument();
  });

  it("cancel requires a note for another reason and maps errors", async () => {
    const cancel = vi
      .spyOn(api.rfqs, "cancel")
      .mockRejectedValue(new ApiError(409, "rfq_not_cancellable", null, null));
    mount(
      "owner",
      `/o/${ORG}/rfqs/${RFQ}`,
      withRfq(rfq({ status: "closed", effective_status: "closed" })),
    );
    const user = userEvent.setup();
    await user.click(
      await screen.findByRole("button", { name: "إلغاء الطلب" }),
    );
    const dialog = screen.getByRole("dialog", { name: "إلغاء طلب التسعير" });
    await user.selectOptions(within(dialog).getByLabelText("السبب"), "other");
    const confirm = within(dialog).getByRole("button", { name: "إلغاء الطلب" });
    expect(confirm).toBeDisabled();
    await user.type(
      within(dialog).getByLabelText("ملاحظة (مطلوبة)"),
      "تغير المورد",
    );
    await user.click(confirm);
    expect(cancel).toHaveBeenCalledWith(ORG, RFQ, 4, "other", "تغير المورد");
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "لا يمكن إلغاء هذا الطلب في حالته الحالية.",
    );
  });

  it("detail and list have no serious axe violations", async () => {
    mount(
      "member",
      `/o/${ORG}/rfqs/${RFQ}`,
      withRfq(rfq({ status: "published", effective_status: "published" })),
    );
    await screen.findByText("البنود");
    await expectNoSeriousAxeViolations(document.body);
  });

  it("list shows the effective status and has no serious axe violations", async () => {
    vi.spyOn(api.rfqs, "list").mockResolvedValue({
      items: [
        {
          id: RFQ,
          number: 1001,
          title: "علب بيتزا",
          status: "published",
          effective_status: "closed",
          quote_deadline: "2026-12-01T10:00:00Z",
          quote_deadline_cairo: "2026-12-01T12:00:00+02:00",
          item_count: 1,
          quotation_count: 0,
          lowest_total: null,
          created_at: "2026-11-20T10:00:00Z",
          updated_at: "2026-11-20T10:00:00Z",
        },
      ],
      next_cursor: null,
      server_time: "2026-12-09T10:00:00Z",
    });
    mount("viewer", `/o/${ORG}/rfqs`);
    expect(
      await screen.findByRole("link", { name: "علب بيتزا" }),
    ).toBeInTheDocument();
    expect(
      within(screen.getByRole("list", { name: "طلبات التسعير" })).getByText(
        "مغلق",
      ),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("link", { name: /طلب تسعير جديد/ }),
    ).not.toBeInTheDocument();
    await expectNoSeriousAxeViolations(document.body);
  });
});

const ATTACHMENT = {
  file_id: "0190f2b4-0000-7000-8000-0000000000aa",
  filename: "spec.pdf",
  content_type: "application/pdf",
  size_bytes: 10,
  scanned: true,
  item_position: null,
  position: 1,
};

// Firefox crash fix: each section is named by aria-label equal to its visible
// heading, dynamic counts included.
describe("named regions (Firefox crash fix)", () => {
  it("editor of a saved draft: the files' count from the RFQ", async () => {
    mount("owner", `/o/${ORG}/rfqs/${RFQ}/edit`, withRfq(rfq({ attachments: [ATTACHMENT], delivery_governorate: value(CAIRO) })));
    await userEvent.setup().click(await screen.findByRole("button", { name: /الملفات والتسليم/ }));
    expectLabelledRegion("المرفقات (1/10)", 3);
  });

  it("detail: items, attachments, invitations and quotations", async () => {
    vi.spyOn(api.rfqs, "invitations").mockResolvedValue([]);
    vi.spyOn(api.rfqs, "quotations").mockResolvedValue([]);
    mount(
      "member",
      `/o/${ORG}/rfqs/${RFQ}`,
      withRfq(rfq({ status: "published", effective_status: "published", attachments: [ATTACHMENT] })),
    );
    await screen.findByRole("region", { name: "البنود" });
    expectLabelledRegion("البنود");
    expectLabelledRegion("المرفقات");
    expectLabelledRegion("المصانع المدعوة");
    expectLabelledRegion("العروض المستلمة");
  });
});
