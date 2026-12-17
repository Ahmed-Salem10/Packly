"""Step 6A.4, Tier 1 (A-8.6): the SQL matcher against the oracle.

Every case builds a **world**: the intended oracle input plus how each fact
is stored (which archive rows make a capability legacy, why a factory is not
listed, which invitations are inactive). A case then:

1. writes the world into the real schema, under its real constraints;
2. reads it back with plain ORM queries, independently of ``query.py``,
   into oracle inputs, and proves they equal the intended input;
3. compares the whole SQL result with the oracle's: every factory's
   evaluation (``FactoryEvaluation`` equality: per-item fit, rank and
   statuses including unmatched items, counts, keys and exclusion codes),
   the order of all factories, and ``suggestions`` at several limits.

Each case also asserts the value its row is about, so it proves the row and
not only agreement. Rows DT-01 to DT-31 and PT1 to PT11 of plan v2 section
3.6 and the A-8 cases each have a named test (coverage checked at the end).

Definitions the reader uses (the oracle's inputs, A-8):

* legacy MOQ (DT-14): the capability has **any** archive row. The SQL reads
  the ``product_type`` row only (A-8.1); the worlds keep the migration
  invariant (an archived capability always has one ``product_type`` row), so
  agreement here is the A-8.1 equivalence proof;
* material awaiting mapping (D12b, A-8.2): an unmatched ``materials`` row with
  no staff mapping;
* name rank: position in ``ORDER BY name, id`` from the same database
  (A-8.5); equal names, equal rank.

The tie order between equal key tuples is therefore the database's.
"""

import dataclasses
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import delete, insert, select, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from packly.modules.catalog.models import (
    Capability,
    CapabilityValue,
    Factory,
    FactoryKind,
    FactoryValue,
)
from packly.modules.catalog.vocabulary.models import (
    LegacyMapping,
    LegacyValue,
    VocabularyValue,
)
from packly.modules.identity.models import (
    Memberships,
    MembershipType,
    Organizations,
    OrgType,
    Users,
)
from packly.modules.sourcing import directory_service, eligibility
from packly.modules.sourcing.matching import adapter, query, rules
from packly.modules.sourcing.matching import constants as c
from packly.modules.sourcing.models import Rfq, RfqInvitation, RfqItem
from packly.modules.verification.models import VerificationGrant

# ───────────────────────────── the world model ─────────────────────────────

NAMESPACE = UUID("6a4e0000-0000-4000-8000-000000000000")
ACTIVE = eligibility.ACTIVE_INVITATION_STATUSES
INACTIVE = ("declined", "revoked")
UNLISTED_REASONS = ("not_verified", "not_opted_in", "inactive")


def derived(parent: UUID, tag: str) -> UUID:
    """A deterministic ID for a row that belongs to ``parent``."""
    return uuid.uuid5(NAMESPACE, f"{parent}:{tag}")


@dataclass(frozen=True)
class Vocab:
    packaging: tuple[UUID, ...]
    product_types: tuple[tuple[UUID, UUID], ...]  # (id, parent packaging)
    materials: tuple[UUID, ...]
    governorates: tuple[UUID, ...]
    retired: frozenset[UUID] = frozenset()  # stored with active = false

    def parent(self, product_type: UUID) -> UUID:
        return dict(self.product_types)[product_type]


@dataclass(frozen=True)
class Archive:
    """One ``catalog_legacy_values`` row of a capability."""

    column: str  # product_type | materials | printing
    result: str  # exact | alias | unmatched
    mapped: bool = False  # a staff mapping row exists (unmatched rows only)


@dataclass(frozen=True)
class DbCapability:
    id: UUID
    offering: str
    packaging_type_id: UUID | None
    product_type_id: UUID | None
    material_ids: tuple[UUID, ...]  # insertion order
    moq: int
    moq_unit: str
    sort_order: int
    archive: tuple[Archive, ...] = ()
    needs_mapping: bool = False

    def __post_init__(self) -> None:
        # The migration invariant (b3c9e5a1d7f2's guard): an archived
        # capability has exactly one product_type row.
        if self.archive:
            columns = [a.column for a in self.archive]
            assert columns.count("product_type") == 1, self
        for a in self.archive:
            assert a.result == "unmatched" or not a.mapped, self

    def oracle(self) -> rules.Capability:
        return rules.Capability(
            id=self.id,
            offering=self.offering,
            packaging_type_id=self.packaging_type_id,
            product_type_id=self.product_type_id,
            material_ids=frozenset(self.material_ids),
            moq=self.moq,
            moq_unit=self.moq_unit,
            sort_order=self.sort_order,
            legacy_moq=bool(self.archive),  # DT-14: any archive row
            material_mapping_pending=any(
                a.column == "materials" and a.result == "unmatched" and not a.mapped
                for a in self.archive
            ),
        )


@dataclass(frozen=True)
class DbFactory:
    org_id: UUID
    name: str
    unlisted: str | None  # None when listed, else one of UNLISTED_REASONS
    governorate_id: UUID | None
    coverage_all: bool
    coverage: tuple[UUID, ...]
    invitations: tuple[str, ...]  # statuses, at most one active
    conflict: bool
    capabilities: tuple[DbCapability, ...]

    def __post_init__(self) -> None:
        assert self.unlisted is None or self.unlisted in UNLISTED_REASONS
        assert sum(s in ACTIVE for s in self.invitations) <= 1, self

    @property
    def factory_id(self) -> UUID:
        return derived(self.org_id, "profile")

    def oracle(self) -> rules.Factory:
        return rules.Factory(
            organization_id=self.org_id,
            name_rank=0,  # set from the database (A-8.5)
            listed=self.unlisted is None,
            governorate_id=self.governorate_id,
            coverage_all=self.coverage_all,
            coverage_governorate_ids=frozenset(self.coverage),
            has_active_invitation=any(s in ACTIVE for s in self.invitations),
            conflict_of_interest=self.conflict,
            capabilities=tuple(cap.oracle() for cap in self.capabilities),
        )


@dataclass(frozen=True)
class World:
    label: str
    vocab: Vocab
    buyer_org_id: UUID
    rfq_id: UUID
    delivery: UUID | None
    items: tuple[rules.Item, ...]  # insertion order
    factories: tuple[DbFactory, ...]  # insertion order

    def oracle(self) -> tuple[rules.Rfq, tuple[rules.Factory, ...]]:
        assert self.delivery is not None
        return (
            rules.Rfq(self.delivery, self.items),
            tuple(f.oracle() for f in self.factories),
        )


# ───────────────────────────── writing a world ─────────────────────────────


def _code(prefix: str, value: UUID) -> str:
    return f"w{prefix}_{value.hex}"


async def write_world(db: AsyncSession, w: World) -> None:
    """Insert the world with plain statements; constraints are the schema's."""
    v = w.vocab
    retired = v.retired

    def vocab_row(list_name: str, value: UUID, parent: UUID | None = None) -> dict:
        return {
            "id": value,
            "list_name": list_name,
            "code": _code(list_name[:2], value),
            "label_ar": f"قيمة {list_name[:2]} {value.hex}",
            "parent_id": parent,
            "parent_list": "packaging_type" if parent is not None else None,
            "active": value not in retired,
        }

    await db.execute(
        insert(VocabularyValue),
        [vocab_row("governorate", g) for g in v.governorates]
        + [vocab_row("packaging_type", p) for p in v.packaging]
        + [vocab_row("material", m) for m in v.materials],
    )
    if v.product_types:
        await db.execute(
            insert(VocabularyValue),
            [vocab_row("product_type", t, parent) for t, parent in v.product_types],
        )

    factories = w.factories
    shared = {
        f.org_id: derived(f.org_id, "shared-member") for f in factories if f.conflict
    }
    buyer_only = derived(w.buyer_org_id, "member")
    users = [buyer_only, *shared.values()]
    users += [derived(f.org_id, "member") for f in factories]
    await db.execute(
        insert(Users),
        [
            {"id": u, "name": "World user", "email": f"w{u.hex}@example.com"}
            for u in users
        ],
    )
    await db.execute(
        insert(Organizations),
        [
            {
                "id": w.buyer_org_id,
                "name": f"Buyer {w.label}"[:100],
                "type": OrgType.buyer,
            }
        ]
        + [
            {"id": f.org_id, "name": f.name, "type": OrgType.factory, "verified": False}
            for f in factories
        ],
    )
    verified = [f.org_id for f in factories if f.unlisted != "not_verified"]
    if verified:
        await db.execute(
            insert(VerificationGrant),
            [
                {
                    "id": derived(o, "grant"),
                    "organization_id": o,
                    "kind": "migrated",
                    "granted_seq": 1,
                    "active": True,
                }
                for o in verified
            ],
        )
        await db.execute(
            text(
                "UPDATE organizations o SET verified = true,"
                " verification_grant_id = g.id FROM verification_grants g"
                " WHERE g.organization_id = o.id AND o.id = ANY(:ids)"
            ),
            {"ids": verified},
        )
    memberships = [(buyer_only, w.buyer_org_id)]
    memberships += [(u, w.buyer_org_id) for u in shared.values()]
    memberships += [(u, o) for o, u in shared.items()]
    memberships += [(derived(f.org_id, "member"), f.org_id) for f in factories]
    await db.execute(
        insert(Memberships),
        [
            {
                "id": derived(u, f"membership:{o}"),
                "user_id": u,
                "organization_id": o,
                "role": MembershipType.member,
            }
            for u, o in memberships
        ],
    )

    if factories:
        await db.execute(
            insert(Factory),
            [
                {
                    "id": f.factory_id,
                    "org_id": f.org_id,
                    "name": f"Profile {f.name}"[:150],
                    "wa_phone": f"+20{f.factory_id.int % 10**10:010d}",
                    "kind": FactoryKind.factory,
                    "governorate_id": f.governorate_id,
                    "active": f.unlisted != "inactive",
                    "rfq_listing": f.unlisted != "not_opted_in",
                    "coverage_all": f.coverage_all,
                }
                for f in factories
            ],
        )
    coverage = [(f.factory_id, g) for f in factories for g in f.coverage]
    if coverage:
        await db.execute(
            insert(FactoryValue),
            [
                {"factory_id": fid, "value_id": g, "list_name": "governorate"}
                for fid, g in coverage
            ],
        )
    caps = [(f, cap) for f in factories for cap in f.capabilities]
    if caps:
        await db.execute(
            insert(Capability),
            [
                {
                    "id": cap.id,
                    "factory_id": f.factory_id,
                    "offering": cap.offering,
                    "packaging_type_id": cap.packaging_type_id,
                    "product_type_id": cap.product_type_id,
                    "summary": "World capability",
                    "moq": cap.moq,
                    "moq_unit": cap.moq_unit,
                    "lead_days": 7,
                    "sort_order": cap.sort_order,
                    "needs_mapping": cap.needs_mapping,
                }
                for f, cap in caps
            ],
        )
    values = [(cap.id, m) for _, cap in caps for m in cap.material_ids]
    if values:
        await db.execute(
            insert(CapabilityValue),
            [
                {"capability_id": cid, "value_id": m, "list_name": "material"}
                for cid, m in values
            ],
        )
    archive = [(cap, k, a) for _, cap in caps for k, a in enumerate(cap.archive)]
    if archive:
        await db.execute(
            insert(LegacyValue),
            [
                {
                    "id": derived(cap.id, f"archive:{k}"),
                    "source_table": "capabilities",
                    "source_column": a.column,
                    "row_id": cap.id,
                    "original_text": f"legacy {a.column} {k}",
                    "result": a.result,
                    "matched_value_id": None
                    if a.result == "unmatched"
                    else v.materials[0],
                }
                for cap, k, a in archive
            ],
        )
        mapped = [(cap, k) for cap, k, a in archive if a.mapped]
        if mapped:
            await db.execute(
                insert(LegacyMapping),
                [
                    {
                        "archive_id": derived(cap.id, f"archive:{k}"),
                        "value_id": v.materials[-1],
                    }
                    for cap, k in mapped
                ],
            )

    await db.execute(
        insert(Rfq),
        [
            {
                "id": w.rfq_id,
                "buyer_org_id": w.buyer_org_id,
                "title": f"World {w.label}"[:150],
                "delivery_governorate_id": w.delivery,
            }
        ],
    )
    await db.execute(
        insert(RfqItem),
        [
            {
                "id": derived(w.rfq_id, f"item:{i.position}"),
                "rfq_id": w.rfq_id,
                "buyer_org_id": w.buyer_org_id,
                "position": i.position,
                "name": f"Item {i.position}",
                "packaging_type_id": i.packaging_type_id,
                "product_type_id": i.product_type_id,
                "quantity": i.quantity,
                "unit": i.unit,
                "material_id": i.material_id,
            }
            for i in w.items
        ],
    )
    now = datetime(2026, 12, 1, tzinfo=UTC)
    invitations = [(f, k, s) for f in factories for k, s in enumerate(f.invitations)]
    if invitations:
        await db.execute(
            insert(RfqInvitation),
            [
                {
                    "id": derived(f.org_id, f"invitation:{k}"),
                    "rfq_id": w.rfq_id,
                    "buyer_org_id": w.buyer_org_id,
                    "factory_org_id": f.org_id,
                    "status": s,
                    "invited_at": now,
                    "responded_at": now if s in ("accepted", "declined") else None,
                    "decline_reason": "capacity" if s == "declined" else None,
                    "revoked_at": now if s == "revoked" else None,
                    "revoke_reason": "requirements_changed" if s == "revoked" else None,
                }
                for f, k, s in invitations
            ],
        )


# ───────────────────────── reading it back (independent) ─────────────────────────


async def read_world(
    db: AsyncSession, rfq_id: UUID, buyer_org_id: UUID
) -> tuple[rules.Rfq, tuple[rules.Factory, ...]]:
    """Oracle inputs from the tables, by plain ORM reads (not ``query.py``).
    Every factory organization with a profile, ordered by organization ID."""
    delivery = await db.scalar(
        select(Rfq.delivery_governorate_id).where(
            Rfq.id == rfq_id, Rfq.buyer_org_id == buyer_org_id
        )
    )
    assert delivery is not None
    items = tuple(
        rules.Item(
            r.position,
            r.packaging_type_id,
            r.product_type_id,
            r.material_id,
            r.quantity,
            r.unit,
        )
        for r in (
            await db.execute(
                select(RfqItem)
                .where(RfqItem.rfq_id == rfq_id)
                .order_by(RfqItem.position)
            )
        ).scalars()
    )

    profiles = (
        await db.execute(
            select(Organizations, Factory)
            .join(Factory, Factory.org_id == Organizations.id)
            .execution_options(populate_existing=True)
        )
    ).all()

    # Name rank (A-8.5): the database's ORDER BY name, id; equal names share.
    ordered = (
        await db.execute(
            select(Organizations.id, Organizations.name)
            .join(Factory, Factory.org_id == Organizations.id)
            .order_by(Organizations.name, Organizations.id)
        )
    ).all()
    name_rank: dict[UUID, int] = {}
    rank, previous = 0, None
    for org_id, name in ordered:
        if name != previous:
            rank, previous = rank + 1, name
        name_rank[org_id] = rank

    coverage: dict[UUID, set[UUID]] = {}
    for fid, value in (
        await db.execute(
            select(FactoryValue.factory_id, FactoryValue.value_id).where(
                FactoryValue.list_name == "governorate"
            )
        )
    ).all():
        coverage.setdefault(fid, set()).add(value)

    materials: dict[UUID, set[UUID]] = {}
    for cid, value in (
        await db.execute(
            select(CapabilityValue.capability_id, CapabilityValue.value_id).where(
                CapabilityValue.list_name == "material"
            )
        )
    ).all():
        materials.setdefault(cid, set()).add(value)

    mapped = set((await db.execute(select(LegacyMapping.archive_id))).scalars())
    legacy: set[UUID] = set()
    pending: set[UUID] = set()
    for archive_id, row_id, column, result in (
        await db.execute(
            select(
                LegacyValue.id,
                LegacyValue.row_id,
                LegacyValue.source_column,
                LegacyValue.result,
            ).where(LegacyValue.source_table == "capabilities")
        )
    ).all():
        legacy.add(row_id)  # DT-14: any archive row
        if column == "materials" and result == "unmatched" and archive_id not in mapped:
            pending.add(row_id)  # D12b

    caps: dict[UUID, list[rules.Capability]] = {}
    for cap in (await db.execute(select(Capability))).scalars():
        caps.setdefault(cap.factory_id, []).append(
            rules.Capability(
                id=cap.id,
                offering=cap.offering,
                packaging_type_id=cap.packaging_type_id,
                product_type_id=cap.product_type_id,
                material_ids=frozenset(materials.get(cap.id, ())),
                moq=cap.moq,
                moq_unit=cap.moq_unit,
                sort_order=cap.sort_order,
                legacy_moq=cap.id in legacy,
                material_mapping_pending=cap.id in pending,
            )
        )

    invited = set(
        (
            await db.execute(
                select(RfqInvitation.factory_org_id).where(
                    RfqInvitation.rfq_id == rfq_id, RfqInvitation.status.in_(ACTIVE)
                )
            )
        ).scalars()
    )
    members: dict[UUID, set[UUID]] = {}
    for user_id, org_id in (
        await db.execute(select(Memberships.user_id, Memberships.organization_id))
    ).all():
        members.setdefault(org_id, set()).add(user_id)
    buyer_members = members.get(buyer_org_id, set())

    factories = tuple(
        rules.Factory(
            organization_id=org.id,
            name_rank=name_rank[org.id],
            listed=eligibility.refusal_reason(org, profile) is None,  # Python side
            governorate_id=profile.governorate_id,
            coverage_all=profile.coverage_all,
            coverage_governorate_ids=frozenset(coverage.get(profile.id, ())),
            has_active_invitation=org.id in invited,
            conflict_of_interest=bool(members.get(org.id, set()) & buyer_members),
            capabilities=tuple(sorted(caps.get(profile.id, []), key=lambda x: x.id)),
        )
        for org, profile in sorted(profiles, key=lambda pair: pair[0].id)
    )
    return rules.Rfq(delivery, items), factories


def _normal(factory: rules.Factory, *, name_rank: int = 0) -> rules.Factory:
    return dataclasses.replace(
        factory,
        name_rank=name_rank,
        capabilities=tuple(sorted(factory.capabilities, key=lambda x: x.id)),
    )


def assert_read_back(
    w: World, rfq: rules.Rfq, factories: Sequence[rules.Factory]
) -> None:
    """The stored world is exactly the intended oracle input."""
    intended_rfq, intended = w.oracle()
    assert rfq.delivery_governorate_id == intended_rfq.delivery_governorate_id
    assert rfq.items == tuple(sorted(intended_rfq.items, key=lambda i: i.position))
    got = {f.organization_id: _normal(f) for f in factories}
    want = {f.organization_id: _normal(f) for f in intended}
    assert got == want, f"[{w.label}] read-back differs from the intended world"
    # Name ranks follow the names: equal names share a rank, others do not.
    by_org = {f.org_id: f.name for f in w.factories}
    ranks = {f.organization_id: f.name_rank for f in factories}
    for a, name_a in by_org.items():
        for b, name_b in by_org.items():
            assert (name_a == name_b) == (ranks[a] == ranks[b]), (a, b)


# ───────────────────────────── parity ─────────────────────────────


@dataclass(frozen=True)
class Parity:
    rfq: rules.Rfq
    factories: tuple[rules.Factory, ...]
    evaluations: tuple[rules.FactoryEvaluation, ...]  # SQL = oracle, DT-31 order
    suggestions: dict[int, tuple[rules.FactoryEvaluation, ...]] = field(
        default_factory=dict
    )

    def of(self, org_id: UUID) -> rules.FactoryEvaluation:
        return next(e for e in self.evaluations if e.organization_id == org_id)


def describe_difference(
    want: Sequence[rules.FactoryEvaluation], got: Sequence[rules.FactoryEvaluation]
) -> str:
    """A readable oracle/SQL diff: order, then field by field per factory."""
    lines = [
        f"oracle order: {[str(e.organization_id)[-4:] for e in want]}",
        f"sql order:    {[str(e.organization_id)[-4:] for e in got]}",
    ]
    sql = {e.organization_id: e for e in got}
    for e in want:
        other = sql.get(e.organization_id)
        if other is None:
            lines.append(f"  {e.organization_id}: missing from SQL")
            continue
        for f in dataclasses.fields(e):
            a, b = getattr(e, f.name), getattr(other, f.name)
            if a != b:
                lines.append(f"  {e.organization_id} {f.name}: oracle={a!r} sql={b!r}")
    extra = set(sql) - {e.organization_id for e in want}
    lines += [f"  {o}: only in SQL" for o in extra]
    return "\n".join(lines)


async def sql_evaluations(
    db: AsyncSession, w: World
) -> tuple[rules.FactoryEvaluation, ...]:
    rows = (await db.execute(query.evaluations(w.rfq_id, w.buyer_org_id))).mappings()
    return adapter.to_evaluations(rows)


async def sql_suggestions(
    db: AsyncSession, w: World, limit: int
) -> tuple[rules.FactoryEvaluation, ...]:
    rows = (
        await db.execute(query.suggestions(w.rfq_id, w.buyer_org_id, limit=limit))
    ).mappings()
    return adapter.to_evaluations(rows)


LIMITS = (1, 2, 3, 50)


async def compare(
    db: AsyncSession, w: World, *, limits: Iterable[int] = LIMITS, context: str = ""
) -> Parity:
    """Read back, check the input, then require SQL == oracle everywhere."""
    rfq, factories = await read_world(db, w.rfq_id, w.buyer_org_id)
    assert_read_back(w, rfq, factories)
    want = tuple(
        sorted(
            (rules.evaluate_factory(rfq, f) for f in factories), key=rules.ranking_key
        )
    )
    got = await sql_evaluations(db, w)
    assert got == want, f"{context}[{w.label}] evaluations\n" + describe_difference(
        want, got
    )
    suggestions = {}
    for limit in limits:
        want_s = rules.suggest(rfq, factories, limit=limit)
        got_s = await sql_suggestions(db, w, limit)
        assert got_s == want_s, (
            f"{context}[{w.label}] suggestions limit={limit}\n"
            + describe_difference(want_s, got_s)
        )
        suggestions[limit] = got_s
    return Parity(rfq, factories, got, suggestions)


async def check(db: AsyncSession, w: World, **kwargs: Any) -> Parity:
    await write_world(db, w)
    return await compare(db, w, **kwargs)


# ───────────────────────────── case builders ─────────────────────────────


def uid(n: int) -> UUID:
    return UUID(int=n)


BOX, BAG = uid(0x6A410), uid(0x6A411)  # packaging types
PIZZA, CAKE, SHOE = uid(0x6A420), uid(0x6A421), uid(0x6A422)  # product types
KRAFT, PET, FOIL = uid(0x6A430), uid(0x6A431), uid(0x6A432)  # materials
CAIRO, ALEX, GIZA = uid(0x6A440), uid(0x6A441), uid(0x6A442)  # governorates
VOCAB = Vocab(
    packaging=(BOX, BAG),
    product_types=((PIZZA, BOX), (CAKE, BOX), (SHOE, BAG)),
    materials=(KRAFT, PET, FOIL),
    governorates=(CAIRO, ALEX, GIZA),
)
BUYER, RFQ = uid(0x6A4B0), uid(0x6A4A0)
LEGACY = (Archive("product_type", "exact"),)


def org_of(n: int) -> UUID:
    return uid(0x6A49000 + n)


def item(
    position=1,
    *,
    packaging=BOX,
    product_type=PIZZA,
    material=KRAFT,
    quantity="1000",
    unit="piece",
) -> rules.Item:
    return rules.Item(
        position, packaging, product_type, material, Decimal(quantity), unit
    )


def cap(
    n=1,
    *,
    offering="product",
    packaging=BOX,
    product_type=PIZZA,
    materials=(KRAFT,),
    moq=500,
    moq_unit="piece",
    sort_order=0,
    archive=(),
    needs_mapping=False,
    cap_id=None,
) -> DbCapability:
    return DbCapability(
        id=cap_id if cap_id is not None else uid(0x6A4C000 + n),
        offering=offering,
        packaging_type_id=packaging,
        product_type_id=product_type,
        material_ids=tuple(materials),
        moq=moq,
        moq_unit=moq_unit,
        sort_order=sort_order,
        archive=tuple(archive),
        needs_mapping=needs_mapping,
    )


def factory(
    n=1,
    caps=(),
    *,
    name=None,
    unlisted=None,
    governorate=CAIRO,
    coverage_all=False,
    coverage=(),
    invitations=(),
    conflict=False,
    org_id=None,
) -> DbFactory:
    return DbFactory(
        org_id=org_id if org_id is not None else org_of(n),
        name=name if name is not None else f"Factory {n:02d}",
        unlisted=unlisted,
        governorate_id=governorate,
        coverage_all=coverage_all,
        coverage=tuple(coverage),
        invitations=tuple(invitations),
        conflict=conflict,
        capabilities=tuple(caps),
    )


def world(items=(), factories=(), *, delivery=CAIRO, retired=(), label="case") -> World:
    return World(
        label=label,
        vocab=dataclasses.replace(VOCAB, retired=frozenset(retired)),
        buyer_org_id=BUYER,
        rfq_id=RFQ,
        delivery=delivery,
        items=tuple(items) or (item(),),
        factories=tuple(factories),
    )


async def single(db, the_item: rules.Item, *caps: DbCapability) -> rules.ItemResult:
    """The one item's result for factory 1 holding ``caps`` (parity checked)."""
    parity = await check(db, world([the_item], [factory(1, caps)]))
    return parity.of(org_of(1)).items[0]


def ids(evaluations: Iterable[rules.FactoryEvaluation]) -> list[UUID]:
    return [e.organization_id for e in evaluations]


ROWS = frozenset(
    [f"DT-{n:02d}" for n in range(1, 32)]
    + [f"PT{n}" for n in range(1, 12)]
    + [
        "R-3",
        "legacy-archive",
        "legacy-unit",
        "product-type-archive",
        "I2",
        "I3",
        "I4",
        "I5",
        "retired-by-id",
        "decimal-edges",
        "uuid-order",
        "collation-ties",
        "null-delivery",
    ]
)
COVERED: set[str] = set()


def rows(*names: str):
    unknown = set(names) - ROWS
    assert not unknown, unknown
    COVERED.update(names)
    return lambda test: test


# ───────────────────── candidates: DT-01 to DT-10 ─────────────────────


@rows("DT-01")
async def test_dt01_service_offering_is_never_a_candidate(db_session):
    result = await single(db_session, item(), cap(offering="service"))
    assert result.fit == c.FIT_NONE


@rows("DT-02", "DT-09")
async def test_dt02_dt09_null_packaging_never_matches_needs_mapping_otherwise_normal(
    db_session,
):
    unmatched = (Archive("product_type", "unmatched"),)
    waiting = cap(
        1, packaging=None, product_type=None, archive=unmatched, needs_mapping=True
    )
    assert (await single(db_session, item(), waiting)).fit == c.FIT_NONE
    await db_session.rollback()

    flagged = cap(2, archive=unmatched, needs_mapping=True)  # DT-09
    result = await check(
        db_session, world([item()], [factory(1, [flagged])], label="dt09")
    )
    assert (
        result.of(org_of(1)).items[0].fit == c.FIT_POSSIBLE
    )  # legacy MOQ → unverified


@rows("DT-03")
async def test_dt03_other_packaging_is_not_a_candidate(db_session):
    assert (
        await single(db_session, item(), cap(packaging=BAG, product_type=SHOE))
    ).fit == c.FIT_NONE


@rows("DT-04")
async def test_dt04_different_product_type_excludes_the_capability(db_session):
    assert (await single(db_session, item(), cap(product_type=CAKE))).fit == c.FIT_NONE


@rows("DT-05")
async def test_dt05_same_product_type_is_confirmed(db_session):
    result = await single(db_session, item(), cap())
    assert (result.product_type, result.fit) == (
        c.PRODUCT_TYPE_CONFIRMED,
        c.FIT_CONFIRMED,
    )


@rows("DT-06")
async def test_dt06_blank_capability_type_is_not_stated(db_session):
    result = await single(db_session, item(), cap(product_type=None))
    assert (result.product_type, result.rank) == (
        c.PRODUCT_TYPE_NOT_STATED,
        c.RANK_POSSIBLE_OTHER,
    )


@rows("DT-07", "DT-08")
@pytest.mark.parametrize("cap_type", [PIZZA, None], ids=["DT-07", "DT-08"])
async def test_dt07_dt08_untyped_item_is_not_applicable(db_session, cap_type):
    result = await single(
        db_session, item(product_type=None), cap(product_type=cap_type)
    )
    assert (result.product_type, result.fit) == (
        c.PRODUCT_TYPE_NOT_APPLICABLE,
        c.FIT_CONFIRMED,
    )


@rows("DT-10", "retired-by-id")
async def test_dt10_retired_values_compare_by_id_on_both_sides(db_session):
    retired = (BOX, PIZZA, KRAFT, CAIRO)
    w = world([item()], [factory(1, [cap()])], retired=retired, label="retired")
    parity = await check(db_session, w)
    assert parity.of(org_of(1)).items[0].fit == c.FIT_CONFIRMED
    assert parity.of(org_of(1)).excluded == ()
    stored = await db_session.scalars(
        select(VocabularyValue.active).where(VocabularyValue.id.in_(retired))
    )
    assert set(stored) == {False}  # really stored retired


# ───────────────────── material: DT-11 to DT-13, D12b, R-3 ─────────────────────


@rows("DT-11", "DT-12", "DT-13")
@pytest.mark.parametrize(
    ("materials", "status"),
    [
        ((), c.MATERIAL_NOT_STATED),
        ((PET, KRAFT), c.MATERIAL_CONFIRMED),
        ((PET, FOIL), c.MATERIAL_NOT_LISTED),
    ],
    ids=["DT-11", "DT-12", "DT-13"],
)
async def test_dt11_to_dt13_material_status(db_session, materials, status):
    result = await single(db_session, item(), cap(materials=materials))
    assert result.material == status
    assert result.fit != c.FIT_NONE  # a material never excludes (D1)


PENDING = (Archive("product_type", "exact"), Archive("materials", "unmatched"))


@rows("R-3")
async def test_r3_d12b_pending_survives_factory_resave_only_staff_mapping_closes_it(
    db_session,
):
    """A-8.2: an unmatched, unmapped materials archive row keeps a missing
    material ``not_stated_by_factory``; the factory re-saving its materials
    does not close it; a staff mapping does."""
    the_cap = cap(materials=(PET,), archive=PENDING)
    w = world([item(material=KRAFT)], [factory(1, [the_cap])], label="r3")
    before = await check(db_session, w)
    assert before.of(org_of(1)).items[0].material == c.MATERIAL_NOT_STATED

    # The factory re-saves its own materials (as the catalog does: the value
    # rows are replaced and the version bumped). The archive row stays open.
    await db_session.execute(
        delete(CapabilityValue).where(CapabilityValue.capability_id == the_cap.id)
    )
    await db_session.execute(
        insert(CapabilityValue),
        [{"capability_id": the_cap.id, "value_id": FOIL, "list_name": "material"}],
    )
    await db_session.execute(
        text(
            "UPDATE capabilities SET version = version + 1, needs_mapping = false WHERE id = :i"
        ),
        {"i": the_cap.id},
    )
    resaved = dataclasses.replace(the_cap, material_ids=(FOIL,), needs_mapping=False)
    w2 = dataclasses.replace(w, factories=(factory(1, [resaved]),))
    after_resave = await compare(db_session, w2)
    assert after_resave.of(org_of(1)).items[0].material == c.MATERIAL_NOT_STATED

    # Staff map the archive row: now the missing material is not listed.
    await db_session.execute(
        insert(LegacyMapping),
        [{"archive_id": derived(the_cap.id, "archive:1"), "value_id": FOIL}],
    )
    mapped = dataclasses.replace(
        resaved,
        archive=(
            Archive("product_type", "exact"),
            Archive("materials", "unmatched", True),
        ),
    )
    w3 = dataclasses.replace(w, factories=(factory(1, [mapped]),))
    after_mapping = await compare(db_session, w3)
    assert after_mapping.of(org_of(1)).items[0].material == c.MATERIAL_NOT_LISTED


@rows("R-3")
@pytest.mark.parametrize(
    ("archive", "materials", "status"),
    [
        (PENDING, (), c.MATERIAL_NOT_STATED),  # DT-11 first
        (PENDING, (KRAFT,), c.MATERIAL_CONFIRMED),  # a listed match wins
        (PENDING, (PET,), c.MATERIAL_NOT_STATED),  # D12b
        (LEGACY + (Archive("materials", "exact"),), (PET,), c.MATERIAL_NOT_LISTED),
        (
            LEGACY + (Archive("materials", "unmatched", True),),
            (PET,),
            c.MATERIAL_NOT_LISTED,
        ),
        (LEGACY + (Archive("printing", "unmatched"),), (PET,), c.MATERIAL_NOT_LISTED),
    ],
    ids=["empty", "listed", "pending", "matched-row", "mapped-row", "printing-row"],
)
async def test_d12b_only_an_open_materials_row_means_pending(
    db_session, archive, materials, status
):
    result = await single(
        db_session, item(material=KRAFT), cap(materials=materials, archive=archive)
    )
    assert result.material == status


# ───────────────────── MOQ: DT-14 to DT-17 and the archive ─────────────────────


@rows("DT-14", "DT-15", "DT-16", "DT-17", "decimal-edges")
@pytest.mark.parametrize(
    ("archive", "quantity", "unit", "moq", "moq_unit", "status"),
    [
        (LEGACY, "1000", "piece", 500, "piece", c.MOQ_UNVERIFIED),  # DT-14
        (LEGACY, "1", "piece", 500, "piece", c.MOQ_UNVERIFIED),  # DT-14 beats DT-17
        ((), "1000", "kg", 500, "piece", c.MOQ_UNVERIFIED),  # DT-15
        ((), "1000.000", "piece", 1000, "piece", c.MOQ_MEETS),  # DT-16 equal meets
        ((), "1000.001", "piece", 1000, "piece", c.MOQ_MEETS),
        ((), "999.999", "piece", 1000, "piece", c.MOQ_BELOW),  # DT-17
        ((), "99999999999.999", "piece", 2147483647, "piece", c.MOQ_MEETS),
        ((), "2147483646.999", "piece", 2147483647, "piece", c.MOQ_BELOW),
        ((), "2147483647", "carton", 2147483647, "carton", c.MOQ_MEETS),
        ((), "0.001", "sheet", 1, "sheet", c.MOQ_BELOW),
    ],
    ids=[
        "DT-14",
        "DT-14-below",
        "DT-15",
        "DT-16-equal",
        "DT-16-plus",
        "DT-17-minus",
        "max-numeric",
        "int-max-minus",
        "int-max-equal",
        "smallest",
    ],
)
async def test_dt14_to_dt17_moq(
    db_session, archive, quantity, unit, moq, moq_unit, status
):
    result = await single(
        db_session,
        item(quantity=quantity, unit=unit),
        cap(moq=moq, moq_unit=moq_unit, archive=archive),
    )
    assert result.moq == status


@rows("legacy-archive", "legacy-unit")
@pytest.mark.parametrize("unit", ["piece", "sheet", "kg", "carton"])
@pytest.mark.parametrize(
    "archive",
    [
        (Archive("product_type", "exact"),),
        (Archive("product_type", "alias"),),
        (Archive("product_type", "unmatched"),),
        (Archive("product_type", "unmatched", True),),
        (Archive("product_type", "exact"), Archive("materials", "exact")),
        (Archive("product_type", "exact"), Archive("printing", "unmatched", True)),
    ],
    ids=["exact", "alias", "unmatched", "mapped", "with-materials", "with-printing"],
)
async def test_legacy_moq_is_unverified_whatever_the_unit_and_archive_result(
    db_session, unit, archive
):
    """A-8.1: every archived capability is legacy, whatever the archive
    result, mapping, unit or quantity (the stored unit was defaulted)."""
    for q in ("1", "500", "100000"):
        result = await single(
            db_session,
            item(quantity=q, unit=unit),
            cap(moq=500, moq_unit=unit, archive=archive),
        )
        assert result.moq == c.MOQ_UNVERIFIED
        await db_session.rollback()


@rows("product-type-archive")
async def test_product_type_archive_predicate_equals_dt14_under_the_migration_invariant(
    db_session,
):
    """A-8.1: the SQL reads the ``product_type`` row; DT-14 reads "any row".
    Every archive shape the migration can produce (one product_type row, plus
    any materials/printing rows) gives the same answer; ``needs_mapping`` is
    not the predicate (a flagged capability without archive rows is not
    legacy, an unflagged archived one is)."""
    shapes = [
        (),
        (Archive("product_type", "exact"),),
        (Archive("product_type", "unmatched"), Archive("materials", "unmatched")),
        (
            Archive("product_type", "alias"),
            Archive("materials", "exact"),
            Archive("materials", "unmatched", True),
            Archive("printing", "unmatched"),
        ),
    ]
    caps = []
    for n, shape in enumerate(shapes):
        for flagged in (False, True):
            caps.append(cap(10 * n + flagged + 1, archive=shape, needs_mapping=flagged))
    factories = [factory(k + 1, [the_cap]) for k, the_cap in enumerate(caps)]
    parity = await check(db_session, world([item()], factories, label="archive"))
    for k, the_cap in enumerate(caps):
        expected = c.MOQ_UNVERIFIED if the_cap.archive else c.MOQ_MEETS
        assert parity.of(org_of(k + 1)).items[0].moq == expected, the_cap


async def test_the_test_database_holds_the_migration_invariant(db_session):
    """No capability archive row lacks its capability's product_type row."""
    broken = await db_session.scalar(
        text(
            "SELECT count(*) FROM catalog_legacy_values a"
            " WHERE a.source_table = 'capabilities' AND NOT EXISTS ("
            "  SELECT 1 FROM catalog_legacy_values p WHERE p.source_table ="
            "  'capabilities' AND p.source_column = 'product_type'"
            "  AND p.row_id = a.row_id)"
        )
    )
    assert broken == 0


# ───────────────────── fit and best capability: DT-18 to DT-21, D14a ─────────────────────


@rows("DT-18", "DT-19", "DT-20", "DT-21")
@pytest.mark.parametrize(
    ("the_item", "the_cap", "rank"),
    [
        (item(quantity="1"), cap(), c.RANK_BELOW_MINIMUM),
        (item(), cap(), c.RANK_CONFIRMED),
        (item(product_type=None), cap(), c.RANK_CONFIRMED),
        (item(), cap(materials=(PET,)), c.RANK_POSSIBLE_TYPE_CONFIRMED),
        (item(), cap(archive=LEGACY), c.RANK_POSSIBLE_TYPE_CONFIRMED),
        (item(), cap(product_type=None), c.RANK_POSSIBLE_OTHER),
        (item(product_type=None), cap(materials=()), c.RANK_POSSIBLE_OTHER),
    ],
    ids=[
        "DT-18",
        "DT-19",
        "DT-19-na",
        "DT-20-material",
        "DT-20-moq",
        "DT-21",
        "DT-21-na",
    ],
)
async def test_dt18_to_dt21_rank(db_session, the_item, the_cap, rank):
    assert (await single(db_session, the_item, the_cap)).rank == rank


@rows("DT-26", "uuid-order")
async def test_best_capability_total_order_and_duplicates(db_session):
    """D14a: rank, then u, then sort_order, then ID (first byte and last byte
    differences); duplicates are chosen once and never counted twice."""
    first_byte_low = UUID("01000000-0000-4000-8000-0000000000ff")
    first_byte_high = UUID("ff000000-0000-4000-8000-000000000001")
    last_byte_low = UUID("77777777-0000-4000-8000-000000000001")
    last_byte_high = UUID("77777777-0000-4000-8000-000000000002")
    items = [
        item(1),
        item(2, product_type=CAKE),
        item(3, packaging=BAG, product_type=None, material=PET),
    ]
    caps = [
        # Item 1: rank 2, u = 1 and sort_order 0 for both, with different
        # statuses: the lower ID (first byte) decides which are shown. A
        # lower sort_order does not help a worse rank (below minimum).
        cap(cap_id=first_byte_high, materials=(KRAFT,), archive=LEGACY),
        cap(cap_id=first_byte_low, materials=(PET,)),
        cap(cap_id=uid(0x6A4C100), materials=(PET,), sort_order=-1, moq=2000),
        # Item 2: the same, decided by the last byte, plus an exact
        # duplicate of the losing capability (DT-26).
        cap(cap_id=last_byte_high, product_type=CAKE, materials=(FOIL,)),
        cap(
            cap_id=last_byte_low, product_type=CAKE, materials=(KRAFT,), archive=LEGACY
        ),
        cap(
            cap_id=UUID("77777777-0000-4000-8000-000000000003"),
            product_type=CAKE,
            materials=(FOIL,),
        ),
        # Item 3: a lower u wins over a lower sort_order.
        # (u = 2, sort_order -5) loses to (u = 1, sort_order 5); both rank 3.
        cap(
            cap_id=uid(0x6A4C200),
            packaging=BAG,
            product_type=None,
            materials=(),
            sort_order=-5,
            archive=LEGACY,
        ),
        cap(
            cap_id=uid(0x6A4C201),
            packaging=BAG,
            product_type=SHOE,
            materials=(KRAFT,),
            sort_order=5,
        ),
    ]
    parity = await check(db_session, world(items, [factory(1, caps)], label="best"))
    evaluation = parity.of(org_of(1))
    assert [r.rank for r in evaluation.items] == [2, 2, 3]
    assert (evaluation.items[0].material, evaluation.items[0].moq) == (
        c.MATERIAL_NOT_LISTED,  # first_byte_low
        c.MOQ_MEETS,
    )
    assert (evaluation.items[1].material, evaluation.items[1].moq) == (
        c.MATERIAL_CONFIRMED,  # last_byte_low
        c.MOQ_UNVERIFIED,
    )
    assert (evaluation.items[2].material, evaluation.items[2].moq) == (
        c.MATERIAL_NOT_LISTED,
        c.MOQ_MEETS,
    )
    assert evaluation.covered == 3  # each item once, duplicates not double counted


# ───────────────────── aggregation: DT-22 to DT-27 ─────────────────────


@rows("DT-22", "DT-23", "DT-24", "DT-25")
async def test_dt22_to_dt25_counts_and_unmatched_items(db_session):
    items = [
        item(1),  # confirmed, K1
        item(2, product_type=None),  # confirmed, U
        item(3, product_type=CAKE),  # blank capability: possible, B
        item(4, quantity="1"),  # below minimum
        item(5, packaging=BAG, product_type=SHOE),  # no candidate
    ]
    caps = [cap(1), cap(2, product_type=None)]
    parity = await check(db_session, world(items, [factory(1, caps)], label="counts"))
    e = parity.of(org_of(1))
    assert [r.position for r in e.items] == [1, 2, 3, 4, 5]
    assert e.items[4] == rules.ItemResult(5, c.FIT_NONE, None, None, None, None)
    assert (e.covered, e.confirmed, e.below_minimum, e.not_matched) == (3, 2, 1, 1)
    assert (e.k1, e.u, e.b) == (1, 1, 1)
    assert e.k1 + e.u + e.b == e.covered
    assert e.covered + e.below_minimum + e.not_matched == len(items)


@rows("DT-27")
async def test_dt27_repeated_rfq_lines_each_count(db_session):
    items = [item(1), item(7), item(3, product_type=None)]
    parity = await check(
        db_session,
        world(
            items[::-1], [factory(1, [cap()])], label="repeated"
        ),  # stored out of order
    )
    e = parity.of(org_of(1))
    assert [r.position for r in e.items] == [1, 3, 7]
    assert (e.k1, e.u, e.covered) == (2, 1, 3)


# ───────────────────── inclusion: DT-28 to DT-31 ─────────────────────


@rows("DT-28", "I2", "I3", "I4", "I5")
async def test_dt28_every_exclusion_reason_and_their_combinations(db_session):
    unlisted = [
        factory(n, [cap(n)], unlisted=reason)
        for n, reason in enumerate(UNLISTED_REASONS, start=1)
    ]
    factories = [
        *unlisted,
        factory(4, [cap(4)], governorate=ALEX),  # I2: not served
        factory(5, [cap(5)], governorate=None),  # I2: NULL own governorate
        factory(6, [cap(6)], governorate=ALEX, coverage=(CAIRO,)),  # served by coverage
        factory(7, [cap(7)], governorate=None, coverage_all=True),  # served by all
        factory(8, [cap(8)], invitations=("pending",)),  # I3
        factory(9, [cap(9)], invitations=("declined", "accepted")),  # I3
        factory(10, [cap(10)], invitations=("declined", "revoked")),  # inactive only
        factory(11, [cap(11)], conflict=True),  # I4
        factory(12, [cap(12, packaging=BAG, product_type=SHOE)]),  # I5
        factory(13, [cap(13, moq=5000)]),  # I5: below minimum only
        factory(14, []),  # I5: no capability
        factory(
            15,
            [cap(15, offering="service")],
            unlisted="inactive",
            governorate=GIZA,
            invitations=("pending",),
            conflict=True,
        ),  # every reason at once, in DT-28 order
        factory(16, [cap(16)]),  # included
    ]
    parity = await check(db_session, world([item()], factories, label="exclusions"))
    expected = {
        1: (c.EXCLUDED_NOT_LISTED,),
        2: (c.EXCLUDED_NOT_LISTED,),
        3: (c.EXCLUDED_NOT_LISTED,),
        4: (c.EXCLUDED_OUTSIDE_DELIVERY_AREA,),
        5: (c.EXCLUDED_OUTSIDE_DELIVERY_AREA,),
        6: (),
        7: (),
        8: (c.EXCLUDED_INVITATION_EXISTS,),
        9: (c.EXCLUDED_INVITATION_EXISTS,),
        10: (),
        11: (c.EXCLUDED_CONFLICT_OF_INTEREST,),
        12: (c.EXCLUDED_NO_COVERED_ITEM,),
        13: (c.EXCLUDED_NO_COVERED_ITEM,),
        14: (c.EXCLUDED_NO_COVERED_ITEM,),
        15: (
            c.EXCLUDED_NOT_LISTED,
            c.EXCLUDED_OUTSIDE_DELIVERY_AREA,
            c.EXCLUDED_INVITATION_EXISTS,
            c.EXCLUDED_CONFLICT_OF_INTEREST,
            c.EXCLUDED_NO_COVERED_ITEM,
        ),
        16: (),
    }
    assert {n: parity.of(org_of(n)).excluded for n in expected} == expected
    assert set(ids(parity.suggestions[50])) == {
        org_of(6),
        org_of(7),
        org_of(10),
        org_of(16),
    }


@rows("I2")
async def test_i2_matches_the_directory_governorate_filter(db_session):
    """A-8.4: the matcher's local I2 agrees with the directory's filter on
    the listed factories."""
    factories = [
        factory(1, [cap(1)]),
        factory(2, [cap(2)], governorate=ALEX),
        factory(3, [cap(3)], governorate=None, coverage=(CAIRO, GIZA)),
        factory(4, [cap(4)], governorate=GIZA, coverage_all=True),
        factory(5, [cap(5)], governorate=None),
        factory(6, [cap(6)], governorate=ALEX, coverage=(GIZA,)),
    ]
    w = world([item()], factories, label="i2")
    for delivery in (CAIRO, ALEX, GIZA):
        wd = dataclasses.replace(w, delivery=delivery, label=f"i2-{delivery.hex[-2:]}")
        parity = await check(db_session, wd)
        page = await directory_service.search(
            db_session,
            packaging_type_id=None,
            governorate_id=delivery,
            q=None,
            after=None,
            limit=50,
        )
        directory = {UUID(str(entry.organization_id)) for entry in page.items}
        served = {
            e.organization_id
            for e in parity.evaluations
            if c.EXCLUDED_OUTSIDE_DELIVERY_AREA not in e.excluded
        }
        assert served == directory
        await db_session.rollback()


@rows("null-delivery")
async def test_an_rfq_without_delivery_governorate_serves_only_coverage_all(db_session):
    """Outside the oracle's domain (it needs a delivery governorate): the
    SQL treats an unset target as served only by ``coverage_all``, never
    NULL."""
    w = world(
        [item()],
        [
            factory(1, [cap(1)]),
            factory(2, [cap(2)], governorate=None, coverage_all=True),
        ],
        delivery=None,
        label="no-delivery",
    )
    await write_world(db_session, w)
    evaluations = await sql_evaluations(db_session, w)
    excluded = {e.organization_id: e.excluded for e in evaluations}
    assert excluded == {org_of(1): (c.EXCLUDED_OUTSIDE_DELIVERY_AREA,), org_of(2): ()}


@rows("DT-29", "DT-30")
async def test_dt29_dt30_one_row_per_organization_and_limit_after_ordering(db_session):
    caps_for = lambda n: [cap(10 * n + k, sort_order=k) for k in range(3)]
    factories = [factory(n, caps_for(n)) for n in range(1, 6)]
    parity = await check(
        db_session, world([item(1), item(2)], factories, label="limit")
    )
    assert len(parity.evaluations) == len(
        {e.organization_id for e in parity.evaluations}
    )
    for limit in LIMITS:
        assert parity.suggestions[limit] == parity.evaluations[:limit]
    with pytest.raises(ValueError, match="limit"):
        query.suggestions(RFQ, BUYER, limit=0)
    with pytest.raises(ValueError, match="limit"):
        query.suggestions(RFQ, BUYER, limit=True)


@rows("DT-31", "collation-ties")
async def test_dt31_keys_then_database_name_order_then_id(db_session):
    """Keys first; equal keys order by the database's name order (identical
    names, Arabic with and without diacritics, Latin/Arabic mixes, case),
    then by ID."""
    names = [
        "مصنع النور",
        "مَصْنَع النُّور",
        "Alpha",
        "alpha",
        "مصنع النور",  # identical to the first: the ID decides
        "Alpha مصنع",
        "Ωmega",
        "Zeta",
    ]
    same_keys = [
        factory(n, [cap(n)], name=name) for n, name in enumerate(names, start=1)
    ]
    better = factory(
        20, [cap(20), cap(21, packaging=BAG, product_type=SHOE)], name="ZZZ"
    )
    w = world(
        [item(1), item(2, packaging=BAG, product_type=SHOE)],
        [*same_keys, better],
        label="ties",
    )
    parity = await check(db_session, w)
    order = ids(parity.suggestions[50])
    assert order[0] == org_of(20)  # K1 = 2 beats every name
    db_order = list(
        await db_session.scalars(
            select(Organizations.id)
            .where(Organizations.id.in_([f.org_id for f in same_keys]))
            .order_by(Organizations.name, Organizations.id)
        )
    )
    assert order[1:] == db_order
    twins = [org_of(1), org_of(5)]
    assert [o for o in order if o in twins] == sorted(twins)


KEY_CASES = {
    # K1 decides before K1+U: (2, 2, 2, 2) above (1, 4, 4, 4).
    "K1": (
        [
            item(1),
            item(2, product_type=CAKE),
            *(item(n, packaging=BAG, product_type=None) for n in (3, 4, 5)),
        ],
        [cap(1), cap(2, product_type=CAKE)],
        [cap(3), cap(4, packaging=BAG, product_type=SHOE)],
        (2, 2, 2, 2),
        (1, 4, 4, 4),
    ),
    # K1+U decides before K1+U+B: (1, 2, 2, 2) above (1, 1, 3, 1).
    "K1+U": (
        [
            item(1),
            item(2, packaging=BAG, product_type=None),
            item(3, product_type=CAKE),
            item(4, product_type=CAKE),
        ],
        [cap(1), cap(2, packaging=BAG, product_type=SHOE)],
        [cap(3), cap(4, product_type=None)],
        (1, 2, 2, 2),
        (1, 1, 3, 1),
    ),
    # K1+U+B decides before C: (1, 1, 3, 0) above (1, 1, 2, 1).
    "K1+U+B": (
        [
            item(1),
            item(2, product_type=CAKE),
            item(3, packaging=BAG, product_type=SHOE),
        ],
        [
            cap(1, materials=(PET,)),
            cap(2, product_type=None, materials=(PET,)),
            cap(3, packaging=BAG, product_type=None, materials=(PET,)),
        ],
        [cap(4), cap(5, product_type=None)],
        (1, 1, 3, 0),
        (1, 1, 2, 1),
    ),
}


@rows("DT-31")
@pytest.mark.parametrize("key", list(KEY_CASES))
async def test_dt31_each_key_decides_before_the_next(db_session, key):
    """The expected winner has the later name and the higher ID, so only
    the key named can put it first; swapping it with the next key cannot."""
    items, winner_caps, loser_caps, winner_keys, loser_keys = KEY_CASES[key]
    winner = factory(2, winner_caps, name="Zulu")
    loser = factory(1, loser_caps, name="Alpha")
    parity = await check(db_session, world(items, [loser, winner], label=f"key-{key}"))
    ranked = parity.suggestions[50]
    assert ids(ranked) == [org_of(2), org_of(1)]
    assert [e.keys for e in ranked] == [winner_keys, loser_keys]


# ───────────────────── PT1 to PT11 ─────────────────────


@rows("PT1")
async def test_pt1_explicit_type_everything_met_is_confirmed_and_counts(db_session):
    parity = await check(db_session, world([item()], [factory(1, [cap()])]))
    e = parity.of(org_of(1))
    assert (e.items[0].fit, e.items[0].product_type, e.k1) == (
        c.FIT_CONFIRMED,
        c.PRODUCT_TYPE_CONFIRMED,
        1,
    )


@rows("PT2")
async def test_pt2_blank_capability_is_possible_never_confirmed_and_never_counts(
    db_session,
):
    parity = await check(
        db_session, world([item()], [factory(1, [cap(product_type=None)])])
    )
    e = parity.of(org_of(1))
    assert (e.items[0].fit, e.k1, e.b) == (c.FIT_POSSIBLE, 0, 1)


@rows("PT3", "PT4")
@pytest.mark.parametrize("cap_type", [PIZZA, None], ids=["PT3", "PT4"])
async def test_pt3_pt4_untyped_item_can_be_confirmed_never_counts_k1(
    db_session, cap_type
):
    parity = await check(
        db_session,
        world([item(product_type=None)], [factory(1, [cap(product_type=cap_type)])]),
    )
    e = parity.of(org_of(1))
    assert (e.items[0].fit, e.k1, e.u) == (c.FIT_CONFIRMED, 0, 1)


@rows("PT5")
async def test_pt5_different_product_types_never_match(db_session):
    assert (
        await single(db_session, item(product_type=PIZZA), cap(product_type=CAKE))
    ).fit == c.FIT_NONE


@rows("PT6")
async def test_pt6_below_minimum_explicit_loses_to_blank_that_meets(db_session):
    caps = [cap(1, moq=5000), cap(2, product_type=None, moq=10)]
    parity = await check(db_session, world([item()], [factory(1, caps)]))
    e = parity.of(org_of(1))
    assert (e.items[0].product_type, e.k1, e.b, e.below_minimum) == (
        c.PRODUCT_TYPE_NOT_STATED,
        0,
        1,
        0,
    )


@rows("PT7")
async def test_pt7_explicit_possible_beats_blank_all_met_and_counts(db_session):
    caps = [cap(1, product_type=None), cap(2, materials=(PET,))]
    parity = await check(db_session, world([item()], [factory(1, caps)]))
    e = parity.of(org_of(1))
    assert (e.items[0].rank, e.k1) == (c.RANK_POSSIBLE_TYPE_CONFIRMED, 1)


@rows("PT8")
async def test_pt8_untyped_rfq_orders_by_coverage_then_confirmed_then_name_and_id(
    db_session,
):
    items = [item(1, product_type=None), item(2, packaging=BAG, product_type=None)]
    factories = [
        factory(
            1,
            [cap(1), cap(2, packaging=BAG, product_type=SHOE, materials=(PET,))],
            name="Zed",
        ),
        factory(2, [cap(3)], name="Same"),
        factory(3, [cap(4, materials=(PET,))], name="Same"),
        factory(4, [cap(5, materials=(PET,))], name="Same"),
    ]
    parity = await check(db_session, world(items, factories))
    assert ids(parity.suggestions[50]) == [org_of(1), org_of(2), org_of(3), org_of(4)]


@rows("PT9")
@pytest.mark.parametrize("seed", range(12))
async def test_pt9_small_seeded_worlds(db_session, seed):
    """A few seeded worlds in the ordinary suite; Tier 2 runs at least 2,000
    (``test_matching_parity_worlds.py``)."""
    from tests.phase6.test_matching_parity_worlds import generate_world

    w = generate_world(seed)
    await check(db_session, w, context=f"seed={seed} ")


@rows("PT10")
async def test_pt10_pins_the_r4_prime_residual(db_session):
    items = [item(1, product_type=PIZZA), item(2, product_type=CAKE)]
    x = factory(1, [cap(1), cap(2)], name="A")
    y = factory(2, [cap(3), cap(4, product_type=None)], name="B")
    parity = await check(db_session, world(items, [x, y]))
    assert ids(parity.suggestions[50]) == [org_of(2), org_of(1)]
    assert [e.keys for e in parity.suggestions[50]] == [(1, 1, 2, 1), (1, 1, 1, 1)]


@rows("PT11")
@pytest.mark.parametrize(
    ("quantity", "materials", "fit"),
    [
        ("1000", (KRAFT,), c.FIT_CONFIRMED),
        ("1000", (PET,), c.FIT_POSSIBLE),
        ("1", (KRAFT,), c.FIT_BELOW_MINIMUM),
    ],
)
async def test_pt11_not_applicable_items_never_count_toward_k1(
    db_session, quantity, materials, fit
):
    items = [
        item(1, product_type=None, quantity=quantity),
        item(2, product_type=None, packaging=BAG),
    ]
    parity = await check(
        db_session, world(items, [factory(1, [cap(materials=materials)])])
    )
    e = parity.of(org_of(1))
    assert (e.items[0].fit, e.items[1].fit, e.k1) == (fit, c.FIT_NONE, 0)


# ───────────────────── the statement itself ─────────────────────


async def test_the_statement_is_read_only_and_names_no_capability(db_session):
    statement = query.suggestions(RFQ, BUYER, limit=5)
    sql = str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    ).upper()
    for verb in ("INSERT", "UPDATE", "DELETE", "FOR UPDATE", "FOR SHARE"):
        assert verb not in sql
    names = {col.name for col in statement.selected_columns}
    assert not any("capab" in n for n in names), names
    assert names == {
        "organization_id",
        "name_rank",
        *adapter.ITEM_COLUMNS,
        *adapter.COUNT_COLUMNS,
        "excluded",
    }


def test_every_row_has_a_named_case():
    assert sorted(ROWS - COVERED) == []
