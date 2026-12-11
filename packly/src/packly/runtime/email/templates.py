"""Code-owned email templates (Phase 3, Step 3.4).

Plain text only, no user-supplied HTML. A template receives only the values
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


def _invitation(context: dict[str, Any], name: str) -> tuple[str, str]:
    org = _clean(context["organization_name"])
    role = _clean(context["role"], 20)
    return (
        f"Invitation to join {org} on Packly",
        (
            f"Hello {_clean(name)},\n\n"
            f"You have been invited to join {org} on Packly as a {role}.\n"
            "Sign in to Packly to accept or decline the invitation.\n\n"
            "If you did not expect this, you can ignore this email."
        ),
    )


def _ownership(context: dict[str, Any], name: str) -> tuple[str, str]:
    org = _clean(context["organization_name"])
    return (
        f"You are now the owner of {org} on Packly",
        (
            f"Hello {_clean(name)},\n\n"
            f"Ownership of {org} was transferred to you on Packly.\n"
            "If you did not expect this, contact your organization's administrators."
        ),
    )


# Phase 4, Step 4.5: the verification decision email. The outcome is a code
# from a fixed list; the organization name and every note are left out
# (requirements 8.5): the details are shown after sign-in.
VERIFICATION_OUTCOMES: dict[str, tuple[str, str]] = {
    "approved": (
        "Your factory is verified on Packly",
        "Packly has verified your factory profile.",
    ),
    "changes_requested": (
        "Action needed on your Packly verification",
        "Packly reviewed your verification request and needs changes.",
    ),
    "rejected": (
        "Your Packly verification request was declined",
        "Packly reviewed your verification request and declined it.",
    ),
    "revoked": (
        "Your Packly verification was withdrawn",
        "Packly has withdrawn the verification of your factory profile.",
    ),
    "override_granted": (
        "Your factory is verified on Packly",
        "Packly has verified your factory profile.",
    ),
}


def _verification(context: dict[str, Any], name: str) -> tuple[str, str]:
    subject, line = VERIFICATION_OUTCOMES[str(context["outcome"])]
    return (
        subject,
        (
            f"Hello {_clean(name)},\n\n"
            f"{line}\n"
            "Sign in to Packly to see the details.\n\n"
            "Packly verification is a platform check, not a legal certification."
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
    )
}
