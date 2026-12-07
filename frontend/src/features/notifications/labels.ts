import type { AppNotification } from "../../api/http";

export interface NotificationText {
  text: string;
  to: string | null;
}

/**
 * Arabic text and destination for a notification. The server sends ids and
 * the organization (only while the reader still belongs to it); every
 * display string is written here, never taken from the server as text.
 */
export function notificationText(n: AppNotification): NotificationText {
  switch (n.kind) {
    case "invitation.received":
      return { text: "وصلتك دعوة جديدة للانضمام إلى منشأة على Packly.", to: "/invitations" };
    case "ownership.received":
      return n.organization
        ? { text: `أصبحت مالكاً لمنشأة «${n.organization.name}».`, to: `/o/${n.organization.id}` }
        : { text: "أصبحت مالكاً لإحدى المنشآت.", to: null };
    default:
      return { text: "إشعار جديد.", to: null };
  }
}

export const CATEGORY_LABEL: Record<string, { title: string; description: string }> = {
  invitations: {
    title: "دعوات الانضمام",
    description: "رسالة بريد إلكتروني عندما تصلك دعوة للانضمام إلى منشأة.",
  },
  security: {
    title: "تنبيهات الأمان والملكية",
    description: "تُرسل دائماً، مثل نقل ملكية منشأة إليك.",
  },
};

export function unreadLabel(count: number): string {
  if (count <= 0) return "الإشعارات";
  return `الإشعارات (${count >= 100 ? "99+ غير مقروء" : `${count} غير مقروء`})`;
}
