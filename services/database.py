from collections.abc import AsyncIterator

from sqlalchemy import text
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from config import settings

engine = create_async_engine(
    URL.create(
        "postgresql+asyncpg",
        username=settings.postgres_user,
        password=settings.postgres_password,
        host=settings.postgres_host,
        port=settings.postgres_port,
        database=settings.postgres_database,
    ),
    pool_pre_ping=True,
    pool_timeout=5,
    echo=False,
    hide_parameters=True,
    connect_args={
        "timeout": 5,
        "command_timeout": 10,
        "server_settings": {"timezone": "UTC"},
    },
)
async_session = async_sessionmaker(engine, expire_on_commit=False)


async def database_ping() -> bool:
    async with engine.connect() as conn:
        await conn.execute(text("SELECT id FROM task_outbox LIMIT 0"))
        return True


async def get_db() -> AsyncIterator[AsyncSession]:
    # The domain layer owns transaction boundaries, including read-only requests.
    async with async_session() as session:
        yield session
