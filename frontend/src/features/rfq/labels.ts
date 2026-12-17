import type { BadgeTone } from "../../components/ui";
import type {
  DeclineReason,
  QuotationChargeWrite,
  QuotationDraftWrite,
  RevokeReason,
  RfqCancelReason,
  RfqStatus,
  SuggestionItem,
  WithdrawReason,
} from "../../api/http";

export const RFQ_STATUS: Record<RfqStatus, { label: string; tone: BadgeTone }> =
  {
    draft: { label: "مسودة", tone: "neutral" },
    published: { label: "منشور ويستقبل العروض", tone: "primary" },
    closed: { label: "مغلق", tone: "warning" },
    awarded: { label: "تمت الترسية", tone: "success" },
    cancelled: { label: "ملغى", tone: "error" },
  };

export const CANCEL_REASONS: { value: RfqCancelReason; label: string }[] = [
  { value: "requirements_changed", label: "تغيرت المتطلبات" },
  { value: "no_longer_needed", label: "لم يعد الطلب مطلوباً" },
  { value: "budget", label: "الميزانية" },
  { value: "no_suitable_offers", label: "لا توجد عروض مناسبة" },
  { value: "other", label: "سبب آخر" },
];

export const UNITS: {
  value: "piece" | "sheet" | "kg" | "carton";
  label: string;
}[] = [
  { value: "piece", label: "قطعة" },
  { value: "sheet", label: "فرخ" },
  { value: "kg", label: "كجم" },
  { value: "carton", label: "كرتونة" },
];

export const unitLabel = (unit: string) =>
  UNITS.find((u) => u.value === unit)?.label ?? unit;

export const OWNER_ONLY_HINT = "هذا الإجراء متاح لمالك المنشأة فقط.";

// ───────────── Step 5.2: invitations and quotations ─────────────

export const INVITATION_STATUS: Record<
  string,
  { label: string; tone: BadgeTone }
> = {
  pending: { label: "بانتظار الرد", tone: "primary" },
  accepted: { label: "مقبولة", tone: "success" },
  declined: { label: "مرفوضة", tone: "neutral" },
  revoked: { label: "مسحوبة", tone: "neutral" },
  expired: { label: "انتهت دون رد", tone: "neutral" },
};

export const QUOTATION_STATUS: Record<string, { label: string; tone: BadgeTone }> = {
  draft: { label: "مسودة", tone: "neutral" },
  submitted: { label: "عرض مُرسل", tone: "success" },
  withdrawn: { label: "عرض مسحوب", tone: "warning" },
};

export const REVOKE_REASONS: { value: RevokeReason; label: string }[] = [
  { value: "factory_unsuitable", label: "المصنع غير مناسب لهذا الطلب" },
  { value: "invited_by_mistake", label: "دعوة بالخطأ" },
  { value: "requirements_changed", label: "تغيرت المتطلبات" },
  { value: "other", label: "سبب آخر" },
];

export const DECLINE_REASONS: { value: DeclineReason; label: string }[] = [
  { value: "capacity", label: "لا توجد طاقة إنتاجية كافية" },
  { value: "not_our_products", label: "ليس من منتجاتنا" },
  { value: "deadline_too_short", label: "الموعد قصير جداً" },
  { value: "other", label: "سبب آخر" },
];

export const WITHDRAW_REASONS: { value: WithdrawReason; label: string }[] = [
  { value: "pricing_error", label: "خطأ في التسعير" },
  { value: "capacity", label: "لم تعد هناك طاقة إنتاجية كافية" },
  { value: "terms_changed", label: "تغيرت شروطنا" },
  { value: "other", label: "سبب آخر" },
];

export const PAYMENT_TERMS: { value: QuotationDraftWrite["payment_terms"]; label: string }[] = [
  { value: "advance", label: "دفع مقدم كامل" },
  { value: "deposit_balance", label: "دفعة مقدمة والباقي عند التسليم" },
  { value: "on_delivery", label: "الدفع عند التسليم" },
  { value: "net_days", label: "آجل بعد عدد أيام" },
  { value: "other", label: "شروط أخرى" },
];

export const DELIVERY_METHODS: { value: QuotationDraftWrite["delivery_method"]; label: string }[] = [
  { value: "delivered", label: "توصيل إلى عنوان المشتري" },
  { value: "ex_works", label: "استلام من المصنع" },
];

/** The factory's own statement (PD5-42): never prefilled, no tax-status text. */
export const VAT_TREATMENTS: { value: QuotationDraftWrite["vat_treatment"]; label: string }[] = [
  { value: "vat_added", label: "الأسعار مضاف إليها ضريبة القيمة المضافة" },
  { value: "no_vat", label: "بدون ضريبة قيمة مضافة" },
];

export const CHARGE_KINDS: { value: QuotationChargeWrite["kind"]; label: string }[] = [
  { value: "tooling", label: "أدوات" },
  { value: "mold", label: "قوالب" },
  { value: "setup", label: "تجهيز" },
  { value: "sample", label: "عينات" },
  { value: "shipping", label: "شحن" },
  { value: "other", label: "أخرى" },
];

export const labelOf = (
  list: { value: string; label: string }[],
  value: string | null | undefined,
) => list.find((x) => x.value === value)?.label ?? "—";

// Phase 6A.6: how a suggested factory matches each RFQ item. Shown as text
// with an icon; the colour only repeats what the text says.
type Tone = { label: string; tone: BadgeTone };

export const SUGGESTION_FIT: Record<SuggestionItem["fit"], Tone> = {
  confirmed: { label: "مطابق", tone: "success" },
  possible: { label: "مطابقة محتملة", tone: "primary" },
  below_minimum: { label: "الكمية أقل من حدّه الأدنى", tone: "warning" },
  none: { label: "لا يغطي هذا البند", tone: "neutral" },
};

export const SUGGESTION_PRODUCT_TYPE: Record<NonNullable<SuggestionItem["product_type"]>, string> = {
  confirmed: "نوع المنتج مطابق",
  not_stated_by_factory: "لم يحدد المصنع نوع المنتج",
  not_applicable: "لا نوع منتج محدد في هذا البند",
};

export const SUGGESTION_MATERIAL: Record<NonNullable<SuggestionItem["material"]>, string> = {
  confirmed: "الخامة مطابقة",
  not_listed_by_factory: "الخامة ليست ضمن خامات المصنع المذكورة",
  not_stated_by_factory: "لم يذكر المصنع خاماته",
};

export const SUGGESTION_MOQ: Record<NonNullable<SuggestionItem["moq"]>, string> = {
  meets_stated_minimum: "الكمية تفي بالحد الأدنى المذكور",
  below_stated_minimum: "الكمية أقل من الحد الأدنى المذكور",
  unverified: "الحد الأدنى غير مؤكد",
};
