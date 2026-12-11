"""Factory self-service profile (Phase 4, Step 4.1; requirements R-PROF).

Every write locks the organization row first (the lock shared with the
verification transitions, technical design 3.3/3.6), then the factory row,
then runs the registered guards (the verification step adds the
critical-field lock), writes, and records the audit event in the same
transaction. Optimistic concurrency uses the ``version`` field in the body
(TD-4).
"""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core import audit
from packly.core.errors import AppError, Forbidden, NotFound
from packly.modules.catalog.models import Factory, FactoryKind, FactoryValue
from packly.modules.catalog.vocabulary import service as vocabulary
from packly.modules.identity.conflicts import ensure_no_conflict
from packly.modules.identity.deps import ROLE_RANK
from packly.modules.identity.models import Memberships, MembershipType, Organizations

# Fields whose change matters to verification (PD-3); the verification step
# decides what a change means (refused, or a re-review).
IDENTITY_FIELDS: frozenset[str] = frozenset(
    {"name", "kind", "governorate", "address", "city"}
)


@dataclass(frozen=True)
class ProfileChange:
    """What a profile write is about to change, for the guards."""

    organization_id: uuid.UUID
    factory_id: uuid.UUID | None
    actor_id: uuid.UUID
    actor_role: str | None  # tenant role on factory routes, None on staff routes
    source: str  # "factory" or "staff"
    fields: frozenset[str]
    created: bool


# Guards run after the locks, before the write. They raise to refuse and may
# return a callback that runs after the write, in the same transaction.
ProfileGuard = Callable[
    [AsyncSession, ProfileChange], Awaitable[Callable[[], Awaitable[None]] | None]
]
PROFILE_GUARDS: list[ProfileGuard] = []


def version_mismatch() -> AppError:
    return AppError(
        "version_mismatch", "This profile was changed; reload and retry.", 409
    )


def profile_missing() -> AppError:
    return AppError(
        "factory_profile_missing", "The factory profile has not been set up yet.", 404
    )


def phone_in_use() -> AppError:
    # No hint about which factory has the number (threat T-9).
    return AppError("phone_in_use", "This WhatsApp number is already registered.", 409)


async def lock_organization(session: AsyncSession, org_id: uuid.UUID) -> None:
    await session.execute(
        select(Organizations.id).where(Organizations.id == org_id).with_for_update()
    )


async def lock_as_member(
    session: AsyncSession,
    org_id: uuid.UUID,
    actor_id: uuid.UUID,
    min_role: MembershipType = MembershipType.member,
) -> MembershipType:
    """Lock the organization row, then re-read the actor's role.

    The route checked the role before this lock; membership changes take the
    same lock, so re-reading it here closes the removal race.
    """
    await lock_organization(session, org_id)
    role = await session.scalar(
        select(Memberships.role).where(
            Memberships.user_id == actor_id, Memberships.organization_id == org_id
        )
    )
    if role is None:
        raise NotFound("organization")
    if ROLE_RANK[MembershipType(role)] < ROLE_RANK[min_role]:
        raise Forbidden("Insufficient role")
    return MembershipType(role)


async def lock_member_factory(
    session: AsyncSession, org_id: uuid.UUID, actor_id: uuid.UUID
) -> Factory:
    """Org lock, role re-check, then the factory row lock (capability writes)."""
    await lock_as_member(session, org_id, actor_id)
    factory = await get_for_org(session, org_id, lock=True)
    if factory is None:
        raise profile_missing()
    return factory


async def get_for_org(
    session: AsyncSession, org_id: uuid.UUID, *, lock: bool = False
) -> Factory | None:
    query = select(Factory).where(Factory.org_id == org_id)
    if lock:
        query = query.with_for_update()
    return await session.scalar(query)


async def value_codes(session: AsyncSession, factory_id: uuid.UUID) -> dict[str, list]:
    rows = (
        await session.scalars(
            select(FactoryValue).where(FactoryValue.factory_id == factory_id)
        )
    ).all()
    out: dict[str, list] = {"governorate": [], "service": []}
    for row in rows:
        out[row.list_name].append(row.value)
    for values in out.values():
        values.sort(key=lambda v: (v.sort_order, v.code))
    return out


async def run_guards(
    session: AsyncSession, change: ProfileChange
) -> list[Callable[[], Awaitable[None]]]:
    after: list[Callable[[], Awaitable[None]]] = []
    for guard in PROFILE_GUARDS:
        callback = await guard(session, change)
        if callback is not None:
            after.append(callback)
    return after


async def _set_values(
    session: AsyncSession,
    factory_id: uuid.UUID,
    list_name: str,
    values: list,
) -> None:
    await session.execute(
        delete(FactoryValue).where(
            FactoryValue.factory_id == factory_id, FactoryValue.list_name == list_name
        )
    )
    for value in values:
        session.add(
            FactoryValue(factory_id=factory_id, value_id=value.id, list_name=list_name)
        )


async def save_profile(
    session: AsyncSession,
    *,
    org_id: uuid.UUID,
    actor_id: uuid.UUID,
    actor_role: str,
    version: int | None,
    data: dict,
) -> Factory:
    """Create (``version`` None) or replace the profile of a factory org."""
    actor_role = (await lock_as_member(session, org_id, actor_id)).value
    factory = await get_for_org(session, org_id, lock=True)
    if factory is None and version is not None:
        raise version_mismatch()
    if factory is not None and version != factory.version:
        raise version_mismatch()

    current_gov = factory.governorate_id if factory else None
    governorate = await vocabulary.resolve(
        session, "governorate", data["governorate"], current_id=current_gov
    )
    existing = await value_codes(session, factory.id) if factory else {}
    coverage = await vocabulary.resolve_many(
        session,
        "governorate",
        data["coverage"],
        current_ids={v.id for v in existing.get("governorate", [])},
    )
    services = await vocabulary.resolve_many(
        session,
        "service",
        data["services"],
        current_ids={v.id for v in existing.get("service", [])},
    )
    scalar = {
        "name": data["name"],
        "governorate_id": governorate.id,
        "wa_phone": data["wa_phone"],
        "kind": FactoryKind(data["kind"]),
        "city": data.get("city"),
        "address": data.get("address"),
        "description": data.get("description"),
        "established_year": data.get("established_year"),
        "workforce_band": data.get("workforce_band"),
        "coverage_all": data["coverage_all"],
    }
    if factory is None:
        names = {"governorate" if k == "governorate_id" else k for k in scalar}
        changed = frozenset(names | {"coverage", "services"})
    else:
        changed_set = {
            ("governorate" if k == "governorate_id" else k)
            for k, v in scalar.items()
            if getattr(factory, k) != v
        }
        if {v.id for v in coverage} != {v.id for v in existing["governorate"]}:
            changed_set.add("coverage")
        if {v.id for v in services} != {v.id for v in existing["service"]}:
            changed_set.add("services")
        changed = frozenset(changed_set)

    phone_owner = await session.scalar(
        select(Factory.id).where(Factory.wa_phone == scalar["wa_phone"])
    )
    if phone_owner is not None and (factory is None or phone_owner != factory.id):
        raise phone_in_use()

    after = await run_guards(
        session,
        ProfileChange(
            organization_id=org_id,
            factory_id=factory.id if factory else None,
            actor_id=actor_id,
            actor_role=actor_role,
            source="factory",
            fields=changed,
            created=factory is None,
        ),
    )
    if factory is not None and not changed:
        return factory

    try:
        async with session.begin_nested():
            if factory is None:
                factory = Factory(org_id=org_id, updated_by=actor_id, **scalar)
                session.add(factory)
                await session.flush()
                action = "factory.profile_created"
                metadata: dict[str, object] = {"source": "factory"}
            else:
                for key, value in scalar.items():
                    setattr(factory, key, value)
                factory.version += 1
                factory.updated_by = actor_id
                action = "factory.profile_updated"
                metadata = {"source": "factory", "fields": sorted(changed)}
            await _set_values(session, factory.id, "governorate", coverage)
            await _set_values(session, factory.id, "service", services)
            await session.flush()
    except IntegrityError as exc:
        if "uq_factories_wa_phone" in str(exc.orig):
            raise phone_in_use() from None
        raise
    audit.record(
        session,
        action=action,  # type: ignore[arg-type]
        target_type="factory",
        target_id=factory.id,
        actor_user_id=actor_id,
        organization_id=org_id,
        metadata=metadata,
    )
    for callback in after:
        await callback()
    return factory


# ───────────────────────── Legacy mapping (unmapped report) ─────────────────
async def _map_governorate(session: AsyncSession, actor_id, row, value) -> None:
    """Apply a staff mapping of an archived free-text governorate.

    A staff catalog write (S1–S8): org lock, then factory lock (re-checking
    that the link did not change in between), conflict of interest
    (PD-25), guards, write, audit, all in the caller's transaction. Only a
    still-empty governorate is filled: the mapping restores the factory's
    original value and never replaces a newer one.
    """
    factory = None
    for _ in range(3):
        org_id = await session.scalar(
            select(Factory.org_id).where(Factory.id == row.row_id)
        )
        if org_id is not None:
            await lock_organization(session, org_id)
        factory = await session.scalar(
            select(Factory)
            .where(Factory.id == row.row_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if factory is None or factory.org_id == org_id:
            break
    else:
        raise AppError("factory_link_changed", "The factory link changed; retry.", 409)
    if factory is None:
        raise AppError("legacy_row_missing", "The original row no longer exists.", 409)
    if factory.governorate_id is not None:
        raise AppError(
            "legacy_already_resolved", "This factory already has a governorate.", 409
        )
    after: list[Callable[[], Awaitable[None]]] = []
    if factory.org_id is not None:
        await ensure_no_conflict(session, actor_id, factory.org_id)
        after = await run_guards(
            session,
            ProfileChange(
                organization_id=factory.org_id,
                factory_id=factory.id,
                actor_id=actor_id,
                actor_role=None,
                source="staff",
                fields=frozenset({"governorate"}),
                created=False,
            ),
        )
    factory.governorate_id = value.id
    factory.version += 1
    factory.updated_by = actor_id
    await session.flush()
    audit.record(
        session,
        action="factory.profile_updated",
        target_type="factory",
        target_id=factory.id,
        actor_user_id=actor_id,
        organization_id=factory.org_id,
        metadata={"source": "staff", "fields": ["governorate"]},
    )
    for callback in after:
        await callback()


vocabulary.LEGACY_TARGETS[("factories", "governorate")] = (
    "governorate",
    _map_governorate,
)
