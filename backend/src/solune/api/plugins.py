"""Plugin UI hosting: manifest of enabled UI plugins and their static ES modules."""

from __future__ import annotations

import mimetypes
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, Response

from ..storage import safe_join
from .deps import CtxDep, CurrentUser, api_error

router = APIRouter(prefix="/plugins", tags=["plugins"])

_UI_ASSET_SUFFIXES = {
    ".js",
    ".mjs",
    ".css",
    ".json",
    ".map",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".svg",
    ".webp",
    ".ico",
    ".woff",
    ".woff2",
    ".ttf",
    ".otf",
    ".wasm",
    ".html",
}


def _ui_asset_roots(state: object) -> list:
    """Directories the plugin's manifest declares as UI asset roots (entry/styles parents)."""

    base = getattr(state, "ui_dir", None)
    if base is None:
        return []
    manifest = getattr(state, "manifest", {}) or {}
    ui = manifest.get("ui") or {}
    if not isinstance(ui, dict):
        return []
    styles = ui.get("styles") or []
    if isinstance(styles, str):
        styles = [styles]
    if not isinstance(styles, (list, tuple)):
        styles = []
    entry = ui.get("entry")
    declared = [entry if isinstance(entry, str) else "", *(s for s in styles if isinstance(s, str))]
    base_resolved = base.resolve()
    roots: list = []
    for raw in declared:
        if not raw:
            continue
        relative = str(raw).replace("\\", "/").lstrip("/")
        parent = (base_resolved / relative).parent.resolve()
        if parent != base_resolved and base_resolved not in parent.parents:
            continue
        if parent not in roots:
            roots.append(parent)
    return roots or [base_resolved]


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
    normalized = str(file_path).replace("\\", "/")
    if not normalized or any(part.startswith(".") or not part for part in normalized.split("/")):
        raise api_error(404, "not_found", "资源不存在")
    if Path(normalized).suffix.lower() not in _UI_ASSET_SUFFIXES:
        raise api_error(404, "not_found", "资源不存在")
    try:
        target = safe_join(root, normalized)
    except ValueError:
        raise api_error(404, "not_found", "资源不存在") from None
    if not target.is_file():
        raise api_error(404, "not_found", "资源不存在")
    allowed_roots = _ui_asset_roots(state)
    if not any(target == allowed or allowed in target.parents for allowed in allowed_roots):
        raise api_error(404, "not_found", "资源不存在")
    media_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    if target.suffix in {".js", ".mjs"}:
        media_type = "text/javascript; charset=utf-8"
    elif target.suffix == ".css":
        media_type = "text/css; charset=utf-8"
    return FileResponse(target, media_type=media_type, headers={"Cache-Control": "no-cache"})
