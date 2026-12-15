"""Step 5.2: ``sourcing.close_due`` records deadline closes (PD5-44)."""

import uuid

from sqlalchemy import select

from packly.modules.sourcing import closing
from packly.modules.sourcing.models import Rfq
from tests.phase5.conftest import make_due, published_rfq


class _Ctx:
    def __init__(self, sessions):
        self.sessions = sessions


async def test_close_due_records_closes(client, db_session, actors, vocab):
    from sqlalchemy.ext.asyncio import async_sessionmaker

    rfq = await published_rfq(client, actors, vocab)
    open_rfq = await published_rfq(client, actors, vocab)
    await make_due(db_session, rfq["id"])
    sessions = async_sessionmaker(
        bind=await db_session.connection(), expire_on_commit=False
    )
    result = await closing.close_due(_Ctx(sessions), closing.NoPayload())
    assert result["closed"] >= 1
    db_session.expire_all()
    closed = await db_session.get(Rfq, uuid.UUID(rfq["id"]))
    assert closed is not None and closed.status == "closed"
    still = await db_session.scalar(
        select(Rfq.status).where(Rfq.id == uuid.UUID(open_rfq["id"]))
    )
    assert still == "published"
