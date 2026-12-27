"""Global settings, data directory layout and secret handling."""

from __future__ import annotations

import contextlib
import os
import re
import secrets
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_BASE_PATH_RE = re.compile(r"^/[A-Za-z0-9._~/-]+$")


class Settings(BaseSettings):
    """Runtime configuration, overridable via ``SOLUNE_*`` environment variables."""

    model_config = SettingsConfigDict(env_prefix="SOLUNE_", env_file=".env", extra="ignore")

    app_name: str = "Solune"
    site_name: str = "拾光"
    data_dir: Path = Field(default_factory=lambda: Path.home() / ".solune")
    db_url: str | None = None
    host: str = "0.0.0.0"
    port: int = 8000
    server: str = "uvicorn"
    web_dist: Path | None = None
    admin_dist: Path | None = None
    base_path: str = ""

    @field_validator("base_path")
    @classmethod
    def _normalize_base_path(cls, value: str) -> str:
        """Normalise a deployment prefix such as ``solune`` / ``/solune/`` to ``/solune``."""

        text = (value or "").strip()
        if not text or text == "/":
            return ""
        if not text.startswith("/"):
            text = "/" + text
        text = text.rstrip("/")
        if text == "/":
            return ""
        parts = text.split("/")
        if not _BASE_PATH_RE.fullmatch(text) or "//" in text or any(part in {".", ".."} for part in parts):
            raise ValueError(
                "SOLUNE_BASE_PATH 只能包含字母、数字、点、下划线、短横线和 ~，且不能包含 . 或 .. 路径段"
            )
        return text

    # Plugin marketplace: signed index sources, optional mirrors and the trusted Ed25519 public key (base64 / hex).
    market_urls: list[str] = Field(default_factory=list)
    market_mirrors: list[str] = Field(default_factory=list)
    market_public_key: str = ""
    market_allow_unsigned: bool = False
    # DLNA / UPnP casting
    cast_enabled: bool = True
    secret_key: str | None = None
    access_token_minutes: int = 720
    refresh_token_days: int = 30
    allow_registration: bool = False
    ffmpeg: str = "ffmpeg"
    ffprobe: str = "ffprobe"
    hwaccel: str = "auto"  # auto | none | nvenc | qsv | amf | vaapi | videotoolbox
    hwaccel_device: str = "/dev/dri/renderD128"
    transcode_idle_seconds: int = 60
    transcode_max_concurrent: int = 2
    image_cache_mb: int = 1024
    max_upload_mb: int = 20
    allow_private_metadata_images: bool = False
    trusted_proxies: list[str] = Field(default_factory=lambda: ["127.0.0.1", "::1"])
    cors_origins: list[str] = Field(default_factory=list)
    debug: bool = False

    # ---- derived directories ------------------------------------------------

    @property
    def db_path(self) -> Path:
        return self.data_dir / "solune.db"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def images_dir(self) -> Path:
        return self.cache_dir / "images"

    @property
    def photos_dir(self) -> Path:
        return self.cache_dir / "photos"

    @property
    def plugins_dir(self) -> Path:
        return self.data_dir / "plugins"

    @property
    def transcodes_dir(self) -> Path:
        return self.data_dir / "transcodes"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def secret_file(self) -> Path:
        return self.data_dir / "secrets.key"

    def ensure_dirs(self) -> None:
        for directory in (
            self.data_dir,
            self.cache_dir,
            self.images_dir,
            self.photos_dir,
            self.plugins_dir,
            self.transcodes_dir,
            self.logs_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)

    # ---- database URLs ------------------------------------------------------

    def async_db_url(self) -> str:
        if self.db_url:
            return self.db_url
        return f"sqlite+aiosqlite:///{self.db_path.as_posix()}"

    def migration_db_url(self) -> str:
        """Synchronous driver URL used by Alembic."""

        if self.db_url:
            return (
                self.db_url.replace("+aiosqlite", "")
                .replace("+asyncpg", "+psycopg")
                .replace("postgresql://", "postgresql+psycopg://")
            )
        return f"sqlite:///{self.db_path.as_posix()}"

    # ---- secret -------------------------------------------------------------

    def _read_secret(self) -> str:
        try:
            return self.secret_file.read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def resolve_secret(self) -> str:
        """Return the signing secret, generating and persisting one on first run."""

        if self.secret_key:
            return self.secret_key
        existing = self._read_secret()
        if existing:
            return existing
        self.secret_file.parent.mkdir(parents=True, exist_ok=True)
        value = secrets.token_urlsafe(48)
        tmp = self.secret_file.with_name(f".{self.secret_file.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(value)
                handle.flush()
                with contextlib.suppress(OSError):
                    os.fsync(handle.fileno())
            try:
                # Atomic exclusive publish: concurrent first starts read the same winning secret.
                os.link(tmp, self.secret_file)
            except FileExistsError:
                winner = self._read_secret()
                if winner:
                    return winner
                with contextlib.suppress(OSError):
                    self.secret_file.unlink()
                with contextlib.suppress(OSError):
                    os.link(tmp, self.secret_file)
            except OSError:
                with contextlib.suppress(OSError):
                    os.replace(tmp, self.secret_file)
        finally:
            with contextlib.suppress(OSError):
                tmp.unlink()
        return self._read_secret() or value
