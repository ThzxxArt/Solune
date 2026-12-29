"""Password hashing and JWT/token helpers."""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError, ValueError):
        return False


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def new_refresh_token() -> tuple[str, str]:
    """Return ``(raw, sha256)`` for a new refresh token."""

    raw = secrets.token_urlsafe(40)
    return raw, hash_token(raw)


def password_binding(password_hash: str) -> str:
    """Short non-reversible fingerprint embedded in access tokens to bind them to password state."""

    return hashlib.sha256(str(password_hash or "").encode("utf-8")).hexdigest()[:16]


def create_access_token(
    secret: str, user_id: str, role: str, minutes: int, *, password_hash: str | None = None
) -> str:
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": user_id,
        "role": role,
        "typ": "access",
        "jti": secrets.token_hex(8),
        "iat": now,
        "exp": now + timedelta(minutes=minutes),
    }
    if password_hash is not None:
        payload["pwd"] = password_binding(password_hash)
    return jwt.encode(payload, secret, algorithm="HS256")


def decode_access_token(secret: str, token: str) -> dict[str, Any] | None:
    try:
        payload = jwt.decode(token, secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    if payload.get("typ") != "access" or not payload.get("sub"):
        return None
    return payload


def new_api_key() -> tuple[str, str, str]:
    """Return ``(raw, prefix, sha256)`` for a new personal API key."""

    raw = "sl_" + secrets.token_urlsafe(32)
    return raw, raw[:10], hash_token(raw)


def new_ticket() -> str:
    return secrets.token_urlsafe(24)
