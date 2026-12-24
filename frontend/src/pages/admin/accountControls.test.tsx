import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import type { AccountControls, Role } from "../../api/http";
import { api, ApiError } from "../../api/http";
import { ME_KEY } from "../../app/useMe";
import { expectNoSeriousAxeViolations } from "../../test/axe";
import { AccountControlsPanel } from "./AccountControlsPanel";

const ORG = "0190f2b4-0000-7000-8000-000000000001";
const open: AccountControls = {
  suspended_at: null,
  suspension_reason: null,
  rfq_blocked_at: null,
  rfq_block_reason: null,
  subscription_state: "none",
  subscription_ends_at: null,
  subscriptions: [],
  delete_blockers: [],
};
const period = (id: string, ends_at: string, cancelled_at: string | null = null) => ({
  id,
  period: "month" as const,
  amount_egp: 750,
  note: null,
  starts_at: "2027-01-01T00:00:00Z",
  ends_at,
  created_at: "2027-01-01T00:00:00Z",
  cancelled_at,
});

async function show(data: AccountControls, role: Role = "owner", type = "factory") {
  vi.spyOn(api.accounts, "controls").mockResolvedValue(data);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(ME_KEY, { user: {}, memberships: [], staff: { role, organization_id: "s" } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <AccountControlsPanel orgId={ORG} name="مصنع النيل" type={type} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  await screen.findByRole("heading", { name: "التحكم في الحساب" });
  return userEvent.setup();
}

describe("account controls", () => {
  it("suspends only with a reason, then shows it", async () => {
    const user = await show(open);
    await expectNoSeriousAxeViolations(document.body);
    const save = vi
      .spyOn(api.accounts, "setSuspension")
      .mockResolvedValue({ ...open, suspended_at: "2027-01-01T00:00:00Z", suspension_reason: "شركة وهمية" });
    await user.click(screen.getByRole("button", { name: "إيقاف الحساب" }));
    const dialog = await screen.findByRole("dialog");
    const confirm = within(dialog).getByRole("button", { name: "إيقاف الحساب" });
    expect(confirm).toBeDisabled();
    await user.type(within(dialog).getByLabelText("السبب"), " شركة وهمية ");
    await user.click(confirm);
    expect(save).toHaveBeenCalledWith(ORG, "شركة وهمية");
    expect(await screen.findByText("السبب: شركة وهمية")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "إعادة تشغيل الحساب" })).toBeInTheDocument();
  });

  it("lifts a block without a reason", async () => {
    const user = await show({ ...open, rfq_blocked_at: "2027-01-01T00:00:00Z", rfq_block_reason: "تأخير" });
    const save = vi.spyOn(api.accounts, "setRfqBlock").mockResolvedValue(open);
    await user.click(screen.getByRole("button", { name: "السماح بالطلبات" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "السماح بالطلبات" }));
    expect(save).toHaveBeenCalledWith(ORG, null);
  });

  it("fills the list price, takes another amount, and sends the end it saw", async () => {
    const ends = "2027-02-01T00:00:00Z";
    const user = await show({ ...open, subscription_state: "active", subscription_ends_at: ends, subscriptions: [period("a", ends)] });
    const save = vi.spyOn(api.accounts, "activate").mockResolvedValue(open);
    await user.click(screen.getByRole("button", { name: "إضافة فترة" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("radio", { name: /سنة/ }));
    const amount = within(dialog).getByLabelText("المبلغ المدفوع (جنيه)");
    expect(amount).toHaveValue("7500");
    await user.clear(amount);
    expect(within(dialog).getByRole("button", { name: "إضافة فترة" })).toBeDisabled();
    await user.type(amount, "500");
    await user.click(within(dialog).getByRole("button", { name: "إضافة فترة" }));
    expect(save).toHaveBeenCalledWith(ORG, { period: "year", amount_egp: 500, note: null, current_ends_at: ends });
  });

  it("offers to undo the last period only", async () => {
    const user = await show({
      ...open,
      subscriptions: [
        period("gone", "2027-05-01T00:00:00Z", "2027-01-02T00:00:00Z"),
        period("last", "2027-03-01T00:00:00Z"),
        period("first", "2027-02-01T00:00:00Z"),
      ],
    });
    const cancel = vi.spyOn(api.accounts, "cancelSubscription").mockResolvedValue(open);
    await user.click(screen.getByRole("button", { name: "إلغاء الفترة" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "إلغاء الفترة" }));
    expect(cancel).toHaveBeenCalledWith(ORG, "last");
  });

  it("deletes only after the name is typed", async () => {
    const user = await show(open);
    const remove = vi.spyOn(api.accounts, "deleteOrganization").mockRejectedValue(new ApiError(409, "organization_in_use", null, null));
    await user.click(screen.getByRole("button", { name: "حذف المنشأة نهائيًا" }));
    const dialog = await screen.findByRole("dialog");
    const confirm = within(dialog).getByRole("button", { name: "حذف نهائي" });
    await user.type(within(dialog).getByLabelText("اسم المنشأة"), "مصنع");
    expect(confirm).toBeDisabled();
    await user.type(within(dialog).getByLabelText("اسم المنشأة"), " النيل");
    await user.click(confirm);
    expect(remove).toHaveBeenCalledOnce();
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("استخدم الإيقاف");
  });

  it("deletes a test account with its files, after its name is typed", async () => {
    const user = await show({ ...open, delete_blockers: ["files"] }, "owner", "buyer");
    const remove = vi.spyOn(api.accounts, "deleteOrganization").mockResolvedValue(undefined);
    expect(screen.queryByRole("button", { name: "حذف المنشأة نهائيًا" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "مسح الحساب التجريبي" }));
    const dialog = await screen.findByRole("dialog");
    await expectNoSeriousAxeViolations(document.body);
    const confirm = within(dialog).getByRole("button", { name: "مسح نهائي" });
    expect(confirm).toBeDisabled();
    await user.type(within(dialog).getByLabelText("اسم المنشأة"), "مصنع النيل");
    await user.click(confirm);
    expect(remove).toHaveBeenCalledWith(ORG, true);
  });

  it.each(["rfqs", "invitations", "verification", "payments"] as const)("%s keep even a test account", async (blocker) => {
    await show({ ...open, delete_blockers: ["files", blocker] });
    expect(screen.queryByRole("button", { name: "مسح الحساب التجريبي" })).toBeNull();
    expect(screen.getByText(/استخدم الإيقاف بدلًا منه/)).toBeInTheDocument();
  });

  it("says why an account cannot be deleted", async () => {
    await show({ ...open, delete_blockers: ["rfqs", "payments"] });
    expect(screen.getByText(/طلبات تسعير، اشتراكات مدفوعة/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "حذف المنشأة نهائيًا" })).toBeNull();
  });

  it("a member cannot delete, a viewer changes nothing, a buyer has no subscription", async () => {
    await show(open, "member");
    expect(screen.getByRole("button", { name: "إيقاف الحساب" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "الحذف النهائي" })).toBeNull();
    document.body.innerHTML = "";
    await show(open, "viewer");
    expect(screen.queryByRole("button")).toBeNull();
    document.body.innerHTML = "";
    await show(open, "owner", "buyer");
    await waitFor(() => {
      expect(screen.queryByRole("heading", { name: "الاشتراك" })).toBeNull();
    });
    expect(screen.queryByText("وصول الطلبات الجديدة")).toBeNull();
  });
});
