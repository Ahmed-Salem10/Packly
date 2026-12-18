"""Insert ``generator.Data`` (Phase 6A.7 benchmark).

Plain bulk inserts through the ORM models; every constraint is the
schema's own. RFQs are inserted as drafts and then published in one
statement, the way the matching tests do it (the publish CHECK needs the
packaging type, target date, publish time and deadline together). The
deadline is 30 days ahead, so the RFQs stay open for the whole run.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from sqlalchemy import insert, text
from sqlalchemy.ext.asyncio import AsyncSession

from packly.modules.catalog.models import (
    Capability,
    CapabilityValue,
    Factory,
    FactoryKind,
    FactoryValue,
)
from packly.modules.catalog.vocabulary.models import LegacyValue, VocabularyValue
from packly.modules.identity.models import (
    Memberships,
    MembershipType,
    Organizations,
    OrgType,
    Users,
)
from packly.modules.sourcing.models import Rfq, RfqItem
from packly.modules.verification.models import VerificationGrant
from tools.bench.generator import Data

BATCH = 5000

# Insertion order (foreign keys first).
MODELS: tuple[tuple[str, Any], ...] = (
    ("vocabulary_values", VocabularyValue),
    ("users", Users),
    ("organizations", Organizations),
    ("verification_grants", VerificationGrant),
    ("memberships", Memberships),
    ("factories", Factory),
    ("factory_values", FactoryValue),
    ("capabilities", Capability),
    ("capability_values", CapabilityValue),
    ("catalog_legacy_values", LegacyValue),
    ("rfqs", Rfq),
    ("rfq_items", RfqItem),
)

ENUMS: dict[str, dict[str, Any]] = {
    "organizations": {"type": OrgType},
    "memberships": {"role": MembershipType},
    "factories": {"kind": FactoryKind},
}


def _coerce(table: str, row: dict[str, Any]) -> dict[str, Any]:
    enums = ENUMS.get(table, {})
    return {k: enums[k](v) if k in enums else v for k, v in row.items()}


def _batches(table: str, rows: list[dict[str, Any]]) -> Iterable[list[dict[str, Any]]]:
    for start in range(0, len(rows), BATCH):
        yield [_coerce(table, r) for r in rows[start : start + BATCH]]


async def write(db: AsyncSession, data: Data) -> None:
    for table, model in MODELS:
        for batch in _batches(table, data.rows.get(table, [])):
            await db.execute(insert(model), batch)
        if table == "verification_grants":
            await db.execute(
                text(
                    "UPDATE organizations o SET verified = true, verification_grant_id = g.id"
                    " FROM verification_grants g WHERE g.organization_id = o.id"
                )
            )
    rfq_ids = [r["id"] for r in data.rows.get("rfqs", [])]
    if rfq_ids:
        await db.execute(
            text(
                "UPDATE rfqs SET status = 'published', target_delivery_date = current_date + 60,"
                " published_at = clock_timestamp() - interval '1 hour',"
                " quote_deadline = clock_timestamp() + interval '30 days' WHERE id = ANY(:ids)"
            ),
            {"ids": rfq_ids},
        )
    invitations = data.rows.get("rfq_invitations", [])
    for start in range(0, len(invitations), BATCH):
        await db.execute(
            text(
                "INSERT INTO rfq_invitations (id, rfq_id, buyer_org_id, factory_org_id, status, invited_at)"
                " VALUES (:id, :rfq_id, :buyer_org_id, :factory_org_id, :status, clock_timestamp())"
            ),
            invitations[start : start + BATCH],
        )
