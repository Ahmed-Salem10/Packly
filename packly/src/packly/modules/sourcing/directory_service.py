"""The factory directory and the listing switch (Phase 5, Step 5.2).

Every factory with a profile is shown, verified or not, unless its owner hid
it (2026-12-30; replaces the opt-in of PD5-02 and PD5-40). Only a verified one
can be invited. Hiding or losing verification blocks new invitations only. The
response carries exactly the public fields of FR-DIR-03, built here field by
field, so a later profile column cannot leak (S-09).
"""

import base64
import json
import uuid

from sqlalchemy import and_, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import audit
from packly.core.errors import AppError, NotFound
from packly.modules.catalog import profile
from packly.modules.catalog.models import (
    Capability,
    Factory,
    FactoryGallery,
    FactoryValue,
)
from packly.modules.files import router as files_router
from packly.modules.files.models import Files
from packly.modules.identity.models import Organizations
from packly.modules.sourcing import clock, eligibility, locks
from packly.modules.sourcing.deps import SideContext
from packly.modules.sourcing.models import RfqInvitation
from packly.modules.sourcing.schemas import (
    DirectoryCapability,
    DirectoryCoverage,
    DirectoryEntry,
    DirectoryFactory,
    DirectoryPage,
    ListingRead,
    ValueRead,
)


def _value(v) -> ValueRead | None:
    if v is None:
        return None
    return ValueRead(id=v.id, code=v.code, label_ar=v.label_ar, active=v.active)


# ───────────────────────── E42: listing ─────────────────────────


async def set_listing(
    db: AsyncSession, ctx: SideContext, listed: bool, version: int
) -> ListingRead:
    await locks.share_organizations(db, [ctx.org_id])
    factory = await profile.get_for_org(db, ctx.org_id, lock=True)
    if factory is None:
        raise profile.profile_missing()
    if version != factory.version:
        raise profile.version_mismatch()
    if factory.rfq_listing != listed:
        factory.rfq_listing = listed
        factory.rfq_listing_changed_at = await clock.db_clock(db)
        factory.version += 1
        await db.flush()
        audit.record(
            db,
            action="factory.rfq_listing_changed",
            target_type="organization",
            target_id=ctx.org_id,
            actor_user_id=ctx.user_id,
            organization_id=ctx.org_id,
            metadata={"listed": listed},
        )
    return ListingRead(listed=factory.rfq_listing, version=factory.version)


# ───────────────────────── E12: search ─────────────────────────


def _cursor(name: str, org_id: uuid.UUID) -> str:
    raw = json.dumps({"n": name, "i": str(org_id)}, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def _decode(cursor: str) -> tuple[str, uuid.UUID]:
    try:
        d = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        return str(d["n"]), uuid.UUID(d["i"])
    except (ValueError, KeyError, TypeError):
        raise AppError("invalid_cursor", "Invalid pagination cursor", 400) from None


def _like(q: str) -> str:
    escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


async def search(
    db: AsyncSession,
    *,
    packaging_type_id: uuid.UUID | None,
    governorate_id: uuid.UUID | None,
    verified: bool | None = None,
    q: str | None,
    after: str | None,
    limit: int,
) -> DirectoryPage:
    query = (
        select(Organizations, Factory)
        .join(Factory, Factory.org_id == Organizations.id)
        .where(*eligibility.visible_conditions())
    )
    if verified is not None:
        query = query.where(Organizations.verified.is_(verified))
    if packaging_type_id is not None:
        query = query.where(
            exists().where(
                Capability.factory_id == Factory.id,
                Capability.packaging_type_id == packaging_type_id,
            )
        )
    if governorate_id is not None:
        query = query.where(
            or_(
                Factory.governorate_id == governorate_id,
                Factory.coverage_all.is_(True),
                exists().where(
                    FactoryValue.factory_id == Factory.id,
                    FactoryValue.list_name == "governorate",
                    FactoryValue.value_id == governorate_id,
                ),
            )
        )
    if q:
        pattern = _like(q)
        query = query.where(
            or_(
                Organizations.name.ilike(pattern, escape="\\"),
                Factory.name.ilike(pattern, escape="\\"),
            )
        )
    if after:
        name, last = _decode(after)
        query = query.where(
            or_(
                Organizations.name > name,
                and_(Organizations.name == name, Organizations.id > last),
            )
        )
    rows = (
        await db.execute(
            query.order_by(Organizations.name, Organizations.id).limit(limit + 1)
        )
    ).all()
    page = rows[:limit]
    items = [await _entry(db, org, factory) for org, factory in page]
    next_cursor = None
    if len(rows) > limit:
        last_org = page[-1][0]
        next_cursor = _cursor(last_org.name, last_org.id)
    return DirectoryPage(items=items, next_cursor=next_cursor)


async def read(db: AsyncSession, factory_org_id: uuid.UUID) -> DirectoryFactory:
    """The page of one factory, under the directory's own rule: a hidden,
    suspended or unknown one is the same 404."""
    row = (
        await db.execute(
            select(Organizations, Factory)
            .join(Factory, Factory.org_id == Organizations.id)
            .where(
                Organizations.id == factory_org_id, *eligibility.visible_conditions()
            )
        )
    ).one_or_none()
    if row is None:
        raise NotFound("Factory")
    org, factory = row
    photos = await db.scalars(
        select(FactoryGallery.file_id)
        .join(Files, Files.id == FactoryGallery.file_id)
        .where(
            FactoryGallery.factory_id == factory.id,
            Files.organization_id == org.id,
            Files.status == "active",
        )
        .order_by(FactoryGallery.position)
    )
    entry = await _entry(db, org, factory)
    return DirectoryFactory(**dict(entry), photos=list(photos))


async def photo(
    db: AsyncSession, factory_org_id: uuid.UUID, file_id: uuid.UUID
) -> Files:
    """A picture that is now in the gallery of a factory of the directory."""
    found = await db.scalar(
        select(Files)
        .join(FactoryGallery, FactoryGallery.file_id == Files.id)
        .join(Factory, Factory.id == FactoryGallery.factory_id)
        .join(Organizations, Organizations.id == Factory.org_id)
        .where(
            Organizations.id == factory_org_id,
            Files.id == file_id,
            Files.organization_id == Organizations.id,
            Files.status == "active",
            *eligibility.visible_conditions(),
        )
    )
    if found is None:
        raise files_router.not_found()
    return found


async def logo(
    db: AsyncSession,
    buyer_org_id: uuid.UUID,
    factory_org_id: uuid.UUID,
    file_id: uuid.UUID,
) -> Files:
    """The current logo of a factory this buyer sees: in the directory, or once invited
    by the buyer (its quotations and orders stay visible after it is unlisted).
    Anything else is the same 404."""
    invited = exists().where(
        RfqInvitation.buyer_org_id == buyer_org_id,
        RfqInvitation.factory_org_id == Organizations.id,
    )
    found = await db.scalar(
        select(Files)
        .join(Organizations, Organizations.logo_file_id == Files.id)
        .join(Factory, Factory.org_id == Organizations.id)
        .where(
            Organizations.id == factory_org_id,
            Files.id == file_id,
            Files.status == "active",
            or_(invited, and_(*eligibility.visible_conditions())),
        )
    )
    if found is None:
        raise files_router.not_found()
    return found


async def _entry(
    db: AsyncSession, org: Organizations, factory: Factory
) -> DirectoryEntry:
    values = await profile.value_codes(db, factory.id)
    capabilities = list(
        await db.scalars(
            select(Capability)
            .where(Capability.factory_id == factory.id)
            .order_by(Capability.sort_order, Capability.id)
        )
    )
    return DirectoryEntry(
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
            governorates=[r for v in values["governorate"] if (r := _value(v))],
        ),
        services=[r for v in values["service"] if (r := _value(v))],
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
            for c in capabilities
        ],
        verified=org.verified,
    )
