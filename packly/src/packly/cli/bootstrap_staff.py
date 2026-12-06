"""Create Packly's staff organization and its first owner. OPERATOR COMMAND.

Phase 2 plan 1.8 (fix F), Step 2.7 design 5::

    python -m packly.cli.bootstrap_staff --email <address>

In ONE transaction: the user must exist with a verified email (registered
through the sign-in code); no staff organization may exist yet (the database
allows one: ``uq_organizations_one_staff``); then the staff organization and
the user's ``owner`` membership are created and ``staff.bootstrapped`` is
recorded with actor ``system`` and the operating-system user. It works once:
every later staff change goes through the staff organization's audited
endpoints. Running it needs the database credentials, which already allow
anything, so it opens no new access path. Prints only a masked email.

Exit codes: 0 done; 2 no such verified user; 3 a staff organization exists.
"""

import argparse
import asyncio
import getpass
import re
import sys
import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

STAFF_ORG_NAME = "Packly"
EXIT_NO_USER = 2
EXIT_STAFF_EXISTS = 3
_OS_USER = re.compile(r"[^A-Za-z0-9_.\-]")


class BootstrapRefused(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


def os_user() -> str:
    """The OS account, reduced to the audit value rule, else ``unknown``."""
    try:
        name = getpass.getuser()
    except Exception:  # noqa: BLE001 (no account name is not an error here)
        return "unknown"
    cleaned = _OS_USER.sub("", name)[:64]
    return cleaned or "unknown"


async def bootstrap(session: AsyncSession, email: str, operator: str) -> uuid.UUID:
    """Returns the staff organization id; raises ``BootstrapRefused``."""
    from packly.core import audit
    from packly.modules.identity.models import MembershipType, Organizations, OrgType
    from packly.modules.identity.repository import (
        MembershipRepository,
        OrganizationRepository,
        UserRepository,
    )

    try:
        user = await UserRepository(session).get_user_by_email(email)
        if user is None or user.email_verified_at is None:
            raise BootstrapRefused(
                EXIT_NO_USER, "No registered user with a verified email."
            )
        user_id = user.id
        existing = await session.scalar(
            select(Organizations.id).where(Organizations.type == OrgType.staff)
        )
        if existing is not None:
            raise BootstrapRefused(
                EXIT_STAFF_EXISTS, "A staff organization already exists."
            )
        org = await OrganizationRepository(session).create_organization(
            STAFF_ORG_NAME, OrgType.staff, None
        )
        org_id = org.id
        await MembershipRepository(session).create_membership(
            user_id, org_id, MembershipType.owner
        )
        audit.record(
            session,
            action="staff.bootstrapped",
            target_type="organization",
            target_id=org_id,
            actor_user_id=None,  # actor_type "system"
            organization_id=org_id,
            target_user_id=user_id,
            metadata={"os_user": operator},
        )
        await session.commit()
        return org_id
    except IntegrityError as exc:
        await session.rollback()
        if "uq_organizations_one_staff" in str(exc.orig):
            raise BootstrapRefused(
                EXIT_STAFF_EXISTS, "A staff organization already exists."
            ) from None
        raise
    except Exception:
        await session.rollback()
        raise


async def _run(email: str) -> uuid.UUID:
    from packly.core.db import engine, sessionlocal

    try:
        async with sessionlocal() as session:
            return await bootstrap(session, email, os_user())
    finally:
        await engine.dispose()


def main(argv: list[str]) -> int:
    from packly.modules.identity.utils.email import mask_email

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--email", required=True)
    args = parser.parse_args(argv)
    try:
        org_id = asyncio.run(_run(args.email))
    except BootstrapRefused as refused:
        print(f"refused: {refused}", file=sys.stderr)
        return refused.code
    print(f"staff organization {org_id} created; owner {mask_email(args.email)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
