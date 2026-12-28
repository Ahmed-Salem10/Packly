"""Code-owned email templates (Phase 3, Step 3.4).

Arabic, plain text only, no user-supplied HTML. A template receives only the values
in the message's ``context`` (captured at creation) and the recipient's
display name. ``transactional`` mail (security notices) ignores the user's
email preferences; every template respects hard-bounce suppression.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Template:
    kind: str
    category: str  # preference category (Step 3.5)
    transactional: bool
    context_keys: frozenset[str]
    render: Callable[[dict[str, Any], str], tuple[str, str]]  # -> subject, text


def _clean(value: object, limit: int = 150) -> str:
    """One line, bounded: context values can never inject headers or layout."""
    return " ".join(str(value).split())[:limit]


ROLES = {"owner": "مالك", "member": "عضو", "viewer": "مشاهد"}


def _invitation(context: dict[str, Any], name: str) -> tuple[str, str]:
    org = _clean(context["organization_name"])
    role = ROLES.get(str(context["role"]), _clean(context["role"], 20))
    return (
        f"دعوة للانضمام إلى {org} على Packly",
        (
            f"أهلًا {_clean(name)}،\n\n"
            f"وصلتك دعوة للانضمام إلى {org} على Packly بصلاحية: {role}.\n"
            "سجّل الدخول إلى Packly لقبول الدعوة أو رفضها.\n\n"
            "لو مش متوقع الدعوة دي، تجاهل الرسالة."
        ),
    )


def _ownership(context: dict[str, Any], name: str) -> tuple[str, str]:
    org = _clean(context["organization_name"])
    return (
        f"أصبحت مالك {org} على Packly",
        (
            f"أهلًا {_clean(name)}،\n\n"
            f"تم نقل ملكية {org} إليك على Packly.\n"
            "لو مش متوقع ده، تواصل مع مسؤولي منشأتك."
        ),
    )


# Phase 4, Step 4.5: the verification decision email. The outcome is a code
# from a fixed list; the organization name and every note are left out
# (requirements 8.5): the details are shown after sign-in.
VERIFICATION_OUTCOMES: dict[str, tuple[str, str]] = {
    "approved": (
        "تم توثيق مصنعك على Packly",
        "وثّق فريق Packly ملف مصنعك.",
    ),
    "changes_requested": (
        "طلب التوثيق على Packly محتاج تعديل",
        "راجع فريق Packly طلب التوثيق ومحتاج منك تعديلات.",
    ),
    "rejected": (
        "تم رفض طلب التوثيق على Packly",
        "راجع فريق Packly طلب التوثيق ولم يوافق عليه.",
    ),
    "revoked": (
        "تم سحب توثيق مصنعك على Packly",
        "سحب فريق Packly توثيق ملف مصنعك.",
    ),
    "override_granted": (
        "تم توثيق مصنعك على Packly",
        "وثّق فريق Packly ملف مصنعك.",
    ),
}


def _verification(context: dict[str, Any], name: str) -> tuple[str, str]:
    subject, line = VERIFICATION_OUTCOMES[str(context["outcome"])]
    return (
        subject,
        (
            f"أهلًا {_clean(name)}،\n\n"
            f"{line}\n"
            "سجّل الدخول إلى Packly لمعرفة التفاصيل.\n\n"
            "توثيق Packly مراجعة من المنصة، وليس شهادة قانونية."
        ),
    )


# Phase 5, Step 5.2: sourcing emails. The event is a code from this list and
# the only other value is the RFQ number: no names, notes or prices; the
# details are shown after sign-in.
SOURCING_EVENTS: dict[str, tuple[str, str]] = {
    "invited": (
        "طلب عرض سعر جديد على Packly",
        "دعا أحد المشترين مصنعك لتقديم عرض سعر على الطلب {rfq}.",
    ),
    "invitation_revoked": (
        "تم سحب دعوة لتقديم عرض سعر على Packly",
        "سحب المشتري دعوة تقديم عرض السعر على الطلب {rfq}.",
    ),
    "quotation_submitted": (
        "وصلك عرض سعر على Packly",
        "قدّم أحد المصانع عرض سعر على طلبك {rfq}.",
    ),
    "deadline_extended": (
        "تم تمديد موعد تقديم العروض على Packly",
        "مدّد المشتري آخر موعد لتقديم العروض على الطلب {rfq}.",
    ),
    "cancelled": (
        "تم إلغاء طلب عرض سعر على Packly",
        "ألغى المشتري الطلب {rfq}.",
    ),
    # Step 5.4 (PD5-52): sent once per invitation, at the order's confirmation.
    "not_selected": (
        "تم اختيار مصنع آخر لطلب على Packly",
        "اختار المشتري مصنعًا آخر للطلب {rfq}.",
    ),
    "deadline_reminder": (
        "قرب آخر موعد لتقديم عرض السعر على Packly",
        "باقي أقل من 24 ساعة على آخر موعد لتقديم العروض على الطلب {rfq}.",
    ),
}


# Phase 5, Step 5.3: order mail carries only the order number.
ORDER_EVENTS: dict[str, tuple[str, str]] = {
    "awarded": (
        "تم اختيار عرضك على Packly",
        "اختار المشتري عرضك. الأوردر {order} في انتظار تأكيدك.",
    ),
    # Step 5.4: the other party of each transition.
    "confirmed": (
        "تم تأكيد أوردر على Packly",
        "أكّد المصنع الأوردر {order}.",
    ),
    "declined": (
        "تم رفض أوردر على Packly",
        "رفض المصنع الأوردر {order}.",
    ),
    "started": (
        "بدأ تنفيذ أوردر على Packly",
        "بدأ المصنع تنفيذ الأوردر {order}.",
    ),
    "completed": (
        "اكتمل أوردر على Packly",
        "أكّد المشتري اكتمال الأوردر {order}.",
    ),
    "cancelled": (
        "تم إلغاء أوردر على Packly",
        "تم إلغاء الأوردر {order}.",
    ),
    "message": (
        "رسالة جديدة على أوردر في Packly",
        "وصلتك رسالة جديدة على الأوردر {order}.",
    ),
    "completion_requested": (
        "مطلوب تأكيد اكتمال أوردر على Packly",
        "طلب المصنع منك تأكيد اكتمال الأوردر {order}.",
    ),
}


def _order(context: dict[str, Any], name: str) -> tuple[str, str]:
    subject, line = ORDER_EVENTS[str(context["event"])]
    order = _clean(context["order_number"], 20)
    return (
        subject,
        (
            f"أهلًا {_clean(name)}،\n\n"
            f"{line.format(order=order)}\n"
            "سجّل الدخول إلى Packly لمعرفة التفاصيل."
        ),
    )


# Staff account controls and subscriptions: what happened and the end date.
# The written reason is shown after sign-in only.
ACCOUNT_EVENTS: dict[str, tuple[str, str]] = {
    "suspended": (
        "تم إيقاف حساب منشأتك على Packly",
        "أوقف فريق Packly حساب منشأتك. بياناتك محفوظة ولم يُحذف منها شيء.",
    ),
    "reactivated": (
        "رجع حساب منشأتك على Packly للعمل",
        "أعاد فريق Packly تشغيل حساب منشأتك.",
    ),
    "rfq_blocked": (
        "توقف وصول الطلبات الجديدة لمصنعك على Packly",
        "أوقف فريق Packly وصول الطلبات الجديدة لمصنعك. الأوردرات الحالية مستمرة.",
    ),
    "rfq_unblocked": (
        "رجع وصول الطلبات لمصنعك على Packly",
        "مصنعك يستقبل الطلبات الجديدة مرة أخرى.",
    ),
    "subscription_activated": (
        "تم تفعيل اشتراك مصنعك على Packly",
        "اشتراك مصنعك مفعّل حتى {ends_on}.",
    ),
    "subscription_ending": (
        "اشتراك مصنعك على Packly قرب ينتهي",
        "ينتهي اشتراك مصنعك يوم {ends_on}. جدّده حتى يستمر وصول الطلبات الجديدة.",
    ),
    "subscription_ended": (
        "انتهى اشتراك مصنعك على Packly",
        "انتهى اشتراك مصنعك يوم {ends_on}. الطلبات الجديدة متوقفة حتى التجديد.",
    ),
}


def _account(context: dict[str, Any], name: str) -> tuple[str, str]:
    subject, line = ACCOUNT_EVENTS[str(context["event"])]
    ends_on = _clean(context["ends_on"], 10)
    return (
        subject,
        (
            f"أهلًا {_clean(name)}،\n\n"
            f"{line.format(ends_on=ends_on)}\n"
            "سجّل الدخول إلى Packly لمعرفة التفاصيل."
        ),
    )


def _sourcing(context: dict[str, Any], name: str) -> tuple[str, str]:
    subject, line = SOURCING_EVENTS[str(context["event"])]
    rfq = _clean(context["rfq_number"], 20)
    return (
        subject,
        (
            f"أهلًا {_clean(name)}،\n\n"
            f"{line.format(rfq=rfq)}\n"
            "سجّل الدخول إلى Packly لمعرفة التفاصيل."
        ),
    )


TEMPLATES: dict[str, Template] = {
    t.kind: t
    for t in (
        Template(
            "invitation.received",
            "invitations",
            False,
            frozenset({"organization_name", "role"}),
            _invitation,
        ),
        Template(
            "ownership.received",
            "security",
            True,
            frozenset({"organization_name"}),
            _ownership,
        ),
        Template(
            "verification.updated",
            "verification",
            True,
            frozenset({"outcome"}),
            _verification,
        ),
        Template(
            "sourcing.updated",
            "sourcing",
            False,
            frozenset({"event", "rfq_number"}),
            _sourcing,
        ),
        Template(
            "order.updated",
            "orders",
            True,
            frozenset({"event", "order_number"}),
            _order,
        ),
        Template(
            "account.updated",
            "account",
            True,
            frozenset({"event", "ends_on"}),
            _account,
        ),
    )
}
