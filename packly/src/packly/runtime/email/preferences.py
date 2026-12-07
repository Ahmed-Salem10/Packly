"""Email preference lookup. Step 3.4 default: every category is enabled.
Step 3.5 replaces this with the notification_preferences table."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession


async def email_enabled(
    session: AsyncSession, user_id: uuid.UUID, category: str
) -> bool:
    return True
