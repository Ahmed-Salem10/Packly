/**
 * Step 5.4: F-06 for orders: actions by side and role (confirm, decline,
 * complete and cancel are owner only; members see them disabled with the
 * hint; viewers see none), one request per click, reasons and notes, a
 * conflict reloads the order, the ended order explains itself; axe.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Outlet, Route, Routes } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Order, OrganizationDetail } from "../../api/http";
import { api, ApiError } from "../../api/http";
import { expectNoSeriousAxeViolations } from "../../test/axe";
import { ORDER_FIXTURE_IDS, orderFixture } from "../../test/orderFixture";
import { OrderDetailPage } from "./OrderDetailPage";

const BUYER = "0190f2b4-0000-7000-8000-000000000001";
const FACTORY = "0190f2b4-0000-7000-8000-000000000002";
type Role = OrganizationDetail["role"];
type Side = "buyer" | "factory";

const detail = (role: Role, side: Side): OrganizationDetail => ({
  organization: {
    id: side === "buyer" ? BUYER : FACTORY,
    name: side === "buyer" ? "شركة المشتري" : "مصنع النور",
    type: side,
    verified: true, logo_file_id: null,
    address: null,
    created_at: "2026-12-05T10:00:00Z",
  },
  role,
  member_count: 3,
});

afterEach(() => {
  vi.restoreAllMocks();
});

function show(role: Role, side: Side, data: Order) {
  vi.spyOn(api.orders, "get").mockResolvedValue(data);
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const org = side === "buyer" ? BUYER : FACTORY;
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter
        initialEntries={[`/o/${org}/orders/${ORDER_FIXTURE_IDS.order}`]}
      >
        <Routes>
          <Route
            path="/o/:orgId"
            element={<Outlet context={detail(role, side)} />}
          >
            <Route path="orders/:orderId" element={<OrderDetailPage />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const group = () => screen.findByRole("group", { name: "إجراءات أمر الشراء" });

describe("order actions by side and role", () => {
  it("the factory owner confirms or declines a pending order", async () => {
    const view = show(
      "owner",
      "factory",
      orderFixture("factory", { actions: ["confirm", "decline"] }),
    );
    const actions = await group();
    expect(
      within(actions).getByRole("button", { name: "تأكيد أمر الشراء" }),
    ).toBeEnabled();
    expect(
      within(actions).getByRole("button", { name: "الاعتذار عن الأمر" }),
    ).toBeEnabled();
    expect(
      within(actions).queryByRole("button", { name: "إلغاء أمر الشراء" }),
    ).not.toBeInTheDocument();
    await expectNoSeriousAxeViolations(view.container);
  });

  it("a factory member sees the owner-only actions disabled, with the hint", async () => {
    show("member", "factory", orderFixture("factory", { actions: [] }));
    const actions = await group();
    for (const name of ["تأكيد أمر الشراء", "الاعتذار عن الأمر"]) {
      const button = within(actions).getByRole("button", { name });
      expect(button).toBeDisabled();
      expect(button).toHaveAttribute("aria-describedby", "order-owner-hint");
    }
    expect(
      screen.getByText("هذا الإجراء متاح لمالك المنشأة فقط."),
    ).toBeInTheDocument();
  });

  it("a factory member starts and requests completion; cancelling stays with the owner", async () => {
    show(
      "member",
      "factory",
      orderFixture("factory", {
        status: "confirmed",
        confirmed_at: "2026-12-10T11:00:00Z",
        actions: ["start", "request_completion"],
      }),
    );
    const actions = await group();
    expect(
      within(actions).getByRole("button", { name: "بدء التنفيذ" }),
    ).toBeEnabled();
    expect(
      within(actions).getByRole("button", { name: "طلب تأكيد الإتمام" }),
    ).toBeEnabled();
    expect(
      within(actions).getByRole("button", { name: "إلغاء أمر الشراء" }),
    ).toBeDisabled();
  });

  it("viewers see no action at all", async () => {
    show(
      "viewer",
      "buyer",
      orderFixture("buyer", {
        status: "confirmed",
        confirmed_at: "2026-12-10T11:00:00Z",
      }),
    );
    expect(await screen.findByText("أمر شراء رقم 1001")).toBeInTheDocument();
    expect(
      screen.queryByRole("group", { name: "إجراءات أمر الشراء" }),
    ).not.toBeInTheDocument();
  });

  it("a buyer member sees complete and cancel disabled", async () => {
    show(
      "member",
      "buyer",
      orderFixture("buyer", {
        status: "in_progress",
        confirmed_at: "2026-12-10T11:00:00Z",
        started_at: "2026-12-10T12:00:00Z",
      }),
    );
    const actions = await group();
    expect(
      within(actions).getByRole("button", { name: "تأكيد اكتمال الأمر" }),
    ).toBeDisabled();
    expect(
      within(actions).getByRole("button", { name: "إلغاء أمر الشراء" }),
    ).toBeDisabled();
  });
});

describe("order transitions", () => {
  it("confirm sends one request per click and shows the new state", async () => {
    const user = userEvent.setup();
    const confirmed = orderFixture("factory", {
      status: "confirmed",
      version: 2,
      confirmed_at: "2026-12-10T11:00:00Z",
      actions: ["start", "request_completion", "cancel"],
    });
    let release: (o: Order) => void = () => undefined;
    const spy = vi.spyOn(api.orders, "transition").mockImplementation(
      () =>
        new Promise<Order>((resolve) => {
          release = resolve;
        }),
    );
    show(
      "owner",
      "factory",
      orderFixture("factory", { actions: ["confirm", "decline"] }),
    );
    await user.click(
      within(await group()).getByRole("button", { name: "تأكيد أمر الشراء" }),
    );
    const dialog = screen.getByRole("dialog", { name: "تأكيد أمر الشراء" });
    const go = within(dialog).getByRole("button", { name: "تأكيد الأمر" });
    await user.click(go);
    await user.click(go);
    expect(spy).toHaveBeenCalledTimes(1);
    expect(spy).toHaveBeenCalledWith(
      FACTORY,
      ORDER_FIXTURE_IDS.order,
      "confirm",
      { version: 1 },
    );
    release(confirmed);
    expect(
      await screen.findByText("تم: تأكيد أمر الشراء."),
    ).toBeInTheDocument();
    expect(
      within(await group()).getByRole("button", { name: "بدء التنفيذ" }),
    ).toBeEnabled();
  });

  it("decline needs a reason, and a note for other", async () => {
    const user = userEvent.setup();
    const spy = vi
      .spyOn(api.orders, "transition")
      .mockResolvedValue(
        orderFixture("factory", {
          status: "declined",
          version: 2,
          ended_at: "2026-12-10T11:00:00Z",
          ended_from: "pending_confirmation",
          end_reason: "other",
          end_note: "لا",
          actions: [],
        }),
      );
    show(
      "owner",
      "factory",
      orderFixture("factory", { actions: ["confirm", "decline"] }),
    );
    await user.click(
      within(await group()).getByRole("button", { name: "الاعتذار عن الأمر" }),
    );
    const dialog = screen.getByRole("dialog", { name: "الاعتذار عن الأمر" });
    const go = within(dialog).getByRole("button", {
      name: "الاعتذار عن الأمر",
    });
    expect(go).toBeDisabled();
    await user.selectOptions(within(dialog).getByLabelText("السبب"), "other");
    expect(go).toBeDisabled();
    expect(
      within(dialog).getByLabelText("ملاحظة (مطلوبة)"),
    ).toBeInTheDocument();
    await user.type(within(dialog).getByLabelText("ملاحظة (مطلوبة)"), "  لا  ");
    await user.click(go);
    expect(spy).toHaveBeenCalledWith(
      FACTORY,
      ORDER_FIXTURE_IDS.order,
      "decline",
      {
        version: 1,
        reason: "other",
        note: "لا",
      },
    );
    expect(
      await screen.findByText(/اعتذر المصنع عن هذا الأمر: سبب آخر — لا/),
    ).toBeInTheDocument();
  });

  it("a cancellation after confirmation needs a note whatever the reason", async () => {
    const user = userEvent.setup();
    const spy = vi.spyOn(api.orders, "transition");
    show(
      "owner",
      "buyer",
      orderFixture("buyer", {
        status: "confirmed",
        confirmed_at: "2026-12-10T11:00:00Z",
        actions: ["complete", "cancel"],
      }),
    );
    await user.click(
      within(await group()).getByRole("button", { name: "إلغاء أمر الشراء" }),
    );
    const dialog = screen.getByRole("dialog", { name: "إلغاء أمر الشراء" });
    await user.selectOptions(
      within(dialog).getByLabelText("السبب"),
      "duplicate",
    );
    expect(
      within(dialog).getByRole("button", { name: "إلغاء الأمر" }),
    ).toBeDisabled();
    expect(
      within(dialog).getByLabelText("ملاحظة (مطلوبة)"),
    ).toBeInTheDocument();
    expect(spy).not.toHaveBeenCalled();
  });

  it("a buyer cancellation before confirmation needs a reason only", async () => {
    const user = userEvent.setup();
    const spy = vi
      .spyOn(api.orders, "transition")
      .mockResolvedValue(
        orderFixture("buyer", {
          status: "cancelled",
          version: 2,
          ended_at: "2026-12-10T11:00:00Z",
          ended_from: "pending_confirmation",
          end_reason: "duplicate",
          actions: [],
        }),
      );
    show("owner", "buyer", orderFixture("buyer", { actions: ["cancel"] }));
    await user.click(
      within(await group()).getByRole("button", { name: "إلغاء أمر الشراء" }),
    );
    const dialog = screen.getByRole("dialog", { name: "إلغاء أمر الشراء" });
    await user.selectOptions(
      within(dialog).getByLabelText("السبب"),
      "duplicate",
    );
    await user.click(
      within(dialog).getByRole("button", { name: "إلغاء الأمر" }),
    );
    expect(spy).toHaveBeenCalledWith(BUYER, ORDER_FIXTURE_IDS.order, "cancel", {
      version: 1,
      reason: "duplicate",
    });
    // The buyer is shown the way back to the award (re-sourcing).
    expect(
      await screen.findByText(/يمكنك الترسية على عرض مصنع آخر/),
    ).toBeInTheDocument();
  });

  it("a completion request takes an optional note", async () => {
    const user = userEvent.setup();
    const spy = vi
      .spyOn(api.orders, "transition")
      .mockResolvedValue(
        orderFixture("factory", {
          status: "in_progress",
          version: 4,
          confirmed_at: "2026-12-10T11:00:00Z",
          started_at: "2026-12-10T12:00:00Z",
          completion_requested_at: "2026-12-10T13:00:00Z",
          actions: ["cancel"],
        }),
      );
    show(
      "owner",
      "factory",
      orderFixture("factory", {
        status: "in_progress",
        version: 3,
        confirmed_at: "2026-12-10T11:00:00Z",
        started_at: "2026-12-10T12:00:00Z",
        actions: ["request_completion", "cancel"],
      }),
    );
    await user.click(
      within(await group()).getByRole("button", { name: "طلب تأكيد الإتمام" }),
    );
    const dialog = screen.getByRole("dialog", { name: "طلب تأكيد الإتمام" });
    expect(
      within(dialog).getByLabelText("ملاحظة (اختيارية)"),
    ).toBeInTheDocument();
    await user.click(
      within(dialog).getByRole("button", { name: "إرسال الطلب" }),
    );
    expect(spy).toHaveBeenCalledWith(
      FACTORY,
      ORDER_FIXTURE_IDS.order,
      "request_completion",
      { version: 3 },
    );
    expect(
      await screen.findByText(/طلبت منشأتك من المشتري تأكيد الاكتمال/),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "طلب تأكيد الإتمام" }),
    ).not.toBeInTheDocument();
  });

  it("a conflict reloads the order and explains it", async () => {
    const user = userEvent.setup();
    vi.spyOn(api.orders, "transition").mockRejectedValue(
      new ApiError(409, "order_state", null, null, { status: "cancelled" }),
    );
    const get = vi.spyOn(api.orders, "get");
    show(
      "owner",
      "factory",
      orderFixture("factory", { actions: ["confirm", "decline"] }),
    );
    await user.click(
      within(await group()).getByRole("button", { name: "تأكيد أمر الشراء" }),
    );
    const calls = get.mock.calls.length;
    await user.click(
      within(screen.getByRole("dialog")).getByRole("button", {
        name: "تأكيد الأمر",
      }),
    );
    expect(
      await screen.findByText(
        /لا يمكن تنفيذ هذا الإجراء في حالة أمر الشراء الحالية/,
      ),
    ).toBeInTheDocument();
    expect(get.mock.calls.length).toBeGreaterThan(calls);
  });

  it("a conflict that leaves no action still explains it (the other side cancelled)", async () => {
    const user = userEvent.setup();
    vi.spyOn(api.orders, "transition").mockRejectedValue(
      new ApiError(409, "order_state", null, null, { status: "cancelled" }),
    );
    const get = vi.spyOn(api.orders, "get");
    show(
      "owner",
      "factory",
      orderFixture("factory", { actions: ["confirm", "decline"] }),
    );
    await user.click(
      within(await group()).getByRole("button", { name: "تأكيد أمر الشراء" }),
    );
    // The reload finds the order cancelled by the buyer: no action is left.
    get.mockResolvedValue(
      orderFixture("factory", { status: "cancelled", actions: [] }),
    );
    await user.click(
      within(screen.getByRole("dialog")).getByRole("button", {
        name: "تأكيد الأمر",
      }),
    );
    expect(
      await screen.findByText(
        /لا يمكن تنفيذ هذا الإجراء في حالة أمر الشراء الحالية/,
      ),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("group", { name: "إجراءات أمر الشراء" }),
    ).not.toBeInTheDocument();
  });
});
