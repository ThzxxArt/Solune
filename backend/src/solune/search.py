"""Full-text search: jieba tokenization, pinyin initials, Traditional→Simplified."""

from __future__ import annotations

import logging
import re

import jieba
import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .models import MediaItem
from .naming import pinyin_index

jieba.setLogLevel(logging.ERROR)

logger = structlog.get_logger("solune.search")

_ASCII_QUERY_RE = re.compile(r"^[a-z0-9\s]+$")
_TOKEN_CLEAN_RE = re.compile(r"[^\w\u3400-\u9fff]+", re.UNICODE)


class SearchService:
    """Maintains the FTS5 index and answers unified queries."""

    def __init__(self) -> None:
        self._cc = None
        try:
            import opencc

            self._cc = opencc.OpenCC("t2s")
        except Exception as exc:  # pragma: no cover - dependency is pinned
            logger.warning("OpenCC unavailable; Traditional Chinese normalization disabled", error=str(exc))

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

        await self.remove_item(session, item.id)
        await session.execute(
            text("INSERT INTO media_fts (item_id, text) VALUES (:item_id, :text)"),
            {"item_id": item.id, "text": " ".join(tokens)},
        )
        await session.execute(
            text("INSERT INTO media_fts_py (item_id, pinyin, initials) VALUES (:item_id, :p, :i)"),
            {"item_id": item.id, "p": full, "i": initials},
        )

    async def remove_item(self, session: AsyncSession, item_id: str) -> None:
        await session.execute(text("DELETE FROM media_fts WHERE item_id = :id"), {"id": item_id})
        await session.execute(text("DELETE FROM media_fts_py WHERE item_id = :id"), {"id": item_id})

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

    async def _fts_ids(self, session: AsyncSession, expr: str, limit: int) -> list[str]:
        try:
            rows = await session.execute(
                text("SELECT item_id FROM media_fts WHERE media_fts MATCH :expr ORDER BY rank LIMIT :lim"),
                {"expr": expr, "lim": limit},
            )
            return [str(r[0]) for r in rows.all()]
        except Exception as exc:
            logger.warning("fts query failed", expr=expr, error=str(exc))
            return []

    async def _pinyin_ids(self, session: AsyncSession, compact: str, limit: int) -> list[str]:
        found: list[str] = []
        if len(compact) >= 3:
            try:
                rows = await session.execute(
                    text(
                        "SELECT item_id FROM media_fts_py WHERE media_fts_py MATCH :expr "
                        "ORDER BY rank LIMIT :lim"
                    ),
                    {"expr": self._quoted(compact), "lim": limit},
                )
                found.extend(str(r[0]) for r in rows.all())
            except Exception as exc:
                logger.warning("pinyin fts query failed", error=str(exc))
        try:
            rows = await session.execute(
                text("SELECT item_id FROM media_fts_py WHERE pinyin LIKE :a OR initials LIKE :b LIMIT :lim"),
                {"a": f"{compact}%", "b": f"{compact}%", "lim": limit},
            )
            found.extend(str(r[0]) for r in rows.all())
        except Exception:
            pass
        return found

    async def _like_ids(self, session: AsyncSession, query: str, limit: int) -> list[str]:
        rows = await session.execute(
            text(
                "SELECT id FROM media_items WHERE deleted_at IS NULL AND ("
                "lower(title) LIKE :like OR lower(coalesce(original_title, '')) LIKE :like "
                "OR lower(coalesce(aliases, '')) LIKE :like) LIMIT :lim"
            ),
            {"like": f"%{query}%", "lim": limit},
        )
        return [str(r[0]) for r in rows.all()]

    async def search_ids(self, session: AsyncSession, q: str, *, limit: int = 60) -> list[str]:
        """Return item ids ordered by relevance (best first)."""

        query = self.simplify((q or "").strip()).lower()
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
                add(await self._fts_ids(session, " AND ".join(self._quoted(t) for t in tokens), limit))
            if len(ordered) < limit:
                add(await self._like_ids(session, compact, limit))
        else:
            tokens = self.tokenize(query)
            if tokens:
                add(await self._fts_ids(session, " AND ".join(self._quoted(t) for t in tokens), limit))
            # Loose OR recall only uses meaningful tokens: single-character stop
            # characters such as "的" would otherwise drag in unrelated titles.
            loose = [t for t in tokens if len(t) >= 2] or tokens
            if loose and len(ordered) < 5 and len(loose) > 1:
                add(await self._fts_ids(session, " OR ".join(self._quoted(t) for t in loose), limit))
            add(await self._like_ids(session, query, limit))
            if loose and len(ordered) < limit:
                add(await self._fts_ids(session, " OR ".join(self._quoted(t) for t in loose), limit))

        return ordered[:limit]
