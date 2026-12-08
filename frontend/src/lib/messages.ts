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
  // Phase 4: concurrency and retries
  version_mismatch: "تغيرت هذه البيانات من جلسة أخرى. أعدنا تحميلها؛ راجعها ثم احفظ مرة أخرى.",
  idempotency_key_required: UNEXPECTED,
  idempotency_key_reuse: UNEXPECTED,
  idempotency_in_progress: "طلبك السابق ما زال قيد التنفيذ. انتظر لحظة ثم أعد التحميل.",
  invalid_cursor: "انتهت صلاحية الصفحة الحالية من القائمة. أعد تحميل القائمة.",
  invalid_org_type: "هذا الإجراء متاح للمصانع فقط.",
  // Phase 4: factory profile and capabilities
  factory_profile_missing: "أكمل البيانات الأساسية للمصنع أولاً.",
  factory_link_changed: "تغير ارتباط هذه المنشأة بملف المصنع. أعد تحميل الصفحة.",
  phone_in_use: "رقم الواتساب هذا مستخدم لمصنع آخر.",
  capability_limit_reached: "وصلت إلى الحد الأقصى لعدد المنتجات والخدمات. احذف بعضها أولاً.",
  invalid_size_range: "الحد الأدنى للمقاس يجب ألا يزيد على الحد الأقصى.",
  invalid_lead_time: "مدة التنفيذ غير صحيحة.",
  packaging_type_required: "اختر نوع التغليف.",
  // Phase 4: controlled vocabulary
  vocabulary_unknown: "إحدى القيم المختارة غير معروفة. أعد تحميل الصفحة واختر من القائمة.",
  vocabulary_inactive: "إحدى القيم المختارة لم تعد متاحة. اختر قيمة أخرى.",
  vocabulary_mismatch: "نوع المنتج المختار لا يتبع نوع التغليف المختار.",
  vocabulary_code_taken: "هذا الرمز مستخدم بالفعل في القائمة.",
  vocabulary_label_taken: "هذا الاسم العربي مستخدم بالفعل في القائمة.",
  vocabulary_parent_required: "اختر نوع التغليف الذي يتبعه نوع المنتج.",
  vocabulary_parent_not_allowed: "هذه القائمة لا تقبل قيمة أصل.",
  vocabulary_read_only: "هذه القائمة ثابتة ولا يمكن تعديلها من التطبيق.",
  legacy_already_mapped: "تم ربط هذه القيمة القديمة بالفعل.",
  legacy_already_resolved: "تمت معالجة هذه القيمة القديمة بالفعل.",
  legacy_row_missing: "السجل الأصلي لهذه القيمة لم يعد موجوداً.",
  // Phase 4: files and scanning
  scanner_unavailable: "فحص الملفات غير متاح مؤقتاً، فلم يُحفظ الملف. حاول مرة أخرى بعد قليل.",
  file_rejected_malware: "رُفض الملف لأن الفحص الأمني اكتشف فيه محتوى ضاراً.",
  file_not_found: "هذا الملف غير موجود أو حُذف.",
  file_not_scanned: "لم يكتمل فحص هذا الملف بعد.",
  file_purpose_mismatch: "هذا الملف لا يصلح لهذا الاستخدام. ارفعه من القسم المخصص له.",
  file_in_use: "لا يمكن حذف هذا الملف لأنه مرفق بطلب توثيق.",
  gallery_limit_reached: "وصل معرض الصور إلى الحد الأقصى لعدد الصور.",
  file_name_invalid: "اسم الملف غير صالح. أعد تسميته ثم ارفعه مرة أخرى.",
  file_type_not_allowed: "نوع الملف غير مسموح. المسموح: PDF أو صور PNG وJPEG.",
  file_type_mismatch: "محتوى الملف لا يطابق امتداده.",
  file_content_rejected: "رُفض ملف PDF لأنه يحتوي على محتوى نشط (نصوص برمجية).",
  file_empty: "الملف فارغ.",
  storage_quota_exceeded: "امتلأت المساحة المخصصة لملفات منشأتك. احذف ملفات غير مستخدمة أولاً.",
  // Phase 4: verification
  verification_already_open: "يوجد طلب توثيق مفتوح بالفعل.",
  verification_cooldown: "لا يمكن إرسال طلب جديد الآن. حاول لاحقاً.",
  verification_document_needs_replacement: "استبدل المستندات المطلوب تعديلها قبل الإرسال.",
  verification_documents_missing: "ارفع كل المستندات المطلوبة قبل الإرسال.",
  verification_documents_not_accepted: "يجب قبول كل المستندات المرفقة قبل الموافقة.",
  verification_exception_note_required: "اكتب ملاحظة داخلية تشرح سبب الاستثناء.",
  verification_explanation_required: "اكتب توضيحاً عند اختيار سبب «أخرى».",
  verification_field_locked: "لا يمكن تعديل هذا الحقل أثناء مراجعة طلب التوثيق.",
  verification_flag_required: "حدد مستنداً واحداً على الأقل يحتاج تعديلاً، أو اختر سبباً يخص الملف.",
  verification_owner_required: "تعديل هذا الحقل في مصنع موثق متاح للمالك فقط، لأنه يفتح مراجعة جديدة.",
  verification_profile_incomplete: "أكمل العناصر المطلوبة في ملف المصنع قبل الإرسال.",
  verification_state_changed: "تغيرت حالة التوثيق. أعدنا تحميل البيانات.",
  verification_workflow_required: "توثيق المصانع يتم من خلال قائمة مراجعة التوثيق.",
  conflict_of_interest: "لا يمكنك اتخاذ قرار في توثيق منشأة أنت أو كنت عضواً فيها.",
};

/** Every error code the Phase 4 API can return (kept in step with the server). */
export const PHASE_4_CODES = [
  "version_mismatch",
  "idempotency_in_progress",
  "invalid_cursor",
  "invalid_org_type",
  "factory_profile_missing",
  "factory_link_changed",
  "phone_in_use",
  "capability_limit_reached",
  "invalid_size_range",
  "invalid_lead_time",
  "packaging_type_required",
  "vocabulary_unknown",
  "vocabulary_inactive",
  "vocabulary_mismatch",
  "vocabulary_code_taken",
  "vocabulary_label_taken",
  "vocabulary_parent_required",
  "vocabulary_parent_not_allowed",
  "vocabulary_read_only",
  "legacy_already_mapped",
  "legacy_already_resolved",
  "legacy_row_missing",
  "scanner_unavailable",
  "file_rejected_malware",
  "file_not_found",
  "file_not_scanned",
  "file_purpose_mismatch",
  "file_in_use",
  "gallery_limit_reached",
  "file_name_invalid",
  "file_type_not_allowed",
  "file_type_mismatch",
  "file_content_rejected",
  "file_empty",
  "storage_quota_exceeded",
  "verification_already_open",
  "verification_cooldown",
  "verification_document_needs_replacement",
  "verification_documents_missing",
  "verification_documents_not_accepted",
  "verification_exception_note_required",
  "verification_explanation_required",
  "verification_field_locked",
  "verification_flag_required",
  "verification_owner_required",
  "verification_profile_incomplete",
  "verification_state_changed",
  "verification_workflow_required",
  "conflict_of_interest",
] as const;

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
