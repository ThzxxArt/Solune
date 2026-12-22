"""FastAPI application factory, middleware and SPA hosting."""

from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import structlog
from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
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


def _default_dist(name: str) -> Path | None:
    """Auto-detect ``frontend/<name>/dist`` when running from the repository."""

    try:
        repo_root = Path(__file__).resolve().parents[3]
    except IndexError:  # pragma: no cover
        return None
    candidate = repo_root / "frontend" / name / "dist"
    return candidate if (candidate / "index.html").is_file() else None


def _spa_handler(dist: Path):
    root = dist.resolve()
    index = root / "index.html"

    async def handler(full_path: str = ""):
        if full_path.startswith("api/") or full_path == "api":
            return JSONResponse(
                status_code=404,
                content={"error": {"code": "not_found", "message": "接口不存在"}},
            )
        if full_path:
            try:
                target = (root / full_path).resolve()
            except OSError:
                target = root
            if root in target.parents and target.is_file():
                return FileResponse(target)
        return FileResponse(
            index, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"}
        )

    return handler


def _mount_frontends(app: FastAPI, web_dist: Path | None, admin_dist: Path | None) -> None:
    """Register SPA fallbacks. Must run after plugin routers are mounted."""

    # The admin SPA must be registered before the web catch-all, otherwise "/admin/*"
    # would be swallowed by the web app's SPA fallback route.
    if admin_dist is not None and (admin_dist / "index.html").is_file():
        admin_root = admin_dist.resolve()
        admin_assets = admin_root / "assets"
        if admin_assets.is_dir():
            app.mount("/admin/assets", StaticFiles(directory=admin_assets), name="admin-assets")
        admin_handler = _spa_handler(admin_root)

        async def serve_admin_root() -> FileResponse:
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
        handler = _spa_handler(web_root)

        async def serve_web_root() -> FileResponse:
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
        await ctx.jobs.start()
        ctx.hardware = await detect_hardware(settings)
        ctx.transcode.start()
        await ctx.runtime.start_all(app)
        _mount_frontends(app, web_dist, admin_dist)
        logger.info(
            "solune ready",
            version=__version__,
            data_dir=str(settings.data_dir),
            plugins=len(ctx.runtime.states),
        )
        try:
            yield
        finally:
            await ctx.runtime.stop_all()
            await ctx.transcode.stop()
            await ctx.jobs.stop()
            await ctx.events.stop()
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
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
        request.state.request_id = request_id
        started = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Request-Id"] = request_id
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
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
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "请求参数不合法",
                    "details": jsonable_encoder(exc.errors()),
                    "request_id": getattr(request.state, "request_id", None),
                }
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled error", path=request.url.path, error=str(exc))
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "internal_error",
                    "message": "服务器内部错误",
                    "request_id": getattr(request.state, "request_id", None),
                }
            },
        )

    app.include_router(api_router, prefix="/api/v1")

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    return app


def app() -> FastAPI:  # pragma: no cover - uvicorn factory entry
    return create_app()
