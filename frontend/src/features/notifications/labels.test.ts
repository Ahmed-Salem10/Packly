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
