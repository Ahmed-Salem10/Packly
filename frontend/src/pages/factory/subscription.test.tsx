import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { describe, expect, it, vi } from "vitest";
import type { FactorySubscription } from "../../api/http";
import { api, ApiError } from "../../api/http";
import { expectNoSeriousAxeViolations } from "../../test/axe";
import { OrgLayout } from "../organizations/OrgLayout";
import { SubscriptionCard, SubscriptionNotice } from "./SubscriptionCard";

const ORG = "0190f2b4-0000-7000-8000-000000000001";
const none: FactorySubscription = {
  state: "none",
  ends_at: null,
  receives_rfqs: true,
  rfq_blocked: false,
  rfq_block_reason: null,
  periods: [],
};

function show(ui: React.ReactNode, path = "/") {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[path]}>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

function subscription(data: FactorySubscription) {
  vi.spyOn(api.accounts, "subscription").mockResolvedValue(data);
  show(
    <>
      <SubscriptionNotice orgId={ORG} />
      <SubscriptionCard orgId={ORG} name="مصنع النيل" />
    </>,
  );
}

describe("factory subscription", () => {
  it("shows the prices and a WhatsApp link, and no warning without a subscription", async () => {
    subscription(none);
    expect(await screen.findByText("2,000 جنيه")).toBeInTheDocument();
    const link = screen.getByRole("link", { name: "الاشتراك على واتساب" });
    expect(decodeURIComponent(link.getAttribute("href") ?? "")).toContain("مصنع النيل");
    expect(screen.queryByRole("alert")).toBeNull();
    await expectNoSeriousAxeViolations(document.body);
  });

  it("warns before the end, and says that requests stopped after it", async () => {
    subscription({ ...none, state: "ending", ends_at: "2027-02-01T00:00:00Z" });
    expect(await screen.findByText(/جدّده حتى لا تتوقف/)).toBeInTheDocument();
    document.body.innerHTML = "";
    subscription({ ...none, state: "ended", ends_at: "2027-02-01T00:00:00Z", receives_rfqs: false });
    expect(await screen.findByRole("alert")).toHaveTextContent("انتهى اشتراك مصنعك");
  });

  it("shows the reason of a block", async () => {
    subscription({ ...none, rfq_blocked: true, rfq_block_reason: "تأخير متكرر", receives_rfqs: false });
    expect(await screen.findByRole("alert")).toHaveTextContent("السبب: تأخير متكرر");
  });
});

describe("a suspended organization", () => {
  it("shows the reason instead of any page", async () => {
    vi.spyOn(api.organizations, "get").mockRejectedValue(
      new ApiError(403, "organization_suspended", null, null, { reason: "مستندات غير صحيحة" }),
    );
    show(
      <Routes>
        <Route path="/o/:orgId" element={<OrgLayout />}>
          <Route index element={<p>page</p>} />
        </Route>
      </Routes>,
      `/o/${ORG}`,
    );
    expect(await screen.findByRole("heading", { name: "حساب المنشأة موقوف" })).toBeInTheDocument();
    expect(screen.getByText("مستندات غير صحيحة")).toBeInTheDocument();
    expect(screen.queryByText("page")).toBeNull();
    await expectNoSeriousAxeViolations(document.body);
  });
});
