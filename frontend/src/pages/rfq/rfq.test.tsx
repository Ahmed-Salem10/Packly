/**
 * Step 5.1: F-01 (RFQ editor), F-02 (publish, close, cancel dialogs by role)
 * and F-09 (axe) for the new RFQ pages.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Outlet, Route, Routes } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { OrganizationDetail, Rfq, Vocabulary } from "../../api/http";
import { api, ApiError } from "../../api/http";
import { rfqKey } from "../../features/rfq/queries";
import { VOCABULARY_KEY } from "../../features/vocabulary/queries";
import { expectNoSeriousAxeViolations } from "../../test/axe";
import { expectLabelledRegion } from "../../test/regions";
import { RfqDetailPage } from "./RfqDetailPage";
import { RfqEditorPage } from "./RfqEditorPage";
import { RfqListPage } from "./RfqListPage";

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
const CAIRO = v("governorate", "cairo", "القاهرة");
const vocabulary: Vocabulary = {
  lists: {
    packaging_type: [BOX],
    product_type: [v("product_type", "pizza", "علبة بيتزا", "box")],
    material: [KRAFT],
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

afterEach(() => {
  vi.restoreAllMocks();
});

describe("F-01 RFQ editor", () => {
  it("shows the client validation and sends nothing", async () => {
    const create = vi.spyOn(api.rfqs, "create");
    mount("member", `/o/${ORG}/rfqs/new`);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "إضافة بند" }));
    await user.click(screen.getByRole("button", { name: "حفظ المسودة" }));
    expect(screen.getByText("العنوان من 3 إلى 150 حرفاً.")).toBeInTheDocument();
    expect(screen.getByText("اكتب اسم البند.")).toBeInTheDocument();
    expect(
      screen.getByText("الكمية رقم أكبر من صفر، بثلاث خانات عشرية على الأكثر."),
    ).toBeInTheDocument();
    expect(create).not.toHaveBeenCalled();
  });

  it("refuses a Cairo time skipped by the spring change", async () => {
    mount("member", `/o/${ORG}/rfqs/new`);
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("عنوان الطلب"), "طلب علب");
    await user.type(screen.getByLabelText("التاريخ"), "2026-04-24");
    await user.type(screen.getByLabelText("الوقت"), "00:30");
    await user.click(screen.getByRole("button", { name: "حفظ المسودة" }));
    expect(
      screen.getByText(/هذا الوقت غير موجود في توقيت القاهرة/),
    ).toBeInTheDocument();
  });

  it("creates with an Idempotency-Key and a Cairo offset, and reuses the key on retry", async () => {
    const create = vi
      .spyOn(api.rfqs, "create")
      .mockRejectedValueOnce(new ApiError(503, "unavailable", null, null))
      .mockResolvedValueOnce(rfq());
    mount("member", `/o/${ORG}/rfqs/new`);
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("عنوان الطلب"), "طلب علب");
    await user.type(screen.getByLabelText("التاريخ"), "2026-07-10");
    await user.type(screen.getByLabelText("الوقت"), "23:59");
    await user.click(screen.getByRole("button", { name: "حفظ المسودة" }));
    await screen.findByRole("alert");
    await user.click(screen.getByRole("button", { name: "حفظ المسودة" }));
    expect(create).toHaveBeenCalledTimes(2);
    const [first, second] = create.mock.calls;
    expect(first?.[1]).toMatchObject({
      title: "طلب علب",
      quote_deadline: "2026-07-10T23:59:00+03:00",
      items: [],
    });
    expect(first?.[2]).toBe(second?.[2]);
  });

  it("adds, reorders and removes items, then saves with the version", async () => {
    const replace = vi
      .spyOn(api.rfqs, "replace")
      .mockResolvedValue(rfq({ version: 5 }));
    mount("member", `/o/${ORG}/rfqs/${RFQ}/edit`, withRfq(rfq()));
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "إضافة بند" }));
    const names = screen.getAllByLabelText("اسم البند");
    await user.type(names[1] as HTMLElement, "علبة صغيرة");
    await user.click(
      screen.getByRole("button", { name: "تحريك البند 2 لأعلى" }),
    );
    expect(
      (screen.getAllByLabelText("اسم البند")[0] as HTMLInputElement).value,
    ).toBe("علبة صغيرة");
    await user.click(screen.getByRole("button", { name: "حذف البند 2" }));
    expect(screen.getAllByLabelText("اسم البند")).toHaveLength(1);
    // The remaining item is the new one, still incomplete.
    await user.click(screen.getByRole("button", { name: "حفظ المسودة" }));
    expect(replace).not.toHaveBeenCalled();
    await user.selectOptions(screen.getByLabelText("الخامة"), KRAFT.id);
    await user.selectOptions(
      within(screen.getByRole("group", { name: /البند 1/ })).getByLabelText(
        "نوع التغليف",
      ),
      BOX.id,
    );
    await user.type(screen.getByLabelText("الكمية"), "250.5");
    await user.click(screen.getByRole("button", { name: "حفظ المسودة" }));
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
    const c = withRfq(rfq());
    mount("member", `/o/${ORG}/rfqs/${RFQ}/edit`, c);
    const get = vi.mocked(api.rfqs.get);
    const user = userEvent.setup();
    await user.click(
      await screen.findByRole("button", { name: "حفظ المسودة" }),
    );
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(get).toHaveBeenCalled();
  });

  it("has no serious axe violations", async () => {
    mount("member", `/o/${ORG}/rfqs/${RFQ}/edit`, withRfq(rfq()));
    await screen.findByRole("button", { name: "حفظ المسودة" });
    await expectNoSeriousAxeViolations(document.body);
  });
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
  it("editor: items and attachments carry their current counts", async () => {
    mount("owner", `/o/${ORG}/rfqs/new`);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "إضافة بند" }));
    expectLabelledRegion("البنود (1)");
    expectLabelledRegion("المرفقات (0/10)");
    await user.click(screen.getByRole("button", { name: "إضافة بند" }));
    expectLabelledRegion("البنود (2)");
    expect(screen.queryByRole("region", { name: "البنود (1)" })).not.toBeInTheDocument();
  });

  it("editor of a saved draft: counts from the RFQ", async () => {
    mount("owner", `/o/${ORG}/rfqs/${RFQ}/edit`, withRfq(rfq({ attachments: [ATTACHMENT] })));
    await screen.findByRole("button", { name: "إضافة بند" });
    expectLabelledRegion("البنود (1)");
    expectLabelledRegion("المرفقات (1/10)");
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
