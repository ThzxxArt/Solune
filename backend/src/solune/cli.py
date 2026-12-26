"""Command line interface: ``solune serve``, ``solune version``, ``solune create-admin``."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import re
import sys

from . import __version__

_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="solune",
        description="Solune (拾光) — 一切皆插件的现代化自托管媒体中心",
    )
    parser.add_argument("--version", action="version", version=f"solune {__version__}")
    sub = parser.add_subparsers(dest="command")

    serve = sub.add_parser("serve", help="启动 Solune 服务（API + 用户侧 + 管理侧）")
    serve.add_argument("--host", default=None, help="监听地址（默认 0.0.0.0）")
    serve.add_argument("--port", type=int, default=None, help="监听端口（默认 8000）")
    serve.add_argument("--data-dir", default=None, help="数据目录（默认 ~/.solune）")
    serve.add_argument("--db-url", default=None, help="自定义数据库 URL（默认 SQLite）")
    serve.add_argument("--web-dist", default=None, help="用户侧前端构建目录")
    serve.add_argument("--admin-dist", default=None, help="管理侧前端构建目录")
    serve.add_argument(
        "--server",
        choices=["uvicorn", "granian"],
        default=None,
        help="ASGI 服务器实现（默认 uvicorn，可选 granian）",
    )
    serve.add_argument("--debug", action="store_true", help="调试日志")

    sub.add_parser("version", help="显示版本号")

    create = sub.add_parser("create-admin", help="在数据库中创建管理员，或重置已有用户的密码并设为管理员")
    create.add_argument("--username", required=True)
    create.add_argument("--password", default=None, help="密码（省略则交互输入；会出现在进程参数中）")
    create.add_argument(
        "--password-stdin",
        action="store_true",
        help="从标准输入读取密码（推荐；避免密码出现在进程列表中）",
    )
    create.add_argument("--data-dir", default=None)
    create.add_argument("--db-url", default=None)
    return parser


def granian_app():
    """ASGI application factory used by Granian (``--server granian``)."""

    from .main import create_app

    return create_app()


def _cmd_serve(args: argparse.Namespace) -> int:
    from .config import Settings

    overrides: dict = {}
    for key, attr in (
        ("host", "host"),
        ("port", "port"),
        ("data_dir", "data_dir"),
        ("db_url", "db_url"),
        ("web_dist", "web_dist"),
        ("admin_dist", "admin_dist"),
        ("server", "server"),
    ):
        value = getattr(args, attr)
        if value is not None:
            overrides[key] = value
    if args.debug:
        overrides["debug"] = True
    settings = Settings(**overrides)
    server_impl = str(settings.server or "uvicorn").lower()
    if server_impl == "granian":
        import os

        try:
            from granian import Granian
            from granian.constants import Interfaces
        except ImportError as exc:  # pragma: no cover - dependency is always installed
            print(f"Granian 运行时不可用：{exc}；请使用默认的 uvicorn", file=sys.stderr)
            return 2
        # Granian loads ``solune.cli:granian_app`` by import string; pass resolved settings via env.
        for key in ("host", "port", "data_dir", "db_url", "web_dist", "admin_dist", "base_path", "debug"):
            value = getattr(settings, key)
            if value is not None:
                os.environ[f"SOLUNE_{key.upper()}"] = (
                    "1" if value is True else "0" if value is False else str(value)
                )
        granian = Granian(
            "solune.cli:granian_app",
            address=settings.host,
            port=settings.port,
            interface=Interfaces.ASGI,
            workers=1,
            factory=True,
            log_enabled=True,
            log_level="debug" if settings.debug else "info",
            log_access=False,
        )
        granian.serve()
        return 0
    if server_impl != "uvicorn":
        print(f"不支持的服务器实现：{settings.server!r}（可选 uvicorn / granian）", file=sys.stderr)
        return 2
    import uvicorn

    from .main import create_app

    app = create_app(settings)
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        log_level="debug" if settings.debug else "info",
        access_log=False,
    )
    return 0


async def _create_admin(username: str, password: str, data_dir: str | None, db_url: str | None) -> int:
    from sqlalchemy import delete, func, select, update

    from .config import Settings
    from .db import create_engine, create_sessionmaker
    from .migrations_runner import run_migrations
    from .models import ApiKey, RefreshToken, User
    from .security import hash_password

    username = username.strip()
    if not _USERNAME_RE.match(username):
        print("用户名需为 3–32 位字母、数字、下划线、点或短横线", file=sys.stderr)
        return 2
    if not 8 <= len(password) <= 128:
        print("密码长度需为 8–128 位", file=sys.stderr)
        return 2
    overrides: dict = {}
    if data_dir:
        overrides["data_dir"] = data_dir
    if db_url:
        overrides["db_url"] = db_url
    settings = Settings(**overrides)
    settings.ensure_dirs()
    await run_migrations(settings.migration_db_url())
    engine = create_engine(settings.async_db_url())
    sessionmaker = create_sessionmaker(engine)
    try:
        async with sessionmaker() as session:
            user = (
                (await session.execute(select(User).where(func.lower(User.username) == username.lower())))
                .scalars()
                .first()
            )
            if user is None:
                user = User(
                    username=username,
                    display_name=username,
                    password_hash=hash_password(password),
                    role="admin",
                    preferences={},
                )
                session.add(user)
                print(f"已创建管理员：{username}")
            else:
                user.password_hash = hash_password(password)
                user.role = "admin"
                user.disabled = False
                # Resetting an admin password from the CLI must invalidate every old refresh
                # token just like the admin API and password-change endpoint do.
                await session.execute(
                    update(RefreshToken).where(RefreshToken.user_id == user.id).values(revoked=True)
                )
                await session.execute(delete(ApiKey).where(ApiKey.user_id == user.id))
                print(f"已重置密码并设为管理员：{username}")
            await session.commit()
    finally:
        await engine.dispose()
    return 0


def main(argv: list[str] | None = None) -> None:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "version":
        print(f"solune {__version__}")
        return
    if args.command == "create-admin":
        if args.password_stdin:
            if args.password is not None:
                print("--password 与 --password-stdin 不能同时使用", file=sys.stderr)
                raise SystemExit(2)
            raw_password = sys.stdin.read(258)
            if len(raw_password) > 257:
                print("密码长度需为 8–128 位", file=sys.stderr)
                raise SystemExit(2)
            password = raw_password.rstrip("\r\n")
        else:
            password = args.password or getpass.getpass("新密码（至少 8 位）：")
        if not 8 <= len(password) <= 128:
            print("密码长度需为 8–128 位", file=sys.stderr)
            raise SystemExit(2)
        raise SystemExit(asyncio.run(_create_admin(args.username, password, args.data_dir, args.db_url)))
    if args.command in (None, "serve"):
        if args.command is None:
            parser.print_help()
            return
        raise SystemExit(_cmd_serve(args))
    parser.print_help()


if __name__ == "__main__":  # pragma: no cover
    main()
