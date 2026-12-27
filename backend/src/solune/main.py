"""FastAPI application factory, middleware and SPA hosting."""

from __future__ import annotations

import json
import logging
import re
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import structlog
from fastapi import FastAPI, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__
from .api import api_router
from .config import Settings
from .context import AppContext, ensure_default_storage
from .db import ensure_fts
from .hardware import detect_hardware
from .migrations_runner import run_migrations

logger = structlog.get_logger("solune.app")

_DEFAULT_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    416: "range_not_satisfiable",
    422: "validation_error",
    429: "too_many_requests",
    500: "internal_error",
}


def _configure_logging(debug: bool) -> None:
    level = logging.DEBUG if debug else logging.INFO
    logging.basicConfig(format="%(asctime)s [%(levelname)s] %(name)s: %(message)s", level=level, force=True)
    for noisy in ("uvicorn.access", "watchfiles", "httpx", "httpcore", "multipart"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    structlog.configure(
        processors=[
            structlog.stdlib.filter_by_level,
            structlog.stdlib.add_log_level,
            structlog.processors.TimeStamper(fmt="%H:%M:%S"),
            structlog.dev.ConsoleRenderer(colors=debug),
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )


def _bundled_dist(name: str) -> Path | None:
    """Locate frontend assets bundled inside an installed wheel/sdist."""

    candidate = Path(__file__).resolve().parent / "_static" / name
    return candidate if (candidate / "index.html").is_file() else None


def _default_dist(name: str) -> Path | None:
    """Auto-detect ``frontend/<name>/dist`` in a repo checkout, else bundled wheel assets."""

    try:
        repo_root = Path(__file__).resolve().parents[3]
    except IndexError:
        return _bundled_dist(name)
    candidate = repo_root / "frontend" / name / "dist"
    if (candidate / "index.html").is_file():
        return candidate
    return _bundled_dist(name)


class BasePathMiddleware:
    """Serve the whole app under ``base_path`` (e.g. ``/solune``) while keeping root routes working.

    Reverse proxies may either forward the prefix untouched (``/solune/api/v1/...``) or strip it
    (``/api/v1/...``); both styles route correctly. For websocket upgrades the prefix is stripped
    without redirecting.
    """

    def __init__(self, app, base_path: str) -> None:  # type: ignore[no-untyped-def]
        self.app = app
        self.base_path = base_path

    async def __call__(self, scope, receive, send) -> None:  # type: ignore[no-untyped-def]
        if not self.base_path or scope.get("type") not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return
        path = str(scope.get("path") or "")
        if path == self.base_path and scope.get("type") == "http" and scope.get("method") in {"GET", "HEAD"}:
            response = RedirectResponse(url=self.base_path + "/", status_code=307)
            await response(scope, receive, send)
            return
        if path == self.base_path or path.startswith(self.base_path + "/"):
            # Keep the original path and set ASGI root_path: Starlette strips root_path for routing
            # while Mount/StaticFiles keep matching correctly (stripping path manually breaks mounts).
            new_scope = dict(scope)
            new_scope["root_path"] = str(scope.get("root_path") or "") + self.base_path
            await self.app(new_scope, receive, send)
            return
        if (
            scope.get("type") == "http"
            and scope.get("method") in {"GET", "HEAD"}
            and path
            in {
                "/",
                "/admin",
                "/admin/",
            }
        ):
            target = self.base_path + ("/admin/" if path.startswith("/admin") else "/")
            response = RedirectResponse(url=target, status_code=307)
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")


def _clean_request_id(raw: str | None) -> str:
    """Accept only bounded, log/header-safe request ids; otherwise generate a fresh one."""

    value = (raw or "").strip()
    if value and _REQUEST_ID_RE.fullmatch(value):
        return value
    return uuid.uuid4().hex[:16]


def _inject_runtime(html: str, *, base_path: str, admin: bool) -> str:
    root = f"{base_path}/admin/" if admin else f"{base_path}/"
    config = json.dumps({"basePath": base_path, "adminPath": f"{base_path}/admin/", "version": __version__})
    snippet = f'<base href="{root}" />\n    <script>window.__SOLUNE_CONFIG__ = {config};</script>'
    if "<head>" in html:
        return html.replace("<head>", f"<head>\n    {snippet}", 1)
    return snippet + html


def _spa_handler(dist: Path, *, base_path: str = "", admin: bool = False, web: bool = False):
    root = dist.resolve()
    index = root / "index.html"

    async def handler(full_path: str = ""):
        if full_path.startswith("api/") or full_path == "api":
            return JSONResponse(
                status_code=404,
                content={"error": {"code": "not_found", "message": "接口不存在"}},
            )
        if web and base_path and full_path == "manifest.webmanifest":
            manifest_path = root / "manifest.webmanifest"
            if manifest_path.is_file():
                try:
                    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                    manifest["start_url"] = f"{base_path}/"
                    manifest["scope"] = f"{base_path}/"
                    for icon in manifest.get("icons") or []:
                        src = str(icon.get("src") or "")
                        if src.startswith("/"):
                            icon["src"] = base_path + src
                    return JSONResponse(manifest, media_type="application/manifest+json")
                except (OSError, ValueError):
                    pass
        if full_path:
            try:
                target = (root / full_path).resolve()
            except OSError:
                target = root
            if root in target.parents and target.is_file():
                if target.name == "index.html":
                    try:
                        html = target.read_text(encoding="utf-8")
                    except OSError:
                        html = ""
                    return HTMLResponse(
                        _inject_runtime(html, base_path=base_path, admin=admin),
                        headers={"Cache-Control": "no-cache"},
                    )
                return FileResponse(target)
        html = index.read_text(encoding="utf-8")
        return HTMLResponse(
            _inject_runtime(html, base_path=base_path, admin=admin),
            headers={"Cache-Control": "no-cache"},
        )

    return handler


def _mount_frontends(
    app: FastAPI, web_dist: Path | None, admin_dist: Path | None, base_path: str = ""
) -> None:
    """Register SPA fallbacks. Must run after plugin routers are mounted."""

    # The admin SPA must be registered before the web catch-all, otherwise "/admin/*"
    # would be swallowed by the web app's SPA fallback route.
    if admin_dist is not None and (admin_dist / "index.html").is_file():
        admin_root = admin_dist.resolve()
        admin_assets = admin_root / "assets"
        if admin_assets.is_dir():
            app.mount("/admin/assets", StaticFiles(directory=admin_assets), name="admin-assets")
        admin_handler = _spa_handler(admin_root, base_path=base_path, admin=True)

        async def serve_admin_root() -> HTMLResponse:
            return await admin_handler("")

        app.add_api_route(
            "/admin", serve_admin_root, methods=["GET"], include_in_schema=False, name="spa:admin-root"
        )
        app.add_api_route(
            "/admin/{full_path:path}",
            admin_handler,
            methods=["GET"],
            include_in_schema=False,
            name="spa:admin",
        )

    if web_dist is not None and (web_dist / "index.html").is_file():
        web_root = web_dist.resolve()
        assets = web_root / "assets"
        if assets.is_dir():
            app.mount("/assets", StaticFiles(directory=assets), name="web-assets")
        handler = _spa_handler(web_root, base_path=base_path, web=True)

        async def serve_web_root() -> HTMLResponse:
            return await handler("")

        app.add_api_route("/", serve_web_root, methods=["GET"], include_in_schema=False, name="spa:web-root")
        app.add_api_route(
            "/{full_path:path}", handler, methods=["GET"], include_in_schema=False, name="spa:web"
        )


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    _configure_logging(settings.debug)
    ctx = AppContext.create(settings)
    web_dist = settings.web_dist or _default_dist("web")
    admin_dist = settings.admin_dist or _default_dist("admin")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await run_migrations(settings.migration_db_url())
        await ensure_fts(ctx.engine)
        await ensure_default_storage(ctx)
        ctx.events.start()
        ctx.hardware = await detect_hardware(settings)
        ctx.transcode.start()
        await ctx.transcode.recover()
        # Start plugins before the job workers so recovered scan jobs see a fully populated registry.
        await ctx.runtime.start_all(app)
        await ctx.jobs.start()
        _mount_frontends(app, web_dist, admin_dist, settings.base_path)
        logger.info(
            "solune ready",
            version=__version__,
            data_dir=str(settings.data_dir),
            plugins=len(ctx.runtime.states),
        )
        try:
            yield
        finally:
            await ctx.jobs.stop()
            await ctx.transcode.stop()
            await ctx.runtime.stop_all()
            await ctx.events.stop()
            ctx.storages.close_all()
            await ctx.engine.dispose()

    app = FastAPI(
        title="Solune API",
        description="Solune (拾光) — 一切皆插件的现代化自托管媒体中心",
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.ctx = ctx
    if settings.base_path:
        app.add_middleware(BasePathMiddleware, base_path=settings.base_path)

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    @app.middleware("http")
    async def request_context(request: Request, call_next):  # type: ignore[no-untyped-def]
        request_id = _clean_request_id(request.headers.get("x-request-id"))
        request.state.request_id = request_id
        started = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Request-Id"] = request_id
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        path = request.url.path
        if path.startswith("/api/") and not path.startswith("/api/v1/media/"):
            logger.info(
                "request",
                method=request.method,
                path=path,
                status=response.status_code,
                ms=round((time.perf_counter() - started) * 1000, 1),
            )
        return response

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        detail = exc.detail
        if isinstance(detail, dict) and "code" in detail:
            error: dict = {"code": detail.get("code"), "message": detail.get("message", "")}
            if detail.get("details") is not None:
                error["details"] = detail["details"]
        else:
            error = {
                "code": _DEFAULT_CODES.get(exc.status_code, "error"),
                "message": str(detail) if detail else "请求失败",
            }
        error["request_id"] = getattr(request.state, "request_id", None)
        headers = getattr(exc, "headers", None)
        return JSONResponse(status_code=exc.status_code, content={"error": error}, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Never echo raw ``input`` values: validation errors on login/password endpoints would leak secrets.
        safe_errors = [
            {
                "type": item.get("type"),
                "loc": item.get("loc"),
                "msg": item.get("msg"),
            }
            for item in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "请求参数不合法",
                    "details": jsonable_encoder(safe_errors),
                    "request_id": getattr(request.state, "request_id", None),
                }
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled error", path=request.url.path, error=str(exc))
        request_id = _clean_request_id(getattr(request.state, "request_id", None))
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "internal_error",
                    "message": "服务器内部错误",
                    "request_id": request_id,
                }
            },
            headers={
                "X-Request-Id": request_id or uuid.uuid4().hex[:16],
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "SAMEORIGIN",
                "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
                "Referrer-Policy": "strict-origin-when-cross-origin",
            },
        )

    app.include_router(api_router, prefix="/api/v1")

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> JSONResponse:
        # The native desktop/mobile shell probes /healthz cross-origin before connecting.
        return JSONResponse(
            {"status": "ok", "version": __version__},
            headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "no-store"},
        )

    @app.options("/healthz", include_in_schema=False)
    async def healthz_options() -> Response:
        return Response(
            status_code=204,
            headers={
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Methods": "GET, OPTIONS",
                "Access-Control-Allow-Headers": "*",
                "Access-Control-Max-Age": "600",
                "Cache-Control": "no-store",
            },
        )

    return app


def app() -> FastAPI:  # pragma: no cover - uvicorn factory entry
    return create_app()
