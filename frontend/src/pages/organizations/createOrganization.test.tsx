import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider, createMemoryRouter, useLocation } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import type { OrganizationDetail } from "../../api/http";
import { api } from "../../api/http";
import { CreateOrganizationPage } from "./CreateOrganizationPage";

const server = vi.hoisted(() => ({ created: false }));

vi.mock("../../app/useMe", () => ({
  ME_KEY: ["me"],
  useMe: () =>
    useQuery({
      queryKey: ["me"],
      queryFn: () => ({
        user: { id: "u", name: "منى", email: "a@example.com" },
        memberships: server.created
          ? [{ role: "owner", organization: { id: "org-1", name: "شركة الأمل", type: "buyer", verified: false } }]
          : [],
        staff: null,
      }),
    }),
}));

afterEach(() => {
  vi.restoreAllMocks();
});

function Home() {
  return <p>{JSON.stringify(useLocation().state)}</p>;
}

it("tells the home page that the organization was just created", async () => {
  const user = userEvent.setup();
  vi.spyOn(api.organizations, "create").mockImplementation(() => {
    server.created = true;
    return Promise.resolve({ organization: { id: "org-1" } } as OrganizationDetail);
  });
  const router = createMemoryRouter(
    [
      { path: "/organizations/new", element: <CreateOrganizationPage /> },
      { path: "/o/org-1", element: <Home /> },
    ],
    { initialEntries: ["/organizations/new"] },
  );
  // Every place the app goes to, in order: the redirect for people who
  // already own an organization must not follow the one after creating it.
  const visits: unknown[] = [];
  router.subscribe((s) => {
    if (s.navigation.state === "idle" && s.location.pathname === "/o/org-1") visits.push(s.location.state);
  });
  render(
    <QueryClientProvider client={new QueryClient()}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  await user.click(screen.getByRole("radio", { name: /^مشتري/ }));
  await user.type(screen.getByLabelText("اسم المنشأة"), "شركة الأمل");
  await user.click(screen.getByRole("button", { name: "إنشاء المنشأة" }));
  expect(await screen.findByText('{"created":true}')).toBeInTheDocument();
  expect(visits).toEqual([{ created: true }]);
});
