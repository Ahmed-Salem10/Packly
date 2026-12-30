"""Phase 6A.5: factory suggestions for an open RFQ (read-only).

Decisions: A-9 in ``docs/phase-6/phase-6a-decisions.md`` (D2, D3, E1, E3,
E5, E6′, E7, E11, O-3a, T-LIFE L6 option (a)); plan v2 sections 3.4 and 3.5
and the G-Design review section 1.

**Admission** (plan v2 3.5; the flag and ``BuyerMember`` run first, in the
route):

1. a slot of this process (E5: at most ``SLOT_LIMIT`` in flight, no global
   lease). A full process refuses at once with 503
   ``suggestions_unavailable`` and ``Retry-After: 2`` (E7), without queueing
   and before the quota, so a busy refusal never uses quota. Taking a slot is
   synchronous (no ``await``), so it is race-free in the event loop;
2. the quota ``factory_suggestions`` (E3), Redis, fail closed;
3. the snapshot transaction; the slot is released in ``finally``, also when
   the request is cancelled (T-LIFE L6).

**Snapshot** (E6′, E11; G-Design 1.2): the dependencies ran two reads in an
autobegun READ COMMITTED transaction. The guard proves that transaction holds
no pending ORM change and no transaction id (PostgreSQL assigns one at the
first write); then it is rolled back and a new one starts with
``SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY`` as its first
statement (PostgreSQL refuses it after a query, SQLSTATE 25001, so it cannot
silently not apply) and ``SET LOCAL statement_timeout``. Both are
transaction-scoped: the pooled connection returns at its defaults. The RFQ
read, the matcher and the directory entries all see that one snapshot.

**Cancellation** (T-LIFE L6, A-9.11): a cancelled request releases its slot
and its pool connection at once; the server-side statement can run on until
the 2000 ms statement timeout ends it. That residual is accepted and bounded;
``tests/phase6/test_suggestions_lifecycle.py`` proves the bound.

The response carries the directory's public entry and per-item statuses only
(D2); nothing identifies the chosen capability.
"""

import time
import uuid
from collections import defaultdict
from collections.abc import Sequence
from typing import Final

import structlog
from sqlalchemy import exc as sa_exc
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import user_limits
from packly.core.db_errors import is_db_unavailable, service_unavailable, sqlstate
from packly.core.errors import AppError
from packly.core.protection import require_quota
from packly.modules.catalog.models import Capability, Factory, FactoryValue
from packly.modules.identity.models import Organizations
from packly.modules.sourcing import clock, rfq_service
from packly.modules.sourcing.deps import SideContext
from packly.modules.sourcing.directory_service import _value
from packly.modules.sourcing.matching import adapter, query
from packly.modules.sourcing.matching.rules import FactoryEvaluation
from packly.modules.sourcing.models import Rfq, RfqItem
from packly.modules.sourcing.schemas import (
    DirectoryCapability,
    DirectoryCoverage,
    DirectoryEntry,
    Suggestion,
    SuggestionItem,
    SuggestionPage,
    SuggestionSummary,
)

log = structlog.get_logger("packly.factory_suggestions")

# E5 (A-9.6): in-flight suggestion requests per process. Revisit trigger
# (O-3a): W·L > 10% of max_connections, or WEB_CONCURRENCY > 4.
SLOT_LIMIT: Final = 2
# E6′/E7 (A-9.7, A-9.8).
STATEMENT_TIMEOUT_MS: Final = 2000
RETRY_AFTER_SECONDS: Final = 2
QUERY_CANCELED: Final = "57014"
# E3 (A-9.5): starting value, not measured.
QUOTA_ACTION: Final = "factory_suggestions"
QUOTA: Final = (user_limits.Window("hour", 60, 3600),)
# The route's limit bounds (plan v2 3.1: limit=1..30).
MAX_LIMIT: Final = 30


class Slots:
    """At most ``limit`` requests in flight in this process. ``try_take``
    and ``release`` never await, so they cannot interleave in one event
    loop: of L + 1 simultaneous requests exactly L are admitted."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.in_use = 0

    def try_take(self) -> bool:
        if self.in_use >= self.limit:
            return False
        self.in_use += 1
        return True

    def release(self) -> None:
        if self.in_use <= 0:
            raise RuntimeError("factory suggestions: slot released twice")
        self.in_use -= 1


SLOTS = Slots(SLOT_LIMIT)


def suggestions_unavailable() -> AppError:
    """E7: no free slot, or the statement timeout."""
    return AppError(
        "suggestions_unavailable",
        "Suggestions are temporarily unavailable. Try again shortly.",
        503,
        headers={"Retry-After": str(RETRY_AFTER_SECONDS)},
    )


class SnapshotGuardError(RuntimeError):
    """E11: the request transaction is not provably write-free; rolling it
    back would discard a write, so the request fails instead."""


async def begin_snapshot(db: AsyncSession) -> None:
    """E11, then E6′ (G-Design 1.2, statements 4 to 8)."""
    if db.new or db.dirty or db.deleted:
        raise SnapshotGuardError("pending ORM changes before the snapshot")
    xid = await db.scalar(text("SELECT pg_current_xact_id_if_assigned()"))
    if xid is not None:
        raise SnapshotGuardError("the request transaction wrote before the snapshot")
    await db.rollback()
    await db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
    await db.execute(text(f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT_MS}ms'"))


async def suggest(
    db: AsyncSession, ctx: SideContext, rfq_id: uuid.UUID, *, limit: int
) -> SuggestionPage:
    if not SLOTS.try_take():
        log.info(
            "factory_suggestions",
            outcome="busy",
            organization_id=str(ctx.org_id),
            rfq_id=str(rfq_id),
        )
        raise suggestions_unavailable()
    started = time.perf_counter()
    outcome = "cancelled"  # replaced on every path that returns or raises
    returned: int | None = None
    try:
        try:
            await require_quota(QUOTA_ACTION, ctx.user_id, QUOTA)
            page = await _compute(db, ctx, rfq_id, limit)
        except AppError as error:
            outcome = error.code
            raise
        except Exception as error:
            if isinstance(error, sa_exc.DBAPIError) and sqlstate(error) == (
                QUERY_CANCELED
            ):
                outcome = "timeout"
                raise suggestions_unavailable() from None
            if is_db_unavailable(error):
                outcome = "service_unavailable"
                raise service_unavailable() from None
            outcome = "error"
            raise
        outcome = "ok"
        returned = len(page.suggestions)
        return page
    finally:
        SLOTS.release()
        log.info(
            "factory_suggestions",
            outcome=outcome,
            organization_id=str(ctx.org_id),
            rfq_id=str(rfq_id),
            limit=limit,
            suggestions=returned,
            duration_ms=round((time.perf_counter() - started) * 1000, 1),
        )


async def _compute(
    db: AsyncSession, ctx: SideContext, rfq_id: uuid.UUID, limit: int
) -> SuggestionPage:
    await begin_snapshot(db)
    # The RFQ checks are invite's (plan v1 3.3): another organization's RFQ
    # is 404, an RFQ not open for quotations 409 rfq_not_published.
    rfq = await db.scalar(
        select(Rfq).where(Rfq.id == rfq_id, Rfq.buyer_org_id == ctx.org_id)
    )
    if rfq is None:
        raise rfq_service.rfq_not_found()
    now = await clock.db_clock(db)
    if not rfq_service.is_open(rfq, now):
        raise rfq_service.not_published()
    item_ids = dict(
        (
            await db.execute(
                select(RfqItem.position, RfqItem.id).where(RfqItem.rfq_id == rfq.id)
            )
        )
        .tuples()
        .all()
    )
    rows = (
        (await db.execute(query.suggestions(rfq.id, ctx.org_id, limit=limit)))
        .mappings()
        .all()
    )
    evaluations = adapter.to_evaluations(rows)
    entries = await _build_entries(db, [e.organization_id for e in evaluations])
    return SuggestionPage(
        rfq_version=rfq.version,
        generated_at=now,
        suggestions=[
            _suggestion(entries[e.organization_id], e, item_ids) for e in evaluations
        ],
    )


def _suggestion(
    entry: DirectoryEntry, e: FactoryEvaluation, item_ids: dict[int, uuid.UUID]
) -> Suggestion:
    if len(e.items) != len(item_ids):
        raise RuntimeError("the matcher's items differ from the RFQ's items")
    return Suggestion(
        factory=entry,
        summary=SuggestionSummary(
            rfq_items=len(e.items),
            covered=e.covered,
            specified_coverage=e.k1,
            untyped_coverage=e.u,
            blank_coverage=e.b,
            confirmed=e.confirmed,
            below_minimum=e.below_minimum,
            not_matched=e.not_matched,
        ),
        items=[
            SuggestionItem.model_validate(
                {
                    "item_id": item_ids[i.position],
                    "fit": i.fit,
                    "product_type": i.product_type,
                    "material": i.material,
                    "moq": i.moq,
                }
            )
            for i in e.items
        ],
    )


async def _build_entries(
    db: AsyncSession, org_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, DirectoryEntry]:
    """The directory's entries (``directory_service._entry``) for many
    factories in a fixed number of queries, whatever their count (plan v1
    3.1). Field for field the same as ``_entry``; a test compares them."""
    if not org_ids:
        return {}
    pairs = (
        await db.execute(
            select(Organizations, Factory)
            .join(Factory, Factory.org_id == Organizations.id)
            .where(Organizations.id.in_(org_ids))
        )
    ).all()
    factory_ids = [factory.id for _, factory in pairs]
    values: dict[uuid.UUID, dict[str, list]] = {
        fid: {"governorate": [], "service": []} for fid in factory_ids
    }
    for row in await db.scalars(
        select(FactoryValue).where(FactoryValue.factory_id.in_(factory_ids))
    ):
        values[row.factory_id][row.list_name].append(row.value)
    for lists in values.values():
        for found in lists.values():
            found.sort(key=lambda v: (v.sort_order, v.code))
    capabilities: dict[uuid.UUID, list[Capability]] = defaultdict(list)
    for c in await db.scalars(
        select(Capability)
        .where(Capability.factory_id.in_(factory_ids))
        .order_by(Capability.factory_id, Capability.sort_order, Capability.id)
    ):
        capabilities[c.factory_id].append(c)
    return {
        org.id: DirectoryEntry(
            organization_id=org.id,
            name=org.name,
            display_name=factory.name,
            logo_file_id=org.logo_file_id,
            governorate=_value(factory.governorate_value),
            city=factory.city,
            description=factory.description,
            established_year=factory.established_year,
            workforce_band=factory.workforce_band,
            coverage=DirectoryCoverage(
                all=factory.coverage_all,
                governorates=[
                    r for v in values[factory.id]["governorate"] if (r := _value(v))
                ],
            ),
            services=[r for v in values[factory.id]["service"] if (r := _value(v))],
            capabilities=[
                DirectoryCapability(
                    packaging_type=_value(c.packaging_type_value),
                    product_type=_value(c.product_type_value),
                    materials=[r for v in c.values_in("material") if (r := _value(v))],
                    printing_methods=[
                        r for v in c.values_in("printing_method") if (r := _value(v))
                    ],
                    finishes=[r for v in c.values_in("finish") if (r := _value(v))],
                    moq=c.moq,
                    moq_unit=c.moq_unit,
                    lead_days=c.lead_days,
                    size_min_mm=c.size_min_mm,
                    size_max_mm=c.size_max_mm,
                    summary=c.summary,
                )
                for c in capabilities[factory.id]
            ],
            verified=org.verified,
        )
        for org, factory in pairs
    }
