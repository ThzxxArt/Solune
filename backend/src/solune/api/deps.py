"""FastAPI dependencies and error helpers."""

from __future__ import annotations

import ipaddress
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Annotated

from fastapi import Depends, HTTPException, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..context import AppContext
from ..models import ApiKey, User, as_utc, utcnow
from ..security import decode_access_token, hash_token, password_binding

bearer_scheme = HTTPBearer(auto_error=False)


def api_error(status_code: int, code: str, message: str, details: object = None) -> HTTPException:
    return HTTPException(
        status_code=status_code, detail={"code": code, "message": message, "details": details}
    )


def get_ctx(request: Request) -> AppContext:
    return request.app.state.ctx


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    ctx: AppContext = request.app.state.ctx
    async with ctx.sessionmaker() as session:
        yield session


CtxDep = Annotated[AppContext, Depends(get_ctx)]
DbDep = Annotated[AsyncSession, Depends(get_db)]
TokenQuery = Query(default=None, include_in_schema=False)


def extract_token(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None,
    token_query: str | None,
) -> str | None:
    if credentials is not None and credentials.credentials:
        return credentials.credentials
    if token_query:
        return token_query
    return None


async def user_from_token(db: AsyncSession, ctx: AppContext, token: str | None) -> User | None:
    if not token:
        return None
    if token.startswith("sl_"):
        row = (await db.execute(select(ApiKey).where(ApiKey.key_hash == hash_token(token)))).scalars().first()
        if row is None:
            return None
        user = await db.get(User, row.user_id)
        if user is None or user.disabled:
            return None
        last_used = as_utc(row.last_used_at)
        if last_used is None or utcnow() - last_used > timedelta(minutes=1):
            row.last_used_at = utcnow()
            await db.commit()
        return user
    payload = decode_access_token(ctx.secret, token)
    if payload is None:
        return None
    user = await db.get(User, str(payload["sub"]))
    if user is None or user.disabled:
        return None
    # Tokens issued after v0.1.25 carry a password-state binding so resetting/changing the password
    # invalidates previously issued access tokens immediately instead of waiting for JWT expiry.
    # Legacy tokens without the claim remain accepted until they expire.
    binding = payload.get("pwd")
    if binding is not None and str(binding) != password_binding(user.password_hash):
        return None
    return user


async def get_raw_token(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)] = None,
    token: str | None = TokenQuery,
) -> str:
    raw = extract_token(request, credentials, token)
    if not raw:
        raise api_error(401, "unauthorized", "请先登录")
    return raw


async def get_current_user(
    request: Request,
    db: DbDep,
    ctx: CtxDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)] = None,
    token: str | None = TokenQuery,
) -> User:
    raw = extract_token(request, credentials, token)
    user = await user_from_token(db, ctx, raw)
    if user is None:
        raise api_error(401, "unauthorized", "登录已失效，请重新登录")
    return user


async def get_optional_user(
    request: Request,
    db: DbDep,
    ctx: CtxDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)] = None,
    token: str | None = TokenQuery,
) -> User | None:
    raw = extract_token(request, credentials, token)
    if not raw:
        return None
    return await user_from_token(db, ctx, raw)


async def get_admin_user(user: Annotated[User, Depends(get_current_user)]) -> User:
    if user.role != "admin":
        raise api_error(403, "forbidden", "需要管理员权限")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
OptionalUser = Annotated[User | None, Depends(get_optional_user)]
AdminUser = Annotated[User, Depends(get_admin_user)]
RawToken = Annotated[str, Depends(get_raw_token)]


def _valid_ip(value: str | None) -> str | None:
    text = str(value or "").strip()
    if not text or len(text) > 64:
        return None
    try:
        return str(ipaddress.ip_address(text))
    except ValueError:
        return None


def _ip_matches_any(address: str | None, networks: list[str] | tuple[str, ...]) -> bool:
    ip = _valid_ip(address)
    if ip is None:
        return False
    parsed = ipaddress.ip_address(ip)
    for raw in networks or ():
        try:
            network = ipaddress.ip_network(str(raw).strip(), strict=False)
        except ValueError:
            continue
        if parsed.version == network.version and parsed in network:
            return True
    return False


def _resolve_client_ip(
    peer: str | None,
    *,
    real_ip: str | None,
    forwarded_for: str | None,
    trusted_proxies: list[str] | tuple[str, ...],
) -> str | None:
    """Return the client IP, honoring proxy headers only from trusted peers.

    Direct clients cannot spoof ``X-Forwarded-For``. Behind a trusted reverse proxy, the
    rightmost untrusted hop is used (nginx appends the real peer after client-supplied values).
    """

    if peer is None:
        return None
    if not _ip_matches_any(peer, trusted_proxies):
        return peer
    real = _valid_ip(real_ip)
    if real is not None:
        return real
    if forwarded_for:
        hops = [part.strip() for part in forwarded_for.split(",") if part.strip()]
        for hop in reversed(hops):
            candidate = _valid_ip(hop)
            if candidate is None:
                continue
            if _ip_matches_any(candidate, trusted_proxies):
                continue
            return candidate
        if hops:
            first = _valid_ip(hops[0])
            if first is not None:
                return first
    return peer


def client_ip(request: Request) -> str | None:
    peer = request.client.host if request.client else None
    trusted: list[str] = ["127.0.0.1", "::1"]
    try:
        settings = request.app.state.ctx.settings
        configured = getattr(settings, "trusted_proxies", None)
        if configured is not None:
            trusted = [str(item) for item in configured]
    except Exception:
        pass
    return _resolve_client_ip(
        peer,
        real_ip=request.headers.get("x-real-ip"),
        forwarded_for=request.headers.get("x-forwarded-for"),
        trusted_proxies=trusted,
    )
