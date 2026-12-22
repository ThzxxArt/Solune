"""Plugin UI hosting: manifest of enabled UI plugins and their static ES modules."""

from __future__ import annotations

import mimetypes

from fastapi import APIRouter
from fastapi.responses import FileResponse, Response

from ..storage import safe_join
from .deps import CtxDep, CurrentUser, api_error

router = APIRouter(prefix="/plugins", tags=["plugins"])


@router.get("/ui")
async def plugin_ui_manifest(ctx: CtxDep, user: CurrentUser) -> dict:
    """List UI plugins (remote ES modules + slots) and theme token bundles."""

    return ctx.runtime.ui_plugins()


@router.get("/{plugin_id}/ui/{file_path:path}", include_in_schema=False)
async def plugin_ui_asset(plugin_id: str, file_path: str, ctx: CtxDep) -> Response:
    state = ctx.runtime.states.get(plugin_id)
    if state is None or state.status != "running" or state.ui_dir is None:
        raise api_error(404, "not_found", "插件界面资源不存在")
    root = state.ui_dir.resolve()
    try:
        target = safe_join(root, file_path)
    except ValueError:
        raise api_error(404, "not_found", "资源不存在") from None
    if not target.is_file():
        raise api_error(404, "not_found", "资源不存在")
    media_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    if target.suffix == ".js":
        media_type = "text/javascript; charset=utf-8"
    elif target.suffix == ".css":
        media_type = "text/css; charset=utf-8"
    return FileResponse(target, media_type=media_type, headers={"Cache-Control": "no-cache"})
