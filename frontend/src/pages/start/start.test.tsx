import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api/http";
import { useMe } from "../../app/useMe";
import { keepBrand, readBrand } from "../../features/brand/draft";
import { START } from "../../features/brand/starter";
import { expectNoSeriousAxeViolations } from "../../test/axe";
import { SaveBrandPage } from "./SaveBrandPage";
import { StartPage } from "./StartPage";

const auth = vi.hoisted(() => ({ status: "signed_out" }));
vi.mock("../../auth/AuthProvider", () => ({ useAuth: () => auth }));
vi.mock("../../app/useMe", () => ({ ME_KEY: ["me"], useMe: vi.fn() }));
vi.mock("../../features/brand/starter", async (load) => ({
  ...(await load<object>()),
  logoFile: () => Promise.resolve(new File(["x"], "brand-logo.png", { type: "image/png" })),
}));
vi.mock("../../features/brand/scenes", async (load) => ({
  ...(await load<object>()),
  shareFile: () => Promise.resolve(new File(["x"], "packly-brand.png", { type: "image/png" })),
}));

function Where() {
  const { pathname, search, state } = useLocation() as { pathname: string; search: string; state: unknown };
  return <p data-testid="where">{pathname + search} {JSON.stringify(state)}</p>;
}
function open(path: string) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/start" element={<StartPage />} />
          <Route path="/start/save" element={<SaveBrandPage />} />
          <Route path="*" element={<Where />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}
type Memberships = NonNullable<ReturnType<typeof useMe>["data"]>["memberships"];
const signIn = (memberships: { role: string; organization: { id: string; type: string; name: string } }[]) => {
  vi.mocked(useMe).mockReturnValue({ data: { user: { name: "سامر علي" }, staff: null, memberships: memberships as Memberships } } as ReturnType<typeof useMe>);
};

beforeEach(() => {
  localStorage.clear();
  auth.status = "signed_out";
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
  vi.stubGlobal("scrollTo", vi.fn());
  URL.createObjectURL = () => "blob:x";
  URL.revokeObjectURL = () => undefined;
});

// jsdom has no layout to scroll.
Element.prototype.scrollIntoView = () => undefined;

describe("/start", () => {
  it("offers finished designs with the name on them, and goes straight to the request", async () => {
    const user = userEvent.setup();
    const { container } = open("/start");
    await user.keyboard("{Escape}");
    await user.type(screen.getByLabelText("اسم مشروعك"), "وهج");
    await user.click(screen.getByRole("button", { name: "وريني الأشكال" }));
    expect(screen.queryByRole("button", { name: "علبة شوكولاتة" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "14 تصميم كمان" }));
    await user.click(screen.getByRole("button", { name: "علبة شوكولاتة" }));
    expect(screen.getByRole("button", { name: "علبة شوكولاتة" })).toHaveAttribute("aria-pressed", "true");
    expect(readBrand()).toMatchObject({ ready: "choco", pack: "choco_box", set: false });
    await expectNoSeriousAxeViolations(container);
    await user.click(screen.getByRole("button", { name: "كمّل بالشكل ده" }));
    expect(screen.getByRole("img", { name: "علبة شوكولاتة باسم وهج" })).toBeInTheDocument();
    expect(screen.getByText(/الصورة دي هتتبعت مع طلب السعر/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "في مكان" })).toBeNull();
    await expectNoSeriousAxeViolations(container);
    // Another print makes it a design of one's own again.
    await user.click(screen.getByRole("button", { name: "الشكل" }));
    await user.click(screen.getByRole("button", { name: /^الشكل رقم 2/ }));
    expect(readBrand()?.ready).toBeNull();
  }, 20_000);
  it("goes from a name to registration, and keeps the brand", async () => {
    const user = userEvent.setup();
    const { container } = open("/start");
    // Any key skips the entrance, and the page is there.
    await user.keyboard("{Escape}");
    await user.type(screen.getByLabelText("اسم مشروعك"), "وهج");
    await user.click(screen.getByRole("button", { name: "أكل ومشروبات" }));
    await user.click(screen.getByRole("button", { name: "قهوة" }));
    // The whole set first, then the one that was picked.
    expect(screen.getByRole("img", { name: "معاينة مجسمة: طقم تغليف باسم وهج" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "كوب قهوة" }));
    expect(screen.getByRole("img", { name: "معاينة مجسمة: كوب قهوة باسم وهج" })).toBeInTheDocument();
    await expectNoSeriousAxeViolations(container);
    await user.click(screen.getByRole("button", { name: "وريني الأشكال" }));
    expect(screen.getByRole("heading", { level: 1 })).toHaveFocus();
    await user.click(screen.getByRole("button", { name: /^الشكل رقم 3/ }));
    await expectNoSeriousAxeViolations(container);
    await user.click(screen.getByRole("button", { name: "كمّل بالشكل ده" }));
    await user.click(screen.getByRole("button", { name: "ملصق" }));
    await expectNoSeriousAxeViolations(container);
    await user.click(screen.getByRole("button", { name: "وريني النتيجة" }));
    // A studio in its own colour, then its trade's own places, and the rest behind one press.
    expect(screen.getByRole("img", { name: /براند وهج في الاستوديو: / })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "في مكان" }));
    expect(screen.getByRole("img", { name: /براند وهج في مكانه: / })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "كافيه" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByRole("button", { name: "محل ورد" })).toBeNull();
    await user.click(screen.getByRole("button", { name: /مكان كمان/ }));
    await user.click(screen.getByRole("button", { name: "محل ورد" }));
    expect(screen.getByRole("button", { name: "محل ورد" })).toHaveAttribute("aria-pressed", "true");
    // The brand's own colour and name are one press away, and the place is remembered.
    await user.click(screen.getByRole("button", { name: "لونك واسمك" }));
    expect(screen.getByRole("img", { name: "معاينة مجسمة: كوب قهوة باسم وهج" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "محل ورد" })).toBeNull();
    await expectNoSeriousAxeViolations(container);
    await user.click(screen.getByRole("button", { name: "في مكان" }));
    expect(screen.getByRole("button", { name: "محل ورد" })).toHaveAttribute("aria-pressed", "true");
    await user.click(screen.getByRole("button", { name: "اطلب سعر للتغليف ده" }));
    expect(screen.getByRole("alert")).toHaveTextContent("اختار الكمية الأول");
    await user.click(screen.getByRole("button", { name: "300" }));
    await expectNoSeriousAxeViolations(container);
    await user.click(screen.getByRole("button", { name: "اطلب سعر للتغليف ده" }));
    expect(screen.getByTestId("where")).toHaveTextContent("/register?type=buyer&next=%2Fstart%2Fsave");
    expect(readBrand()).toMatchObject({ name: "وهج", sells: "coffee", mark: "tag", pick: 2, scene: "flowers", quantity: 300 });
    // The whole way with five accessibility checks: two seconds alone, more beside other tests.
  }, 20_000);

  it("asks for a name before saving", async () => {
    const user = userEvent.setup();
    keepBrand({ ...START, step: "share" });
    open("/start");
    await user.click(screen.getByRole("button", { name: "عدّل فيه بنفسك" }));
    expect(screen.getByLabelText("اسم مشروعك")).toHaveAccessibleDescription(/اكتب اسم مشروعك الأول/);
    await waitFor(() => { expect(screen.getByLabelText("اسم مشروعك")).toHaveFocus(); });
  });
});

describe("/start/save", () => {
  const buyer = { role: "owner", organization: { id: "o1", type: "buyer", name: "وهج" } };
  it("saves once even when a later part fails, then opens the quote check", async () => {
    const user = userEvent.setup();
    signIn([buyer]);
    keepBrand({ ...START, name: "وهج", quantity: 500 });
    const create = vi.spyOn(api.designs, "create").mockResolvedValue({ id: "d1" } as Awaited<ReturnType<typeof api.designs.create>>);
    const upload = vi.spyOn(api.files, "upload").mockResolvedValue({ id: "f1" } as Awaited<ReturnType<typeof api.files.upload>>);
    vi.spyOn(api.brandKit, "get").mockResolvedValue({ version: 0, kit: { colors: [], logos: [] } });
    const save = vi.spyOn(api.brandKit, "save").mockRejectedValueOnce(new Error("offline")).mockResolvedValue({ version: 1, kit: { colors: [], logos: [] } });
    open("/start/save");
    await user.click(screen.getByRole("button", { name: "احفظ وكمّل طلب السعر" }));
    await user.click(await screen.findByRole("button", { name: "احفظ وكمّل طلب السعر" }));
    await waitFor(() => { expect(screen.getByTestId("where")).toHaveTextContent('/o/o1/tools/designs/d1 {"ask":{"quantity":500,"shape":"علبة منتج"}}'); });
    expect([create.mock.calls.length, upload.mock.calls.length, save.mock.calls.length]).toEqual([1, 1, 2]);
    expect(readBrand()).toBeNull();
  });
  it("opens the design in Studio for someone who wants to change it", async () => {
    const user = userEvent.setup();
    signIn([buyer]);
    keepBrand({ ...START, name: "وهج" });
    const create = vi.spyOn(api.designs, "create").mockResolvedValue({ id: "d2" } as Awaited<ReturnType<typeof api.designs.create>>);
    vi.spyOn(api.files, "upload").mockResolvedValue({ id: "f1" } as Awaited<ReturnType<typeof api.files.upload>>);
    vi.spyOn(api.brandKit, "get").mockResolvedValue({ version: 0, kit: { colors: [], logos: [] } });
    vi.spyOn(api.brandKit, "save").mockResolvedValue({ version: 1, kit: { colors: [], logos: [] } });
    open("/start/save");
    await user.click(screen.getByRole("button", { name: "احفظ وعدّل فيه" }));
    await waitFor(() => { expect(screen.getByTestId("where")).toHaveTextContent("/o/o1/tools/designs/d2 null"); });
    // The kind of packaging is in the name the factory reads.
    expect(JSON.stringify(create.mock.calls[0])).toContain("وهج - ");
  });
  it("creates the organization for someone who has none", async () => {
    const user = userEvent.setup();
    signIn([]);
    keepBrand({ ...START, name: "وهج" });
    const create = vi.spyOn(api.organizations, "create").mockRejectedValue(new Error("offline"));
    open("/start/save");
    expect(screen.getByLabelText("اسم المنشأة")).toHaveValue("وهج");
    await user.click(screen.getByRole("button", { name: "احفظ وعدّل فيه" }));
    expect(create).toHaveBeenCalledWith({ type: "buyer", name: "وهج" });
    expect(readBrand()).not.toBeNull();
  });
  it("tells a factory it cannot keep a brand, and offers a start when there is none", () => {
    signIn([{ role: "owner", organization: { id: "o2", type: "factory", name: "م" } }]);
    keepBrand({ ...START, name: "وهج" });
    const { unmount } = open("/start/save");
    expect(screen.getByText(/حسابك مش حساب مشتري/)).toBeInTheDocument();
    unmount();
    localStorage.clear();
    open("/start/save");
    expect(screen.getByRole("link", { name: "شكّل براندك" })).toHaveAttribute("href", "/start");
  });
});
