import { createBrowserRouter } from "react-router";
import { WithHelp } from "../components/HelpButton";
import { AuthPage } from "../pages/AuthPage";
import { NotFoundPage } from "../pages/NotFoundPage";
import { HomeRedirect } from "../pages/organizations/HomeRedirect";
import { Protected } from "./Protected";

// Phase 2.8 (Part B): pages behind sign-in are split per route, so the first
// load carries only sign-in, the home redirect and the not-found page, and
// members never download the staff-only admin pages. Authorization is
// enforced by the API, not by what the bundle contains.
export const router = createBrowserRouter([
  {
    element: <WithHelp />,
    children: [
      { path: "/login", element: <AuthPage mode="login" /> },
      { path: "/register", element: <AuthPage mode="register" /> },
      {
        path: "/privacy",
        lazy: async () => ({ Component: (await import("../pages/PrivacyPage")).PrivacyPage }),
      },
      {
        path: "/start",
        lazy: async () => ({ Component: (await import("../pages/start/StartPage")).StartPage }),
      },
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
            path: "start/save",
            lazy: async () => ({ Component: (await import("../pages/start/SaveBrandPage")).SaveBrandPage }),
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
            path: "admin/activity",
            lazy: async () => ({
              Component: (await import("../pages/admin/activity/AdminActivityPage")).AdminActivityPage,
            }),
          },
          {
            path: "admin/activity/orders/:orderId",
            lazy: async () => ({
              Component: (await import("../pages/admin/activity/AdminOrderPage")).AdminOrderPage,
            }),
          },
          // Phase 4, Step 4.7: staff verification and vocabulary.
          {
            path: "admin/verification",
            lazy: async () => ({
              Component: (await import("../pages/admin/verification/AdminVerificationQueuePage"))
                .AdminVerificationQueuePage,
            }),
          },
          {
            path: "admin/verification/:requestId",
            lazy: async () => ({
              Component: (await import("../pages/admin/verification/AdminVerificationRequestPage"))
                .AdminVerificationRequestPage,
            }),
          },
          {
            path: "admin/sourcing",
            lazy: async () => ({
              Component: (await import("../pages/admin/sourcing/AdminSourcingSupportPage")).AdminSourcingSupportPage,
            }),
          },
          {
            path: "admin/vocabulary",
            lazy: async () => ({
              Component: (await import("../pages/admin/vocabulary/AdminVocabularyPage")).AdminVocabularyPage,
            }),
          },
          {
            path: "admin/vocabulary/unmapped",
            lazy: async () => ({
              Component: (await import("../pages/admin/vocabulary/AdminUnmappedPage")).AdminUnmappedPage,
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
              // Phase 4, Step 4.7: factory self-service (factory organizations only).
              {
                path: "factory/setup",
                lazy: async () => ({
                  Component: (await import("../pages/factory/FactorySetupPage")).FactorySetupPage,
                }),
              },
              {
                path: "factory/profile",
                lazy: async () => ({
                  Component: (await import("../pages/factory/FactoryProfilePage")).FactoryProfilePage,
                }),
              },
              {
                path: "factory/products",
                lazy: async () => ({
                  Component: (await import("../pages/factory/FactoryProductsPage")).FactoryProductsPage,
                }),
              },
              {
                path: "factory/gallery",
                lazy: async () => ({
                  Component: (await import("../pages/factory/FactoryGalleryPage")).FactoryGalleryPage,
                }),
              },
              {
                path: "factory/verification",
                lazy: async () => ({
                  Component: (await import("../pages/factory/FactoryVerificationPage")).FactoryVerificationPage,
                }),
              },
              // Phase 5: RFQs (buyer organizations only).
              {
                path: "rfqs",
                lazy: async () => ({
                  Component: (await import("../pages/rfq/RfqListPage")).RfqListPage,
                }),
              },
              {
                path: "quotes",
                lazy: async () => ({
                  Component: (await import("../pages/rfq/QuotesPage")).QuotesPage,
                }),
              },
              // The packaging design tool.
              {
                path: "tools",
                lazy: async () => ({
                  Component: (await import("../pages/tools/ToolsPage")).ToolsPage,
                }),
              },
              {
                path: "tools/designs/:designId",
                lazy: async () => ({
                  Component: (await import("../pages/tools/DesignEditorPage")).DesignEditorPage,
                }),
              },
              {
                path: "factories",
                lazy: async () => ({
                  Component: (await import("../pages/rfq/FactoriesPage")).FactoriesPage,
                }),
              },
              {
                path: "factories/:factoryId",
                lazy: async () => ({
                  Component: (await import("../pages/rfq/FactoryPage")).FactoryPage,
                }),
              },
              {
                path: "rfqs/new",
                lazy: async () => ({
                  Component: (await import("../pages/rfq/RfqEditorPage")).RfqEditorPage,
                }),
              },
              {
                path: "rfqs/:rfqId",
                lazy: async () => ({
                  Component: (await import("../pages/rfq/RfqDetailPage")).RfqDetailPage,
                }),
              },
              {
                path: "rfqs/:rfqId/edit",
                lazy: async () => ({
                  Component: (await import("../pages/rfq/RfqEditorPage")).RfqEditorPage,
                }),
              },
              // Phase 5, Step 5.3: the buyer's quotations, comparison and award.
              {
                path: "rfqs/:rfqId/compare",
                lazy: async () => ({
                  Component: (await import("../pages/rfq/ComparisonPage")).ComparisonPage,
                }),
              },
              {
                path: "rfqs/:rfqId/quotations/:quotationId",
                lazy: async () => ({
                  Component: (await import("../pages/rfq/BuyerQuotationPage")).BuyerQuotationPage,
                }),
              },
              // Step 5.3: orders, for both parties.
              {
                path: "orders",
                lazy: async () => ({
                  Component: (await import("../pages/orders/OrderListPage")).OrderListPage,
                }),
              },
              {
                path: "orders/:orderId",
                lazy: async () => ({
                  Component: (await import("../pages/orders/OrderDetailPage")).OrderDetailPage,
                }),
              },
              // Phase 5, Step 5.2: the factory's incoming RFQs.
              {
                path: "rfq-invitations",
                lazy: async () => ({
                  Component: (await import("../pages/rfq-invitations/FactoryInvitationsPage"))
                    .FactoryInvitationsPage,
                }),
              },
              {
                path: "rfq-invitations/:invitationId",
                lazy: async () => ({
                  Component: (await import("../pages/rfq-invitations/FactoryInvitationPage"))
                    .FactoryInvitationPage,
                }),
              },
              { path: "*", element: <NotFoundPage /> },
            ],
          },
          { path: "*", element: <NotFoundPage /> },
        ],
      },
    ],
  },
]);
