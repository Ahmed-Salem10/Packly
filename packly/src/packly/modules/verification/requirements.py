"""Verification rules held in code configuration (PD-2, PD-3, PD-5).

The required evidence is Packly platform verification, not legal
certification. The lists match the CHECKs written by M4; a test compares
them.
"""

from packly.modules.catalog.models import FactoryKind

DOCUMENT_TYPES: tuple[str, ...] = (
    "commercial_register",
    "tax_card",
    "industrial_license",
    "iso_certificate",
    "food_safety_certificate",
    "other",
)
COMMON_REQUIRED: tuple[str, ...] = ("commercial_register", "tax_card")
REQUIRED_BY_KIND: dict[FactoryKind, tuple[str, ...]] = {
    FactoryKind.factory: ("industrial_license",),
    FactoryKind.distributor: (),
}
OPTIONAL: tuple[str, ...] = ("iso_certificate", "food_safety_certificate", "other")

CHANGE_REASONS: tuple[str, ...] = (
    "document_unreadable",
    "document_expired",
    "name_mismatch",
    "wrong_document_type",
    "missing_page",
    "profile_incomplete",
    "other",
)
# A change request must flag something: a document, or one of these.
PROFILE_REASONS: frozenset[str] = frozenset({"name_mismatch", "profile_incomplete"})
REJECT_REASONS: tuple[str, ...] = (
    "not_a_manufacturer",
    "fraudulent_documents",
    "duplicate_account",
    "outside_service_area",
    "prohibited_activity",
    "other",
)
REVOKE_REASONS: tuple[str, ...] = (
    "licence_expired",
    "fraud",
    "quality_complaints",
    "owner_request",
    "other",
)
RE_REVIEW_REJECTED = "re_review_rejected"  # the T9 revocation reason
EVIDENCE_EXCEPTION = "evidence_exception"  # PD-22

# PD-3: locked while a request is open; on a verified factory a change opens
# a re-review (T7, PD-7). The organization name of a factory org too.
LOCKED_PROFILE_FIELDS: frozenset[str] = frozenset(
    {"name", "kind", "governorate", "address", "city"}
)
MAX_DOCUMENTS = 20


def required_for(kind: FactoryKind | str) -> tuple[str, ...]:
    return COMMON_REQUIRED + REQUIRED_BY_KIND[FactoryKind(kind)]
