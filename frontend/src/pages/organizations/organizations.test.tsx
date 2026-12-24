import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter, Outlet, Route, Routes } from "react-router";
import { describe, expect, it, vi } from "vitest";
import type { OrganizationDetail, Role } from "../../api/http";
import { ApiError } from "../../api/http";
import { creatableTypes } from "../../features/organizations/labels";
import { formatSeconds, messageFor, organizationLimitMessage } from "../../lib/messages";
import { CreateOrganizationPage, createSchema } from "./CreateOrganizationPage";
import { HomeRedirect } from "./HomeRedirect";
import { changesFor, OrgSettingsPage } from "./OrgSettingsPage";
import { WelcomePage } from "./WelcomePage";

vi.mock("../../app/useMe", () => ({
  ME_KEY: ["me"],
  useMe: () => ({
    data: {
      user: { id: "u", name: "أحمد", email: "a@example.com" },
      memberships: [{ role: "owner", organization: { id: "org-1", name: "متجر الورد", type: "buyer", verified: false, logo_file_id: null } }],
      staff: null,
    },
  }),
}));

function detail(role: Role, address: string | null = "القاهرة"): OrganizationDetail {
  return {
    organization: {
      id: "0190f2b4-0000-7000-8000-000000000001",
      name: "شركة النيل",
      type: "buyer",
      verified: false, logo_file_id: null,
      address,
      created_at: "2026-12-05T10:00:00Z",
    },
    role,
    member_count: 3,
  };
}

function renderSettings(d: OrganizationDetail) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <Routes>
          <Route element={<Outlet context={d} />}>
            <Route index element={<OrgSettingsPage />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("organization settings: role-aware rendering", () => {
  it("shows the edit form to owners", () => {
    renderSettings(detail("owner"));
    expect(screen.getByLabelText("اسم المنشأة")).toHaveValue("شركة النيل");
    expect(screen.getByRole("button", { name: "حفظ التغييرات" })).toBeDisabled();
    expect(screen.getByText("مالك")).toBeInTheDocument();
  });

  it.each<Role>(["member", "viewer"])("is read-only for %s", (role) => {
    renderSettings(detail(role, null));
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByRole("button", { name: "حفظ التغييرات" })).toBeNull();
    expect(screen.getByText("تعديل بيانات المنشأة متاح لمالكيها فقط.")).toBeInTheDocument();
    expect(screen.getByText("لم يُضف عنوان بعد")).toBeInTheDocument();
  });
});

describe("changesFor", () => {
  const current = { name: "A", address: "Cairo" };
  it.each([
    [{ name: "A", address: "Cairo" }, null],
    [{ name: "B", address: "Cairo" }, { name: "B" }],
    [{ name: "A", address: "" }, { address: null }],
    [{ name: "B", address: "Giza" }, { name: "B", address: "Giza" }],
  ])("%o → %o", (next, expected) => {
    expect(changesFor(current, next)).toEqual(expected);
  });
  it("does not send an unchanged empty address", () => {
    expect(changesFor({ name: "A", address: null }, { name: "A", address: "" })).toBeNull();
  });
});

describe("creatableTypes: one organization per brand owner", () => {
  const m = (type: "buyer" | "factory", role: Role) => ({ role, organization: { id: type, name: "x", type, verified: false, logo_file_id: null } });
  it.each([
    [[], ["buyer", "factory"]],
    [[m("buyer", "owner")], []],
    [[m("factory", "owner")], ["factory"]],
    [[m("buyer", "member"), m("factory", "viewer")], ["buyer", "factory"]],
  ])("case %#", (memberships, expected) => {
    expect(creatableTypes(memberships)).toEqual(expected);
  });
});

describe("a brand owner goes straight into their organization", () => {
  it.each(["/", "/welcome", "/organizations/new"])("from %s", async (path) => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route index element={<HomeRedirect />} />
            <Route path="welcome" element={<WelcomePage />} />
            <Route path="organizations/new" element={<CreateOrganizationPage />} />
            <Route path="o/org-1" element={<p>لوحة المنشأة</p>} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByText("لوحة المنشأة")).toBeInTheDocument();
  });
});

describe("createSchema", () => {
  it("requires a type and a name; address is optional", () => {
    expect(createSchema.safeParse({ name: "x", address: "" }).success).toBe(false);
    expect(createSchema.safeParse({ type: "staff", name: "x", address: "" }).success).toBe(false);
    expect(createSchema.safeParse({ type: "buyer", name: "   ", address: "" }).success).toBe(false);
    expect(createSchema.safeParse({ type: "buyer", name: " x ", address: "" }).data).toEqual({
      type: "buyer",
      name: "x",
      address: "",
    });
    expect(createSchema.safeParse({ type: "factory", name: "x", address: "a".repeat(201) }).success).toBe(false);
  });
});

describe("organization messages", () => {
  it("explains the creation limit with the wait time in Arabic", () => {
    const limited = new ApiError(429, "rate_limited", "r", 1800);
    expect(organizationLimitMessage(limited)).toBe(
      "وصلت إلى الحد المسموح لإنشاء المنشآت (5 في الساعة و20 في اليوم). حاول مرة أخرى بعد 30 دقيقة.",
    );
    expect(organizationLimitMessage(new ApiError(422, "validation_error", "r", null))).toBeNull();
  });
  it.each([
    [3600, "60 دقيقة"],
    [3601, "ساعتين"],
    [3 * 3600, "3 ساعات"],
    [20 * 3600, "20 ساعة"],
  ])("formatSeconds(%i) = %s", (seconds, text) => {
    expect(formatSeconds(seconds)).toBe(text);
  });
  it.each([
    ["not_found", 404, "هذه المنشأة غير موجودة، أو لم تعد عضواً فيها."],
    ["forbidden", 403, "صلاحيتك في هذه المنشأة لا تسمح بهذا الإجراء."],
  ])("%s has an Arabic message", (code, status, text) => {
    expect(messageFor(new ApiError(status, code, "r", null))).toBe(text);
  });
});
