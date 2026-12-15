import type { Order, OrderAction, OrderReason, OrderStatus } from "../../api/http";
import type { BadgeTone } from "../../components/ui";

export const ORDER_STATUS: Record<OrderStatus, { label: string; tone: BadgeTone }> = {
  pending_confirmation: { label: "بانتظار تأكيد المصنع", tone: "warning" },
  confirmed: { label: "مؤكد", tone: "primary" },
  in_progress: { label: "قيد التنفيذ", tone: "primary" },
  completed: { label: "مكتمل", tone: "success" },
  cancelled: { label: "ملغى", tone: "error" },
  declined: { label: "اعتذر عنه المصنع", tone: "error" },
};

export const ORDER_FILTERS: { value: OrderStatus | ""; label: string }[] = [
  { value: "", label: "الكل" },
  ...(Object.keys(ORDER_STATUS) as OrderStatus[]).map((value) => ({
    value,
    label: ORDER_STATUS[value].label,
  })),
];

/** Step 5.4: the transitions, in display order (workflows section 6). */
export const ORDER_ACTION_LABEL: Record<OrderAction, string> = {
  confirm: "تأكيد أمر الشراء",
  decline: "الاعتذار عن الأمر",
  start: "بدء التنفيذ",
  request_completion: "طلب تأكيد الإتمام",
  complete: "تأكيد اكتمال الأمر",
  cancel: "إلغاء أمر الشراء",
};

export const ORDER_ACTION_ORDER: OrderAction[] = [
  "confirm",
  "decline",
  "start",
  "request_completion",
  "complete",
  "cancel",
];

/**
 * The owner-only transitions an owner of the caller's side could perform at
 * the order's state (PD5-13, PD5-29, PD5-53): shown to members disabled,
 * with the owner-only hint (product spec section 7). Display only; the
 * server decides.
 */
export function ownerActionsAt(order: Pick<Order, "status" | "role">): OrderAction[] {
  const s = order.status;
  const open = s === "confirmed" || s === "in_progress";
  if (order.role === "factory") {
    if (s === "pending_confirmation") return ["confirm", "decline"];
    return open ? ["cancel"] : [];
  }
  if (s === "pending_confirmation") return ["cancel"];
  return open ? ["complete", "cancel"] : [];
}

export const ORDER_DECLINE_REASONS: { value: OrderReason; label: string }[] = [
  { value: "capacity", label: "لا توجد طاقة إنتاجية كافية" },
  { value: "price_or_terms", label: "السعر أو الشروط لم تعد مناسبة" },
  { value: "specification", label: "المواصفات غير ممكنة التنفيذ" },
  { value: "other", label: "سبب آخر" },
];

export const ORDER_CANCEL_REASONS: { value: OrderReason; label: string }[] = [
  { value: "buyer_changed_plans", label: "تغيّرت خطة المشتري" },
  { value: "factory_unable", label: "المصنع غير قادر على التنفيذ" },
  { value: "payment_not_received", label: "لم يصل الدفع" },
  { value: "delivery_delayed", label: "تأخر التسليم" },
  { value: "terms_dispute", label: "خلاف على الشروط" },
  { value: "duplicate", label: "أمر مكرر" },
  { value: "other", label: "سبب آخر" },
];

export function reasonLabel(reason: string | null | undefined): string | null {
  if (!reason) return null;
  return [...ORDER_DECLINE_REASONS, ...ORDER_CANCEL_REASONS].find((r) => r.value === reason)?.label ?? reason;
}
