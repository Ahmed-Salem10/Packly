"""Row locks in the global order (architecture section 4.1):

idempotency key → organization rows (FOR SHARE, sorted) → RFQ → invitation
→ quotation → award → order.

Every transaction takes the subset it needs in this order, then reads the
database clock (``clock.db_clock``). IDs needed for later locks are read
without locks first; every locked row is re-read (``populate_existing``).
Organization rows are locked ``FOR SHARE``, never ``FOR KEY SHARE``: only a
share lock blocks a concurrent ``UPDATE … SET verified`` and the identity
member changes, which lock the organization row ``FOR UPDATE``.
"""

import uuid
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packly.modules.identity.models import Organizations
from packly.modules.sourcing.models import Rfq


async def share_organizations(
    session: AsyncSession, org_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, Organizations]:
    """Lock organization rows FOR SHARE, sorted by ID (deadlock-free)."""
    found: dict[uuid.UUID, Organizations] = {}
    for org_id in sorted(set(org_ids)):
        row = await session.scalar(
            select(Organizations)
            .where(Organizations.id == org_id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
        if row is not None:
            found[org_id] = row
    return found


async def lock_rfq(
    session: AsyncSession,
    rfq_id: uuid.UUID,
    buyer_org_id: uuid.UUID | None = None,
    *,
    shared: bool = False,
) -> Rfq | None:
    """The RFQ, locked exclusively (RFQ-level writes) or shared (factory-side
    writes, so factories do not block each other but cannot interleave with
    a close, cancel or award). Filtered by the buyer organization when given."""
    query = select(Rfq).where(Rfq.id == rfq_id)
    if buyer_org_id is not None:
        query = query.where(Rfq.buyer_org_id == buyer_org_id)
    return await session.scalar(
        query.with_for_update(read=shared).execution_options(populate_existing=True)
    )


async def lock_invitation(
    session: AsyncSession, invitation_id: uuid.UUID, *, shared: bool = False
):
    """Step 5.2: an invitation (after its RFQ), re-read under the lock."""
    from packly.modules.sourcing.models import RfqInvitation

    return await session.scalar(
        select(RfqInvitation)
        .where(RfqInvitation.id == invitation_id)
        .with_for_update(read=shared)
        .execution_options(populate_existing=True)
    )


async def lock_quotation(session: AsyncSession, invitation_id: uuid.UUID):
    """Step 5.2: the quotation of an invitation (after the invitation)."""
    from packly.modules.sourcing.models import Quotation

    return await session.scalar(
        select(Quotation)
        .where(Quotation.invitation_id == invitation_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
