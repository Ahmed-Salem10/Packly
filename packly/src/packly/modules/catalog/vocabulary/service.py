"""Vocabulary reads, resolution of codes and legacy text, staff management.

Resolution (PD-16): a value is found by its code, or by case- and
whitespace-insensitive equality with its Arabic or English label (``exact``),
or with one of its reviewed aliases (``alias``). There is no fuzzy matching:
anything else is unknown. Two candidates at the same level are ambiguous and
also unknown, so a result never depends on row order.
"""

import base64
import json
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import audit
from packly.core.errors import AppError, NotFound
from packly.modules.catalog.vocabulary.models import (
    READ_ONLY_LISTS,
    VOCABULARY_LISTS,
    LegacyMapping,
    LegacyValue,
    VocabularyValue,
)


def normalize(raw: str) -> str:
    return " ".join(raw.split()).casefold()


def unknown(list_name: str) -> AppError:
    return AppError(
        "vocabulary_unknown",
        f"Unknown value for {list_name}.",
        422,
        details={"list": list_name},
    )


def inactive(list_name: str, code: str) -> AppError:
    return AppError(
        "vocabulary_inactive",
        "This value is no longer offered; choose another one.",
        422,
        details={"list": list_name, "code": code},
    )


def mismatch() -> AppError:
    return AppError(
        "vocabulary_mismatch",
        "The product type does not belong to the selected packaging type.",
        422,
    )


async def values_of(session: AsyncSession, list_name: str) -> list[VocabularyValue]:
    return list(
        (
            await session.scalars(
                select(VocabularyValue)
                .where(VocabularyValue.list_name == list_name)
                .order_by(VocabularyValue.sort_order, VocabularyValue.code)
            )
        ).all()
    )


async def all_values(session: AsyncSession) -> list[VocabularyValue]:
    return list(
        (
            await session.scalars(
                select(VocabularyValue).order_by(
                    VocabularyValue.list_name,
                    VocabularyValue.sort_order,
                    VocabularyValue.code,
                )
            )
        ).all()
    )


def match_in(
    values: list[VocabularyValue], raw: str
) -> tuple[VocabularyValue | None, str]:
    """Return (value, "exact" | "alias") or (None, "unmatched")."""
    needle = normalize(raw)
    if not needle:
        return None, "unmatched"
    exact = [
        v
        for v in values
        if needle in {v.code, normalize(v.label_ar), normalize(v.label_en or "")}
    ]
    if len(exact) == 1:
        return exact[0], "exact"
    if exact:
        return None, "unmatched"
    alias = [v for v in values if needle in {normalize(a) for a in v.aliases}]
    if len(alias) == 1:
        return alias[0], "alias"
    return None, "unmatched"


async def resolve(
    session: AsyncSession,
    list_name: str,
    raw: str,
    *,
    current_id: uuid.UUID | None = None,
    parent_id: uuid.UUID | None = None,
) -> VocabularyValue:
    """Resolve a code (or mapped legacy text) for a write.

    An inactive value is refused unless it is the one already stored
    (``current_id``): existing entries keep a deactivated value.
    """
    value, _ = match_in(await values_of(session, list_name), raw)
    if value is None:
        raise unknown(list_name)
    if not value.active and value.id != current_id:
        raise inactive(list_name, value.code)
    if parent_id is not None and value.parent_id != parent_id:
        raise mismatch()
    return value


async def resolve_many(
    session: AsyncSession,
    list_name: str,
    raws: list[str],
    *,
    current_ids: set[uuid.UUID] | None = None,
) -> list[VocabularyValue]:
    values = await values_of(session, list_name)
    keep = current_ids or set()
    out: dict[uuid.UUID, VocabularyValue] = {}
    for raw in raws:
        value, _ = match_in(values, raw)
        if value is None:
            raise unknown(list_name)
        if not value.active and value.id not in keep:
            raise inactive(list_name, value.code)
        out.setdefault(value.id, value)
    return list(out.values())


# ───────────────────────── Staff management (PD-14) ─────────────────────────
def _check_list(list_name: str, *, write: bool) -> None:
    if list_name not in VOCABULARY_LISTS:
        raise NotFound("Vocabulary list")
    if write and list_name in READ_ONLY_LISTS:
        raise AppError(
            "vocabulary_read_only", "This list is maintained by migration only.", 409
        )


def _label_conflict(exc: IntegrityError) -> AppError:
    text = str(exc.orig)
    if "uq_vocabulary_values_list_code" in text:
        return AppError("vocabulary_code_taken", "This code already exists.", 409)
    if "uq_vocabulary_values_list_label_ar" in text:
        return AppError(
            "vocabulary_label_taken", "This Arabic label already exists.", 409
        )
    raise exc


async def create_value(
    session: AsyncSession,
    actor_id: uuid.UUID,
    list_name: str,
    *,
    code: str,
    label_ar: str,
    label_en: str | None,
    parent_code: str | None,
    sort_order: int,
    aliases: list[str],
) -> VocabularyValue:
    _check_list(list_name, write=True)
    parent_id = None
    if list_name == "product_type":
        if parent_code is None:
            raise AppError(
                "vocabulary_parent_required",
                "A product type needs its packaging type.",
                422,
            )
        parent = await session.scalar(
            select(VocabularyValue).where(
                VocabularyValue.list_name == "packaging_type",
                VocabularyValue.code == parent_code,
            )
        )
        if parent is None:
            raise unknown("packaging_type")
        parent_id = parent.id
    elif parent_code is not None:
        raise AppError(
            "vocabulary_parent_not_allowed", "Only product types have a parent.", 422
        )
    value = VocabularyValue(
        list_name=list_name,
        code=code,
        label_ar=label_ar,
        label_en=label_en,
        parent_id=parent_id,
        parent_list="packaging_type" if parent_id else None,
        aliases=aliases,
        sort_order=sort_order,
        updated_by=actor_id,
    )
    try:
        async with session.begin_nested():
            session.add(value)
            await session.flush()
    except IntegrityError as exc:
        raise _label_conflict(exc) from None
    audit.record(
        session,
        action="vocabulary.created",
        target_type="vocabulary_value",
        target_id=value.id,
        actor_user_id=actor_id,
        metadata={"list": list_name, "code": code},
    )
    return value


async def update_value(
    session: AsyncSession,
    actor_id: uuid.UUID,
    list_name: str,
    value_id: uuid.UUID,
    *,
    version: int,
    changes: dict,
) -> VocabularyValue:
    _check_list(list_name, write=True)
    value = await session.scalar(
        select(VocabularyValue)
        .where(VocabularyValue.id == value_id, VocabularyValue.list_name == list_name)
        .with_for_update()
    )
    if value is None:
        raise NotFound("Vocabulary value")
    if value.version != version:
        raise AppError(
            "version_mismatch", "This value was changed; reload and retry.", 409
        )
    fields = sorted(
        k for k, v in changes.items() if k != "active" and getattr(value, k) != v
    )
    toggled = "active" in changes and changes["active"] != value.active
    if not fields and not toggled:
        return value
    for key in fields:
        setattr(value, key, changes[key])
    if toggled:
        value.active = changes["active"]
    value.version += 1
    value.updated_by = actor_id
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError as exc:
        raise _label_conflict(exc) from None
    await session.refresh(value)
    base: dict[str, object] = {"list": list_name, "code": value.code}
    if fields:
        audit.record(
            session,
            action="vocabulary.updated",
            target_type="vocabulary_value",
            target_id=value.id,
            actor_user_id=actor_id,
            metadata={**base, "fields": fields},
        )
    if toggled:
        audit.record(
            session,
            action="vocabulary.reactivated"
            if value.active
            else "vocabulary.deactivated",
            target_type="vocabulary_value",
            target_id=value.id,
            actor_user_id=actor_id,
            metadata=base,
        )
    return value


# ───────────────────────── Legacy archive and mapping ─────────────────────
# (source_table, source_column) -> (vocabulary list, handler). Each handler
# applies a mapping to the source row; the catalog steps register theirs.
# (session, actor_id, archive row, value): the target's own locked, audited write.
LegacyHandler = Callable[
    [AsyncSession, uuid.UUID, LegacyValue, VocabularyValue], Awaitable[None]
]
LEGACY_TARGETS: dict[tuple[str, str], tuple[str, LegacyHandler]] = {}


def _cursor(row: LegacyValue) -> str:
    raw = json.dumps({"t": row.migrated_at.isoformat(), "i": str(row.id)})
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def _decode(after: str) -> tuple[datetime, uuid.UUID]:
    try:
        d = json.loads(base64.urlsafe_b64decode(after + "=" * (-len(after) % 4)))
        return datetime.fromisoformat(d["t"]), uuid.UUID(d["i"])
    except (ValueError, KeyError, TypeError):
        raise AppError("invalid_cursor", "Invalid pagination cursor", 400) from None


async def unmapped_page(
    session: AsyncSession, *, after: str | None, limit: int
) -> tuple[list[LegacyValue], str | None]:
    """Archive rows still unmatched and not mapped by hand, oldest first."""
    query = (
        select(LegacyValue)
        .outerjoin(LegacyMapping, LegacyMapping.archive_id == LegacyValue.id)
        .where(LegacyValue.result == "unmatched", LegacyMapping.archive_id.is_(None))
        .order_by(LegacyValue.migrated_at, LegacyValue.id)
    )
    if after:
        ts, id_ = _decode(after)
        query = query.where(
            or_(
                LegacyValue.migrated_at > ts,
                and_(LegacyValue.migrated_at == ts, LegacyValue.id > id_),
            )
        )
    rows = list((await session.scalars(query.limit(limit + 1))).all())
    items = rows[:limit]
    return items, (_cursor(items[-1]) if len(rows) > limit else None)


async def map_legacy(
    session: AsyncSession,
    actor_id: uuid.UUID,
    archive_id: uuid.UUID,
    value_id: uuid.UUID,
) -> LegacyValue:
    row = await session.get(LegacyValue, archive_id)
    if row is None or row.result != "unmatched":
        raise NotFound("Unmapped value")
    target = LEGACY_TARGETS.get((row.source_table, row.source_column))
    if target is None:
        raise NotFound("Unmapped value")
    list_name, handler = target
    # Serialize concurrent mappings of the same archive row.
    await session.execute(
        select(LegacyValue.id).where(LegacyValue.id == archive_id).with_for_update()
    )
    if await session.get(LegacyMapping, archive_id) is not None:
        raise AppError("legacy_already_mapped", "This value is already mapped.", 409)
    value = await session.scalar(
        select(VocabularyValue).where(
            VocabularyValue.id == value_id, VocabularyValue.list_name == list_name
        )
    )
    if value is None:
        raise unknown(list_name)
    if not value.active:
        raise inactive(list_name, value.code)
    await handler(session, actor_id, row, value)
    session.add(
        LegacyMapping(archive_id=archive_id, value_id=value.id, mapped_by=actor_id)
    )
    audit.record(
        session,
        action="vocabulary.legacy_mapped",
        target_type="legacy_value",
        target_id=archive_id,
        actor_user_id=actor_id,
        metadata={"source_column": row.source_column, "list": list_name},
    )
    await session.flush()
    return row
