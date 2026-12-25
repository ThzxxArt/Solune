"""Async engine/session helpers and dialect-aware full-text search bootstrap."""

from __future__ import annotations

from typing import Any

from sqlalchemy import event, text
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

FTS_DDL = (
    "CREATE VIRTUAL TABLE IF NOT EXISTS media_fts USING fts5(item_id UNINDEXED, text, tokenize='unicode61')",
    "CREATE VIRTUAL TABLE IF NOT EXISTS media_fts_py USING fts5("
    "item_id UNINDEXED, pinyin, initials, tokenize='trigram')",
)

POSTGRES_FTS_DDL = (
    "CREATE TABLE IF NOT EXISTS media_fts (item_id VARCHAR(36) PRIMARY KEY, text TEXT NOT NULL DEFAULT '')",
    "CREATE TABLE IF NOT EXISTS media_fts_py ("
    "item_id VARCHAR(36) PRIMARY KEY, pinyin TEXT NOT NULL DEFAULT '', initials TEXT NOT NULL DEFAULT '')",
    "CREATE INDEX IF NOT EXISTS ix_media_fts_tsv ON media_fts USING GIN (to_tsvector('simple', text))",
    "CREATE INDEX IF NOT EXISTS ix_media_fts_py_pinyin ON media_fts_py (pinyin text_pattern_ops)",
    "CREATE INDEX IF NOT EXISTS ix_media_fts_py_initials ON media_fts_py (initials text_pattern_ops)",
)


def fts_ddl_for_dialect(dialect: str) -> tuple[str, ...]:
    """Return the FTS bootstrap statements for ``sqlite`` or ``postgresql``."""

    name = (dialect or "").lower()
    if name in {"postgres", "postgresql"}:
        return POSTGRES_FTS_DDL
    return FTS_DDL


def create_engine(url: str) -> AsyncEngine:
    kwargs: dict = {"echo": False}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"timeout": 30}
    elif url.startswith("postgresql"):
        kwargs["pool_pre_ping"] = True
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
    """Create FTS tables/indexes appropriate for the connected database dialect."""

    ddl = fts_ddl_for_dialect(engine.dialect.name)
    async with engine.begin() as conn:
        for statement in ddl:
            await conn.execute(text(statement))


async def upsert_row(
    session: AsyncSession,
    model: Any,
    values: dict[str, Any],
    *,
    index_elements: list[Any],
    update_columns: list[str],
) -> None:
    """Insert or update a row atomically on SQLite and PostgreSQL.

    Concurrent cache writers (plugin KV caches, metadata caches) race when they use a
    SELECT-then-INSERT pattern; a single dialect-native ``ON CONFLICT`` statement
    avoids integrity errors and lost updates on both supported databases. Passing an
    empty ``update_columns`` uses ``DO NOTHING`` for idempotent inserts (favorites,
    subscriptions).
    """

    bind = session.get_bind()
    dialect = str(getattr(getattr(bind, "dialect", None), "name", "sqlite") or "sqlite").lower()
    insert_fn = postgresql_insert if dialect in {"postgres", "postgresql"} else sqlite_insert
    statement = insert_fn(model).values(**values)
    if not update_columns:
        statement = statement.on_conflict_do_nothing(index_elements=index_elements)
    else:
        statement = statement.on_conflict_do_update(
            index_elements=index_elements,
            set_={column: getattr(statement.excluded, column) for column in update_columns},
        )
    await session.execute(statement)
