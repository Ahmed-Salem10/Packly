"""Capabilities with coded values (Phase 4, Step 4.2; requirements R-CAP).

The factory routes and the staff routes write through the same functions
here (technical design 1: one set of rules per table):

- values are vocabulary codes (or, on the staff routes, a mapped legacy
  text, PD-16): unknown → 422 ``vocabulary_unknown``; inactive for a new
  selection → 422 ``vocabulary_inactive`` (a value already stored may stay);
  a product type outside its packaging type → 422 ``vocabulary_mismatch``;
- lead time is stored normalised in days (``lead_days``), with the unit the
  factory entered (a week is 7 days, PD-12);
- ``content_updated_at`` moves whenever the described content changes;
- ``needs_mapping`` stays true while legacy text of the row is unresolved.

Every write runs after the organization lock and the factory row lock
(technical design 4.5 and 5.2), so the per-factory count limit (PD-15) is
checked under the factory lock and cannot be exceeded by concurrent
creates.
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, exists, func, select
from sqlalchemy import true as sa_true
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import audit
from packly.core.config import get_settings
from packly.core.errors import AppError, NotFound
from packly.modules.catalog.models import Capability, CapabilityValue
from packly.modules.catalog.units import DAYS_PER_UNIT, LeadTimeUnit
from packly.modules.catalog.vocabulary import service as vocabulary
from packly.modules.catalog.vocabulary.models import (
    LegacyMapping,
    LegacyValue,
    VocabularyValue,
)

# API field -> vocabulary list of the join rows.
VALUE_FIELDS: dict[str, str] = {
    "materials": "material",
    "printing_methods": "printing_method",
    "finishes": "finish",
}
CONTENT_FIELDS: frozenset[str] = frozenset(
    {
        "offering",
        "packaging_type",
        "product_type",
        "summary",
        "moq",
        "moq_unit",
        "lead_days",
        "lead_time_unit",
        "size_min_mm",
        "size_max_mm",
        *VALUE_FIELDS,
    }
)


def limit_reached() -> AppError:
    return AppError(
        "capability_limit_reached",
        "This factory has reached the maximum number of products.",
        409,
    )


def version_mismatch() -> AppError:
    return AppError(
        "version_mismatch", "This product was changed; reload and retry.", 409
    )


def size_order() -> AppError:
    return AppError(
        "invalid_size_range",
        "The minimum size cannot be larger than the maximum size.",
        422,
    )


def lead_days(value: int, unit: str) -> int:
    return value * DAYS_PER_UNIT[LeadTimeUnit(unit)]


def lead_time(capability: Capability) -> int:
    """The lead time in the unit it was entered in (a CHECK keeps weeks whole)."""
    return (
        capability.lead_days // DAYS_PER_UNIT[LeadTimeUnit(capability.lead_time_unit)]
    )


async def resolve_kind(
    session: AsyncSession,
    *,
    packaging_type: str,
    product_type: str | None,
    current: Capability | None,
) -> tuple[VocabularyValue, VocabularyValue | None]:
    """Coded packaging type plus an optional product type of it."""
    packaging = await vocabulary.resolve(
        session,
        "packaging_type",
        packaging_type,
        current_id=current.packaging_type_id if current else None,
    )
    if product_type is None:
        return packaging, None
    product = await vocabulary.resolve(
        session,
        "product_type",
        product_type,
        current_id=current.product_type_id if current else None,
        parent_id=packaging.id,
    )
    return packaging, product


async def resolve_legacy_kind(
    session: AsyncSession, raw: str, *, current: Capability | None
) -> tuple[VocabularyValue, VocabularyValue | None]:
    """The staff ``product_type`` field (PD-16): a packaging-type or a
    product-type code or mapped text, the same rule as migration M2."""
    candidates = await vocabulary.values_of(
        session, "packaging_type"
    ) + await vocabulary.values_of(session, "product_type")
    value, _ = vocabulary.match_in(candidates, raw)
    if value is None:
        raise vocabulary.unknown("product_type")
    keep = {current.packaging_type_id, current.product_type_id} if current else set()
    if not value.active and value.id not in keep:
        raise vocabulary.inactive(value.list_name, value.code)
    if value.list_name == "packaging_type":
        return value, None
    packaging = await session.get(VocabularyValue, value.parent_id)
    assert packaging is not None  # the parent FK guarantees it
    return packaging, value


async def resolve_values(
    session: AsyncSession,
    field: str,
    raws: list[str],
    *,
    current: Capability | None,
) -> list[VocabularyValue]:
    list_name = VALUE_FIELDS[field]
    keep = {v.id for v in current.values_in(list_name)} if current else set()
    return await vocabulary.resolve_many(session, list_name, raws, current_ids=keep)


async def set_values(
    session: AsyncSession,
    capability_id: uuid.UUID,
    list_name: str,
    values: list[VocabularyValue],
) -> None:
    await session.execute(
        delete(CapabilityValue).where(
            CapabilityValue.capability_id == capability_id,
            CapabilityValue.list_name == list_name,
        )
    )
    for value in values:
        session.add(
            CapabilityValue(
                capability_id=capability_id, value_id=value.id, list_name=list_name
            )
        )


async def unresolved_legacy(
    session: AsyncSession,
    capability: Capability,
    *,
    resolving: uuid.UUID | None = None,
) -> bool:
    """True while the row still has legacy text waiting for staff mapping.

    ``resolving`` is an archive row being mapped in this transaction (its
    mapping row is written after the source row).
    """
    if capability.packaging_type_id is None:
        return True
    return bool(
        await session.scalar(
            select(
                exists().where(
                    LegacyValue.source_table == "capabilities",
                    LegacyValue.row_id == capability.id,
                    LegacyValue.source_column.in_(("materials", "printing")),
                    LegacyValue.result == "unmatched",
                    ~exists().where(LegacyMapping.archive_id == LegacyValue.id),
                    LegacyValue.id != resolving if resolving is not None else sa_true(),
                )
            )
        )
    )


async def count_for_factory(session: AsyncSession, factory_id: uuid.UUID) -> int:
    return int(
        await session.scalar(
            select(func.count())
            .select_from(Capability)
            .where(Capability.factory_id == factory_id)
        )
        or 0
    )


async def ensure_below_limit(session: AsyncSession, factory_id: uuid.UUID) -> None:
    """Call only while holding the factory row lock (PD-15)."""
    if await count_for_factory(session, factory_id) >= (
        get_settings().factory_max_capabilities
    ):
        raise limit_reached()


async def lock_capability(
    session: AsyncSession, capability_id: uuid.UUID, factory_id: uuid.UUID
) -> Capability:
    """The capability row, locked, only if it belongs to ``factory_id``."""
    capability = await session.scalar(
        select(Capability)
        .where(Capability.id == capability_id, Capability.factory_id == factory_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if capability is None:
        raise NotFound("Capability")
    return capability


async def write(
    session: AsyncSession,
    *,
    factory_id: uuid.UUID,
    capability: Capability | None,
    actor_id: uuid.UUID,
    resolved: dict,
) -> tuple[Capability, list[str]]:
    """Create (``capability`` None) or update with already-resolved values.

    ``resolved`` holds model attributes (``packaging_type_id``, ``moq`` ...)
    and the join lists by vocabulary list name. Returns the row and the
    changed API field names (empty: nothing to write).
    """
    joins = {name: resolved.pop(name) for name in list(resolved) if name in _LISTS}
    if capability is None:
        capability = Capability(
            factory_id=factory_id, updated_by=actor_id, needs_mapping=False, **resolved
        )
        session.add(capability)
        await session.flush()
        for list_name, values in joins.items():
            await set_values(session, capability.id, list_name, values)
        await session.flush()
        await session.refresh(capability)
        return capability, sorted(_api_names(set(resolved) | set(joins)))

    changed = {k for k, v in resolved.items() if getattr(capability, k) != v}
    for list_name, values in joins.items():
        before = {v.id for v in capability.values_in(list_name)}
        if before != {v.id for v in values}:
            changed.add(list_name)
    if not changed:
        return capability, []
    for key in changed & set(resolved):
        setattr(capability, key, resolved[key])
    for list_name in changed & set(joins):
        await set_values(session, capability.id, list_name, joins[list_name])
    names = _api_names(changed)
    capability.version += 1
    capability.updated_by = actor_id
    if names & CONTENT_FIELDS:
        capability.content_updated_at = datetime.now(UTC)
    await session.flush()
    capability.needs_mapping = await unresolved_legacy(session, capability)
    await session.flush()
    await session.refresh(capability)
    return capability, sorted(names)


_LISTS = frozenset(VALUE_FIELDS.values())
_ATTR_TO_API = {
    "packaging_type_id": "packaging_type",
    "product_type_id": "product_type",
    **{v: k for k, v in VALUE_FIELDS.items()},
}


def _api_names(attrs: set[str]) -> set[str]:
    return {_ATTR_TO_API.get(a, a) for a in attrs}


def record(
    session: AsyncSession,
    action: str,
    capability_id: uuid.UUID,
    actor_id: uuid.UUID,
    org_id: uuid.UUID | None,
    *,
    source: str,
    fields: list[str] | None = None,
) -> None:
    metadata: dict[str, object] = {"source": source}
    if action == "capability.updated":
        metadata["fields"] = fields or []
    audit.record(
        session,
        action=action,  # type: ignore[arg-type]
        target_type="capability",
        target_id=capability_id,
        actor_user_id=actor_id,
        organization_id=org_id,
        metadata=metadata,
    )
