import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { RouterProvider, createMemoryRouter, Outlet } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Design, OrganizationDetail, Role } from "../../api/http";
import { ApiError, api } from "../../api/http";
import { newDoc, textLayer, withSide } from "../../features/designs/model";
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
  vi.spyOn(api.designs, "list").mockResolvedValue({ items: [design], next_cursor: null });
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
    expect(screen.queryByRole("button", { name: "اطلب عروض أسعار بالتصميم" })).toBeNull();
    unmount();
    expect(replace).not.toHaveBeenCalled();
  });

  it("answers a missing design with the not-found page", async () => {
    vi.spyOn(api.designs, "get").mockRejectedValue(new ApiError(404, "not_found", null, null));
    open("tools/designs/d1");
    expect(await screen.findByRole("heading", { level: 1 })).toBeInTheDocument();
    expect(screen.queryByLabelText("اسم التصميم")).toBeNull();
  });
});
