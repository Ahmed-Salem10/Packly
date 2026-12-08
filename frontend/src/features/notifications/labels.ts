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
    // Phase 4, Step 4.5: verification. The factory's notifications name it;
    // staff notifications name the staff organization and open the queue.
    case "verification.submitted":
      return { text: "وصل طلب توثيق جديد إلى قائمة المراجعة.", to: "/admin/verification" };
    case "verification.re_review_opened":
      return verification(n, "فُتحت إعادة مراجعة لتوثيق منشأتك بعد تعديل بيانات أساسية.");
    case "verification.approved":
    case "verification.override_granted":
      return verification(n, "تم توثيق منشأتك على Packly.");
    case "verification.changes_requested":
      return verification(n, "طلب فريق Packly تعديلات على طلب توثيق منشأتك.");
    case "verification.rejected":
      return verification(n, "رُفض طلب توثيق منشأتك.");
    case "verification.revoked":
      return verification(n, "ألغى فريق Packly توثيق منشأتك.");
    default:
      return { text: "إشعار جديد.", to: null };
  }
}

function verification(n: AppNotification, text: string): NotificationText {
  return n.organization
    ? { text: `${text} («${n.organization.name}»)`, to: `/o/${n.organization.id}/factory/verification` }
    : { text, to: null };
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
  verification: {
    title: "قرارات التوثيق",
    description: "تُرسل دائماً عند اتخاذ قرار في توثيق منشأتك.",
  },
};

export function unreadLabel(count: number): string {
  if (count <= 0) return "الإشعارات";
  return `الإشعارات (${count >= 100 ? "99+ غير مقروء" : `${count} غير مقروء`})`;
}
