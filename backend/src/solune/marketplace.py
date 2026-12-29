"""Signed plugin marketplace: index aggregation, mirrors, verified install/update/uninstall."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import io
import ipaddress
import json
import secrets
import shutil
import tarfile
import tempfile
import time
import zipfile
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

import httpx
import structlog
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from solune_plugin_sdk import load_manifest, parse_semver, validate_manifest

if TYPE_CHECKING:
    from .context import AppContext

logger = structlog.get_logger("solune.market")

MAX_ARCHIVE_BYTES = 20 * 1024 * 1024
MAX_EXTRACTED_BYTES = 60 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 400
MAX_INDEX_BYTES = 2 * 1024 * 1024


class MarketError(ValueError):
    """Raised for marketplace validation, signature or install failures."""


def _decode_b64_or_hex(value: str, expected_len: int | None = None) -> bytes:
    raw = value.strip()
    if not raw:
        raise MarketError("公钥或签名为空")
    candidates: list[bytes] = []
    # Hex strings (64 chars for a public key / 128 for a signature) are also valid base64
    # alphabet text, so decode both representations and pick the one with the right byte length.
    if len(raw) % 2 == 0 and all(ch in "0123456789abcdefABCDEF" for ch in raw):
        with contextlib.suppress(ValueError):
            candidates.append(bytes.fromhex(raw))
    with contextlib.suppress(Exception):
        candidates.append(base64.b64decode(raw, validate=True))
    if not candidates:
        try:
            candidates.append(bytes.fromhex(raw))
        except ValueError as exc:
            raise MarketError("无法解析公钥或签名格式") from exc
    if expected_len is not None:
        for candidate in candidates:
            if len(candidate) == expected_len:
                return candidate
        raise MarketError(f"公钥或签名长度无效（需要 {expected_len} 字节）")
    return candidates[0]


def verify_signature(entry: dict[str, Any], public_key: str) -> None:
    """Verify the Ed25519 signature over ``"{id}:{version}:{sha256}"``."""

    plugin_id = str(entry.get("id") or "")
    version = str(entry.get("version") or "")
    sha = str(entry.get("sha256") or "").lower()
    signature = str(entry.get("signature") or "")
    if len(sha) != 64:
        raise MarketError("市场条目缺少有效的 sha256")
    if not signature:
        raise MarketError("市场条目缺少签名")
    try:
        key_bytes = _decode_b64_or_hex(public_key, 32)
        key = Ed25519PublicKey.from_public_bytes(key_bytes)
    except (MarketError, ValueError) as exc:
        raise MarketError("市场公钥无效（需要 32 字节 Ed25519 公钥）") from exc
    message = f"{plugin_id}:{version}:{sha}".encode()
    try:
        sig_bytes = _decode_b64_or_hex(signature, 64)
        key.verify(sig_bytes, message)
    except InvalidSignature as exc:
        raise MarketError("插件签名校验失败") from exc
    except MarketError:
        raise
    except Exception as exc:
        raise MarketError("插件签名校验失败") from exc


def _remove_path(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        with contextlib.suppress(OSError):
            path.unlink()
    elif path.exists():
        shutil.rmtree(path, ignore_errors=True)


def _safe_member_path(name: str) -> PurePosixPath:
    cleaned = name.replace("\\", "/")
    path = PurePosixPath(cleaned)
    if path.is_absolute() or any(part in {"..", ""} for part in path.parts) or ":" in cleaned:
        raise MarketError(f"安装包包含非法路径：{name!r}")
    return path


def extract_plugin_archive(data: bytes, filename: str, target_dir: Path) -> Path:
    """Safely extract a zip / tar.gz plugin package into ``target_dir`` and return its root."""

    target_dir.mkdir(parents=True, exist_ok=True)
    entries = 0
    total = 0

    def write_member(rel: PurePosixPath, reader: Any) -> None:
        nonlocal entries, total
        entries += 1
        if entries > MAX_ARCHIVE_ENTRIES:
            raise MarketError("安装包文件数量过多")
        destination = (target_dir / Path(*rel.parts)).resolve()
        if target_dir.resolve() not in destination.parents and destination != target_dir.resolve():
            raise MarketError("安装包包含路径穿越")
        destination.parent.mkdir(parents=True, exist_ok=True)
        size = 0
        with destination.open("wb") as output:
            while chunk := reader(65536):
                size += len(chunk)
                total += len(chunk)
                if size > MAX_ARCHIVE_BYTES or total > MAX_EXTRACTED_BYTES:
                    raise MarketError("安装包解压后体积超出限制")
                output.write(chunk)

    lower = filename.lower()
    try:
        if lower.endswith(".zip") or data[:4] == b"PK\x03\x04":
            try:
                archive = zipfile.ZipFile(io.BytesIO(data))
            except zipfile.BadZipFile as exc:
                raise MarketError("无效的 zip 插件包") from exc
            with archive:
                for info in archive.infolist():
                    if info.is_dir():
                        continue
                    rel = _safe_member_path(info.filename)
                    with archive.open(info) as handle:
                        write_member(rel, handle.read)
        else:
            try:
                archive = tarfile.open(fileobj=io.BytesIO(data), mode="r:*")  # noqa: SIM115
            except tarfile.TarError as exc:
                raise MarketError("无效的 tar 插件包") from exc
            with archive:
                for member in archive.getmembers():
                    if member.isdir():
                        continue
                    if not member.isfile() or member.issym() or member.islnk():
                        raise MarketError("插件包不允许符号链接或特殊文件")
                    rel = _safe_member_path(member.name)
                    extracted = archive.extractfile(member)
                    if extracted is None:
                        continue
                    with extracted:
                        write_member(rel, extracted.read)
    except MarketError:
        raise
    except Exception as exc:
        raise MarketError(f"插件包损坏或无法解压：{type(exc).__name__}") from exc

    roots = [target_dir]
    children = [entry for entry in target_dir.iterdir() if entry.is_dir() and not entry.name.startswith(".")]
    if not (target_dir / "solune-plugin.toml").is_file() and len(children) == 1:
        roots.insert(0, children[0])
    manifest_root = next((root for root in roots if (root / "solune-plugin.toml").is_file()), None)
    if manifest_root is None:
        raise MarketError("插件包内没有 solune-plugin.toml")
    return manifest_root


class MarketplaceService:
    """Fetches signed plugin indexes and manages drop-in plugin installs."""

    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx
        self._index: dict[str, Any] | None = None
        self._index_source = ""
        self._fetched_at = 0.0
        self._mutate_lock = asyncio.Lock()

    def _index_sources(self) -> list[str]:
        return [*self.ctx.settings.market_urls, *self.ctx.settings.market_mirrors]

    async def _fetch_index_body(self, client: httpx.AsyncClient, url: str) -> dict[str, Any]:
        async with client.stream("GET", url) as response:
            if response.status_code != 200:
                raise MarketError(f"HTTP {response.status_code}")
            try:
                declared = int(response.headers.get("content-length") or 0)
            except (TypeError, ValueError):
                declared = 0
            if declared > MAX_INDEX_BYTES:
                raise MarketError("索引超过 2 MiB 大小限制")
            chunks: list[bytes] = []
            size = 0
            async for chunk in response.aiter_bytes():
                size += len(chunk)
                if size > MAX_INDEX_BYTES:
                    raise MarketError("索引超过 2 MiB 大小限制")
                chunks.append(chunk)
        try:
            data = json.loads(b"".join(chunks).decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise MarketError("索引不是有效的 JSON") from exc
        if not isinstance(data, dict) or not isinstance(data.get("plugins"), list):
            raise MarketError("索引格式无效")
        return data

    async def fetch_index(self, force: bool = False) -> dict[str, Any]:
        if not force and self._index is not None and time.monotonic() - self._fetched_at < 30.0:
            return self._index
        sources = self._index_sources()
        if not sources:
            raise MarketError("未配置插件市场索引（设置 SOLUNE_MARKET_URLS 后重试）")
        errors: list[str] = []
        async with httpx.AsyncClient(timeout=httpx.Timeout(12.0), follow_redirects=True) as client:
            for url in sources:
                try:
                    data = await self._fetch_index_body(client, url)
                except Exception as exc:
                    errors.append(f"{url} → {exc}")
                    continue
                self._index = data
                self._index_source = url
                self._fetched_at = time.monotonic()
                return data
        raise MarketError("无法获取插件市场索引：" + "; ".join(errors[:3]))

    def _check_signature(self, entry: dict[str, Any]) -> None:
        key = self.ctx.settings.market_public_key.strip()
        if key:
            verify_signature(entry, key)
        elif not self.ctx.settings.market_allow_unsigned:
            raise MarketError("未配置市场公钥（SOLUNE_MARKET_PUBLIC_KEY），已拒绝未签名插件")

    async def list_plugins(self, *, force: bool = False) -> dict[str, Any]:
        index = await self.fetch_index(force=force)
        states = self.ctx.runtime.states
        grouped: dict[str, list[dict[str, Any]]] = {}
        for entry in index.get("plugins", []):
            if not isinstance(entry, dict) or not entry.get("id") or not entry.get("version"):
                continue
            grouped.setdefault(str(entry["id"]), []).append(entry)
        plugins: list[dict[str, Any]] = []
        for plugin_id, entries in grouped.items():
            valid_entries: list[dict[str, Any]] = []
            for entry in entries:
                try:
                    parse_semver(str(entry["version"]))
                except ValueError:
                    continue
                valid_entries.append(entry)
            if not valid_entries:
                continue
            valid_entries.sort(key=lambda entry: parse_semver(str(entry["version"])), reverse=True)
            entries = valid_entries
            entry = entries[0]
            state = states.get(plugin_id)
            installed_version = state.record.version if state is not None else None
            update_available = False
            if installed_version:
                try:
                    update_available = parse_semver(str(entry.get("version"))) > parse_semver(
                        installed_version
                    )
                except ValueError:
                    update_available = False
            signature_ok = True
            signature_error = ""
            try:
                self._check_signature(entry)
            except MarketError as exc:
                signature_ok = False
                signature_error = str(exc)
            plugins.append(
                {
                    **entry,
                    "installed": state is not None,
                    "installedVersion": installed_version,
                    "installedSource": state.source if state is not None else None,
                    "updateAvailable": update_available,
                    "signatureValid": signature_ok,
                    "signatureError": signature_error,
                    "availableVersions": [str(item.get("version")) for item in entries],
                }
            )
        return {
            "name": index.get("name") or "Solune 插件市场",
            "version": index.get("version", 1),
            "generatedAt": index.get("generatedAt"),
            "source": self._index_source,
            "sources": self._index_sources(),
            "plugins": plugins,
        }

    @staticmethod
    def _pick_entry(entries: list[dict[str, Any]], plugin_id: str, version: str | None) -> dict[str, Any]:
        candidates: list[dict[str, Any]] = []
        for entry in entries:
            if str(entry.get("id")) != plugin_id or not entry.get("version"):
                continue
            if version is not None and str(entry.get("version")) != str(version):
                continue
            try:
                parse_semver(str(entry["version"]))
            except ValueError:
                continue
            candidates.append(entry)
        if not candidates:
            raise MarketError("市场中找不到该插件或指定版本")
        candidates.sort(key=lambda entry: parse_semver(str(entry["version"])), reverse=True)
        return candidates[0]

    def _configured_market_hosts(self) -> set[str]:
        settings = getattr(self.ctx, "settings", None)
        hosts: set[str] = set()
        for value in [
            *(getattr(settings, "market_urls", None) or []),
            *(getattr(settings, "market_mirrors", None) or []),
        ]:
            try:
                host = httpx.URL(str(value)).host
            except Exception:
                continue
            if host:
                hosts.add(str(host).lower().rstrip("."))
        return hosts

    async def _download_package(self, entry: dict[str, Any]) -> bytes:
        urls: list[str] = []
        configured_hosts = self._configured_market_hosts()

        def _safe_url(raw: Any) -> str | None:
            text = str(raw or "").strip()
            if not text:
                return None
            try:
                parsed = httpx.URL(text)
            except Exception:
                return None
            if parsed.scheme not in {"http", "https"} or not parsed.host:
                raise MarketError(f"插件下载地址不支持该协议：{text[:120]}")
            host = str(parsed.host).lower().rstrip(".")
            restricted = host == "localhost" or host.endswith(".localhost")
            if not restricted:
                try:
                    address = ipaddress.ip_address(host.strip("[]"))
                except ValueError:
                    address = None
                if address is not None and (
                    address.is_loopback
                    or address.is_link_local
                    or address.is_unspecified
                    or address.is_multicast
                    or address.is_reserved
                ):
                    restricted = True
            if restricted and host not in configured_hosts:
                raise MarketError(f"插件下载地址指向受限网络：{text[:120]}")
            return text

        direct = _safe_url(entry.get("download_url") or entry.get("url"))
        if direct:
            urls.append(direct)
        path = str(entry.get("path") or "").lstrip("/")
        for mirror in self.ctx.settings.market_mirrors:
            if path:
                candidate = _safe_url(mirror.rstrip("/") + "/" + path)
                if candidate:
                    urls.append(candidate)
        extra_mirrors = entry.get("mirrors") or []
        if isinstance(extra_mirrors, str):
            extra_mirrors = [extra_mirrors]
        if isinstance(extra_mirrors, (list, tuple)):
            for extra in extra_mirrors:
                candidate = _safe_url(extra) if isinstance(extra, str) else None
                if candidate:
                    urls.append(candidate)
        if not urls:
            raise MarketError("市场条目缺少下载地址")
        errors: list[str] = []
        # Redirects are followed manually so every hop is revalidated against the private-network policy.
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0), follow_redirects=False) as client:
            for url in urls:
                try:
                    current = url
                    for hop in range(4):
                        chunks: list[bytes] = []
                        size = 0
                        async with client.stream("GET", current) as response:
                            if response.status_code in {301, 302, 303, 307, 308}:
                                location = response.headers.get("location")
                                if not location or hop == 3:
                                    raise MarketError("插件下载重定向次数过多")
                                target = _safe_url(str(httpx.URL(current).join(location)))
                                if not target:
                                    raise MarketError("插件下载重定向地址无效")
                                current = target
                                continue
                            if response.status_code != 200:
                                errors.append(f"{url} → HTTP {response.status_code}")
                                break
                            try:
                                declared = int(response.headers.get("content-length") or 0)
                            except (TypeError, ValueError):
                                declared = 0
                            if declared > MAX_ARCHIVE_BYTES:
                                raise MarketError("插件包超过 20MB 大小限制")
                            async for chunk in response.aiter_bytes():
                                size += len(chunk)
                                if size > MAX_ARCHIVE_BYTES:
                                    raise MarketError("插件包超过 20MB 大小限制")
                                chunks.append(chunk)
                            return b"".join(chunks)
                except MarketError:
                    raise
                except Exception as exc:
                    errors.append(f"{url} → {type(exc).__name__}: {exc}")
        raise MarketError("插件包下载失败：" + "; ".join(errors[:3]))

    async def _install_entry(self, entry: dict[str, Any]) -> dict[str, Any]:
        plugin_id = str(entry["id"])
        data = await self._download_package(entry)
        expected = str(entry.get("sha256") or "").lower()
        actual = hashlib.sha256(data).hexdigest()
        if actual != expected:
            raise MarketError("插件包 sha256 校验失败")

        plugins_dir = self.ctx.settings.plugins_dir
        plugins_dir.mkdir(parents=True, exist_ok=True)
        temp_dir = Path(tempfile.mkdtemp(prefix=".market-", dir=str(plugins_dir)))
        target = plugins_dir / plugin_id
        backup: Path | None = None
        try:
            try:
                root = extract_plugin_archive(
                    data, str(entry.get("filename") or entry.get("download_url") or "plugin.zip"), temp_dir
                )
                manifest = load_manifest(root / "solune-plugin.toml")
                validate_manifest(manifest)
            except MarketError:
                raise
            except (ValueError, OSError, RuntimeError) as exc:
                raise MarketError(f"插件清单无效：{exc}") from exc
            if str(manifest["plugin"]["id"]) != plugin_id:
                raise MarketError("插件清单中的 id 与市场条目不一致")
            if str(manifest["plugin"].get("version")) != str(entry.get("version")):
                raise MarketError("插件清单中的版本与市场条目不一致")
            existing_state = self.ctx.runtime.states.get(plugin_id)
            if existing_state is not None and existing_state.source != "data-dir":
                raise MarketError("内置插件不可被市场包覆盖")
            # Swap old -> backup -> new -> reload; restore the old directory on failure.
            try:
                if target.exists() or target.is_symlink():
                    backup = plugins_dir / f".market-backup-{plugin_id}-{secrets.token_hex(4)}"
                    target.replace(backup)
                root.replace(target)
                await self.ctx.runtime.reload()
            except Exception as exc:
                _remove_path(target)
                if backup is not None and backup.exists():
                    with contextlib.suppress(OSError):
                        backup.replace(target)
                    backup = None
                with contextlib.suppress(Exception):
                    await self.ctx.runtime.reload()
                if isinstance(exc, MarketError):
                    raise
                raise MarketError(f"插件安装后加载失败：{exc}") from exc
            state = self.ctx.runtime.states.get(plugin_id)
            if state is None:
                _remove_path(target)
                if backup is not None and backup.exists():
                    backup.replace(target)
                    backup = None
                with contextlib.suppress(Exception):
                    await self.ctx.runtime.reload()
                raise MarketError("插件安装后未被运行时发现")
            try:
                state = await self.ctx.runtime.enable(plugin_id)
            except Exception as exc:  # enable records start errors itself; unexpected failures roll back
                _remove_path(target)
                if backup is not None and backup.exists():
                    with contextlib.suppress(OSError):
                        backup.replace(target)
                    backup = None
                    with contextlib.suppress(Exception):
                        await self.ctx.runtime.reload()
                raise MarketError(f"插件启用失败：{exc}") from exc
            if state.status != "running":
                error = state.error or "插件启动失败"
                if backup is not None and backup.exists():
                    # An update must never leave a previously working plugin broken when the new
                    # version fails to start: restore the old directory and reload it.
                    _remove_path(target)
                    with contextlib.suppress(OSError):
                        backup.replace(target)
                    backup = None
                    with contextlib.suppress(Exception):
                        await self.ctx.runtime.reload()
                    raise MarketError(f"插件启动失败，已回滚到旧版本：{error}")
                return {
                    "ok": False,
                    "pluginId": plugin_id,
                    "version": str(entry.get("version")),
                    "status": state.status,
                    "error": error,
                }
            if backup is not None:
                _remove_path(backup)
                backup = None
            return {
                "ok": state.status == "running",
                "pluginId": plugin_id,
                "version": str(entry.get("version")),
                "status": state.status,
                "error": state.error,
            }
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
            if backup is not None and backup.exists():
                if not (target.exists() or target.is_symlink()):
                    with contextlib.suppress(OSError):
                        backup.replace(target)
                else:
                    logger.warning(
                        "preserving plugin marketplace backup after failed rollback",
                        plugin=plugin_id,
                        path=str(backup),
                    )

    async def install(self, plugin_id: str, version: str | None = None) -> dict[str, Any]:
        async with self._mutate_lock:
            index = await self.fetch_index()
            entry = self._pick_entry(index.get("plugins", []), plugin_id, version)
            self._check_signature(entry)
            state = self.ctx.runtime.states.get(plugin_id)
            if state is not None and state.source != "data-dir":
                raise MarketError("内置插件不可被市场包覆盖")
            return await self._install_entry(entry)

    async def update(self, plugin_id: str) -> dict[str, Any]:
        async with self._mutate_lock:
            state = self.ctx.runtime.states.get(plugin_id)
            if state is None:
                raise MarketError("插件尚未安装")
            if state.source != "data-dir":
                raise MarketError("内置插件通过 Solune 版本更新，不支持市场更新")
            index = await self.fetch_index()
            entry = self._pick_entry(index.get("plugins", []), plugin_id, None)
            try:
                installed_version = parse_semver(str(entry.get("version")))
                current_version = parse_semver(str(state.record.version))
            except ValueError as exc:
                raise MarketError("插件版本号格式无效，无法比较版本") from exc
            if installed_version <= current_version:
                raise MarketError("已是最新版本")
            self._check_signature(entry)
            return await self._install_entry(entry)

    async def uninstall(self, plugin_id: str) -> dict[str, Any]:
        async with self._mutate_lock:
            state = self.ctx.runtime.states.get(plugin_id)
            if state is None:
                raise MarketError("插件尚未安装")
            if state.source != "data-dir":
                raise MarketError("内置插件不可卸载")
            path = Path(state.record.path) if state.record.path else None
            await self.ctx.runtime.uninstall(plugin_id)
            plugins_dir = self.ctx.settings.plugins_dir.resolve()
            if path is not None:
                resolved = path.resolve()
                if resolved.parent == plugins_dir and resolved.exists():
                    shutil.rmtree(resolved, ignore_errors=True)
            return {"ok": True, "pluginId": plugin_id}

    @staticmethod
    def sign_entry(entry: dict[str, Any], private_key: Any) -> dict[str, Any]:
        """Helper used by tests / publishing tools to sign an index entry."""

        payload = dict(entry)
        sha = str(payload.get("sha256") or "").lower()
        message = f"{payload['id']}:{payload['version']}:{sha}".encode()
        payload["signature"] = base64.b64encode(private_key.sign(message)).decode("ascii")
        return payload


def index_json_bytes(index: dict[str, Any]) -> bytes:
    return json.dumps(index, ensure_ascii=False, indent=2).encode("utf-8")
