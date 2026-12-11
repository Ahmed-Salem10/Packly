import type { BadgeTone } from "../../components/ui";

/** Display state (requirements 8.2), derived on the server. */
export const STATE_LABEL: Record<string, { text: string; tone: BadgeTone; description: string }> = {
  unverified: {
    text: "غير موثق",
    tone: "neutral",
    description: "لم يُرسل طلب توثيق بعد. أكمل ملف المصنع وارفع المستندات المطلوبة ثم أرسل الطلب.",
  },
  under_review: {
    text: "قيد المراجعة",
    tone: "primary",
    description: "يراجع فريق Packly طلبك. ستصلك رسالة عند اتخاذ القرار.",
  },
  verified: {
    text: "موثق",
    tone: "success",
    description: "تحقق فريق Packly من بيانات المصنع ومستنداته.",
  },
  verified_re_review: {
    text: "موثق — قيد إعادة المراجعة",
    tone: "success",
    description: "تبقى الشارة ظاهرة أثناء مراجعة التعديلات الأخيرة على بيانات المصنع.",
  },
  action_needed: {
    text: "مطلوب تعديل",
    tone: "warning",
    description: "طلب فريق Packly تعديلات. راجع الأسباب، واستبدل المستندات المطلوبة، ثم أرسل طلباً جديداً.",
  },
  rejected: {
    text: "مرفوض",
    tone: "error",
    description: "رُفض طلب التوثيق الأخير. راجع الأسباب أدناه.",
  },
  revoked: {
    text: "أُلغي التوثيق",
    tone: "error",
    description: "ألغى فريق Packly توثيق المصنع. يمكنك إرسال طلب جديد.",
  },
};

export const REQUEST_STATUS_LABEL: Record<string, string> = {
  submitted: "قيد المراجعة",
  approved: "تمت الموافقة",
  changes_requested: "مطلوب تعديل",
  rejected: "مرفوض",
  withdrawn: "مسحوب",
};

export const REQUEST_KIND_LABEL: Record<string, string> = {
  review: "مراجعة",
  re_review: "إعادة مراجعة",
};

export const GRANT_KIND_LABEL: Record<string, string> = {
  review: "بعد مراجعة المستندات",
  override: "استثناء من فريق Packly",
  migrated: "توثيق سابق (قبل نظام المراجعة)",
};

export const DOCUMENT_LABEL: Record<string, string> = {
  commercial_register: "السجل التجاري",
  tax_card: "البطاقة الضريبية",
  industrial_license: "الرخصة الصناعية",
  iso_certificate: "شهادة ISO",
  food_safety_certificate: "شهادة سلامة الغذاء",
  other: "مستند آخر",
};

export const DOCUMENT_STATUS_LABEL: Record<string, { text: string; tone: BadgeTone }> = {
  pending: { text: "بانتظار المراجعة", tone: "neutral" },
  accepted: { text: "مقبول", tone: "success" },
  needs_changes: { text: "يحتاج استبدال", tone: "warning" },
};

/** Every reason code: changes requested, rejection, revocation, document review. */
export const REASON_LABEL: Record<string, string> = {
  document_unreadable: "مستند غير مقروء",
  document_expired: "مستند منتهي الصلاحية",
  name_mismatch: "الاسم لا يطابق المستندات",
  wrong_document_type: "نوع المستند غير صحيح",
  missing_page: "صفحة ناقصة",
  profile_incomplete: "ملف المصنع غير مكتمل",
  not_a_manufacturer: "النشاط ليس تصنيعاً أو توريداً للتغليف",
  fraudulent_documents: "مستندات غير صحيحة",
  duplicate_account: "حساب مكرر",
  outside_service_area: "خارج نطاق الخدمة",
  prohibited_activity: "نشاط غير مسموح",
  licence_expired: "انتهاء صلاحية الترخيص",
  fraud: "احتيال",
  quality_complaints: "شكاوى متكررة من الجودة",
  owner_request: "بطلب من مالك المنشأة",
  re_review_rejected: "رُفضت إعادة المراجعة",
  evidence_exception: "استثناء من المستندات",
  other: "أخرى",
};

export const CHANGE_REASONS = [
  "document_unreadable",
  "document_expired",
  "name_mismatch",
  "wrong_document_type",
  "missing_page",
  "profile_incomplete",
  "other",
] as const;
export const REJECT_REASONS = [
  "not_a_manufacturer",
  "fraudulent_documents",
  "duplicate_account",
  "outside_service_area",
  "prohibited_activity",
  "other",
] as const;
export const REVOKE_REASONS = ["licence_expired", "fraud", "quality_complaints", "owner_request", "other"] as const;
export const DOCUMENT_REASONS = [
  "document_unreadable",
  "document_expired",
  "name_mismatch",
  "wrong_document_type",
  "missing_page",
  "other",
] as const;

export const reasonLabel = (code: string) => REASON_LABEL[code] ?? code;
