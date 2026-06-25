from __future__ import annotations

import asyncio
import logging

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from app.models import Base, Product, Setting

logger = logging.getLogger(__name__)
DEFAULT_VOLUMES = (10, 20, 30, 50, 100, 200)


def create_engine(database_url: str) -> AsyncEngine:
    kwargs: dict = {"pool_pre_ping": True}
    if database_url.startswith("postgresql+asyncpg://"):
        kwargs.update(pool_size=5, max_overflow=5, pool_recycle=300)
    return create_async_engine(database_url, **kwargs)


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker:
    return async_sessionmaker(engine, expire_on_commit=False)


async def initialize_database(engine: AsyncEngine, sessions: async_sessionmaker) -> None:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    async with sessions() as session:
        async with session.begin():
            existing = set((await session.scalars(select(Product.volume_gb))).all())
            for volume in DEFAULT_VOLUMES:
                if volume not in existing:
                    session.add(Product(title=f"بسته {volume} گیگ", volume_gb=volume, price_toman=0, active=True))
            defaults = {
                "card_number": "تنظیم نشده",
                "card_holder": "تنظیم نشده",
                "min_topup_toman": "10000",
            }
            for key, value in defaults.items():
                if await session.get(Setting, key) is None:
                    session.add(Setting(key=key, value=value))


async def wait_for_database(
    engine: AsyncEngine,
    sessions: async_sessionmaker,
    retries: int,
    delay_seconds: int,
) -> None:
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            async with engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
            await initialize_database(engine, sessions)
            logger.info("Database connection established and schema initialized")
            return
        except Exception as exc:  # pragma: no cover - exercised in production startup
            last_error = exc
            logger.warning("Database attempt %s/%s failed: %s", attempt, retries, exc)
            if attempt < retries:
                await asyncio.sleep(delay_seconds)
    raise RuntimeError("Could not connect to the database after all retries") from last_error
