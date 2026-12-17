"""Seeded data for the suggestions benchmark (Phase 6A.7, plan v2 4.1, E8).

Pure and deterministic: ``build(Params(...))`` returns the same rows for the
same parameters on every machine (``random.Random(seed)``, ids from
``uuid5``). No I/O here; ``writer.py`` inserts the rows.

Every distribution parameter is a field of ``Params`` and is written into
the benchmark artifact's header (``Params.header()``).

Distributions (plan v2 4.1):

* listed factories F, plus ``noise_share`` × F unlisted, unverified or
  inactive ones;
* factory governorate uniform; coverage 60% own only, 25% own plus
  U{1..5} others, 15% all governorates;
* capabilities per factory 1 + Geometric(mean 4), at most 200; exactly 1% of
  the listed factories have 200 (``factory_max_capabilities``);
* packaging type Zipf(s = 1.1) over the packaging vocabulary; product type
  empty for 30%; ``service`` offering 10%; materials none for 20%, else
  U{1..6}; a legacy archive row for 20%; ``needs_mapping`` with no
  packaging type 2%; MOQ log-uniform 10..100,000 with units piece 70%,
  sheet / kg / carton 10% each;
* per RFQ 0..5 invited listed factories; 1% of listed factories share a
  member with the buyer;
* RFQ pools of ``rfq_pool`` RFQs for each item count, items drawn like
  capabilities (product type on 50%), quantity log-uniform 10..100,000.

The worst case (``worst=True``): every factory serves every governorate
(``coverage_all``) and every RFQ has 50 items on the hottest packaging type.
"""

from __future__ import annotations

import math
import random
import uuid
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from typing import Any

NAMESPACE = uuid.UUID("6a7b3e10-0000-4000-8000-00000000be0c")
UNITS = ("piece", "sheet", "kg", "carton")
NOISE = ("not_opted_in", "not_verified", "inactive")


def uid(*parts: object) -> uuid.UUID:
    return uuid.uuid5(NAMESPACE, ":".join(str(p) for p in parts))


@dataclass(frozen=True)
class Params:
    seed: int = 6001
    listed: int = 1000
    noise_share: float = 0.20
    governorates: int = 27
    packaging_types: int = 12
    product_types_per_packaging: int = 4
    materials: int = 15
    zipf_s: float = 1.1
    coverage_own_only: float = 0.60
    coverage_extra: float = 0.25  # the rest (0.15) is coverage_all
    coverage_extra_max: int = 5
    capability_geometric_mean: float = 4.0
    capability_max: int = 200
    full_share: float = 0.01
    blank_product_type: float = 0.30
    service_share: float = 0.10
    material_empty: float = 0.20
    material_max: int = 6
    legacy_share: float = 0.20
    needs_mapping_share: float = 0.02
    moq_min: int = 10
    moq_max: int = 100_000
    unit_weights: tuple[float, ...] = (0.70, 0.10, 0.10, 0.10)
    invitations_max: int = 5
    conflict_share: float = 0.01
    rfq_pool: int = 50
    rfq_item_counts: tuple[int, ...] = (1, 5, 20, 50)
    item_product_type_share: float = 0.50
    quantity_min: int = 10
    quantity_max: int = 100_000
    worst: bool = False
    worst_items: int = 50

    def header(self) -> dict[str, Any]:
        return {"generator": "tools.bench.generator v1"} | asdict(self)


@dataclass
class Data:
    """Rows keyed by table, in insertion order, plus what the runner needs."""

    rows: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    buyer_org_id: uuid.UUID = field(default_factory=lambda: uid("buyer"))
    buyer_user_id: uuid.UUID = field(default_factory=lambda: uid("buyer", "member"))
    rfqs: dict[str, list[uuid.UUID]] = field(default_factory=dict)  # cell → ids
    hottest_packaging: uuid.UUID | None = None

    def add(self, table: str, row: dict[str, Any]) -> None:
        self.rows.setdefault(table, []).append(row)

    def counts(self) -> dict[str, int]:
        return {table: len(rows) for table, rows in self.rows.items()}


def _zipf_weights(n: int, s: float) -> list[float]:
    return [1 / (k**s) for k in range(1, n + 1)]


def _log_uniform(rng: random.Random, low: int, high: int) -> int:
    return max(
        low, min(high, round(math.exp(rng.uniform(math.log(low), math.log(high)))))
    )


def _geometric_extra(rng: random.Random, mean: float) -> int:
    """Failures before the first success, P(success) = 1 / (1 + mean)."""
    p = 1 / (1 + mean)
    return int(math.log(1 - rng.random()) / math.log(1 - p))


def build(params: Params) -> Data:
    rng = random.Random(params.seed)
    data = Data()

    # Vocabulary of the benchmark's own (codes prefixed, deterministic).
    governorates = [uid("governorate", k) for k in range(params.governorates)]
    packaging = [uid("packaging", k) for k in range(params.packaging_types)]
    product_types = {
        p: [uid("product", k, j) for j in range(params.product_types_per_packaging)]
        for k, p in enumerate(packaging)
    }
    materials = [uid("material", k) for k in range(params.materials)]
    for name, values in (
        ("governorate", governorates),
        ("packaging_type", packaging),
        ("material", materials),
    ):
        for k, v in enumerate(values):
            data.add(
                "vocabulary_values",
                {
                    "id": v,
                    "list_name": name,
                    "code": f"bench_{name[:3]}_{k:03d}",
                    "label_ar": f"قيمة {name} {k}",
                    "parent_id": None,
                    "parent_list": None,
                    "active": True,
                },
            )
    for k, p in enumerate(packaging):
        for j, t in enumerate(product_types[p]):
            data.add(
                "vocabulary_values",
                {
                    "id": t,
                    "list_name": "product_type",
                    "code": f"bench_pro_{k:03d}_{j:02d}",
                    "label_ar": f"منتج {k} {j}",
                    "parent_id": p,
                    "parent_list": "packaging_type",
                    "active": True,
                },
            )
    zipf = _zipf_weights(len(packaging), params.zipf_s)
    data.hottest_packaging = packaging[0]

    def draw_packaging() -> uuid.UUID:
        return rng.choices(packaging, weights=zipf)[0]

    def draw_unit() -> str:
        return rng.choices(UNITS, weights=params.unit_weights)[0]

    # The buyer and its member.
    data.add(
        "users",
        {
            "id": data.buyer_user_id,
            "name": "Bench buyer",
            "email": "bench-buyer@example.com",
        },
    )
    data.add(
        "organizations",
        {
            "id": data.buyer_org_id,
            "name": "Bench buyer",
            "type": "buyer",
            "verified": False,
        },
    )
    data.add(
        "memberships",
        {
            "id": uid("membership", data.buyer_user_id),
            "user_id": data.buyer_user_id,
            "organization_id": data.buyer_org_id,
            "role": "owner",
        },
    )

    noise = round(params.listed * params.noise_share)
    total = params.listed + noise
    full = set(
        rng.sample(range(params.listed), round(params.listed * params.full_share))
    )
    conflicts = set(
        rng.sample(range(params.listed), round(params.listed * params.conflict_share))
    )
    listed_orgs: list[uuid.UUID] = []

    for n in range(total):
        org = uid("factory", n)
        profile = uid("profile", n)
        unlisted = (
            None if n < params.listed else NOISE[(n - params.listed) % len(NOISE)]
        )
        if unlisted is None:
            listed_orgs.append(org)
        data.add(
            "organizations",
            {
                "id": org,
                "name": f"مصنع القياس {n:05d}",
                "type": "factory",
                "verified": False,
            },
        )
        if unlisted != "not_verified":
            data.add(
                "verification_grants",
                {
                    "id": uid("grant", n),
                    "organization_id": org,
                    "kind": "migrated",
                    "granted_seq": 1,
                    "active": True,
                },
            )
        governorate = rng.choice(governorates)
        roll = rng.random()
        coverage_all = (
            params.worst or roll >= params.coverage_own_only + params.coverage_extra
        )
        extra: list[uuid.UUID] = []
        if not coverage_all and roll >= params.coverage_own_only:
            others = [g for g in governorates if g != governorate]
            extra = rng.sample(others, rng.randint(1, params.coverage_extra_max))
        data.add(
            "factories",
            {
                "id": profile,
                "org_id": org,
                "name": f"مصنع القياس {n:05d}",
                "wa_phone": f"+2010{n:08d}",
                "kind": "factory",
                "governorate_id": governorate,
                "active": unlisted != "inactive",
                "rfq_listing": unlisted != "not_opted_in",
                "coverage_all": coverage_all,
            },
        )
        for g in extra:
            data.add(
                "factory_values",
                {"factory_id": profile, "value_id": g, "list_name": "governorate"},
            )
        if n in conflicts:
            shared = uid("shared-member", n)
            data.add(
                "users",
                {
                    "id": shared,
                    "name": "Bench shared",
                    "email": f"bench-shared-{n}@example.com",
                },
            )
            for o in (org, data.buyer_org_id):
                data.add(
                    "memberships",
                    {
                        "id": uid("membership", shared, o),
                        "user_id": shared,
                        "organization_id": o,
                        "role": "member",
                    },
                )

        count = (
            params.capability_max
            if n in full
            else min(
                params.capability_max,
                1 + _geometric_extra(rng, params.capability_geometric_mean),
            )
        )
        for c in range(count):
            cap = uid("capability", n, c)
            needs_mapping = rng.random() < params.needs_mapping_share
            pkg = None if needs_mapping else draw_packaging()
            product = None
            if pkg is not None and rng.random() >= params.blank_product_type:
                product = rng.choice(product_types[pkg])
            data.add(
                "capabilities",
                {
                    "id": cap,
                    "factory_id": profile,
                    "offering": "service"
                    if rng.random() < params.service_share
                    else "product",
                    "packaging_type_id": pkg,
                    "product_type_id": product,
                    "summary": f"قدرة {c}",
                    "moq": _log_uniform(rng, params.moq_min, params.moq_max),
                    "moq_unit": draw_unit(),
                    "lead_days": 7,
                    "sort_order": c,
                    "needs_mapping": needs_mapping,
                },
            )
            if rng.random() >= params.material_empty:
                for m in rng.sample(materials, rng.randint(1, params.material_max)):
                    data.add(
                        "capability_values",
                        {"capability_id": cap, "value_id": m, "list_name": "material"},
                    )
            if rng.random() < params.legacy_share:
                data.add(
                    "catalog_legacy_values",
                    {
                        "id": uid("archive", n, c),
                        "source_table": "capabilities",
                        "source_column": "product_type",
                        "row_id": cap,
                        "original_text": "legacy product type",
                        # The migration's outcome: matched to the stated type,
                        # or unmatched when the capability has none.
                        "result": "exact" if product is not None else "unmatched",
                        "matched_value_id": product,
                    },
                )

    # RFQs: a pool per item count (or the worst case only).
    cells = {f"items{n}": n for n in params.rfq_item_counts}
    if params.worst:
        cells = {f"worst{params.worst_items}": params.worst_items}
    for cell, size in cells.items():
        for r in range(params.rfq_pool):
            rfq = uid("rfq", cell, r)
            data.rfqs.setdefault(cell, []).append(rfq)
            data.add(
                "rfqs",
                {
                    "id": rfq,
                    "buyer_org_id": data.buyer_org_id,
                    "title": f"طلب قياس {cell} {r}",
                    "delivery_governorate_id": rng.choice(governorates),
                    "packaging_type_id": packaging[0],
                },
            )
            for position in range(1, size + 1):
                pkg = packaging[0] if params.worst else draw_packaging()
                product = None
                if rng.random() < params.item_product_type_share:
                    product = rng.choice(product_types[pkg])
                data.add(
                    "rfq_items",
                    {
                        "id": uid("item", rfq, position),
                        "rfq_id": rfq,
                        "buyer_org_id": data.buyer_org_id,
                        "position": position,
                        "name": f"بند {position}",
                        "packaging_type_id": pkg,
                        "product_type_id": product,
                        "quantity": Decimal(
                            _log_uniform(rng, params.quantity_min, params.quantity_max)
                        ),
                        "unit": draw_unit(),
                        "material_id": rng.choice(materials),
                    },
                )
            for f in rng.sample(
                listed_orgs,
                rng.randint(0, min(params.invitations_max, len(listed_orgs))),
            ):
                data.add(
                    "rfq_invitations",
                    {
                        "id": uid("invitation", rfq, f),
                        "rfq_id": rfq,
                        "buyer_org_id": data.buyer_org_id,
                        "factory_org_id": f,
                        "status": "pending",
                    },
                )
    return data
