"""Email preference lookup: the user's notification preferences (Step 3.5)."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession


async def email_enabled(
    session: AsyncSession, user_id: uuid.UUID, category: str
) -> bool:
    from packly.modules.notifications.service import email_enabled as lookup

    return await lookup(session, user_id, category)
