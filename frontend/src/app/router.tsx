import { createBrowserRouter } from "react-router";
import { AuthPage } from "../pages/AuthPage";
import { NotFoundPage } from "../pages/NotFoundPage";
import { CreateOrganizationPage } from "../pages/organizations/CreateOrganizationPage";
import { HomeRedirect } from "../pages/organizations/HomeRedirect";
import { MembersPage } from "../pages/organizations/MembersPage";
import { OrgHomePage } from "../pages/organizations/OrgHomePage";
import { OrgLayout } from "../pages/organizations/OrgLayout";
import { OrgSettingsPage } from "../pages/organizations/OrgSettingsPage";
import { WelcomePage } from "../pages/organizations/WelcomePage";
import { Protected } from "./Protected";

export const router = createBrowserRouter([
  { path: "/login", element: <AuthPage mode="login" /> },
  { path: "/register", element: <AuthPage mode="register" /> },
  {
    element: <Protected />,
    children: [
      { index: true, element: <HomeRedirect /> },
      { path: "welcome", element: <WelcomePage /> },
      { path: "organizations/new", element: <CreateOrganizationPage /> },
      {
        path: "o/:orgId",
        element: <OrgLayout />,
        children: [
          { index: true, element: <OrgHomePage /> },
          { path: "members", element: <MembersPage /> },
          { path: "settings", element: <OrgSettingsPage /> },
          { path: "*", element: <NotFoundPage /> },
        ],
      },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
]);
