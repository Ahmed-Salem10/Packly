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
    )
}
