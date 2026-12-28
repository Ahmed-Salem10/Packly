import { describe, expect, it } from "vitest";
import type { AppNotification } from "../../api/http";
import { notificationText, unreadLabel } from "./labels";

const base: AppNotification = {
  id: "n1",
  kind: "invitation.received",
  created_at: "2026-12-08T10:00:00Z",
  read_at: null,
  organization: null,
  invitation_id: "i1",
};

describe("notificationText", () => {
  it("links an invitation to my invitations", () => {
    expect(notificationText(base)).toEqual({
      text: "وصلتك دعوة جديدة للانضمام إلى منشأة على Packly.",
      to: "/invitations",
    });
  });

  it("names the organization of an ownership transfer while it is visible", () => {
    const n = { ...base, kind: "ownership.received", organization: { id: "o1", name: "مصنع النور" } };
    expect(notificationText(n)).toEqual({ text: "أصبحت مالكاً لمنشأة «مصنع النور».", to: "/o/o1" });
  });

  it("does not link an organization the server no longer shows", () => {
    expect(notificationText({ ...base, kind: "ownership.received" }).to).toBeNull();
  });

  it("never renders an unknown kind's raw value", () => {
    expect(notificationText({ ...base, kind: "<img src=x>" }).text).toBe("إشعار جديد.");
  });
});

describe("unreadLabel", () => {
  it("caps at 99+", () => {
    expect(unreadLabel(0)).toBe("الإشعارات");
    expect(unreadLabel(3)).toBe("الإشعارات (3 غير مقروء)");
    expect(unreadLabel(100)).toBe("الإشعارات (99+ غير مقروء)");
  });
});

describe("sourcing and order notifications (Phase 5)", () => {
  const org = { id: "o1", name: "Nile" };
  it("opens the invitation on the factory side and the RFQ on the buyer side", () => {
    expect(notificationText({ ...base, kind: "rfq.invited", organization: org }).to).toBe(
      "/o/o1/rfq-invitations/i1",
    );
    expect(
      notificationText({ ...base, kind: "rfq.quotation_submitted", organization: org, rfq_id: "r1" }).to,
    ).toBe("/o/o1/rfqs/r1");
  });

  it("opens the new order for the winning factory (Step 5.3)", () => {
    const n = { ...base, kind: "rfq.awarded", organization: org, invitation_id: null, order_id: "x1" };
    expect(notificationText(n)).toEqual({
      text: "تم اختيار عرضك، وصدر أمر شراء ينتظر تأكيدك.",
      to: "/o/o1/orders/x1",
    });
    // Without the organization (the reader left it) there is no link.
    expect(notificationText({ ...n, organization: null }).to).toBeNull();
  });

  it("opens the order for every order transition (Step 5.4)", () => {
    for (const kind of [
      "order.confirmed",
      "order.declined",
      "order.started",
      "order.completion_requested",
      "order.completed",
      "order.cancelled",
      "order.message",
    ]) {
      const n = { ...base, kind, organization: org, invitation_id: null, order_id: "x2" };
      const result = notificationText(n);
      expect(result.to).toBe("/o/o1/orders/x2");
      expect(result.text).not.toBe("إشعار جديد.");
    }
  });

  it("opens the invitation for a factory that was not selected (Step 5.4)", () => {
    const n = { ...base, kind: "rfq.not_selected", organization: org, invitation_id: "i9", order_id: null };
    expect(notificationText(n)).toEqual({
      text: "اختار المشتري عرض مصنع آخر لطلب تسعير قدّمت عليه.",
      to: "/o/o1/rfq-invitations/i9",
    });
  });

  it("opens the invitation for a deadline reminder (Step 5.5)", () => {
    const n = { ...base, kind: "rfq.deadline_reminder", organization: org, invitation_id: "i7", order_id: null };
    expect(notificationText(n)).toEqual({
      text: "يبقى أقل من 24 ساعة على آخر موعد لتقديم عرض سعر دُعيت إليه.",
      to: "/o/o1/rfq-invitations/i7",
    });
  });
});
