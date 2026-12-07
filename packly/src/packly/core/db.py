from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from packly.core.config import get_settings
from packly.core.tls import database_connect_args

_settings = get_settings()

# Production: connect_args carries a verifying TLS context (Step 2.8, H1).
# Settings refuse TLS parameters in a production DATABASE_URL, and
# SQLAlchemy applies connect_args over URL parameters in any case.
engine = create_async_engine(
    _settings.database_url,
    echo=False,
    pool_pre_ping=True,
    connect_args=database_connect_args(_settings),
)

sessionlocal = async_sessionmaker(
    autocommit=False, expire_on_commit=False, autoflush=False, bind=engine
)


async def get_db() -> AsyncIterator[AsyncSession]:
    async with sessionlocal() as session:
        yield session
