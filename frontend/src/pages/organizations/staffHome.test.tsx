import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { describe, expect, it, vi } from "vitest";
import type { Me } from "../../api/http";
import { AppShell } from "../../app/AppShell";
import { HomeRedirect } from "./HomeRedirect";
import { WelcomePage } from "./WelcomePage";

const me = {
  user: { id: "u", name: "أحمد", email: "a@example.com" },
  memberships: [],
  staff: { role: "owner", organization_id: "s" },
} as unknown as Me;

vi.mock("../../app/useMe", () => ({ ME_KEY: ["me"], useMe: () => ({ data: me }), useCachedMe: () => me }));
vi.mock("../../auth/AuthProvider", () => ({ useAuth: () => ({ logout: vi.fn(), logoutAll: vi.fn() }) }));

describe("Packly's team without an organization of their own", () => {
  it.each(["/", "/welcome"])("%s opens the admin pages, with no start page in the menu", async (path) => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => undefined)));
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route element={<AppShell me={me} />}>
              <Route index element={<HomeRedirect />} />
              <Route path="welcome" element={<WelcomePage />} />
              <Route path="admin/organizations" element={<p>صفحة المنشآت</p>} />
            </Route>
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByText("صفحة المنشآت")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "البداية" })).toBeNull();
    expect(screen.getByRole("link", { name: "المنشآت" })).toHaveAttribute("aria-current", "page");
  });
});
