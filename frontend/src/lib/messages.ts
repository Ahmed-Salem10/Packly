import { ApiError, SessionError } from "../api/http";

/** User-facing Arabic messages. Never shows server text, ids or codes. */
const SERVICE_UNAVAILABLE = "الخدمة غير متاحة مؤقتاً. حاول مرة أخرى بعد قليل.";
const UNEXPECTED = "حدث خطأ غير متوقع. حاول مرة أخرى، وإن تكرر فتواصل مع الدعم.";

const BY_CODE: Record<string, string | undefined> = {
  unauthorized: "الكود غير صحيح أو انتهت صلاحيته. تأكد منه أو اطلب كوداً جديداً.",
  rate_limited: "محاولات كثيرة في وقت قصير. انتظر قليلاً ثم حاول مرة أخرى.",
  otp_unavailable: "تسجيل الدخول غير متاح مؤقتاً. حاول مرة أخرى بعد دقائق.",
  email_unavailable: "تعذر إرسال الكود الآن. حاول مرة أخرى بعد دقائق.",
  service_unavailable: SERVICE_UNAVAILABLE,
  email_not_verified: "لا يمكن تسجيل الدخول بهذا الحساب لأن بريده الإلكتروني غير موثق.",
  csrf_rejected: "تعذر إتمام الطلب من هذه الصفحة. أعد تحميل الصفحة ثم حاول مرة أخرى.",
  conflict: "هذا البريد الإلكتروني أو رقم الهاتف مسجل بالفعل. سجّل الدخول بدلاً من إنشاء حساب.",
  validation_error: "راجع البيانات المدخلة.",
  not_found: "هذه المنشأة غير موجودة، أو لم تعد عضواً فيها.",
  forbidden: "صلاحيتك في هذه المنشأة لا تسمح بهذا الإجراء.",
  internal_error: UNEXPECTED,
  // Member management (Step 2.5, design 13.2)
  last_owner: "يجب أن يبقى للمنشأة مالك واحد على الأقل. عيّن مالكاً آخر أولاً.",
  already_owner: "هذا العضو مالك بالفعل.",
  member_not_found: "لم يعد هذا الشخص عضواً في المنشأة.",
  self_transfer: "لا يمكنك نقل الملكية إلى نفسك.",
  // Invitations (Step 2.6, design 3)
  already_member: "صاحب هذا البريد عضو في المنشأة بالفعل.",
  invitation_pending: "توجد دعوة معلقة لهذا البريد بالفعل.",
  pending_invitation_limit: "لدى المنشأة 100 دعوة معلقة، وهو الحد الأقصى. ألغِ بعضها أولاً.",
  invitation_not_found: "هذه الدعوة لم تعد متاحة: ربما أُلغيت أو انتهت صلاحيتها أو تم الرد عليها.",
  // Platform runtime (Phase 3, Step 3.0)
  payload_too_large: "حجم البيانات المرسلة أكبر من المسموح. قلّل حجمها ثم حاول مرة أخرى.",
  // Notifications (Phase 3, Step 3.5)
  notification_not_found: "هذا الإشعار لم يعد متاحاً.",
  // Long-running operations and quotas (Phase 3, Steps 3.6 and 3.7)
  operation_not_found: "هذه العملية غير موجودة أو لم تعد متاحة لك.",
  operation_not_cancellable: "لا يمكن إلغاء هذه العملية الآن: ربما اكتملت أو أُلغيت بالفعل.",
  quota_exceeded: "وصلت منشأتك إلى الحد المسموح لهذا النوع من العمليات. حاول لاحقاً.",
};

export const SIGNED_OUT_MESSAGE = "انتهت الجلسة. سجّل الدخول مرة أخرى للمتابعة.";
export const OFFLINE_MESSAGE = "تعذر الاتصال بالخادم. تحقق من الاتصال ثم حاول مرة أخرى.";

/** The Arabic message for a known error code, if any (operation failures). */
export function messageForCode(code: string): string | undefined {
  return BY_CODE[code];
}

export function messageFor(error: unknown): string {
  if (error instanceof SessionError) {
    return error.result.kind === "signed_out" ? SIGNED_OUT_MESSAGE : SERVICE_UNAVAILABLE;
  }
  if (error instanceof ApiError) {
    if (error.code === "rate_limited" && error.retryAfter) {
      return `محاولات كثيرة في وقت قصير. حاول مرة أخرى بعد ${formatSeconds(error.retryAfter)}.`;
    }
    const known = BY_CODE[error.code];
    if (known) return known;
    if (error.status >= 500) return SERVICE_UNAVAILABLE;
    return UNEXPECTED;
  }
  if (error instanceof TypeError) return OFFLINE_MESSAGE; // fetch network failure
  return UNEXPECTED;
}

export function formatSeconds(seconds: number): string {
  if (seconds < 60) return seconds === 1 ? "ثانية واحدة" : `${seconds} ثانية`;
  if (seconds <= 3600) {
    const minutes = Math.ceil(seconds / 60);
    return minutes === 1 ? "دقيقة واحدة" : `${minutes} دقيقة`;
  }
  const hours = Math.ceil(seconds / 3600);
  if (hours === 2) return "ساعتين";
  return hours <= 10 ? `${hours} ساعات` : `${hours} ساعة`;
}

/** 429 on organization creation: the per-user limit (5 per hour, 20 per day). */
export function organizationLimitMessage(error: unknown): string | null {
  if (!(error instanceof ApiError) || error.code !== "rate_limited") return null;
  const wait = error.retryAfter ? ` حاول مرة أخرى بعد ${formatSeconds(error.retryAfter)}.` : "";
  return `وصلت إلى الحد المسموح لإنشاء المنشآت (5 في الساعة و20 في اليوم).${wait}`;
}

/** 429 on invitation creation: the per-organization limit (30 per hour). */
export function invitationLimitMessage(error: unknown): string | null {
  if (!(error instanceof ApiError) || error.code !== "rate_limited") return null;
  const wait = error.retryAfter ? ` حاول مرة أخرى بعد ${formatSeconds(error.retryAfter)}.` : "";
  return `وصلت المنشأة إلى الحد المسموح للدعوات (30 دعوة في الساعة).${wait}`;
}
