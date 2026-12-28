import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import type { OrderMessage, OrderMessagePage } from "../../api/http";
import { api, ApiError } from "../../api/http";
import { expectNoSeriousAxeViolations } from "../../test/axe";
import { orderFixture } from "../../test/orderFixture";
import { mergeMessages } from "./messages";
import { OrderChatButton, OrderChatPanel } from "./OrderChat";

const ORG = "0190f2b4-0000-7000-8000-000000000001";
const message = (seq: number, patch: Partial<OrderMessage> = {}): OrderMessage => ({
  seq,
  side: seq % 2 ? "buyer" : "factory",
  sender_name: seq % 2 ? "منى" : "كريم",
  body: `رسالة ${String(seq)}`,
  file: null,
  sent_at: "2026-12-10T10:00:00Z",
  ...patch,
});
const page = (items: OrderMessage[], patch: Partial<OrderMessagePage> = {}): OrderMessagePage => ({
  state: "open",
  can_send: true,
  items,
  has_older: false,
  read_by_other: 0,
  ...patch,
});
const order = orderFixture("buyer", { status: "confirmed", confirmed_at: "2026-12-10T10:00:00Z" });

function show(first: OrderMessagePage, button = false) {
  vi.spyOn(api.orders, "messages").mockResolvedValue(first);
  vi.spyOn(api.orders, "unreadMessages").mockResolvedValue({ total: 2, orders: [{ order_id: order.id, count: 2 }] });
  const seen = vi.spyOn(api.orders, "seenMessages").mockResolvedValue(undefined);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        {button ? <OrderChatButton orgId={ORG} order={order} /> : <OrderChatPanel orgId={ORG} order={order} />}
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { user: userEvent.setup(), seen };
}

describe("the conversation of an order", () => {
  it("keeps what is on screen when a new page arrives, and never hides a gap", () => {
    const old = page([message(1), message(2)], { has_older: true });
    expect(mergeMessages(old, page([message(2), message(3)], { has_older: true })).items.map((m) => m.seq)).toEqual([1, 2, 3]);
    expect(mergeMessages(old, page([message(9)], { has_older: true })).items.map((m) => m.seq)).toEqual([9]);
    expect(mergeMessages(old, page([message(1), message(2)])).has_older).toBe(false);
  });

  it("shows who wrote, says who can read, and marks it as seen", async () => {
    const { seen } = show(page([message(1), message(2)], { read_by_other: 1 }));
    expect(await screen.findByText("رسالة 2")).toBeInTheDocument();
    expect(screen.getByText(/كريم/)).toBeInTheDocument();
    expect(screen.getByText(/اتقرت/)).toBeInTheDocument();
    expect(screen.getByText(/إدارة Packly ممكن تراجعها/)).toBeInTheDocument();
    expect(seen).toHaveBeenCalledWith(ORG, order.id, 2);
    await expectNoSeriousAxeViolations(document.body);
  });

  it("sends, then clears the box; a refusal keeps the text", async () => {
    const { user } = show(page([message(1)]));
    const send = vi.spyOn(api.orders, "sendMessage").mockRejectedValueOnce(new ApiError(429, "rate_limited", "x", null));
    const box = await screen.findByLabelText("رسالتك");
    const button = screen.getByRole("button", { name: "إرسال" });
    expect(button).toBeDisabled();
    await user.type(box, "العينة وصلت");
    await user.click(button);
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(box).toHaveValue("العينة وصلت");
    send.mockResolvedValueOnce(page([message(1), message(3, { body: "العينة وصلت" })]));
    await user.click(button);
    expect(send).toHaveBeenLastCalledWith(ORG, order.id, { body: "العينة وصلت", file_id: null });
    expect(await screen.findByText("العينة وصلت", { selector: "p, span, div" })).toBeInTheDocument();
    expect(box).toHaveValue("");
  });

  it("is read-only once the order has ended, or for a viewer", async () => {
    show(page([message(1)], { state: "closed", can_send: false }));
    expect(await screen.findByText(/أمر الشراء انتهى/)).toBeInTheDocument();
    expect(screen.queryByLabelText("رسالتك")).not.toBeInTheDocument();
  });

  it("opens from a button that carries the unread number", async () => {
    const { user } = show(page([message(2)]), true);
    await user.click(await screen.findByRole("button", { name: /المحادثة مع المصنع\s*2\s*رسالة جديدة/ }));
    const dialog = await screen.findByRole("dialog", { name: "المحادثة" });
    expect(await within(dialog).findByText("رسالة 2")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "رجوع لأمر الشراء" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});
