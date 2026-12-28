"""Full-text search: jieba tokenization, pinyin initials, Traditional→Simplified.

Supports SQLite FTS5 (default) and PostgreSQL full-text search (``tsvector`` + GIN,
with jieba-space-separated tokens indexed under the ``simple`` configuration plus
prefix-indexed pinyin columns).
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass

import jieba
import structlog
from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from .models import MediaItem
from .naming import like_contains, pinyin_index

jieba.setLogLevel(logging.ERROR)

logger = structlog.get_logger("solune.search")

_ASCII_QUERY_RE = re.compile(r"^[a-z0-9\s]+$")
_TOKEN_CLEAN_RE = re.compile(r"[^\w\u3400-\u9fff]+", re.UNICODE)


@dataclass(slots=True)
class FtsStatement:
    """A parameterized SQL statement plus its bind parameters."""

    sql: str
    params: dict[str, object]


def _quote_sqlite(token: str) -> str:
    return '"' + token.replace('"', '""') + '"'


def _quote_pg(token: str) -> str:
    # Tokens are cleaned by tokenize(); strip tsquery operators defensively.
    safe = re.sub(r"[':&|!()<>\\]", " ", token).strip()
    return safe


def build_fts_statement(dialect: str, tokens: list[str], mode: str, limit: int) -> FtsStatement:
    """Build the dialect-specific full-text query for ``tokens`` joined with AND or OR."""

    cleaned = [token for token in tokens if token]
    if not cleaned:
        return FtsStatement("SELECT item_id FROM media_fts WHERE 1 = 0 LIMIT :lim", {"lim": limit})
    if (dialect or "").lower() in {"postgres", "postgresql"}:
        joiner = " & " if mode == "and" else " | "
        expr = joiner.join(_quote_pg(token) for token in cleaned)
        sql = (
            "SELECT item_id FROM media_fts, "
            "to_tsquery('simple', :expr) AS query "
            "WHERE to_tsvector('simple', text) @@ query "
            "ORDER BY ts_rank(to_tsvector('simple', text), query) DESC LIMIT :lim"
        )
        return FtsStatement(sql, {"expr": expr, "lim": limit})
    joiner = " AND " if mode == "and" else " OR "
    expr = joiner.join(_quote_sqlite(token) for token in cleaned)
    sql = "SELECT item_id FROM media_fts WHERE media_fts MATCH :expr ORDER BY rank LIMIT :lim"
    return FtsStatement(sql, {"expr": expr, "lim": limit})


def build_pinyin_fts_statement(dialect: str, compact: str, limit: int) -> FtsStatement:
    """Build the dialect-specific pinyin MATCH query (SQLite trigram only)."""

    return FtsStatement(
        "SELECT item_id FROM media_fts_py WHERE media_fts_py MATCH :expr ORDER BY rank LIMIT :lim",
        {"expr": _quote_sqlite(compact), "lim": limit},
    )


class SearchService:
    """Maintains the FTS index and answers unified queries."""

    def __init__(self) -> None:
        self._cc = None
        try:
            import opencc

            self._cc = opencc.OpenCC("t2s")
        except Exception as exc:  # pragma: no cover - dependency is pinned
            logger.warning("OpenCC unavailable; Traditional Chinese normalization disabled", error=str(exc))

    @staticmethod
    def dialect_of(session: AsyncSession) -> str:
        """Return the SQL dialect name (``sqlite`` / ``postgresql``) for a session."""

        try:
            bind = session.get_bind()
            name = getattr(getattr(bind, "dialect", None), "name", "sqlite")
            return str(name or "sqlite").lower()
        except Exception:
            return "sqlite"

    # -- normalization -------------------------------------------------------------

    def simplify(self, value: str) -> str:
        if not value or self._cc is None:
            return value or ""
        try:
            return str(self._cc.convert(value))
        except Exception:
            return value

    def tokenize(self, value: str) -> list[str]:
        simplified = self.simplify(value or "").lower()
        if not simplified.strip():
            return []
        tokens: list[str] = []
        for raw in jieba.lcut_for_search(simplified):
            token = _TOKEN_CLEAN_RE.sub("", raw).strip()
            if token:
                tokens.append(token)
        return tokens

    # -- indexing ---------------------------------------------------------------------

    async def index_item(self, session: AsyncSession, item: MediaItem, extra_text: str = "") -> None:
        credits_text = await self._credits_text(session, item.id)
        parts = [
            item.title or "",
            item.original_title or "",
            " ".join(item.aliases or []),
            " ".join(item.genres or []),
            " ".join(item.tags or []),
            (item.overview or "")[:800],
            credits_text,
            extra_text,
        ]
        tokens = self.tokenize("\n".join(p for p in parts if p))
        py_source = " ".join(filter(None, [item.title or "", *(item.aliases or [])]))
        full, initials = pinyin_index(self.simplify(py_source))
        dialect = self.dialect_of(session)

        await self.remove_item(session, item.id)
        if dialect in {"postgres", "postgresql"}:
            await session.execute(
                text(
                    "INSERT INTO media_fts (item_id, text) VALUES (:item_id, :text) "
                    "ON CONFLICT (item_id) DO UPDATE SET text = EXCLUDED.text"
                ),
                {"item_id": item.id, "text": " ".join(tokens)},
            )
            await session.execute(
                text(
                    "INSERT INTO media_fts_py (item_id, pinyin, initials) VALUES (:item_id, :p, :i) "
                    "ON CONFLICT (item_id) DO UPDATE SET pinyin = EXCLUDED.pinyin, initials = EXCLUDED.initials"
                ),
                {"item_id": item.id, "p": full, "i": initials},
            )
        else:
            await session.execute(
                text("INSERT INTO media_fts (item_id, text) VALUES (:item_id, :text)"),
                {"item_id": item.id, "text": " ".join(tokens)},
            )
            await session.execute(
                text("INSERT INTO media_fts_py (item_id, pinyin, initials) VALUES (:item_id, :p, :i)"),
                {"item_id": item.id, "p": full, "i": initials},
            )

    async def remove_items(self, session: AsyncSession, item_ids: list[str]) -> None:
        """Delete many FTS rows with two statements per batch instead of two per item."""

        ids = [str(item_id) for item_id in item_ids if item_id]
        for start in range(0, len(ids), 400):
            chunk = ids[start : start + 400]
            for table in ("media_fts", "media_fts_py"):
                statement = text(f"DELETE FROM {table} WHERE item_id IN :ids").bindparams(
                    bindparam("ids", expanding=True)
                )
                await session.execute(statement, {"ids": chunk})

    async def remove_item(self, session: AsyncSession, item_id: str) -> None:
        await self.remove_items(session, [item_id])

    async def _credits_text(self, session: AsyncSession, item_id: str) -> str:
        rows = await session.execute(
            text(
                "SELECT p.name FROM people p JOIN media_credits c ON c.person_id = p.id WHERE c.item_id = :id"
            ),
            {"id": item_id},
        )
        return " ".join(str(r[0]) for r in rows.all())

    # -- querying --------------------------------------------------------------------

    @staticmethod
    def _quoted(token: str) -> str:
        return '"' + token.replace('"', '""') + '"'

    async def _fts_ids(self, session: AsyncSession, tokens: list[str], mode: str, limit: int) -> list[str]:
        statement = build_fts_statement(self.dialect_of(session), tokens, mode, limit)
        try:
            rows = await session.execute(text(statement.sql), statement.params)
            return [str(r[0]) for r in rows.all()]
        except Exception as exc:
            logger.warning("fts query failed", tokens=tokens, mode=mode, error=str(exc))
            return []

    async def _pinyin_ids(self, session: AsyncSession, compact: str, limit: int) -> list[str]:
        found: list[str] = []
        dialect = self.dialect_of(session)
        if dialect not in {"postgres", "postgresql"} and len(compact) >= 3:
            statement = build_pinyin_fts_statement(dialect, compact, limit)
            try:
                rows = await session.execute(text(statement.sql), statement.params)
                found.extend(str(r[0]) for r in rows.all())
            except Exception as exc:
                logger.warning("pinyin fts query failed", error=str(exc))
        try:
            if dialect in {"postgres", "postgresql"}:
                sql = (
                    "SELECT item_id FROM media_fts_py WHERE pinyin LIKE :a OR initials LIKE :b "
                    "ORDER BY item_id LIMIT :lim"
                )
            else:
                sql = "SELECT item_id FROM media_fts_py WHERE pinyin LIKE :a OR initials LIKE :b LIMIT :lim"
            rows = await session.execute(text(sql), {"a": f"{compact}%", "b": f"{compact}%", "lim": limit})
            found.extend(str(r[0]) for r in rows.all())
        except Exception:
            pass
        return found

    async def _like_ids(self, session: AsyncSession, query: str, limit: int) -> list[str]:
        needle = query.lower()
        like = like_contains(needle)
        escaped_json = json.dumps(needle, ensure_ascii=True)[1:-1]
        like_json = like_contains(escaped_json)
        rows = await session.execute(
            text(
                "SELECT id FROM media_items WHERE deleted_at IS NULL AND ("
                "lower(title) LIKE :like ESCAPE '!' OR lower(coalesce(original_title, '')) LIKE :like ESCAPE '!' "
                "OR lower(coalesce(CAST(aliases AS TEXT), '')) LIKE :like ESCAPE '!' "
                "OR lower(coalesce(CAST(aliases AS TEXT), '')) LIKE :like_json ESCAPE '!') LIMIT :lim"
            ),
            {"like": like, "like_json": like_json, "lim": limit},
        )
        return [str(r[0]) for r in rows.all()]

    async def search_ids(self, session: AsyncSession, q: str, *, limit: int = 60) -> list[str]:
        """Return item ids ordered by relevance (best first)."""

        query = re.sub(r"\s+", " ", self.simplify((q or "").strip()).lower()).strip()
        if not query:
            return []
        ordered: list[str] = []
        seen: set[str] = set()

        def add(values: list[str]) -> None:
            for value in values:
                if value not in seen:
                    seen.add(value)
                    ordered.append(value)

        if _ASCII_QUERY_RE.match(query):
            compact = re.sub(r"\s+", "", query)
            if compact:
                add(await self._pinyin_ids(session, compact, limit))
            tokens = self.tokenize(query)
            if tokens:
                add(await self._fts_ids(session, tokens, "and", limit))
            if len(ordered) < limit:
                add(await self._like_ids(session, query, limit))
            if compact and compact != query and len(ordered) < limit:
                add(await self._like_ids(session, compact, limit))
        else:
            tokens = self.tokenize(query)
            if tokens:
                add(await self._fts_ids(session, tokens, "and", limit))
            # Loose OR recall only uses meaningful tokens: single-character stop
            # characters such as "的" would otherwise drag in unrelated titles.
            loose = [t for t in tokens if len(t) >= 2] or tokens
            if loose and len(ordered) < 5 and len(loose) > 1:
                add(await self._fts_ids(session, loose, "or", limit))
            add(await self._like_ids(session, query, limit))
            if loose and len(ordered) < limit:
                add(await self._fts_ids(session, loose, "or", limit))

        return ordered[:limit]
