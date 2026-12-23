"""FastAPI dependencies and error helpers."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Annotated

from fastapi import Depends, HTTPException, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..context import AppContext
from ..models import ApiKey, User, as_utc, utcnow
from ..security import decode_access_token, hash_token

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


def client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    return request.client.host if request.client else None
