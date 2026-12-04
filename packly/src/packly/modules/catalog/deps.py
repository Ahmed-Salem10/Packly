from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from packly.core.db import get_db
from packly.core.errors import Forbidden
from packly.modules.identity.deps import CurrentUser, current_user
from packly.modules.identity.repository import MembershipRepository


async def require_staff(
    user: Annotated[CurrentUser, Depends(current_user)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> CurrentUser:
    """Authorization: staff = عضو في Organization من نوع staff (يتسأل من الـ DB مش الـ JWT)."""
    if not await MembershipRepository(session).user_is_platform_staff(user.id):
        raise Forbidden("Staff access required")
    return user


StaffUser = Annotated[CurrentUser, Depends(require_staff)]
