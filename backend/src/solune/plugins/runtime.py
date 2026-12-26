"""Plugin runtime: discovery, declarative capabilities, permissions and lifecycle."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import inspect
import re
from dataclasses import dataclass, field
from datetime import timedelta
from importlib import metadata as importlib_metadata
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import httpx
import structlog
from sqlalchemy import select, text

from solune_plugin_sdk import (
    ENTRYPOINT_GROUP,
    DeclarativePlugin,
    ManifestError,
    Plugin,
    PluginContext,
    Registration,
    is_api_compatible,
    load_manifest,
    manifest_permissions,
)

from ..db import upsert_row
from ..events import EventBus
from ..jobs import TaskRegistry
from ..models import KvCache, PluginConfig, PluginRecord, as_utc, utcnow
from .process import ProcessPlugin

if TYPE_CHECKING:
    from ..context import AppContext

logger = structlog.get_logger("solune.plugins")

_ALLOWED_SQL_STARTS = {
    "select",
    "with",
    "insert",
    "replace",
    "update",
    "delete",
    "create",
    "drop",
    "alter",
}
_SQL_WORDS = {
    "select",
    "values",
    "set",
    "where",
    "conflict",
    "duplicate",
    "primary",
    "foreign",
    "unique",
    "check",
    "constraint",
    "delete",
    "insert",
    "update",
    "table",
    "as",
    "if",
    "not",
    "exists",
}
_FORBIDDEN_SQL_FUNCTIONS = {
    # SQLite extension / file helpers
    "load_extension",
    "readfile",
    "writefile",
    "edit",
    "fts3_tokenizer",
    # PostgreSQL server-side file / process / admin helpers
    "pg_read_file",
    "pg_read_binary_file",
    "pg_ls_dir",
    "pg_stat_file",
    "pg_ls_logdir",
    "pg_ls_waldir",
    "pg_ls_archive_statusdir",
    "lo_import",
    "lo_export",
    "lo_get",
    "lo_put",
    "lo_from_bytea",
    "dblink",
    "dblink_exec",
    "dblink_connect",
    "dblink_send_query",
    "pg_terminate_backend",
    "pg_cancel_backend",
    "pg_reload_conf",
    "pg_rotate_logfile",
    "pg_switch_wal",
    "pg_create_restore_point",
    "pg_advisory_lock",
    "pg_advisory_xact_lock",
    "pg_try_advisory_lock",
    "pg_try_advisory_xact_lock",
    "pg_sleep",
    "pg_ls_tmpdir",
    "pg_file_write",
    "pg_file_unlink",
    "pg_file_rename",
    "pg_logdir_ls",
    "set_config",
}


# --------------------------------------------------------------------------- #
# Plugin-facing helper services (permission-gated)
# --------------------------------------------------------------------------- #


def _lex_sql(sql: str) -> list[tuple[str, str, int, int]]:
    """Tokenize SQL while ignoring comments and preserving string literals.

    Each token is ``(kind, value, start, end)``.  Comments are skipped so a table
    name mentioned in a comment or a string literal is never misread as a table
    reference, while semicolons inside literals/comments are not statement breaks.
    """

    tokens: list[tuple[str, str, int, int]] = []
    index = 0
    length = len(sql)
    while index < length:
        char = sql[index]
        if char.isspace():
            index += 1
            continue
        if char == "-" and index + 1 < length and sql[index + 1] == "-":
            newline = sql.find("\n", index + 2)
            index = length if newline == -1 else newline + 1
            continue
        if char == "/" and index + 1 < length and sql[index + 1] == "*":
            end = sql.find("*/", index + 2)
            index = length if end == -1 else end + 2
            continue
        if char == "'":
            start = index
            index += 1
            while index < length:
                if sql[index] == "'":
                    if index + 1 < length and sql[index + 1] == "'":
                        index += 2
                        continue
                    index += 1
                    break
                index += 1
            tokens.append(("string", sql[start + 1 : max(start + 1, index - 1)], start, index))
            continue
        if char == '"':
            start = index
            index += 1
            value: list[str] = []
            while index < length:
                if sql[index] == '"':
                    if index + 1 < length and sql[index + 1] == '"':
                        value.append('"')
                        index += 2
                        continue
                    index += 1
                    break
                value.append(sql[index])
                index += 1
            tokens.append(("ident", "".join(value), start, index))
            continue
        if char == "`":
            start = index
            end = sql.find("`", index + 1)
            if end == -1:
                tokens.append(("ident", sql[index + 1 :], start, length))
                break
            tokens.append(("ident", sql[index + 1 : end], start, end + 1))
            index = end + 1
            continue
        if char == "[":
            start = index
            end = sql.find("]", index + 1)
            if end == -1:
                tokens.append(("ident", sql[index + 1 :], start, length))
                break
            tokens.append(("ident", sql[index + 1 : end], start, end + 1))
            index = end + 1
            continue
        if char.isalpha() or char == "_":
            start = index
            while index < length and (sql[index].isalnum() or sql[index] in "_$"):
                index += 1
            tokens.append(("word", sql[start:index], start, index))
            continue
        if char.isdigit():
            start = index
            while index < length and (sql[index].isalnum() or sql[index] == "."):
                index += 1
            tokens.append(("number", sql[start:index], start, index))
            continue
        tokens.append(("punct", char, index, index + 1))
        index += 1
    return tokens


def _sql_tokens(sql: str) -> list[tuple[str, str]]:
    """Small SQL lexer used to inspect identifiers outside strings/comments."""

    return [(kind, value) for kind, value, _start, _end in _lex_sql(sql)]


class PluginDB:
    """Namespace-scoped SQL access for one plugin.

    SQL written by a plugin uses the ``{p}`` placeholder for its table prefix, e.g.
    ``CREATE TABLE IF NOT EXISTS {p}notes (...)``. The prefix is
    ``px_<sanitized-plugin-id>_<sha256-prefix>__`` and index names must share it too.
    Any statement that references a table/index outside the plugin namespace is rejected.
    """

    def __init__(self, plugin_id: str, sessionmaker: Any) -> None:
        safe = re.sub(r"[^a-z0-9_]", "_", plugin_id.lower())[:40]
        # SDK ids may contain '.', '-' and '_', which a simple replacement maps to the same
        # prefix (metadata.tmdb / metadata-tmdb / metadata_tmdb). A digest keeps namespaces unique.
        digest = hashlib.sha256(plugin_id.encode("utf-8")).hexdigest()[:8]
        self.plugin_id = plugin_id
        self.prefix = f"px_{safe}_{digest}__"
        self._sessionmaker = sessionmaker

    def _check_comma_tables(self, sql: str) -> None:
        tokens = _sql_tokens(sql)
        in_from = [False]
        expect_source = False
        stop_words = {
            "where",
            "group",
            "order",
            "limit",
            "having",
            "union",
            "except",
            "intersect",
            "returning",
            "window",
            "values",
            "set",
            "select",
            "with",
            "on",
            "using",
        }
        for index, (kind, value) in enumerate(tokens):
            low = value.lower() if kind in {"word", "ident"} else value
            if kind == "word" and low in {"from", "join"}:
                in_from[-1] = True
                expect_source = True
                continue
            if kind == "word" and low in stop_words:
                in_from[-1] = False
                expect_source = False
                continue
            if kind == "punct" and low == "(":
                # ``FROM (a, b)`` is still a table list; function calls/subqueries are not.
                if expect_source:
                    in_from.append(True)
                    expect_source = True
                else:
                    in_from.append(False)
                continue
            if kind == "punct" and low == ")":
                if len(in_from) > 1:
                    in_from.pop()
                expect_source = False
                continue
            if kind == "punct" and low == ",":
                if not in_from[-1]:
                    expect_source = False
                    continue
                expect_source = True
                cursor = index + 1
                if cursor >= len(tokens):
                    continue
                probe = cursor
                while probe < len(tokens) and tokens[probe] == ("punct", "("):
                    probe += 1
                if (
                    probe < len(tokens)
                    and tokens[probe][0] == "word"
                    and tokens[probe][1].lower()
                    in {
                        "select",
                        "with",
                        "values",
                    }
                ):
                    continue  # subquery: its own FROM clause is checked separately
                if probe < len(tokens) and tokens[probe] == ("punct", "("):
                    continue
                if probe < len(tokens) and tokens[probe][0] in {"word", "ident"}:
                    cursor = probe
                elif probe < len(tokens) and tokens[probe][0] == "string":
                    raise PermissionError(
                        f"plugin {self.plugin_id!r} may not use string literals as table names"
                    )
                elif cursor < len(tokens) and tokens[cursor][0] in {"word", "ident"}:
                    pass
                else:
                    continue
                if (
                    tokens[cursor][0] in {"word", "ident"}
                    and tokens[cursor][1].lower() == "main"
                    and cursor + 1 < len(tokens)
                    and tokens[cursor + 1] == ("punct", ".")
                ):
                    cursor += 2
                if cursor >= len(tokens) or tokens[cursor][0] not in {"word", "ident"}:
                    continue
                name = tokens[cursor][1].lower()
                if name in _SQL_WORDS:
                    continue
                if not name.startswith(self.prefix):
                    raise PermissionError(
                        f"plugin {self.plugin_id!r} may only touch tables prefixed with {self.prefix!r}"
                    )
                continue
            if kind in {"word", "ident", "string"} and expect_source:
                expect_source = False

    def _prepare(self, sql: str) -> str:
        if not isinstance(sql, str) or not sql.strip():
            raise PermissionError("SQL statement is empty")
        prepared = sql.replace("{p}", self.prefix).strip()
        lexed = _lex_sql(prepared)
        tokens = [(kind, value) for kind, value, _start, _end in lexed]
        if not tokens:
            raise PermissionError("SQL statement is empty")
        for kind, value in tokens:
            # Quoted identifiers (``"pg_read_file"`` / ``[readfile]`` / backtick names) call the
            # same functions as bare words, so the forbidden-function guard must cover both.
            if kind in {"word", "ident"} and value.lower() in _FORBIDDEN_SQL_FUNCTIONS:
                raise PermissionError(f"plugin {self.plugin_id!r} may not call SQL function {value.lower()}")

        semicolons = [index for index, (kind, value) in enumerate(tokens) if kind == "punct" and value == ";"]
        if semicolons:
            trailing = len(tokens)
            while trailing > 0 and tokens[trailing - 1] == ("punct", ";"):
                trailing -= 1
            if any(index < trailing for index in semicolons):
                raise PermissionError(f"plugin {self.plugin_id!r} may only execute a single SQL statement")
            # Drop trailing semicolons (and only those) while preserving comments/literals.
            spans = [lexed[index][2:4] for index in semicolons]
            for start, end in reversed(spans):
                prepared = prepared[:start] + prepared[end:]
            prepared = prepared.strip()

        first_kind, first_value = tokens[0]
        if first_kind != "word":
            raise PermissionError(f"plugin {self.plugin_id!r} may only execute SQL statements")
        first = first_value.lower()
        if first not in _ALLOWED_SQL_STARTS:
            raise PermissionError(f"plugin {self.plugin_id!r} may not run {first.upper()} statements")
        second = tokens[1][1].lower() if len(tokens) > 1 and tokens[1][0] in {"word", "ident"} else ""
        if first == "create":
            third = tokens[2][1].lower() if len(tokens) > 2 and tokens[2][0] in {"word", "ident"} else ""
            if second in {"temp", "temporary"}:
                if third != "table":
                    raise PermissionError(
                        f"plugin {self.plugin_id!r} may only create tables/indexes in its namespace"
                    )
            elif second == "unique":
                if third != "index":
                    raise PermissionError(
                        f"plugin {self.plugin_id!r} may only create tables/indexes in its namespace"
                    )
            elif second not in {"table", "index"}:
                raise PermissionError(
                    f"plugin {self.plugin_id!r} may only create tables/indexes in its namespace"
                )
        elif first in {"drop", "alter"} and second not in {"table", "index"}:
            raise PermissionError(
                f"plugin {self.plugin_id!r} may only manage tables/indexes in its namespace"
            )
        if first == "create":
            index_pos: int | None = None
            if second == "index":
                index_pos = 1
            elif (
                second == "unique"
                and len(tokens) > 2
                and tokens[2][0] in {"word", "ident"}
                and tokens[2][1].lower() == "index"
            ):
                index_pos = 2
            if index_pos is not None:
                name = self._read_table_name(tokens, index_pos + 1)
                if name is not None:
                    self._require_prefix(name)
        elif first == "drop" and second == "index":
            name = self._read_table_name(tokens, 2)
            if name is not None:
                self._require_prefix(name)

        self._check_table_references(tokens)
        self._check_comma_tables(prepared)
        return prepared

    def _read_table_name(self, tokens: list[tuple[str, str]], start: int) -> str | None:
        index = start
        while index < len(tokens) and tokens[index][0] == "word":
            word = tokens[index][1].lower()
            if word in {"if", "not", "exists", "only"}:
                index += 1
                continue
            if (
                word == "or"
                and index + 1 < len(tokens)
                and tokens[index + 1][0] == "word"
                and tokens[index + 1][1].lower() in {"replace", "ignore", "abort", "fail", "rollback"}
            ):
                # UPDATE OR REPLACE / OR IGNORE <table>
                index += 2
                continue
            break
        if index >= len(tokens):
            return None
        kind, value = tokens[index]
        if kind == "punct" and value == "(":
            # ``FROM (users)`` is valid SQLite table syntax; only treat it as a subquery
            # when the first keyword inside the parentheses is SELECT/WITH/VALUES.
            probe = index
            while probe < len(tokens) and tokens[probe] == ("punct", "("):
                probe += 1
            if (
                probe < len(tokens)
                and tokens[probe][0] == "word"
                and tokens[probe][1].lower()
                in {
                    "select",
                    "with",
                    "values",
                }
            ):
                return None
            if probe >= len(tokens):
                return None
            kind, value = tokens[probe]
        if kind == "string":
            # SQLite accepts single-quoted strings as identifiers in several contexts
            # (DQS compatibility); never let one smuggle a table outside the namespace.
            raise PermissionError(f"plugin {self.plugin_id!r} may not use string literals as table names")
        if kind not in {"word", "ident"}:
            return None
        if (
            value.lower() == "main"
            and index + 2 < len(tokens)
            and tokens[index + 1] == ("punct", ".")
            and tokens[index + 2][0] in {"word", "ident"}
        ):
            return tokens[index + 2][1].lower()
        if value.lower() in _SQL_WORDS:
            return None
        return value.lower()

    def _require_prefix(self, name: str) -> None:
        if name in _SQL_WORDS or name.startswith(self.prefix):
            return
        raise PermissionError(
            f"plugin {self.plugin_id!r} may only touch tables prefixed with {self.prefix!r}"
        )

    def _check_table_references(self, tokens: list[tuple[str, str]]) -> None:
        for index, (kind, value) in enumerate(tokens):
            if kind != "word":
                continue
            low = value.lower()
            if low in {"from", "join", "into", "update", "table", "references"}:
                name = self._read_table_name(tokens, index + 1)
                if name is not None:
                    self._require_prefix(name)
            elif low == "rename":
                if (
                    index + 1 < len(tokens)
                    and tokens[index + 1][0] == "word"
                    and tokens[index + 1][1].lower() == "to"
                ):
                    name = self._read_table_name(tokens, index + 2)
                    if name is not None:
                        self._require_prefix(name)
            elif low == "index":
                for cursor in range(index + 1, len(tokens)):
                    if tokens[cursor][0] == "word" and tokens[cursor][1].lower() == "on":
                        name = self._read_table_name(tokens, cursor + 1)
                        if name is not None:
                            self._require_prefix(name)
                        break

    async def execute(self, sql: str, params: dict[str, Any] | None = None) -> int:
        prepared = self._prepare(sql)
        async with self._sessionmaker() as session:
            result = await session.execute(text(prepared), params or {})
            await session.commit()
            return int(result.rowcount or 0)

    async def executescript(self, sql: str) -> None:
        statements: list[str] = []
        last = 0
        for kind, value, start, end in _lex_sql(sql):
            if kind == "punct" and value == ";":
                statements.append(sql[last:start])
                last = end
        statements.append(sql[last:])
        for statement in statements:
            if not _sql_tokens(statement):
                continue
            await self.execute(statement)

    async def fetch_all(self, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        prepared = self._prepare(sql)
        async with self._sessionmaker() as session:
            result = await session.execute(text(prepared), params or {})
            return [dict(row) for row in result.mappings().all()]

    async def fetch_one(self, sql: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
        rows = await self.fetch_all(sql, params)
        return rows[0] if rows else None


class GuardedHttp:
    """Outbound HTTP client restricted to the domains declared in ``[permissions].net.outbound``.

    Admin-configured URL fields explicitly declared under ``net.outbound_config`` (for
    example ``base_url`` for an OpenAI-compatible endpoint or a self-hosted mirror) are
    also allowed, scoped to the host parsed from that configuration value.
    """

    MAX_RESPONSE_BYTES = 16 * 1024 * 1024

    def __init__(self, plugin_id: str, allowed_hosts: list[str] | tuple[str, ...] | str | None) -> None:
        self.plugin_id = plugin_id
        if isinstance(allowed_hosts, str):
            allowed_hosts = [allowed_hosts]
        self._allowed = [str(h).strip().lower() for h in (allowed_hosts or [])]
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(15.0, connect=8.0),
            follow_redirects=False,
            headers={"User-Agent": "Solune/0.1.19 (+https://github.com/ThzxxArt/Solune)"},
        )

    def is_allowed(self, url: str) -> bool:
        parsed = urlparse(str(url))
        if parsed.scheme not in {"http", "https"}:
            return False
        host = (parsed.hostname or "").lower().rstrip(".")
        if not host:
            return False
        for pattern in self._allowed:
            if pattern == "*":
                return True
            if pattern.startswith("*."):
                if host == pattern[2:] or host.endswith(pattern[1:]):
                    return True
            elif host == pattern:
                return True
        return False

    def _guard(self, url: str) -> None:
        parsed = urlparse(str(url))
        if parsed.scheme not in {"http", "https"}:
            raise PermissionError(f"plugin {self.plugin_id!r} may only access http(s) URLs")
        if not self.is_allowed(url):
            host = parsed.hostname or str(url)
            raise PermissionError(
                f"plugin {self.plugin_id!r} is not permitted to access {host!r} "
                "(declare it under [permissions].net.outbound)"
            )

    async def _consume_response(self, response: httpx.Response) -> httpx.Response:
        try:
            declared = int(response.headers.get("content-length") or 0)
        except (TypeError, ValueError):
            declared = 0
        if declared > self.MAX_RESPONSE_BYTES:
            raise PermissionError(
                f"plugin {self.plugin_id!r} HTTP response exceeds {self.MAX_RESPONSE_BYTES} byte limit"
            )
        chunks: list[bytes] = []
        size = 0
        async for chunk in response.aiter_bytes():
            size += len(chunk)
            if size > self.MAX_RESPONSE_BYTES:
                raise PermissionError(
                    f"plugin {self.plugin_id!r} HTTP response exceeds {self.MAX_RESPONSE_BYTES} byte limit"
                )
            chunks.append(chunk)
        headers = [
            (key, value)
            for key, value in response.headers.items()
            if key.lower() not in {"content-length", "content-encoding"}
        ]
        headers.append(("content-length", str(size)))
        return httpx.Response(
            response.status_code,
            headers=headers,
            content=b"".join(chunks),
            request=response.request,
        )

    async def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        follow = bool(kwargs.pop("follow_redirects", True))
        current_method = method.upper()
        current_url = str(url)
        request_kwargs = dict(kwargs)
        original_host = (urlparse(current_url).hostname or "").lower().rstrip(".")
        for _hop in range(6):
            self._guard(current_url)
            async with self._client.stream(
                current_method,
                current_url,
                follow_redirects=False,
                **request_kwargs,
            ) as response:
                if follow and response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location")
                    if location:
                        next_url = str(httpx.URL(current_url).join(location))
                        # Query parameters belong to the original request. Re-applying ``params`` on every
                        # hop would leak API keys / tokens to the redirect target (even cross-host).
                        request_kwargs.pop("params", None)
                        if response.status_code == 303 or (
                            response.status_code in {301, 302} and current_method not in {"GET", "HEAD"}
                        ):
                            current_method = "GET"
                            for key in ("json", "content", "data", "files"):
                                request_kwargs.pop(key, None)
                        next_host = (urlparse(next_url).hostname or "").lower().rstrip(".")
                        if next_host != original_host:
                            headers = request_kwargs.get("headers")
                            if headers is not None:
                                entries = headers.items() if hasattr(headers, "items") else headers
                                sensitive = {
                                    "authorization",
                                    "cookie",
                                    "api-key",
                                    "x-api-key",
                                    "x-auth-token",
                                    "proxy-authorization",
                                }
                                request_kwargs["headers"] = [
                                    (str(key), str(value))
                                    for key, value in entries
                                    if str(key).lower() not in sensitive
                                ]
                            # Credentials passed as httpx auth/cookies kwargs must not follow a cross-host redirect.
                            request_kwargs.pop("auth", None)
                            request_kwargs.pop("cookies", None)
                        current_url = next_url
                        continue
                return await self._consume_response(response)
        raise PermissionError(f"plugin {self.plugin_id!r} exceeded the redirect limit")

    async def get(self, url: str, **kwargs: Any) -> httpx.Response:
        return await self.request("GET", url, **kwargs)

    async def post(self, url: str, **kwargs: Any) -> httpx.Response:
        return await self.request("POST", url, **kwargs)

    async def aclose(self) -> None:
        await self._client.aclose()


class PluginKV:
    """Small key/value cache namespaced per plugin and stored in ``kv_cache``."""

    def __init__(self, plugin_id: str, sessionmaker: Any) -> None:
        self.plugin_id = plugin_id
        self._sessionmaker = sessionmaker

    def _key(self, key: str) -> str:
        value = f"{self.plugin_id}:{key}"
        if len(value) <= 250:
            return value
        digest = hashlib.sha256(value.encode("utf-8")).hexdigest()
        return f"{self.plugin_id}:{digest}"[:250]

    async def get(self, key: str, default: Any = None) -> Any:
        async with self._sessionmaker() as session:
            row = await session.get(KvCache, self._key(key))
            if row is None:
                return default
            if row.expires_at is not None and as_utc(row.expires_at) <= utcnow():
                await session.delete(row)
                await session.commit()
                return default
            value = row.value
            return value.get("v", default) if isinstance(value, dict) and "v" in value else default

    async def set(self, key: str, value: Any, ttl_seconds: int | None = None) -> None:
        storage_key = self._key(key)
        expires = utcnow() + timedelta(seconds=ttl_seconds) if ttl_seconds else None
        async with self._sessionmaker() as session:
            await upsert_row(
                session,
                KvCache,
                {
                    "key": storage_key,
                    "plugin_id": self.plugin_id,
                    "value": {"v": value},
                    "expires_at": expires,
                },
                index_elements=[KvCache.key],
                update_columns=["value", "expires_at"],
            )
            await session.commit()


# --------------------------------------------------------------------------- #
# Runtime state
# --------------------------------------------------------------------------- #


@dataclass
class DiscoveredPlugin:
    manifest: dict[str, Any]
    source: str
    entry: str | None
    path: str | None
    obj: Plugin | None
    error: str | None = None


@dataclass
class PluginState:
    record: PluginRecord
    manifest: dict[str, Any]
    plugin: Plugin | None
    source: str = "builtin"
    ui_dir: Path | None = None
    ctx: PluginContext | None = None
    http: GuardedHttp | None = None
    status: str = "disabled"
    error: str | None = None
    routes: list[Any] = field(default_factory=list)


def _module_dir(obj: Any) -> Path | None:
    module = inspect.getmodule(obj.__class__)
    file = getattr(module, "__file__", None)
    return Path(file).resolve().parent if file else None


class PluginRuntime:
    """Loads plugins, enforces permissions, and manages their lifecycle."""

    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx
        self.registry = ctx.registry
        self.events: EventBus = ctx.events
        self.tasks: TaskRegistry = ctx.jobs.tasks
        self._discovered: dict[str, DiscoveredPlugin] = {}
        self._states: dict[str, PluginState] = {}
        self._app: Any = None
        self._lifecycle_lock = asyncio.Lock()

    # -- discovery -------------------------------------------------------------

    def discover(self) -> dict[str, DiscoveredPlugin]:
        found: dict[str, DiscoveredPlugin] = {}

        seen_entry_points: set[tuple[str, str]] = set()
        for ep in importlib_metadata.entry_points(group=ENTRYPOINT_GROUP):
            # Development installs may expose the same official plugin entry point from both the
            # workspace plugin package and the bundled solune distribution; load each target once.
            key = (ep.name, ep.value)
            if key in seen_entry_points:
                continue
            seen_entry_points.add(key)
            fallback_id = ep.name.replace("-", ".")
            try:
                obj = ep.load()
            except Exception as exc:  # broken install / missing optional dependency
                logger.exception("failed to import plugin entry point", entry_point=ep.name)
                found[fallback_id] = DiscoveredPlugin(
                    manifest={
                        "plugin": {
                            "id": fallback_id,
                            "name": ep.name,
                            "version": "0.0.0",
                            "solune_api": "*",
                        }
                    },
                    source="builtin",
                    entry=ep.name,
                    path=None,
                    obj=None,
                    error=f"import failed: {type(exc).__name__}: {exc}",
                )
                continue
            if not isinstance(obj, Plugin):
                logger.error("entry point is not a Plugin instance", entry_point=ep.name)
                continue
            try:
                manifest = getattr(obj, "manifest", None)
                manifest_path = getattr(obj, "manifest_path", None) or getattr(
                    obj.__class__, "manifest_path", None
                )
                if not manifest:
                    if manifest_path is None:
                        raise ManifestError("plugin has neither manifest nor manifest_path")
                    manifest = load_manifest(manifest_path)
                obj.manifest = manifest
                pid = manifest["plugin"]["id"]
                # Declarative plugins resolve resources relative to their manifest file;
                # code plugins relative to their Python module.
                if isinstance(obj, DeclarativePlugin) and manifest_path is not None:
                    module_dir = Path(manifest_path).resolve().parent
                else:
                    module_dir = _module_dir(obj)
                    if module_dir is None and manifest_path is not None:
                        module_dir = Path(manifest_path).resolve().parent
            except Exception as exc:
                logger.exception("invalid plugin manifest", entry_point=ep.name)
                found[fallback_id] = DiscoveredPlugin(
                    manifest={
                        "plugin": {
                            "id": fallback_id,
                            "name": ep.name,
                            "version": "0.0.0",
                            "solune_api": "*",
                        }
                    },
                    source="builtin",
                    entry=ep.name,
                    path=None,
                    obj=None,
                    error=f"invalid manifest: {exc}",
                )
                continue
            if pid in found:
                logger.warning("duplicate plugin id, keeping the first", plugin_id=pid)
                continue
            found[pid] = DiscoveredPlugin(
                manifest=manifest,
                source="builtin",
                entry=ep.name,
                path=str(module_dir) if module_dir else None,
                obj=obj,
            )

        # Drop-in declarative plugins in <data_dir>/plugins/<folder>/solune-plugin.toml
        plugins_dir = self.ctx.settings.plugins_dir
        if plugins_dir.exists():
            for manifest_path in sorted(plugins_dir.glob("*/solune-plugin.toml")):
                if manifest_path.parent.name.startswith("."):
                    # Staging/backup directories (marketplace installs, editors) are never plugins.
                    continue
                try:
                    manifest = load_manifest(manifest_path)
                except Exception as exc:
                    logger.warning("invalid drop-in plugin manifest", path=str(manifest_path), error=str(exc))
                    continue
                pid = manifest["plugin"]["id"]
                if pid in found:
                    logger.warning("drop-in plugin shadows existing id; skipping", plugin_id=pid)
                    continue
                if str((manifest.get("plugin") or {}).get("runtime") or "").lower() == "process":
                    obj: Any = ProcessPlugin(manifest_path, manifest)
                else:
                    obj = DeclarativePlugin(manifest_path)
                found[pid] = DiscoveredPlugin(
                    manifest=manifest,
                    source="data-dir",
                    entry=None,
                    path=str(manifest_path.parent),
                    obj=obj,
                )

        self._discovered = found
        return found

    # -- startup / shutdown ------------------------------------------------------

    async def start_all(self, app: Any) -> None:
        async with self._lifecycle_lock:
            self._app = app
            found = self.discover()
            async with self.ctx.sessionmaker() as session:
                existing = {
                    rec.id: rec for rec in (await session.execute(select(PluginRecord))).scalars().all()
                }
                for pid, discovered in found.items():
                    meta = discovered.manifest["plugin"]
                    perms = manifest_permissions(discovered.manifest)
                    record = existing.get(pid)
                    if record is None:
                        record = PluginRecord(
                            id=pid,
                            version=str(meta.get("version", "0.0.0")),
                            enabled=(discovered.source == "builtin" and discovered.error is None),
                            manifest=discovered.manifest,
                            permissions=perms,
                            source=discovered.source,
                            path=discovered.path,
                            status="discovered",
                        )
                        session.add(record)
                    else:
                        record.version = str(meta.get("version", "0.0.0"))
                        record.manifest = discovered.manifest
                        record.permissions = perms
                        record.source = discovered.source
                        record.path = discovered.path
                    self._states[pid] = PluginState(
                        record=record,
                        manifest=discovered.manifest,
                        plugin=discovered.obj,
                        source=discovered.source,
                        ui_dir=Path(discovered.path) if discovered.path else None,
                    )
                await session.commit()

            for state in self._topo_order():
                pid = state.record.id
                discovered = found[pid]
                if discovered.error:
                    # Surface broken imports/manifests immediately instead of showing a silent disabled entry.
                    msg = discovered.error
                    state.status = "error"
                    state.error = msg
                    await self._set_status(pid, "error", msg)
                    continue
                if not state.record.enabled:
                    state.status = "disabled"
                    continue
                # ``_start_plugin`` also verifies solune_api compatibility, dependencies and
                # cleans up partially registered capabilities on failure.
                await self._start_plugin(state)

            # Drop DB records for entry-point plugins that disappeared.
            async with self.ctx.sessionmaker() as session:
                for pid, record in existing.items():
                    if pid not in found:
                        await session.delete(record)
                await session.commit()

    async def stop_all(self) -> None:
        async with self._lifecycle_lock:
            for state in list(self._states.values()):
                if state.status == "running" and state.plugin is not None:
                    try:
                        await state.plugin.on_disable()
                    except Exception:
                        logger.exception("plugin on_disable failed", plugin=state.record.id)
                self._teardown(state)

    # -- enable / disable / config ----------------------------------------------

    async def enable(self, plugin_id: str) -> PluginState:
        async with self._lifecycle_lock:
            state = self._states.get(plugin_id)
            if state is None:
                raise KeyError(plugin_id)
            if state.status == "running":
                return state
            async with self.ctx.sessionmaker() as session:
                record = await session.get(PluginRecord, plugin_id)
                if record is None:
                    raise KeyError(plugin_id)
                record.enabled = True
                await session.commit()
            state.record.enabled = True
            if plugin_id in self._discovered:
                discovered = self._discovered[plugin_id]
                state.plugin = discovered.obj
                if discovered.error:
                    state.status = "error"
                    state.error = discovered.error
                    await self._set_status(plugin_id, "error", state.error)
                    return state
            await self._start_plugin(state)
            return state

    async def disable(self, plugin_id: str) -> PluginState:
        async with self._lifecycle_lock:
            state = self._states.get(plugin_id)
            if state is None:
                raise KeyError(plugin_id)
            if state.status == "running" and state.plugin is not None:
                try:
                    await state.plugin.on_disable()
                except Exception:
                    logger.exception("plugin on_disable failed", plugin=plugin_id)
            self._teardown(state)
            async with self.ctx.sessionmaker() as session:
                record = await session.get(PluginRecord, plugin_id)
                if record is not None:
                    record.enabled = False
                    record.status = "disabled"
                    record.error = None
                    await session.commit()
            state.record.enabled = False
            state.record.status = "disabled"
            state.record.error = None
            state.status = "disabled"
            state.error = None
            return state

    async def uninstall(self, plugin_id: str, *, keep_config: bool = False) -> bool:
        """Remove a data-dir plugin from the runtime and database (built-ins are protected)."""

        async with self._lifecycle_lock:
            state = self._states.get(plugin_id)
            if state is None:
                raise KeyError(plugin_id)
            if state.source != "data-dir":
                raise ValueError("内置插件不可卸载")
            if state.status == "running" and state.plugin is not None:
                try:
                    await state.plugin.on_disable()
                except Exception:
                    logger.exception("plugin on_disable failed", plugin=plugin_id)
            self._teardown(state)
            self._states.pop(plugin_id, None)
            self._discovered.pop(plugin_id, None)
            async with self.ctx.sessionmaker() as session:
                record = await session.get(PluginRecord, plugin_id)
                if record is not None:
                    await session.delete(record)
                if not keep_config:
                    config = await session.get(PluginConfig, plugin_id)
                    if config is not None:
                        await session.delete(config)
                await session.commit()
            return True

    async def restart(self, plugin_id: str) -> PluginState:
        async with self._lifecycle_lock:
            return await self._restart_locked(plugin_id)

    async def _restart_locked(self, plugin_id: str) -> PluginState:
        state = self._states.get(plugin_id)
        if state is None:
            raise KeyError(plugin_id)
        if state.status == "running" or (state.record.enabled and state.status == "error"):
            if state.status == "running" and state.plugin is not None:
                try:
                    await state.plugin.on_disable()
                except Exception:
                    logger.exception("plugin on_disable failed", plugin=plugin_id)
            self._teardown(state)
            if plugin_id in self._discovered:
                state.plugin = self._discovered[plugin_id].obj
                if self._discovered[plugin_id].error:
                    state.error = self._discovered[plugin_id].error
            if state.record.enabled:
                await self._start_plugin(state)
        return state

    async def update_config(self, plugin_id: str, config: dict[str, Any]) -> dict[str, Any]:
        async with self._lifecycle_lock:
            state = self._states.get(plugin_id)
            if state is None:
                raise KeyError(plugin_id)
            async with self.ctx.sessionmaker() as session:
                row = await session.get(PluginConfig, plugin_id)
                if row is None:
                    session.add(PluginConfig(plugin_id=plugin_id, config=config))
                else:
                    row.config = config
                    row.updated_at = utcnow()
                await session.commit()
            if state.record.enabled and state.status in {"running", "error"}:
                await self._restart_locked(plugin_id)
            return await self.get_config(plugin_id)

    async def get_config(self, plugin_id: str) -> dict[str, Any]:
        state = self._states.get(plugin_id)
        defaults = dict(state.manifest.get("config") or {}) if state else {}
        async with self.ctx.sessionmaker() as session:
            row = await session.get(PluginConfig, plugin_id)
            stored = dict(row.config) if row and isinstance(row.config, dict) else {}
        return {**defaults, **stored}

    async def reload(self) -> list[PluginState]:
        """Re-scan plugin sources: add new plugins, refresh changed manifests and remove deleted drop-ins."""

        async with self._lifecycle_lock:
            found = self.discover()
            removed_ids = [pid for pid in list(self._states) if pid not in found]
            for pid in removed_ids:
                state = self._states.pop(pid)
                if state.status == "running" and state.plugin is not None:
                    try:
                        await state.plugin.on_disable()
                    except Exception:
                        logger.exception("plugin on_disable failed", plugin=pid)
                self._teardown(state)
                self._discovered.pop(pid, None)
            # pid -> (previous plugin object, whether it was running and needs on_disable)
            restarts: dict[str, tuple[Plugin | None, bool]] = {}
            async with self.ctx.sessionmaker() as session:
                existing = {
                    rec.id: rec for rec in (await session.execute(select(PluginRecord))).scalars().all()
                }
                for pid in removed_ids:
                    record = existing.get(pid)
                    if record is not None:
                        await session.delete(record)
                    config = await session.get(PluginConfig, pid)
                    if config is not None:
                        await session.delete(config)
                for pid, discovered in found.items():
                    meta = discovered.manifest["plugin"]
                    version = str(meta.get("version", "0.0.0"))
                    perms = manifest_permissions(discovered.manifest)
                    record = existing.get(pid)
                    state = self._states.get(pid)
                    if record is None:
                        record = PluginRecord(
                            id=pid,
                            version=version,
                            enabled=False,
                            manifest=discovered.manifest,
                            permissions=perms,
                            source=discovered.source,
                            path=discovered.path,
                            status="disabled",
                            error=None,
                        )
                        session.add(record)
                        if state is None:
                            self._states[pid] = PluginState(
                                record=record,
                                manifest=discovered.manifest,
                                plugin=discovered.obj,
                                source=discovered.source,
                                ui_dir=Path(discovered.path) if discovered.path else None,
                                status="disabled",
                            )
                            continue
                        state.record = record
                        state.manifest = discovered.manifest
                        state.source = discovered.source
                        state.ui_dir = Path(discovered.path) if discovered.path else None
                        state.plugin = discovered.obj
                        state.status = "disabled"
                        state.error = None
                        continue
                    changed = (
                        record.version != version
                        or record.manifest != discovered.manifest
                        or record.permissions != perms
                        or record.source != discovered.source
                        or record.path != discovered.path
                    )
                    record.version = version
                    record.manifest = discovered.manifest
                    record.permissions = perms
                    record.source = discovered.source
                    record.path = discovered.path
                    if state is None:
                        state = PluginState(
                            record=record,
                            manifest=discovered.manifest,
                            plugin=discovered.obj,
                            source=discovered.source,
                            ui_dir=Path(discovered.path) if discovered.path else None,
                            status="disabled",
                        )
                        self._states[pid] = state
                        if record.enabled:
                            restarts[pid] = (None, False)
                        continue
                    was_running = state.status == "running"
                    previous_plugin = state.plugin
                    # Keep state pointing at the freshly loaded record so permissions/version stay in sync.
                    state.record = record
                    state.manifest = discovered.manifest
                    state.source = discovered.source
                    state.ui_dir = Path(discovered.path) if discovered.path else None
                    state.plugin = discovered.obj
                    if not record.enabled:
                        state.status = "disabled"
                        state.error = None
                        record.status = "disabled"
                        record.error = None
                        if was_running:
                            restarts[pid] = (previous_plugin, True)
                        continue
                    if discovered.error:
                        state.error = discovered.error
                        if was_running:
                            restarts[pid] = (previous_plugin, True)
                        else:
                            state.status = "error"
                            record.status = "error"
                            record.error = discovered.error
                        continue
                    state.error = None
                    if was_running:
                        if changed or discovered.source == "data-dir":
                            restarts[pid] = (previous_plugin, True)
                        else:
                            # Unchanged built-in stays on its existing plugin instance.
                            state.plugin = previous_plugin
                    else:
                        # Enabled but errored/stopped plugins get another start attempt on reload.
                        restarts[pid] = (previous_plugin if state.status == "running" else None, False)
                await session.commit()
            for state in self._topo_order():
                pid = state.record.id
                info = restarts.get(pid)
                if info is None:
                    continue
                previous_plugin, was_running = info
                if was_running and previous_plugin is not None:
                    try:
                        await previous_plugin.on_disable()
                    except Exception:
                        logger.exception("plugin on_disable failed", plugin=pid)
                self._teardown(state)
                if state.record.enabled:
                    await self._start_plugin(state)
            return list(self._states.values())

    # -- introspection ------------------------------------------------------------

    @property
    def states(self) -> dict[str, PluginState]:
        return self._states

    async def list_plugins(self) -> list[dict[str, Any]]:
        async with self.ctx.sessionmaker() as session:
            configs = {
                row.plugin_id: row.config
                for row in (await session.execute(select(PluginConfig))).scalars().all()
            }
        out: list[dict[str, Any]] = []
        for state in self._states.values():
            pid = state.record.id
            meta = state.manifest.get("plugin", {})
            defaults = state.manifest.get("config")
            stored = configs.get(pid)
            config = {
                **(defaults if isinstance(defaults, dict) else {}),
                **(stored if isinstance(stored, dict) else {}),
            }
            out.append(
                {
                    "id": pid,
                    "name": meta.get("name", pid),
                    "version": str(meta.get("version", "0.0.0")),
                    "description": meta.get("description", ""),
                    "icon": meta.get("icon", "🧩"),
                    "type": meta.get("type", ["capability"]),
                    "authors": meta.get("authors", []),
                    "license": meta.get("license", ""),
                    "homepage": meta.get("homepage"),
                    "soluneApi": meta.get("solune_api", "*"),
                    "source": state.source,
                    "enabled": bool(state.record.enabled),
                    "status": state.status,
                    "error": state.error or state.record.error,
                    "permissions": state.record.permissions or {},
                    "capabilities": [
                        {
                            "point": cap.get("point"),
                            "name": cap.get("name"),
                            "priority": cap.get("priority", 50),
                        }
                        for cap in state.manifest.get("capabilities", [])
                    ],
                    "config": config,
                    "configSchema": state.manifest.get("config_schema") or {},
                    "hasUi": bool((state.manifest.get("ui") or {}).get("entry")),
                }
            )
        out.sort(key=lambda p: (not p["enabled"], p["name"]))
        return out

    def ui_plugins(self) -> dict[str, Any]:
        api_prefix = (self.ctx.settings.base_path or "") + "/api/v1"
        plugins: list[dict[str, Any]] = []
        for state in self._states.values():
            if state.status != "running":
                continue
            manifest = state.manifest
            ui = manifest.get("ui") or {}
            if not isinstance(ui, dict):
                continue
            styles = ui.get("styles") or []
            if isinstance(styles, str):
                styles = [styles]
            if not isinstance(styles, (list, tuple)):
                styles = []
            if ui.get("entry") and state.ui_dir is not None:
                slots = [
                    {
                        "slot": (cap.get("meta") or {}).get("slot"),
                        "label": (cap.get("meta") or {}).get("label", ""),
                        "order": (cap.get("meta") or {}).get("order", 50),
                    }
                    for cap in manifest.get("capabilities", [])
                    if cap.get("point") == "ui.slot"
                ]
                plugins.append(
                    {
                        "id": state.record.id,
                        "name": manifest["plugin"].get("name", state.record.id),
                        "version": state.record.version,
                        "entry": f"{api_prefix}/plugins/{state.record.id}/ui/{str(ui['entry']).lstrip('/')}",
                        "styles": [
                            f"{api_prefix}/plugins/{state.record.id}/ui/{str(style).lstrip('/')}"
                            for style in styles
                            if isinstance(style, str)
                        ],
                        "slots": slots,
                    }
                )
        themes: list[dict[str, Any]] = []
        for record in self.registry.list("theme"):
            meta = record.meta if isinstance(record.meta, dict) else {}
            themes.append(
                {
                    "id": record.name,
                    "pluginId": record.plugin_id,
                    "label": meta.get("label", record.name),
                    "description": meta.get("description", ""),
                    "tokens": meta.get("tokens", {}),
                }
            )
        return {"plugins": plugins, "themes": themes}

    # -- internals ----------------------------------------------------------------

    def _topo_order(self) -> list[PluginState]:
        ordered: list[PluginState] = []
        done: set[str] = set()
        visiting: set[str] = set()

        def visit(pid: str) -> None:
            if pid in done or pid in visiting:
                return
            visiting.add(pid)
            state = self._states.get(pid)
            if state is not None:
                for dep in state.manifest.get("plugin", {}).get("depends_on") or []:
                    visit(str(dep))
                ordered.append(state)
            visiting.discard(pid)
            done.add(pid)

        for pid in list(self._states):
            visit(pid)
        return ordered

    def _invalidate_storage(self, plugin_id: str) -> None:
        storages = getattr(self.ctx, "storages", None)
        invalidate = getattr(storages, "invalidate_plugin", None)
        if callable(invalidate):
            invalidate(plugin_id)

    @staticmethod
    def _compat_error(manifest: dict[str, Any]) -> str | None:
        if not is_api_compatible(manifest):
            return (
                f"plugin requires solune_api {manifest.get('plugin', {}).get('solune_api')!r}, "
                "which is incompatible with this kernel"
            )
        return None

    async def _start_plugin(self, state: PluginState) -> None:
        pid = state.record.id
        manifest = state.manifest
        if state.plugin is None:
            msg = state.error or "plugin entry could not be loaded"
            state.status = "error"
            state.error = msg
            await self._set_status(pid, "error", msg)
            return
        compat_error = self._compat_error(manifest)
        if compat_error:
            state.status = "error"
            state.error = compat_error
            await self._set_status(pid, "error", compat_error)
            return
        if self._states_dependency_error(state):
            msg = self._states_dependency_error(state) or ""
            state.status = "error"
            state.error = msg
            await self._set_status(pid, "error", msg)
            return
        config = await self.get_config(pid)
        perms = manifest_permissions(manifest)
        allowed_hosts: list[str] = []
        raw_hosts = perms.get("net.outbound") or []
        if isinstance(raw_hosts, str):
            raw_hosts = [raw_hosts]
        allowed_hosts.extend(str(host) for host in raw_hosts)
        config_keys = perms.get("net.outbound_config") or []
        if isinstance(config_keys, str):
            config_keys = [config_keys]
        for key in config_keys:
            value = config.get(str(key))
            parsed = urlparse(str(value or "").strip())
            if parsed.scheme in {"http", "https"} and parsed.hostname:
                host = parsed.hostname.lower().rstrip(".")
                if host and host not in allowed_hosts:
                    allowed_hosts.append(host)
        http = GuardedHttp(pid, allowed_hosts)
        state.http = http
        ctx = PluginContext(
            plugin_id=pid,
            manifest=manifest,
            config=config,
            logger=structlog.get_logger("solune.plugin").bind(plugin=pid),
            registry=self.registry,
            events=self.events,
            tasks=self.tasks,
            db=PluginDB(pid, self.ctx.sessionmaker),
            http=http,
            kv=PluginKV(pid, self.ctx.sessionmaker),
        )
        state.ctx = ctx
        try:
            for cap in manifest.get("capabilities", []):
                point = str(cap["point"])
                name = str(cap.get("name") or point.rsplit(".", 1)[-1])
                priority = int(cap.get("priority", 50))
                meta = dict(cap.get("meta") or {})
                self.registry.add(
                    Registration(
                        point=point,
                        name=name,
                        impl=meta,
                        meta=meta,
                        plugin_id=pid,
                        priority=priority,
                    )
                )
            if state.plugin is not None:
                await state.plugin.setup(ctx)
            self._mount_routers(state)
            if state.plugin is not None:
                await state.plugin.on_enable()
            state.status = "running"
            state.error = None
            await self._set_status(pid, "running", None)
            logger.info("plugin started", plugin=pid, version=state.record.version)
        except Exception as exc:
            logger.exception("plugin failed to start", plugin=pid)
            if state.plugin is not None:
                try:
                    await state.plugin.on_disable()
                except Exception:
                    logger.exception("plugin cleanup after failed start failed", plugin=pid)
            self.registry.remove_plugin(pid)
            self.events.unsubscribe_plugin(pid)
            self.tasks.unregister_plugin(pid)
            self._unmount_routers(state)
            with contextlib.suppress(Exception):
                await http.aclose()
            state.http = None
            state.ctx = None
            self._invalidate_storage(pid)
            state.status = "error"
            state.error = f"{type(exc).__name__}: {exc}"
            await self._set_status(pid, "error", state.error)

    def _states_dependency_error(self, state: PluginState) -> str | None:
        for dep in state.manifest.get("plugin", {}).get("depends_on") or []:
            dep_state = self._states.get(str(dep))
            if dep_state is None:
                return f"missing dependency: {dep}"
            if dep_state.status != "running":
                return f"dependency {dep} is not running"
        return None

    def _teardown(self, state: PluginState) -> None:
        pid = state.record.id
        self.registry.remove_plugin(pid)
        self.events.unsubscribe_plugin(pid)
        self.tasks.unregister_plugin(pid)
        self._unmount_routers(state)
        if state.http is not None:
            with contextlib.suppress(RuntimeError):  # pragma: no cover
                asyncio.get_running_loop().create_task(state.http.aclose())
            state.http = None
        state.ctx = None
        self._invalidate_storage(pid)

    def _mount_routers(self, state: PluginState) -> None:
        if self._app is None or state.ctx is None:
            return
        pid = state.record.id
        for router, prefix in state.ctx.routers:
            before = list(self._app.router.routes)
            self._app.include_router(
                router,
                prefix=f"/api/v1/plugins/{pid}{prefix}",
                tags=["plugins"],
            )
            added = [route for route in self._app.router.routes if route not in before]
            # Keep API + plugin routers ahead of the SPA catch-all routes (named "spa:*").
            spa_index = next(
                (
                    index
                    for index, route in enumerate(self._app.router.routes)
                    if str(getattr(route, "name", "")).startswith("spa:")
                ),
                None,
            )
            if spa_index is not None:
                for route in added:
                    try:
                        self._app.router.routes.remove(route)
                    except ValueError:
                        continue
                    self._app.router.routes.insert(spa_index, route)
                    spa_index += 1
            state.routes.extend(added)
        if state.routes:
            self._app.openapi_schema = None

    def _unmount_routers(self, state: PluginState) -> None:
        if self._app is None or not state.routes:
            state.routes.clear()
            return
        for route in state.routes:
            with contextlib.suppress(ValueError):
                self._app.router.routes.remove(route)
        state.routes.clear()
        self._app.openapi_schema = None

    async def _set_status(self, plugin_id: str, status: str, error: str | None) -> None:
        state = self._states.get(plugin_id)
        async with self.ctx.sessionmaker() as session:
            record = await session.get(PluginRecord, plugin_id)
            if record is not None:
                record.status = status
                record.error = error
                await session.commit()
                if state is not None:
                    state.record.status = status
                    state.record.error = error
