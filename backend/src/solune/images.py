"""Image cache: content-addressed posters/backdrops and on-demand photo variants."""

from __future__ import annotations

import contextlib
import glob
import hashlib
import io
import os
import re
import threading
from pathlib import Path

from PIL import Image, ImageOps

try:  # optional HEIC/HEIF support
    import pillow_heif

    pillow_heif.register_heif_opener()
except Exception:  # pragma: no cover
    pass

Image.MAX_IMAGE_PIXELS = 250_000_000

SIZE_MAX_EDGE = {"sm": 320, "md": 960, "lg": 1920, "orig": 2560}
VALID_SIZES = ("sm", "md", "lg", "orig")
IMAGE_KEY_RE = re.compile(r"^[a-f0-9]{16,64}$")


def is_valid_image_key(value: object) -> bool:
    return isinstance(value, str) and IMAGE_KEY_RE.fullmatch(value) is not None


class ImageService:
    """Stores scraped artwork by content hash and derives resized JPEG variants."""

    def __init__(self, images_dir: Path, photos_dir: Path, *, max_bytes: int = 0) -> None:
        self._dir = images_dir
        self._photos_dir = photos_dir
        self._guard = threading.Lock()
        try:
            self._max_bytes = max(0, int(max_bytes or 0))
        except (TypeError, ValueError, OverflowError):
            self._max_bytes = 0
        self._pending_bytes = 0
        self._scan_needed = True

    # -- scraped / generated images ---------------------------------------------

    def _key_path(self, key: str, size: str) -> Path:
        if not is_valid_image_key(key):
            raise ValueError("invalid image key")
        return self._dir / key[:2] / f"{key}_{size}.jpg"

    def _source_path(self, key: str) -> Path:
        if not is_valid_image_key(key):
            raise ValueError("invalid image key")
        return self._dir / key[:2] / f"{key}.src"

    @staticmethod
    def _to_rgb(img: Image.Image) -> Image.Image:
        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
            rgba = img.convert("RGBA")
            background = Image.new("RGB", rgba.size, (10, 12, 22))
            background.paste(rgba, mask=rgba.split()[-1])
            return background
        return img.convert("RGB")

    def _write_jpeg(self, img: Image.Image, target: Path, max_edge: int, quality: int) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        copy = self._to_rgb(img)
        if max(copy.size) > max_edge:
            copy.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
        tmp = target.with_suffix(target.suffix + f".{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            copy.save(tmp, "JPEG", quality=quality, optimize=True, progressive=True)
            tmp.replace(target)
        except BaseException:
            with contextlib.suppress(OSError):
                tmp.unlink(missing_ok=True)
            raise

    def import_bytes(self, data: bytes) -> str:
        """Decode ``data`` as an image, store it by content hash and build variants."""

        if not data:
            raise ValueError("empty image data")
        key = hashlib.sha256(data).hexdigest()[:24]
        marker = self._source_path(key)
        if marker.exists():
            return key
        with Image.open(io.BytesIO(data)) as img:
            img = ImageOps.exif_transpose(img)
            img.load()
            self._write_jpeg(img, self._key_path(key, "orig"), SIZE_MAX_EDGE["orig"], 88)
            for size in ("sm", "md", "lg"):
                self._write_jpeg(img, self._key_path(key, size), SIZE_MAX_EDGE[size], 84)
        marker.parent.mkdir(parents=True, exist_ok=True)
        tmp_marker = marker.with_name(f"{marker.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            tmp_marker.write_bytes(data)
            tmp_marker.replace(marker)
        finally:
            with contextlib.suppress(OSError):
                tmp_marker.unlink(missing_ok=True)
        self._note_growth(len(data))
        return key

    def import_file(self, path: str | Path, max_bytes: int = 20 * 1024 * 1024) -> str:
        file = Path(path)
        if file.stat().st_size > max_bytes:
            raise ValueError("image file too large")
        return self.import_bytes(file.read_bytes())

    def ensure_variant(self, key: str, size: str) -> Path | None:
        if not is_valid_image_key(key):
            return None
        if size not in VALID_SIZES:
            size = "md"
        target = self._key_path(key, size)
        if target.exists():
            return target
        marker = self._source_path(key)
        if not marker.exists():
            return None
        with self._guard:
            if target.exists():
                return target
            try:
                with Image.open(marker) as img:
                    img = ImageOps.exif_transpose(img)
                    img.load()
                    self._write_jpeg(
                        img,
                        target,
                        SIZE_MAX_EDGE[size],
                        88 if size == "orig" else 84,
                    )
            except Exception:
                return None
        return target

    def has_image(self, key: str) -> bool:
        return is_valid_image_key(key) and self._source_path(key).exists()

    # -- user photos (variants derived on demand from the source file) ------------

    def _photo_target(self, file_id: str, source: Path, size: str) -> Path | None:
        try:
            stat = source.stat()
        except OSError:
            return None
        stamp = f"{stat.st_mtime_ns:x}-{stat.st_size:x}"
        return self._photos_dir / f"{file_id}_{stamp}_{size}.jpg"

    def photo_variant(self, file_id: str, source: Path, size: str) -> Path | None:
        if size not in VALID_SIZES:
            size = "md"
        if size == "orig":
            # Keep the source format for originals; callers serve the source file.
            return source if source.is_file() else None
        target = self._photo_target(file_id, source, size)
        if target is None:
            return None
        if target.exists():
            return target
        try:
            with self._guard:
                # Re-stat under the lock: the source may have changed while we waited, and an old
                # stamp written now would immediately be pruned by a newer request.
                target = self._photo_target(file_id, source, size)
                if target is None:
                    return None
                if target.exists():
                    created = False
                else:
                    with Image.open(source) as img:
                        img = ImageOps.exif_transpose(img)
                        img.load()
                        self._write_jpeg(img, target, SIZE_MAX_EDGE[size], 82)
                    created = True
                # Prune only while holding the generation lock so concurrent variants cannot delete
                # each other's freshly written files.
                self._prune_photo_variants(file_id, target, size)
        except Exception:
            return None
        if created:
            with contextlib.suppress(OSError):
                self._note_growth(target.stat().st_size)
        return target

    def _prune_photo_variants(self, file_id: str, keep: Path, size: str) -> None:
        # Target only this photo's stale variants instead of scanning the whole photos cache
        # directory while holding the generation lock.
        pattern = f"{glob.escape(str(file_id))}_*_{glob.escape(str(size))}.jpg"
        try:
            candidates = list(self._photos_dir.glob(pattern))
        except OSError:
            return
        for path in candidates:
            if path == keep:
                continue
            with contextlib.suppress(OSError):
                if path.is_file():
                    path.unlink()

    # -- cache budget -------------------------------------------------------------

    def _note_growth(self, size_bytes: int) -> None:
        if self._max_bytes <= 0:
            return
        enforce = False
        with self._guard:
            self._pending_bytes += max(0, int(size_bytes))
            threshold = max(1, min(8 * 1024 * 1024, self._max_bytes // 10))
            if self._scan_needed or self._pending_bytes >= threshold:
                self._pending_bytes = 0
                self._scan_needed = False
                enforce = True
        if enforce:
            self._enforce_cache_limit()

    def _enforce_cache_limit(self) -> None:
        limit = self._max_bytes
        if limit <= 0:
            return
        with self._guard:
            total = 0
            evictable: list[tuple[float, int, Path]] = []
            for base in (self._dir, self._photos_dir):
                if not base.exists():
                    continue
                for path in base.rglob("*"):
                    try:
                        if not path.is_file():
                            continue
                        stat = path.stat()
                    except OSError:
                        continue
                    total += stat.st_size
                    # Only completed .jpg derivatives are evictable; .src originals and in-flight
                    # .tmp writes (photo variants) must never be deleted by cache maintenance.
                    if path.name.endswith(".jpg"):
                        evictable.append((stat.st_mtime, stat.st_size, path))
            if total <= limit:
                return
            evictable.sort(key=lambda entry: entry[0])
            for _mtime, size_bytes, path in evictable:
                if total <= limit:
                    break
                with contextlib.suppress(OSError):
                    path.unlink()
                    total -= size_bytes

    # -- maintenance ---------------------------------------------------------------

    def cache_size_bytes(self) -> int:
        total = 0
        for base in (self._dir, self._photos_dir):
            if base.exists():
                for path in base.rglob("*"):
                    with contextlib.suppress(OSError):
                        if path.is_file():
                            total += path.stat().st_size
        return total
