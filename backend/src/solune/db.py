"""Async engine/session helpers and FTS bootstrap."""

from __future__ import annotations

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

FTS_DDL = (
    "CREATE VIRTUAL TABLE IF NOT EXISTS media_fts USING fts5(item_id UNINDEXED, text, tokenize='unicode61')",
    "CREATE VIRTUAL TABLE IF NOT EXISTS media_fts_py USING fts5("
    "item_id UNINDEXED, pinyin, initials, tokenize='trigram')",
)


def create_engine(url: str) -> AsyncEngine:
    kwargs: dict = {"echo": False}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"timeout": 30}
    engine = create_async_engine(url, **kwargs)
    if url.startswith("sqlite"):

        @event.listens_for(engine.sync_engine, "connect")
        def _set_sqlite_pragma(dbapi_conn, _connection_record) -> None:  # type: ignore[no-untyped-def]
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=15000")
            cursor.close()

    return engine


def create_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False, autoflush=False)


async def ensure_fts(engine: AsyncEngine) -> None:
    """Create FTS5 virtual tables if missing."""

    async with engine.begin() as conn:
        for ddl in FTS_DDL:
            await conn.execute(text(ddl))
