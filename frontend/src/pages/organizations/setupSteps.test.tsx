import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider, createMemoryRouter, useLocation } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { FactoryProfile, OrganizationDetail } from "../../api/http";
import { ApiError, api } from "../../api/http";
import { WelcomePage } from "./WelcomePage";

const server = vi.hoisted(() => ({ created: false }));

vi.mock("../../app/useMe", () => ({
  ME_KEY: ["me"],
  useMe: () =>
    useQuery({
      queryKey: ["me"],
      queryFn: () => ({
        user: { id: "u", name: "منى عادل", email: "a@example.com", phone: "+201012345678" },
        memberships: server.created
          ? [{ role: "owner", organization: { id: "org-1", name: "x", type: "factory", verified: false } }]
          : [],
        staff: null,
      }),
    }),
}));

const spies = () => ({
  create: vi.spyOn(api.organizations, "create"),
  saveProfile: vi.spyOn(api.factory, "saveProfile"),
});
let create: ReturnType<typeof spies>["create"];
const image = new File(["x"], "logo.png", { type: "image/png" });
let saveProfile: ReturnType<typeof spies>["saveProfile"];

beforeEach(() => {
  server.created = false;
  ({ create, saveProfile } = spies());
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => "blob:logo", revokeObjectURL: () => undefined }));
  vi.spyOn(api.myInvitations, "list").mockResolvedValue([]);
  vi.spyOn(api, "vocabulary").mockResolvedValue({
    lists: { governorate: [{ code: "cairo", label_ar: "القاهرة", active: true }] },
  } as unknown as Awaited<ReturnType<typeof api.vocabulary>>);
  create.mockImplementation(() => {
    server.created = true;
    return Promise.resolve({ organization: { id: "org-1" } } as OrganizationDetail);
  });
  saveProfile.mockResolvedValue({} as FactoryProfile);
});
afterEach(() => {
  localStorage.clear();
});

function Home() {
  return <p>{JSON.stringify(useLocation().state)}</p>;
}
function open() {
  const router = createMemoryRouter(
    [
      { path: "/", element: <p>الصفحة الرئيسية</p> },
      { path: "/welcome", element: <WelcomePage /> },
      { path: "/o/org-1", element: <Home /> },
    ],
    { initialEntries: ["/welcome"] },
  );
  render(
    <QueryClientProvider client={new QueryClient()}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return userEvent.setup();
}
const next = () => screen.getByRole("button", { name: "التالي" });

async function fillFactory(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("radio", { name: /^مصنع/ }));
  await user.click(next());
  await user.click(next());
  expect(screen.getByText("اكتب اسم المصنع.")).toBeInTheDocument();
  expect(screen.getByText("اختر المحافظة.")).toBeInTheDocument();
  await user.type(screen.getByLabelText("اسم المصنع"), "مصنع الدلتا");
  await user.selectOptions(screen.getByLabelText("المحافظة"), "cairo");
  await user.type(screen.getByLabelText(/^نبذة/), "علب");
  expect(screen.getByText("3/2000")).toBeInTheDocument();
  await user.click(next());
}

it("a brand: two steps, then their organization", async () => {
  const user = open();
  expect(await screen.findByRole("heading", { name: "أهلاً منى" })).toBeInTheDocument();
  await user.click(next());
  expect(screen.getByText("اختار الأول: علامة تجارية أو مصنع.")).toBeInTheDocument();
  await user.click(screen.getByRole("radio", { name: /^مشتري/ }));
  await user.click(next());
  expect(screen.getByRole("heading", { name: "بيانات علامتك التجارية" })).toHaveFocus();
  expect(screen.getByText("الخطوة 2 من 2")).toBeInTheDocument();
  await user.type(screen.getByLabelText("اسم المنشأة"), " شركة الأمل ");
  await user.click(screen.getByRole("button", { name: "إنشاء المنشأة" }));
  expect(await screen.findByText('{"created":true}')).toBeInTheDocument();
  expect(create).toHaveBeenCalledWith({ type: "buyer", name: "شركة الأمل" });
  expect(saveProfile).not.toHaveBeenCalled();
});

it("a factory: its profile is saved with the details; going back keeps them", async () => {
  const user = open();
  await fillFactory(user);
  await user.click(screen.getByRole("button", { name: "الخطوة السابقة" }));
  expect(screen.getByLabelText("اسم المصنع")).toHaveValue("مصنع الدلتا");
  await user.click(next());
  expect(screen.getByLabelText("رقم الواتساب")).toHaveValue("+201012345678");
  await user.click(screen.getByRole("checkbox", { name: "بوصّل لكل المحافظات" }));
  await user.click(screen.getByRole("button", { name: "إنشاء المنشأة" }));
  expect(await screen.findByText('{"created":true}')).toBeInTheDocument();
  expect(create).toHaveBeenCalledWith({ type: "factory", name: "مصنع الدلتا" });
  expect(saveProfile).toHaveBeenCalledWith(
    "org-1",
    expect.objectContaining({
      version: null,
      name: "مصنع الدلتا",
      kind: "factory",
      governorate: "cairo",
      wa_phone: "+201012345678",
      description: "علب",
      coverage_all: true,
      coverage: [],
    }),
  );
});

it("a refused profile keeps the page, and trying again creates no second factory", async () => {
  saveProfile.mockRejectedValueOnce(new ApiError(409, "phone_in_use", "x", null, null));
  const user = open();
  await fillFactory(user);
  await user.click(screen.getByRole("button", { name: "إنشاء المنشأة" }));
  expect(await screen.findByText("رقم الواتساب هذا مستخدم لمصنع آخر.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "أكمّل البيانات بعدين" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "الخطوة السابقة" })).toBeNull();
  await user.click(screen.getByRole("button", { name: "حفظ البيانات" }));
  expect(await screen.findByText('{"created":true}')).toBeInTheDocument();
  expect(create).toHaveBeenCalledTimes(1);
  expect(saveProfile).toHaveBeenCalledTimes(2);
});

it("uploads the chosen logo last; a refused one is tried again alone", async () => {
  const upload = vi
    .spyOn(api.files, "upload")
    .mockRejectedValueOnce(new ApiError(503, "scanner_unavailable", "x", null, null))
    .mockResolvedValue({ id: "file-1" } as Awaited<ReturnType<typeof api.files.upload>>);
  const setLogo = vi.spyOn(api.organizations, "setLogo").mockResolvedValue({ logo_file_id: "file-1" });
  const user = open();
  await user.click(await screen.findByRole("radio", { name: /^مصنع/ }));
  await user.click(next());
  await user.upload(screen.getByLabelText(/^لوجو المصنع/), image);
  await user.type(screen.getByLabelText("اسم المصنع"), "مصنع الدلتا");
  await user.selectOptions(await screen.findByLabelText("المحافظة"), "cairo");
  await user.click(next());
  await user.click(screen.getByRole("button", { name: "إنشاء المنشأة" }));
  await user.click(await screen.findByRole("button", { name: "حفظ البيانات" }));
  expect(await screen.findByText('{"created":true}')).toBeInTheDocument();
  expect(upload).toHaveBeenLastCalledWith("org-1", expect.any(File), "logo");
  expect(setLogo).toHaveBeenCalledWith("org-1", "file-1");
  expect([create, saveProfile, upload].map((f) => f.mock.calls.length)).toEqual([1, 1, 2]);
});
