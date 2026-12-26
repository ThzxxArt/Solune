"""Admin marketplace endpoints: list signed packages and install/update/uninstall plugins."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from ..marketplace import MarketError
from .deps import AdminUser, CtxDep, api_error

router = APIRouter(prefix="/admin/market", tags=["admin"])


class MarketInstallRequest(BaseModel):
    pluginId: str = Field(min_length=1, max_length=64)
    version: str | None = Field(default=None, max_length=32)


class MarketPluginRequest(BaseModel):
    pluginId: str = Field(min_length=1, max_length=64)


@router.get("")
async def market_index(admin: AdminUser, ctx: CtxDep, refresh: bool = Query(default=False)) -> dict[str, Any]:
    try:
        return await ctx.marketplace.list_plugins(force=refresh)
    except MarketError as exc:
        raise api_error(502, "market_unavailable", str(exc)) from None
    except OSError:
        raise api_error(502, "market_unavailable", "无法读取插件市场数据") from None


@router.post("/install")
async def market_install(body: MarketInstallRequest, admin: AdminUser, ctx: CtxDep) -> dict[str, Any]:
    try:
        result = await ctx.marketplace.install(body.pluginId, body.version)
    except MarketError as exc:
        raise api_error(422, "market_error", str(exc)) from None
    except OSError:
        raise api_error(422, "market_error", "插件文件操作失败") from None
    return result


@router.post("/update")
async def market_update(body: MarketPluginRequest, admin: AdminUser, ctx: CtxDep) -> dict[str, Any]:
    try:
        result = await ctx.marketplace.update(body.pluginId)
    except MarketError as exc:
        raise api_error(422, "market_error", str(exc)) from None
    except OSError:
        raise api_error(422, "market_error", "插件文件操作失败") from None
    return result


@router.post("/uninstall")
async def market_uninstall(body: MarketPluginRequest, admin: AdminUser, ctx: CtxDep) -> dict[str, Any]:
    try:
        result = await ctx.marketplace.uninstall(body.pluginId)
    except MarketError as exc:
        raise api_error(422, "market_error", str(exc)) from None
    except OSError:
        raise api_error(422, "market_error", "插件文件操作失败") from None
    return result
