import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { RouterProvider, createMemoryRouter, Outlet } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Design, OrganizationDetail, Role } from "../../api/http";
import { ApiError, api } from "../../api/http";
import { newDoc, textLayer, withSide } from "../../features/designs/model";
import { keepDraft, readDraft } from "../../features/designs/recovery";
import { expectNoSeriousAxeViolations } from "../../test/axe";
import { DesignEditorPage } from "./DesignEditorPage";
import { ToolsPage } from "./ToolsPage";

const ORG = "0190f2b4-0000-7000-8000-000000000001";
const layer = { ...textLayer("أهلاً بكم"), id: "layer-1" };
const design: Design = {
  id: "d1", name: "علبة العطر", version: 3,
  document: withSide(newDoc("product_box"), "front", { background: "#112233", layers: [layer] }),
  created_at: "2026-12-20T10:00:00Z", updated_at: "2026-12-21T10:00:00Z",
};

function open(path: string, role: Role = "owner") {
  const detail: OrganizationDetail = {
    organization: { id: ORG, name: "متجر الورد", type: "buyer", verified: false, logo_file_id: null, address: null, created_at: "2026-12-05T10:00:00Z" },
    role, member_count: 1,
  };
  const router = createMemoryRouter(
    [{ path: "/o/:orgId", element: <Outlet context={detail} />, children: [
      { path: "tools", element: <ToolsPage /> },
      { path: "tools/designs/:designId", element: <DesignEditorPage /> },
    ] }],
    { initialEntries: [`/o/${ORG}/${path}`] },
  );
  return { router, ...render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  ) };
}

beforeEach(() => {
  vi.restoreAllMocks();
  // jsdom has no canvas; the pages must work without the pictures.
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
  localStorage.clear();
  vi.stubGlobal("matchMedia", (media: string) => ({ media, matches: media.includes("min-width"), addEventListener: () => undefined, removeEventListener: () => undefined }));
  vi.spyOn(api.designs, "list").mockImplementation((_o, _a, kind) => Promise.resolve({ items: kind === "template" ? [] : [design], next_cursor: null }));
  vi.spyOn(api.designs, "stats").mockResolvedValue({ designs: 1, templates: 0, edited_last_30_days: 1, sent: 2, rfqs_with_design: 1, offers_on_designs: 3, products: { product_box: 1 } });
  vi.spyOn(api.brandKit, "get").mockResolvedValue({ version: 0, updated_at: null, kit: { colors: [{ name: "", color: "#123456" }], heading_font: null, body_font: null, logos: [] } } as never);
  vi.spyOn(api.files, "list").mockResolvedValue({ items: [], next_cursor: null });
  vi.spyOn(api.designs, "get").mockResolvedValue(design);
});

describe("tools page", () => {
  it("starts a design from a product and opens it", async () => {
    const create = vi.spyOn(api.designs, "create").mockResolvedValue({ ...design, id: "d2" });
    const { router, container } = open("tools");
    await screen.findByRole("link", { name: "علبة العطر" });
    await expectNoSeriousAxeViolations(container);
    fireEvent.click(screen.getByRole("button", { name: "كوب ورقي" }));
    await waitFor(() => { expect(router.state.location.pathname).toBe(`/o/${ORG}/tools/designs/d2`); });
    expect(create.mock.calls[0]?.[2].product).toBe("paper_cup");
  });

  it("deletes only after a confirmation", async () => {
    const remove = vi.spyOn(api.designs, "remove").mockResolvedValue(undefined);
    open("tools");
    fireEvent.click(await screen.findByRole("button", { name: "حذف علبة العطر" }));
    expect(remove).not.toHaveBeenCalled();
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "حذف التصميم" }));
    await waitFor(() => { expect(remove).toHaveBeenCalledWith(ORG, "d1"); });
  });

  it("lets a viewer look only", async () => {
    open("tools", "viewer");
    await screen.findByRole("link", { name: "علبة العطر" });
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("starts from nothing, and from a factory's drawing once its lines are named", async () => {
    const create = vi.spyOn(api.designs, "create").mockResolvedValue({ ...design, id: "d2" });
    open("tools");
    fireEvent.click(await screen.findByRole("button", { name: "من الصفر" }));
    fireEvent.click(screen.getByRole("button", { name: /عندي قالب من المصنع/ }));
    const svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100"><path d="M0 0H200V100H0Z" stroke="#f00" fill="none"/><path id="crease" d="M100 0V100" stroke="#00f" fill="none"/></svg>';
    fireEvent.change(screen.getByLabelText("ملف قالب المصنع"), { target: { files: [new File([svg], "box.svg", { type: "image/svg+xml" })] } });
    const start = await screen.findByRole("button", { name: "ابدأ التصميم على القالب" });
    expect(start).toBeDisabled(); // the file does not state its real width
    fireEvent.change(screen.getByLabelText("عرض الرسم كاملاً بالمليمتر"), { target: { value: "400" } });
    fireEvent.click(start);
    await waitFor(() => { expect(create).toHaveBeenCalled(); });
    expect(create.mock.calls[0]?.[2]).toMatchObject({ product: "custom_dieline", size: { length_mm: 400, width_mm: 200 }, dieline: { name: "box" } });
    expect(create.mock.calls[0]?.[2].dieline?.crease).toContain("200");
  });
});

describe("design editor", () => {
  it("edits a layer, undoes it and saves with the version", async () => {
    const replace = vi.spyOn(api.designs, "replace").mockImplementation((_o, _i, version, name, document) =>
      Promise.resolve({ ...design, version: version + 1, name, document }));
    const { container, unmount } = open("tools/designs/d1");
    fireEvent.click(await within(await screen.findByRole("group", { name: "مساحة التصميم: الأمام" })).findByRole("button", { name: "نص: أهلاً بكم" }));
    await expectNoSeriousAxeViolations(container);
    fireEvent.change(screen.getByLabelText("الكلام"), { target: { value: "جديد" } });
    expect(screen.getAllByRole("button", { name: "نص: جديد" })).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: "تراجع" }));
    expect(screen.getAllByRole("button", { name: "نص: أهلاً بكم" })).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: "إعادة" }));
    unmount();
    await waitFor(() => { expect(replace).toHaveBeenCalledTimes(1); });
    expect(replace.mock.calls[0]?.[2]).toBe(3);
    expect(replace.mock.calls[0]?.[4].sides.front?.layers[0]).toMatchObject({ text: "جديد" });
  });

  it("moves and deletes a layer from the keyboard", async () => {
    vi.spyOn(api.designs, "replace").mockResolvedValue(design);
    open("tools/designs/d1");
    const stage = within(await screen.findByRole("group", { name: "مساحة التصميم: الأمام" }));
    const item = stage.getByRole("button", { name: "نص: أهلاً بكم" });
    fireEvent.click(item);
    fireEvent.keyDown(item, { key: "ArrowRight", shiftKey: true });
    fireEvent.keyDown(item, { key: "[", code: "BracketLeft" });
    fireEvent.keyDown(item, { key: "Delete" });
    expect(stage.queryByRole("button", { name: "نص: أهلاً بكم" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "تراجع" }));
    expect(stage.getByRole("button", { name: "نص: أهلاً بكم" })).toBeInTheDocument();
  });

  it("stops saving when someone else changed the design", async () => {
    vi.spyOn(api.designs, "replace").mockRejectedValue(new ApiError(409, "version_mismatch", null, null));
    open("tools/designs/d1");
    fireEvent.change(await screen.findByLabelText("اسم التصميم"), { target: { value: "اسم آخر" } });
    expect(await screen.findByRole("button", { name: "تحميل النسخة الأحدث" }, { timeout: 3000 })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "اطلب عروض أسعار بالتصميم" })).toBeDisabled();
  });

  it("gives a viewer no editing controls and saves nothing", async () => {
    const replace = vi.spyOn(api.designs, "replace");
    const { unmount } = open("tools/designs/d1", "viewer");
    expect(await screen.findByLabelText("اسم التصميم")).toHaveAttribute("readonly");
    expect(screen.queryByRole("region", { name: "أدوات التصميم" })).toBeNull();
    fireEvent.click(screen.getAllByRole("button", { name: "نص: أهلاً بكم" })[0] as HTMLElement);
    expect(screen.queryByRole("region", { name: "العنصر المختار" })).toBeNull();
    expect(screen.queryByRole("button", { name: "اطلب عروض أسعار بالتصميم" })).toBeNull();
    unmount();
    expect(replace).not.toHaveBeenCalled();
  });

  it("copies, groups and pastes with the shortcuts, on an Arabic keyboard too", async () => {
    vi.spyOn(api.designs, "replace").mockResolvedValue(design);
    open("tools/designs/d1");
    const stage = within(await screen.findByRole("group", { name: "مساحة التصميم: الأمام" }));
    const all = () => stage.getAllByRole("button", { name: "نص: أهلاً بكم" });
    fireEvent.click(all()[0] as HTMLElement);
    fireEvent.keyDown(document.body, { key: "ي", code: "KeyD", ctrlKey: true });
    expect(all()).toHaveLength(2);
    fireEvent.keyDown(document.body, { key: "ش", code: "KeyA", ctrlKey: true });
    expect(screen.getByRole("heading", { name: "2 عناصر مختارة" })).toBeInTheDocument();
    fireEvent.keyDown(document.body, { key: "g", code: "KeyG", ctrlKey: true });
    fireEvent.keyDown(document.body, { key: "Escape", code: "Escape" });
    // One press on a member chooses its whole group.
    fireEvent.click(all()[0] as HTMLElement);
    expect(screen.getByRole("heading", { name: "2 عناصر مختارة" })).toBeInTheDocument();
    fireEvent.keyDown(document.body, { key: "c", code: "KeyC", ctrlKey: true });
    fireEvent.keyDown(document.body, { key: "v", code: "KeyV", ctrlKey: true });
    await waitFor(() => { expect(all()).toHaveLength(4); });
  });

  it("keeps a locked layer where it is", async () => {
    open("tools/designs/d1");
    fireEvent.click(await screen.findByRole("button", { name: "قفل نص: أهلاً بكم" }));
    const list = within(screen.getByRole("region", { name: "العناصر" }));
    fireEvent.click(list.getByRole("button", { name: "نص: أهلاً بكم" }));
    fireEvent.keyDown(document.body, { key: "Delete", code: "Delete" });
    expect(list.getByRole("button", { name: "نص: أهلاً بكم" })).toBeInTheDocument();
  });

  it("offers work that never reached the server, and restores it", async () => {
    keepDraft("d1", { version: 3, at: Date.now(), name: "قبل ما النت يقطع", document: design.document });
    const replace = vi.spyOn(api.designs, "replace").mockResolvedValue({ ...design, version: 4 });
    open("tools/designs/d1");
    expect(await screen.findByLabelText("اسم التصميم")).toHaveValue("علبة العطر");
    fireEvent.click(screen.getByRole("button", { name: "استرجعها" }));
    expect(screen.getByLabelText("اسم التصميم")).toHaveValue("قبل ما النت يقطع");
    await waitFor(() => { expect(replace).toHaveBeenCalledTimes(1); }, { timeout: 3000 });
    await waitFor(() => { expect(readDraft("d1")).toBeNull(); });
  });

  it("keeps the work on the device while saving fails", async () => {
    vi.spyOn(api.designs, "replace").mockRejectedValue(new ApiError(503, "unavailable", null, null));
    open("tools/designs/d1");
    fireEvent.change(await screen.findByLabelText("اسم التصميم"), { target: { value: "بدون نت" } });
    await waitFor(() => { expect(readDraft("d1")?.name).toBe("بدون نت"); }, { timeout: 3000 });
    expect(await screen.findByText(/سنعيد المحاولة تلقائياً/, undefined, { timeout: 3000 })).toBeInTheDocument();
    expect(readDraft("d1")?.name).toBe("بدون نت");
  });

  it("checks the design before sending and blocks a blank one", async () => {
    vi.spyOn(api.designs, "get").mockResolvedValue({ ...design, document: newDoc("product_box") });
    const freeze = vi.spyOn(api.designs, "freeze");
    open("tools/designs/d1");
    fireEvent.click(await screen.findByRole("button", { name: "اطلب عروض أسعار بالتصميم" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText(/التصميم فارغ/)).toBeInTheDocument();
    expect(dialog.getByRole("button", { name: "ثبّت النسخة وأكمل طلب السعر" })).toBeDisabled();
    expect(freeze).not.toHaveBeenCalled();
  });

  it("lists the fixed versions and goes back to one", async () => {
    const summary = { id: "v1", design_id: "d1", number: 1, kind: "manual" as const, label: "قبل التعديل", name: design.name, sha256: "a".repeat(64), created_at: "2026-12-21T10:00:00Z" };
    vi.spyOn(api.designs, "versions").mockResolvedValue({ items: [summary] });
    vi.spyOn(api.designs, "version").mockResolvedValue({ ...summary, document: design.document });
    const restore = vi.spyOn(api.designs, "restore").mockResolvedValue({ ...design, version: 4 });
    open("tools/designs/d1");
    fireEvent.click(await screen.findByRole("button", { name: "نسخ التصميم" }));
    fireEvent.click(await screen.findByRole("button", { name: /النسخة 1: قبل التعديل/ }));
    await screen.findByRole("img", { name: /معاينة مجسمة/ });
    await expectNoSeriousAxeViolations(document.body);
    fireEvent.click(screen.getByRole("button", { name: "ارجع للنسخة 1" }));
    await waitFor(() => { expect(restore).toHaveBeenCalledWith(ORG, "d1", 3, "v1"); });
  });

  it.each(["نص", "عناصر", "صور وملفات", "علامتك", "الخلفية", "المقاس والشكل", "التشطيب"])("opens the %s panel without accessibility problems", async (name) => {
    const { container } = open("tools/designs/d1");
    fireEvent.click(await screen.findByRole("button", { name }));
    expect(screen.getByRole("heading", { name, level: 2 })).toBeInTheDocument();
    await waitFor(() => { expect(screen.queryByText(/جارٍ تحميل/)).toBeNull(); });
    await expectNoSeriousAxeViolations(container);
  });

  it("answers a missing design with the not-found page", async () => {
    vi.spyOn(api.designs, "get").mockRejectedValue(new ApiError(404, "not_found", null, null));
    open("tools/designs/d1");
    expect(await screen.findByRole("heading", { level: 1 })).toBeInTheDocument();
    expect(screen.queryByLabelText("اسم التصميم")).toBeNull();
  });
});
