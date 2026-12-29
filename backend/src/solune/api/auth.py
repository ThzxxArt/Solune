"""Authentication, current-user endpoints and personal API keys."""

from __future__ import annotations

import asyncio
import re
import time
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .. import __version__
from ..context import AppContext
from ..models import ApiKey, AuditLog, PlaybackSession, RefreshToken, User, as_utc, utcnow
from ..security import (
    create_access_token,
    hash_password,
    hash_token,
    new_api_key,
    new_refresh_token,
    verify_password,
)
from ..serializers import iso, user_public
from .deps import CtxDep, CurrentUser, DbDep, RawToken, api_error, client_ip

router = APIRouter(prefix="/auth", tags=["auth"])

_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
COOKIE_NAME = "solune_refresh"
LOGIN_MAX_FAILURES = 5
LOGIN_WINDOW_SECONDS = 300.0
LOGIN_MAX_TRACKED_KEYS = 512
_DUMMY_HASH = hash_password("solune-invalid-login-password-placeholder")


class SetupRequest(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=8, max_length=128)
    displayName: str | None = Field(default=None, max_length=64)


class LoginRequest(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=128)
    deviceName: str = Field(default="", max_length=120)


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=8, max_length=128)
    displayName: str | None = Field(default=None, max_length=64)


class RefreshRequest(BaseModel):
    refreshToken: str | None = Field(default=None, max_length=256)


class UpdateMeRequest(BaseModel):
    displayName: str | None = Field(default=None, max_length=64)
    preferences: dict[str, Any] | None = None


class ChangePasswordRequest(BaseModel):
    currentPassword: str = Field(max_length=128)
    newPassword: str = Field(min_length=8, max_length=128)


class ApiKeyRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)


_PREFERENCE_KEYS = {"theme", "autoplayNext", "tvMode", "language", "parentalMaxAge", "onboardingDone"}
MAX_API_KEYS_PER_USER = 50


def sanitize_preferences(values: dict[str, Any]) -> dict[str, Any]:
    """Validate account preferences so invalid client data can not poison auth state."""

    if len(values) > 16:
        raise api_error(422, "invalid_preferences", "偏好设置项过多")
    cleaned: dict[str, Any] = {}
    for key, value in values.items():
        if key not in _PREFERENCE_KEYS:
            raise api_error(422, "invalid_preferences", f"不支持的偏好设置：{key}")
        if key == "theme":
            if value not in {"dark", "light"}:
                raise api_error(422, "invalid_preferences", "主题只能是 dark 或 light")
        elif key in {"autoplayNext", "tvMode", "onboardingDone"}:
            if not isinstance(value, bool):
                raise api_error(422, "invalid_preferences", f"{key} 必须是布尔值")
        elif key == "language":
            if value not in {"zh-CN", "en"}:
                raise api_error(422, "invalid_preferences", "语言只能是 zh-CN 或 en")
        elif key == "parentalMaxAge" and (
            isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 21
        ):
            raise api_error(422, "invalid_preferences", "parentalMaxAge 必须是 0–21 的整数")
        cleaned[key] = value
    return cleaned


async def _issue_tokens(
    ctx: AppContext,
    db: AsyncSession,
    user: User,
    request: Request,
    response: Response,
    device_name: str = "",
) -> dict[str, Any]:
    access = create_access_token(
        ctx.secret,
        user.id,
        user.role,
        ctx.settings.access_token_minutes,
        password_hash=user.password_hash,
    )
    raw_refresh, refresh_hash = new_refresh_token()
    now = utcnow()
    # Keep the refresh-token table bounded: expired or already-revoked rows can never be used again.
    await db.execute(
        delete(RefreshToken).where(
            RefreshToken.user_id == user.id,
            or_(RefreshToken.revoked.is_(True), RefreshToken.expires_at <= now),
        )
    )
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=refresh_hash,
            device_name=(device_name or "")[:120],
            expires_at=now + timedelta(days=ctx.settings.refresh_token_days),
        )
    )
    await db.commit()
    proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    secure = request.url.scheme == "https" or proto == "https"
    response.set_cookie(
        COOKIE_NAME,
        raw_refresh,
        max_age=ctx.settings.refresh_token_days * 86400,
        httponly=True,
        samesite="lax",
        secure=secure,
        path=ctx.settings.base_path + "/api/v1/auth",
    )
    return {
        "accessToken": access,
        "refreshToken": raw_refresh,
        "tokenType": "bearer",
        "expiresIn": ctx.settings.access_token_minutes * 60,
        "user": user_public(user),
    }


@router.get("/status")
async def auth_status(ctx: CtxDep, db: DbDep) -> dict[str, Any]:
    user_count = int((await db.execute(select(func.count()).select_from(User))).scalar_one())
    return {
        "setupRequired": user_count == 0,
        "allowRegistration": ctx.settings.allow_registration,
        "siteName": ctx.settings.site_name,
        "version": __version__,
    }


@router.post("/setup")
async def initial_setup(
    body: SetupRequest, request: Request, response: Response, ctx: CtxDep, db: DbDep
) -> dict[str, Any]:
    async with ctx.setup_lock:
        user_count = int((await db.execute(select(func.count()).select_from(User))).scalar_one())
        if user_count > 0:
            raise api_error(409, "already_initialized", "系统已初始化，请直接登录")
        username = body.username.strip()
        if not _USERNAME_RE.match(username):
            raise api_error(422, "invalid_username", "用户名需为 3–32 位字母、数字、下划线、点或短横线")
        user = User(
            username=username,
            display_name=(body.displayName or username).strip()[:64] or username,
            password_hash=await asyncio.to_thread(hash_password, body.password),
            role="admin",
            preferences={},
        )
        db.add(user)
        await db.flush()
        db.add(
            AuditLog(
                actor_id=user.id,
                action="auth.setup",
                target=user.username,
                ip=client_ip(request),
            )
        )
        await db.commit()
        await db.refresh(user)
        return await _issue_tokens(ctx, db, user, request, response, "setup")


@router.post("/register")
async def register(
    body: RegisterRequest, request: Request, response: Response, ctx: CtxDep, db: DbDep
) -> dict[str, Any]:
    if not ctx.settings.allow_registration:
        raise api_error(403, "registration_disabled", "当前站点未开放自助注册")
    async with ctx.setup_lock:
        user_count = int((await db.execute(select(func.count()).select_from(User))).scalar_one())
        if user_count == 0:
            raise api_error(409, "setup_required", "请先完成管理员初始化")
        username = body.username.strip()
        if not _USERNAME_RE.match(username):
            raise api_error(422, "invalid_username", "用户名需为 3–32 位字母、数字、下划线、点或短横线")
        existing = (
            (await db.execute(select(User).where(func.lower(User.username) == username.lower())))
            .scalars()
            .first()
        )
        if existing is not None:
            raise api_error(409, "username_taken", "用户名已存在")
        user = User(
            username=username,
            display_name=(body.displayName or username).strip()[:64] or username,
            password_hash=await asyncio.to_thread(hash_password, body.password),
            role="user",
            preferences={},
        )
        db.add(user)
        await db.flush()
        db.add(
            AuditLog(
                actor_id=user.id,
                action="auth.register",
                target=user.username,
                ip=client_ip(request),
            )
        )
        await db.commit()
        await db.refresh(user)
        return await _issue_tokens(ctx, db, user, request, response, "register")


def _login_throttle_key(request: Request, username: str) -> str:
    # The socket peer is used directly; proxy headers are only honored from configured trusted
    # proxies (loopback by default) so direct clients cannot rotate headers to bypass throttling.
    host = client_ip(request) or "-"
    return f"{host}:{username.strip().lower()}"


def _check_login_throttle(ctx: AppContext, key: str, now: float) -> None:
    recent = [stamp for stamp in ctx.login_failures.get(key, []) if now - stamp < LOGIN_WINDOW_SECONDS]
    if recent:
        ctx.login_failures[key] = recent
    else:
        ctx.login_failures.pop(key, None)
    if len(ctx.login_failures) > LOGIN_MAX_TRACKED_KEYS:
        cleaned: dict[str, list[float]] = {}
        for other, stamps in ctx.login_failures.items():
            fresh = [stamp for stamp in stamps if now - stamp < LOGIN_WINDOW_SECONDS]
            if fresh:
                cleaned[other] = fresh[-LOGIN_MAX_FAILURES:]
        if len(cleaned) > LOGIN_MAX_TRACKED_KEYS:
            ordered = sorted(cleaned, key=lambda k: max(cleaned[k]) if cleaned[k] else 0.0, reverse=True)
            keep = set(ordered[:LOGIN_MAX_TRACKED_KEYS])
            if key in cleaned and key not in keep:
                keep.discard(ordered[LOGIN_MAX_TRACKED_KEYS - 1])
                keep.add(key)
            cleaned = {k: cleaned[k] for k in ordered if k in keep}
        ctx.login_failures.clear()
        ctx.login_failures.update(cleaned)
    if len(recent) >= LOGIN_MAX_FAILURES:
        raise api_error(429, "too_many_attempts", "登录尝试过于频繁，请稍后再试")


@router.post("/login")
async def login(
    body: LoginRequest, request: Request, response: Response, ctx: CtxDep, db: DbDep
) -> dict[str, Any]:
    key = _login_throttle_key(request, body.username)
    if len(ctx.login_locks) > 256:
        for other in list(ctx.login_locks):
            if other != key and not ctx.login_locks[other].locked():
                ctx.login_locks.pop(other, None)
    lock = ctx.login_locks.setdefault(key, asyncio.Lock())
    # Serialize attempts per (peer, username): concurrent requests cannot race past the counter,
    # and Argon2 runs in a worker thread so verification never blocks the event loop.
    async with lock:
        now = time.monotonic()
        _check_login_throttle(ctx, key, now)
        user = (
            (await db.execute(select(User).where(func.lower(User.username) == body.username.strip().lower())))
            .scalars()
            .first()
        )
        if user is None:
            # Equalize timing with an Argon2 verification so username probing is harder.
            await asyncio.to_thread(verify_password, _DUMMY_HASH, body.password)
            valid = False
        else:
            valid = await asyncio.to_thread(verify_password, user.password_hash, body.password)
        if not valid:
            attempts = ctx.login_failures.setdefault(key, [])
            attempts.append(now)
            if len(attempts) > LOGIN_MAX_FAILURES:
                del attempts[:-LOGIN_MAX_FAILURES]
            db.add(
                AuditLog(
                    action="auth.login_failed",
                    target=body.username[:64],
                    ip=client_ip(request),
                )
            )
            await db.commit()
            raise api_error(401, "invalid_credentials", "用户名或密码不正确")
        if user.disabled:
            raise api_error(403, "account_disabled", "该账号已被禁用")
        ctx.login_failures.pop(key, None)
        user.last_login_at = utcnow()
        db.add(
            AuditLog(
                actor_id=user.id,
                action="auth.login",
                target=user.username,
                ip=client_ip(request),
            )
        )
        return await _issue_tokens(ctx, db, user, request, response, body.deviceName)


@router.post("/refresh")
async def refresh(
    request: Request,
    response: Response,
    ctx: CtxDep,
    db: DbDep,
    body: RefreshRequest | None = None,
) -> dict[str, Any]:
    raw = (body.refreshToken if body else None) or request.cookies.get(COOKIE_NAME)
    if not raw:
        raise api_error(401, "unauthorized", "缺少刷新令牌")
    row = (
        (await db.execute(select(RefreshToken).where(RefreshToken.token_hash == hash_token(raw))))
        .scalars()
        .first()
    )
    if row is None or row.revoked or as_utc(row.expires_at) <= utcnow():  # type: ignore[operator]
        raise api_error(401, "invalid_refresh_token", "登录已过期，请重新登录")
    user = await db.get(User, row.user_id)
    if user is None or user.disabled:
        raise api_error(401, "invalid_refresh_token", "账号不可用")
    # Atomically consume the token: two concurrent refresh calls must never both succeed.
    consumed = await db.execute(
        update(RefreshToken)
        .where(RefreshToken.id == row.id, RefreshToken.revoked.is_(False))
        .values(revoked=True)
    )
    if int(consumed.rowcount or 0) != 1:
        await db.rollback()
        raise api_error(401, "invalid_refresh_token", "登录已过期，请重新登录")
    return await _issue_tokens(ctx, db, user, request, response, row.device_name)


@router.post("/logout")
async def logout(
    request: Request, response: Response, ctx: CtxDep, db: DbDep, body: RefreshRequest | None = None
) -> dict[str, Any]:
    raw = (body.refreshToken if body else None) or request.cookies.get(COOKIE_NAME)
    if raw:
        # Atomic conditional update avoids StaleDataError when refresh rotates the same token
        # concurrently; a token already consumed/rotated is simply already revoked.
        await db.execute(
            update(RefreshToken)
            .where(RefreshToken.token_hash == hash_token(raw), RefreshToken.revoked.is_(False))
            .values(revoked=True)
        )
        await db.commit()
    response.delete_cookie(COOKIE_NAME, path=ctx.settings.base_path + "/api/v1/auth")
    return {"ok": True}


@router.get("/me")
async def get_me(user: CurrentUser, ctx: CtxDep) -> dict[str, Any]:
    return {
        "user": user_public(user),
        "permissions": {"isAdmin": user.role == "admin"},
        "server": {"siteName": ctx.settings.site_name, "version": __version__},
    }


@router.patch("/me")
async def update_me(body: UpdateMeRequest, user: CurrentUser, ctx: CtxDep, db: DbDep) -> dict[str, Any]:
    async with ctx.admin_lock:
        await _reload_active_user(db, user)
        if body.displayName is not None and body.displayName.strip():
            user.display_name = body.displayName.strip()[:64]
        if body.preferences is not None:
            # Refresh above so concurrent preference patches merge instead of overwriting each other.
            merged = dict(user.preferences or {})
            merged.update(sanitize_preferences(body.preferences))
            user.preferences = merged
        await db.commit()
        await db.refresh(user)
    return {"user": user_public(user)}


async def _reload_active_user(db: AsyncSession, user: User) -> None:
    """Reload the account under ``admin_lock`` so disabled/deleted state cannot slip through."""

    try:
        await db.refresh(user)
    except Exception:
        raise api_error(401, "unauthorized", "登录已失效，请重新登录") from None
    if user.disabled:
        raise api_error(401, "unauthorized", "登录已失效，请重新登录")


@router.post("/me/password")
async def change_password(
    body: ChangePasswordRequest,
    request: Request,
    response: Response,
    user: CurrentUser,
    ctx: CtxDep,
    db: DbDep,
) -> dict[str, Any]:
    async with ctx.admin_lock:
        await _reload_active_user(db, user)
        if not await asyncio.to_thread(verify_password, user.password_hash, body.currentPassword):
            raise api_error(400, "invalid_password", "当前密码不正确")
        user.password_hash = await asyncio.to_thread(hash_password, body.newPassword)
        await db.execute(update(RefreshToken).where(RefreshToken.user_id == user.id).values(revoked=True))
        await db.execute(delete(ApiKey).where(ApiKey.user_id == user.id))
        await db.commit()
        result = await _issue_tokens(ctx, db, user, request, response, "password-change")
    # Match admin password resets: changing the password also ends active transcode sessions.
    async with ctx.sessionmaker() as session_db:
        active_ids = (
            (
                await session_db.execute(
                    select(PlaybackSession.id).where(
                        PlaybackSession.user_id == user.id,
                        PlaybackSession.status == "active",
                    )
                )
            )
            .scalars()
            .all()
        )
    for session_id in active_ids:
        await ctx.transcode.stop_session(str(session_id))
    # Other devices must lose live realtime/party sockets in addition to refresh tokens.
    await ctx.ws.disconnect_user(user.id)
    await ctx.party.disconnect_user(user.id)
    return result


# -- personal API keys ----------------------------------------------------------


@router.get("/me/api-keys")
async def list_api_keys(user: CurrentUser, db: DbDep) -> dict[str, Any]:
    rows = (
        (await db.execute(select(ApiKey).where(ApiKey.user_id == user.id).order_by(ApiKey.created_at.desc())))
        .scalars()
        .all()
    )
    return {
        "items": [
            {
                "id": row.id,
                "name": row.name,
                "prefix": row.prefix,
                "createdAt": iso(row.created_at),
                "lastUsedAt": iso(row.last_used_at),
            }
            for row in rows
        ]
    }


@router.post("/me/api-keys")
async def create_api_key(body: ApiKeyRequest, user: CurrentUser, ctx: CtxDep, db: DbDep) -> dict[str, Any]:
    name = body.name.strip()[:120]
    if not name:
        raise api_error(422, "invalid_name", "API 密钥名称不能为空")
    async with ctx.admin_lock:
        await _reload_active_user(db, user)
        existing = int(
            (
                await db.execute(select(func.count()).select_from(ApiKey).where(ApiKey.user_id == user.id))
            ).scalar_one()
        )
        if existing >= MAX_API_KEYS_PER_USER:
            raise api_error(
                422,
                "api_key_limit",
                f"个人 API 密钥数量已达上限（{MAX_API_KEYS_PER_USER}），请先删除不用的密钥",
            )
        raw, prefix, key_hash = new_api_key()
        row = ApiKey(user_id=user.id, name=name, prefix=prefix, key_hash=key_hash)
        db.add(row)
        await db.commit()
        await db.refresh(row)
    return {
        "id": row.id,
        "name": row.name,
        "prefix": prefix,
        "key": raw,
        "createdAt": iso(row.created_at),
    }


@router.delete("/me/api-keys/{key_id}")
async def delete_api_key(key_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    row = await db.get(ApiKey, key_id)
    if row is None or row.user_id != user.id:
        raise api_error(404, "not_found", "API 密钥不存在")
    await db.execute(delete(ApiKey).where(ApiKey.id == key_id))
    await db.commit()
    return {"ok": True}


_ = RawToken  # re-exported convenience for routers
