"""What the buyer may see of quotations (PD5-21, PD5-41, PD5-57 b;
architecture section 5.2).

Open quotations, no sealed period: from publication on, in every RFQ state,
the buyer reads each ``submitted`` quotation's current revision and its
superseded revisions, and every previously submitted revision of a
``withdrawn`` quotation (labelled by ``offer_state``). Never a draft: a
quotation that was never submitted does not exist for the buyer (404), and
draft revisions are never served. Every lookup is filtered by the path
organization in the same query, so another organization's IDs answer 404.
"""

import uuid

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core.errors import NotFound
from packly.modules.files.models import Files
from packly.modules.sourcing.models import (
    Quotation,
    QuotationAttachment,
    QuotationRevision,
    Rfq,
)

VISIBLE_QUOTATION = ("submitted", "withdrawn")
VISIBLE_REVISION = ("submitted", "superseded")


def quotation_visible(quotation: Quotation) -> bool:
    return quotation.status in VISIBLE_QUOTATION


def revision_visible(revision: QuotationRevision, quotation: Quotation) -> bool:
    return quotation_visible(quotation) and revision.status in VISIBLE_REVISION


async def buyer_quotation(
    db: AsyncSession, org_id: uuid.UUID, rfq_id: uuid.UUID, quotation_id: uuid.UUID
) -> tuple[Rfq, Quotation]:
    row = (
        await db.execute(
            select(Rfq, Quotation)
            .join(Quotation, Quotation.rfq_id == Rfq.id)
            .where(
                Rfq.id == rfq_id,
                Rfq.buyer_org_id == org_id,
                Quotation.id == quotation_id,
                Quotation.buyer_org_id == org_id,
                Quotation.status.in_(VISIBLE_QUOTATION),
            )
        )
    ).one_or_none()
    if row is None:
        raise NotFound("quotation")
    return row[0], row[1]


async def buyer_revision(
    db: AsyncSession,
    org_id: uuid.UUID,
    rfq_id: uuid.UUID,
    quotation_id: uuid.UUID,
    revision_id: uuid.UUID,
) -> tuple[Rfq, Quotation, QuotationRevision]:
    rfq, quotation = await buyer_quotation(db, org_id, rfq_id, quotation_id)
    revision = await db.scalar(
        select(QuotationRevision).where(
            QuotationRevision.id == revision_id,
            QuotationRevision.quotation_id == quotation.id,
            QuotationRevision.status.in_(VISIBLE_REVISION),
        )
    )
    if revision is None:
        raise NotFound("revision")
    return rfq, quotation, revision


async def buyer_attachment(
    db: AsyncSession,
    org_id: uuid.UUID,
    rfq_id: uuid.UUID,
    quotation_id: uuid.UUID,
    revision_id: uuid.UUID,
    file_id: uuid.UUID,
) -> tuple[Quotation, Files]:
    """E32 (architecture 5.3), one query: a file of a submitted or superseded
    revision of a submitted or withdrawn quotation on the path
    organization's RFQ, owned by the quotation's factory and still active."""
    row = (
        await db.execute(
            select(Quotation, Files)
            .join(Rfq, Rfq.id == Quotation.rfq_id)
            .join(
                QuotationRevision,
                and_(
                    QuotationRevision.quotation_id == Quotation.id,
                    QuotationRevision.id == revision_id,
                ),
            )
            .join(
                QuotationAttachment,
                and_(
                    QuotationAttachment.revision_id == QuotationRevision.id,
                    QuotationAttachment.file_id == file_id,
                ),
            )
            .join(
                Files,
                and_(
                    Files.id == QuotationAttachment.file_id,
                    Files.organization_id == Quotation.factory_org_id,
                ),
            )
            .where(
                Rfq.id == rfq_id,
                Rfq.buyer_org_id == org_id,
                Quotation.id == quotation_id,
                Quotation.status.in_(VISIBLE_QUOTATION),
                QuotationRevision.status.in_(VISIBLE_REVISION),
                Files.status == "active",
            )
        )
    ).one_or_none()
    if row is None:
        raise NotFound("file")
    return row[0], row[1]
