"""Weighted similarity scorer implementing the ``recommend.similar`` extension point."""

from __future__ import annotations

import contextlib
import math
from pathlib import Path
from typing import Any

from solune_plugin_sdk import Plugin, PluginContext


def _clean_set(value: Any) -> set[str]:
    if isinstance(value, str):
        values = [value]
    elif isinstance(value, (list, tuple, set, frozenset)):
        values = list(value)
    else:
        return set()
    out: set[str] = set()
    for item in values:
        if isinstance(item, (str, int, float)):
            text = str(item).strip().casefold()
            if text:
                out.add(text)
    return out


def _clean_collection(value: Any) -> str:
    return str(value or "").strip().casefold()


class WeightedSimilarity:
    """Pure scorer: ``score(base, candidate) -> float`` (higher is more similar)."""

    def score(self, base: dict[str, Any], candidate: dict[str, Any]) -> float:
        if not isinstance(base, dict) or not isinstance(candidate, dict):
            return 0.0
        base_id, cand_id = base.get("id"), candidate.get("id")
        if base_id is not None and cand_id is not None and base_id == cand_id:
            return -100.0
        base_genres = _clean_set(base.get("genres"))
        cand_genres = _clean_set(candidate.get("genres"))
        base_tags = _clean_set(base.get("tags"))
        cand_tags = _clean_set(candidate.get("tags"))
        score = 0.0
        shared_genres = base_genres & cand_genres
        score += len(shared_genres) * 2.0
        if base_genres and cand_genres and base_genres == cand_genres:
            score += 0.8  # genre fingerprint matches exactly
        score += len(base_tags & cand_tags) * 1.0
        if base.get("year") and candidate.get("year"):
            try:
                gap: int | None = abs(int(base["year"]) - int(candidate["year"]))
            except (TypeError, ValueError):
                gap = None
            if gap == 0:
                score += 0.6
            elif gap is not None and gap <= 2:
                score += 0.3
            elif gap is not None and gap <= 5:
                score += 0.1
        if base.get("collection") and _clean_collection(base.get("collection")) == _clean_collection(
            candidate.get("collection")
        ):
            score += 4.0
        with contextlib.suppress(TypeError, ValueError):
            rating = float(candidate.get("rating") or 0.0)
            if math.isfinite(rating):
                score += max(0.0, min(10.0, rating)) * 0.15
        return score


class RecommendSimilarPlugin(Plugin):
    manifest_path = Path(__file__).parent / "solune-plugin.toml"

    async def setup(self, ctx: PluginContext) -> None:
        ctx.register(
            "recommend.similar",
            "weighted",
            WeightedSimilarity(),
            priority=60,
            label="加权相似度",
            description="类型重合 ×2、标签重合 ×1、年份相近加分、同合集加分、评分轻微加权",
        )


plugin = RecommendSimilarPlugin()
