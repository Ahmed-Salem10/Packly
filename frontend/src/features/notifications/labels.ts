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
    // Phase 5, Step 5.2: sourcing. Buyer-side kinds open the RFQ; factory-side
    // kinds open the invitation. Only ids come from the server.
    case "rfq.invited":
      return factorySide(n, "وصلتك دعوة لتقديم عرض سعر.");
    case "rfq.invitation_revoked":
      return factorySide(n, "سحب المشتري دعوته لتقديم عرض سعر.");
    case "rfq.deadline_extended":
      return factorySide(n, "مدّد المشتري آخر موعد لتقديم العروض.");
    case "rfq.closed":
      return factorySide(n, "أُغلق طلب تسعير دُعيت إليه، ولم يعد يستقبل العروض.");
    case "rfq.cancelled":
      return factorySide(n, "ألغى المشتري طلب تسعير دُعيت إليه.");
    case "rfq.invitation_accepted":
      return buyerSide(n, "قبل مصنع دعوتك لتقديم عرض سعر.");
    case "rfq.invitation_declined":
      return buyerSide(n, "اعتذر مصنع عن دعوتك لتقديم عرض سعر.");
    case "rfq.quotation_submitted":
      return buyerSide(n, "وصل عرض سعر جديد على طلبك.");
    case "rfq.quotation_revised":
      return buyerSide(n, "عدّل مصنع عرض السعر الذي قدّمه.");
    case "rfq.quotation_withdrawn":
      return buyerSide(n, "سحب مصنع عرض السعر الذي قدّمه.");
    // Step 5.3: the winning factory's new order.
    case "rfq.awarded":
      return n.organization && n.order_id
        ? {
            text: "تم اختيار عرضك، وصدر أمر شراء ينتظر تأكيدك.",
            to: `/o/${n.organization.id}/orders/${n.order_id}`,
          }
        : { text: "تم اختيار عرضك وصدر أمر شراء.", to: null };
    // Step 5.4: order transitions (the other party) and factories not
    // selected (once, when the order is confirmed).
    case "order.confirmed":
      return order(n, "أكّد المصنع أمر الشراء.");
    case "order.declined":
      return order(n, "اعتذر المصنع عن أمر الشراء. يمكنك الترسية على عرض آخر.");
    case "order.started":
      return order(n, "بدأ المصنع تنفيذ أمر الشراء.");
    case "order.completion_requested":
      return order(n, "طلب المصنع تأكيد اكتمال أمر الشراء.");
    case "order.completed":
      return order(n, "أكّد المشتري اكتمال أمر الشراء.");
    case "order.message":
      return order(n, "وصلتك رسالة جديدة على أمر شراء.");
    case "order.cancelled":
      return order(n, "أُلغي أمر شراء.");
    case "rfq.not_selected":
      return factorySide(n, "اختار المشتري عرض مصنع آخر لطلب تسعير قدّمت عليه.");
    case "rfq.deadline_reminder":
      return factorySide(n, "يبقى أقل من 24 ساعة على آخر موعد لتقديم عرض سعر دُعيت إليه.");
    // Staff account controls and subscriptions.
    case "account.suspended":
      return account(n, "أوقف فريق Packly حساب منشأتك.");
    case "account.reactivated":
      return account(n, "أعاد فريق Packly تشغيل حساب منشأتك.");
    case "account.rfq_blocked":
      return account(n, "أوقف فريق Packly وصول الطلبات الجديدة لمصنعك.");
    case "account.rfq_unblocked":
      return account(n, "رجع وصول الطلبات الجديدة لمصنعك.");
    case "account.subscription_activated":
      return account(n, "تم تفعيل اشتراك مصنعك.");
    case "account.subscription_ending":
      return account(n, "اشتراك مصنعك قرب ينتهي.");
    case "account.subscription_ended":
      return account(n, "انتهى اشتراك مصنعك، وتوقفت الطلبات الجديدة.");
    default:
      return { text: "إشعار جديد.", to: null };
  }
}

function account(n: AppNotification, text: string): NotificationText {
  return n.organization
    ? { text: `${text} («${n.organization.name}»)`, to: `/o/${n.organization.id}` }
    : { text, to: null };
}

function order(n: AppNotification, text: string): NotificationText {
  return n.organization && n.order_id
    ? { text, to: `/o/${n.organization.id}/orders/${n.order_id}` }
    : { text, to: null };
}

function factorySide(n: AppNotification, text: string): NotificationText {
  const id = n.invitation_id;
  return n.organization && id
    ? { text, to: `/o/${n.organization.id}/rfq-invitations/${id}` }
    : { text, to: null };
}

function buyerSide(n: AppNotification, text: string): NotificationText {
  const id = n.rfq_id;
  return n.organization && id ? { text, to: `/o/${n.organization.id}/rfqs/${id}` } : { text, to: null };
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
  sourcing: {
    title: "طلبات التسعير والعروض",
    description: "رسالة بريد إلكتروني عند دعوة أو عرض جديد أو تغيير في طلب تسعير.",
  },
  orders: {
    title: "أوامر الشراء",
    description: "تُرسل دائماً عند صدور أمر شراء أو تغيّر حالته.",
  },
  account: {
    title: "الحساب والاشتراك",
    description: "تُرسل دائماً عند تغيّر حالة حساب منشأتك أو اشتراكها.",
  },
};

export function unreadLabel(count: number): string {
  if (count <= 0) return "الإشعارات";
  return `الإشعارات (${count >= 100 ? "99+ غير مقروء" : `${count} غير مقروء`})`;
}
