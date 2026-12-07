import { createBrowserRouter } from "react-router";
import { AuthPage } from "../pages/AuthPage";
import { NotFoundPage } from "../pages/NotFoundPage";
import { HomeRedirect } from "../pages/organizations/HomeRedirect";
import { Protected } from "./Protected";

// Phase 2.8 (Part B): pages behind sign-in are split per route, so the first
// load carries only sign-in, the home redirect and the not-found page, and
// members never download the staff-only admin pages. Authorization is
// enforced by the API, not by what the bundle contains.
export const router = createBrowserRouter([
  { path: "/login", element: <AuthPage mode="login" /> },
  { path: "/register", element: <AuthPage mode="register" /> },
  {
    element: <Protected />,
    children: [
      { index: true, element: <HomeRedirect /> },
      {
        path: "welcome",
        lazy: async () => ({
          Component: (await import("../pages/organizations/WelcomePage")).WelcomePage,
        }),
      },
      {
        path: "organizations/new",
        lazy: async () => ({
          Component: (await import("../pages/organizations/CreateOrganizationPage"))
            .CreateOrganizationPage,
        }),
      },
      {
        path: "invitations",
        lazy: async () => ({
          Component: (await import("../pages/invitations/MyInvitations")).MyInvitationsPage,
        }),
      },
      {
        path: "notifications",
        lazy: async () => ({
          Component: (await import("../pages/notifications/NotificationsPage")).NotificationsPage,
        }),
      },
      {
        path: "admin/organizations",
        lazy: async () => ({
          Component: (await import("../pages/admin/AdminOrganizationsPage"))
            .AdminOrganizationsPage,
        }),
      },
      {
        path: "admin/organizations/:orgId",
        lazy: async () => ({
          Component: (await import("../pages/admin/AdminOrganizationPage"))
            .AdminOrganizationPage,
        }),
      },
      {
        path: "o/:orgId",
        lazy: async () => ({
          Component: (await import("../pages/organizations/OrgLayout")).OrgLayout,
        }),
        children: [
          {
            index: true,
            lazy: async () => ({
              Component: (await import("../pages/organizations/OrgHomePage")).OrgHomePage,
            }),
          },
          {
            path: "members",
            lazy: async () => ({
              Component: (await import("../pages/organizations/MembersPage")).MembersPage,
            }),
          },
          {
            path: "invitations",
            lazy: async () => ({
              Component: (await import("../pages/organizations/InvitationsPage"))
                .InvitationsPage,
            }),
          },
          {
            path: "settings",
            lazy: async () => ({
              Component: (await import("../pages/organizations/OrgSettingsPage"))
                .OrgSettingsPage,
            }),
          },
          { path: "*", element: <NotFoundPage /> },
        ],
      },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
]);
