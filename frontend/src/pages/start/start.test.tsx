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
  shareFile: () => Promise.resolve(new File(["x"], "packly-brand.png", { type: "image/png" })),
  logoFile: () => Promise.resolve(new File(["x"], "brand-logo.png", { type: "image/png" })),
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

describe("/start", () => {
  it("goes from a name to registration, and keeps the brand", async () => {
    const user = userEvent.setup();
    const { container } = open("/start");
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
    await user.click(screen.getByRole("button", { name: "الشكل رقم 3" }));
    await expectNoSeriousAxeViolations(container);
    await user.click(screen.getByRole("button", { name: "كمّل بالشكل ده" }));
    await user.click(screen.getByRole("button", { name: "ملصق" }));
    await expectNoSeriousAxeViolations(container);
    await user.click(screen.getByRole("button", { name: "عايز أشاركه وأطلبه" }));
    expect(await screen.findByRole("img", { name: /براند وهج/ })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "اطلب عرض سعر" }));
    expect(screen.getByRole("alert")).toHaveTextContent("اختار الكمية الأول");
    await user.click(screen.getByRole("button", { name: "300" }));
    await expectNoSeriousAxeViolations(container);
    await user.click(screen.getByRole("button", { name: "اطلب عرض سعر" }));
    expect(screen.getByTestId("where")).toHaveTextContent("/register?type=buyer&next=%2Fstart%2Fsave");
    expect(readBrand()).toMatchObject({ name: "وهج", sells: "coffee", mark: "tag", pick: 2, quantity: 300 });
  });

  it("asks for a name before saving", async () => {
    const user = userEvent.setup();
    keepBrand({ ...START, step: "share" });
    open("/start");
    await user.click(screen.getByRole("button", { name: "احفظه في حسابي" }));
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
    await waitFor(() => { expect(screen.getByTestId("where")).toHaveTextContent('/o/o1/tools/designs/d1 {"ask":{"quantity":500}}'); });
    expect([create.mock.calls.length, upload.mock.calls.length, save.mock.calls.length]).toEqual([1, 1, 2]);
    expect(readBrand()).toBeNull();
  });
  it("creates the organization for someone who has none", async () => {
    const user = userEvent.setup();
    signIn([]);
    keepBrand({ ...START, name: "وهج" });
    const create = vi.spyOn(api.organizations, "create").mockRejectedValue(new Error("offline"));
    open("/start/save");
    expect(screen.getByLabelText("اسم المنشأة")).toHaveValue("وهج");
    await user.click(screen.getByRole("button", { name: "احفظ براندي" }));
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
