"""API router aggregation for ``/api/v1``."""

from __future__ import annotations

from fastapi import APIRouter

from . import (
    admin,
    auth,
    cast,
    collections,
    danmaku,
    library,
    market,
    marks,
    media,
    party,
    playback,
    plugins,
    search,
    subscriptions,
    subtitles,
    ws,
)

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(library.router)
api_router.include_router(marks.router)
api_router.include_router(collections.router)
api_router.include_router(collections.shared_router)
api_router.include_router(subscriptions.router)
api_router.include_router(party.router)
api_router.include_router(playback.router)
api_router.include_router(subtitles.router)
api_router.include_router(danmaku.router)
api_router.include_router(cast.router)
api_router.include_router(media.router)
api_router.include_router(plugins.router)
api_router.include_router(search.router)
api_router.include_router(ws.router)
api_router.include_router(market.router)
api_router.include_router(admin.router)

__all__ = ["api_router"]
