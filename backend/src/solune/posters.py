"""Share poster renderer: composes a 1080×1440 social card from item metadata and artwork.

Four built-in templates (``classic``, ``cinema``, ``minimal``, ``aurora``) plus an optional
accent colour let users pick the mood of the poster; the API and detail-page modal expose
the same template list returned by :data:`POSTER_TEMPLATES`.
"""

from __future__ import annotations

import io
import math
import re
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "C:/Windows/Fonts/msyhbd.ttc",
)
POSTER_SIZE = (1080, 1440)
POSTER_TEMPLATES: list[dict[str, str]] = [
    {"id": "classic", "label": "经典流光", "description": "模糊封面背景 + 右侧海报卡片 + 日金强调色"},
    {"id": "cinema", "label": "影院银幕", "description": "深色全幅背景 + 电影片头字幕排版"},
    {"id": "minimal", "label": "留白极简", "description": "宣纸白底色 + 克制排版与细线"},
    {"id": "aurora", "label": "极光渐变", "description": "星紫月蓝渐变 + 玻璃质感信息面板"},
]
DEFAULT_ACCENTS = {
    "classic": "#F6B64B",
    "cinema": "#E8B04A",
    "minimal": "#B4502E",
    "aurora": "#8B6CFF",
}
_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _font(size: int) -> ImageFont.ImageFont:
    for candidate in FONT_CANDIDATES:
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)  # Pillow ≥ 10.1
    except TypeError:  # pragma: no cover - very old Pillow
        return ImageFont.load_default()


def _wrap(text: str, limit: int, max_lines: int = 2) -> list[str]:
    text = (text or "").strip()
    lines: list[str] = []
    while text and len(lines) < max_lines:
        if len(text) <= limit:
            lines.append(text)
            break
        lines.append(text[:limit])
        text = text[limit:]
    if len(lines) == max_lines and len(text) > 0 and lines:
        lines[-1] = lines[-1][:-1] + "…"
    return lines


def _cover(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    return ImageOps.fit(img.convert("RGB"), size, method=Image.Resampling.LANCZOS, centering=(0.5, 0.45))


def _load_image(path: Path | None) -> Image.Image | None:
    if path is None or not path.is_file():
        return None
    try:
        with Image.open(path) as img:
            img = ImageOps.exif_transpose(img)
            img.load()
            return img.convert("RGB")
    except Exception:
        return None


def _hex_rgb(value: str | None, fallback: str) -> tuple[int, int, int]:
    text = (value or "").strip()
    if not _HEX_RE.fullmatch(text):
        text = fallback
    return int(text[1:3], 16), int(text[3:5], 16), int(text[5:7], 16)


def _mix(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return (
        int(a[0] + (b[0] - a[0]) * t),
        int(a[1] + (b[1] - a[1]) * t),
        int(a[2] + (b[2] - a[2]) * t),
    )


def _draw_poster_card(
    base: Image.Image,
    source: Image.Image | None,
    *,
    card_w: int = 360,
    card_h: int = 540,
    card_x: int = 644,
    card_y: int = 190,
    radius: int = 26,
    shadow: bool = True,
) -> Image.Image:
    if source is None:
        return base
    card = _cover(source, (card_w, card_h))
    if shadow:
        shadow_layer = Image.new("RGBA", POSTER_SIZE, (0, 0, 0, 0))
        sdraw = ImageDraw.Draw(shadow_layer)
        sdraw.rounded_rectangle(
            (card_x - 6, card_y + 18, card_x + card_w + 6, card_y + card_h + 30),
            radius=radius + 4,
            fill=(0, 0, 0, 150),
        )
        base = Image.alpha_composite(
            base.convert("RGBA"), shadow_layer.filter(ImageFilter.GaussianBlur(18))
        ).convert("RGB")
    mask = Image.new("L", (card_w, card_h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, card_w, card_h), radius=radius, fill=255)
    base.paste(card, (card_x, card_y), mask)
    draw = ImageDraw.Draw(base)
    draw.rounded_rectangle(
        (card_x, card_y, card_x + card_w, card_y + card_h),
        radius=radius,
        outline=(255, 255, 255, 70),
        width=3,
    )
    return base


def _draw_title(
    draw: ImageDraw.ImageDraw,
    title: str,
    *,
    x: int,
    y: int,
    color: tuple[int, int, int],
    font_size: int = 96,
    limit: int = 9,
    step: int | None = None,
) -> int:
    font = _font(font_size)
    line_height = step or int(font_size * 1.16)
    for line in _wrap(title, limit, 2):
        draw.text((x, y), line, font=font, fill=color)
        y += line_height
    return y


def _render_classic(
    base: Image.Image,
    draw: ImageDraw.ImageDraw,
    data: dict[str, Any],
    source: Image.Image | None,
    accent: tuple[int, int, int],
) -> Image.Image:
    width, height = POSTER_SIZE
    base = _draw_poster_card(base, source)
    draw = ImageDraw.Draw(base)
    brand = data.get("brand") or "Solune · 拾光"
    draw.text((76, 74), brand, font=_font(38), fill=accent)
    draw.text((width - 76, 80), "把光影与旋律，收进一个家", font=_font(26), fill=(220, 224, 236), anchor="ra")

    meta_parts = [str(data["year"])] if data.get("year") else []
    meta_parts.extend((data.get("genres") or [])[:3])
    meta_line = " · ".join(meta_parts)
    if meta_line:
        draw.text((76, height - 560), meta_line, font=_font(36), fill=(210, 216, 232))
    y = height - 500 if meta_line else height - 520
    y = _draw_title(draw, data.get("title") or "未命名", x=76, y=y, color=(250, 248, 244))
    tagline = data.get("tagline") or ""
    if tagline:
        for line in _wrap(tagline, 20, 2):
            draw.text((80, y + 18), line, font=_font(34), fill=(190, 196, 214))
            y += 48
    rating = data.get("rating")
    if rating:
        bx, by = 76, height - 150
        draw.rounded_rectangle((bx, by, bx + 208, by + 74), radius=37, fill=accent)
        draw.text(
            (bx + 104, by + 38), f"★ {float(rating):.1f}", font=_font(38), fill=(24, 18, 8), anchor="mm"
        )
    draw.text((width - 76, height - 98), "Solune", font=_font(40), fill=(255, 255, 255), anchor="ra")
    draw.text(
        (width - 76, height - 54),
        "自托管媒体中心 · MIT",
        font=_font(24),
        fill=(160, 168, 188),
        anchor="ra",
    )
    return base


def _render_cinema(
    base: Image.Image,
    draw: ImageDraw.ImageDraw,
    data: dict[str, Any],
    source: Image.Image | None,
    accent: tuple[int, int, int],
) -> Image.Image:
    width, height = POSTER_SIZE
    # Full-bleed darkened backdrop.
    if source is not None:
        background = _cover(source, POSTER_SIZE)
        base = Image.alpha_composite(
            base.convert("RGBA"),
            Image.blend(background, Image.new("RGB", POSTER_SIZE, (5, 5, 8)), 0.62).convert("RGBA"),
        ).convert("RGB")
    overlay = Image.new("RGBA", POSTER_SIZE, (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    for y in range(height):
        t = y / height
        alpha = int(60 + 190 * (abs(t - 0.5) * 2) ** 1.6)
        odraw.line([(0, y), (width, y)], fill=(3, 3, 6, alpha))
    base = Image.alpha_composite(base.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(base)

    # Letterbox bars and a thin accent frame.
    draw.rectangle((0, 0, width, 54), fill=(2, 2, 4))
    draw.rectangle((0, height - 54, width, height), fill=(2, 2, 4))
    draw.rectangle((54, 100, width - 54, height - 100), outline=(255, 255, 255, 40), width=2)
    draw.text((width // 2, 128), "NOW SHOWING", font=_font(28), fill=accent, anchor="ma")
    brand = data.get("brand") or "Solune · 拾光"
    draw.text((width // 2, 168), brand, font=_font(30), fill=(225, 225, 235), anchor="ma")

    if source is not None:
        base = _draw_poster_card(
            base, source, card_w=300, card_h=450, card_x=width // 2 - 150, card_y=250, radius=18
        )
        draw = ImageDraw.Draw(base)

    y = 775
    meta_parts = [str(data["year"])] if data.get("year") else []
    meta_parts.extend((data.get("genres") or [])[:3])
    if meta_parts:
        draw.text(
            (width // 2, y), "  ·  ".join(meta_parts), font=_font(30), fill=(190, 190, 205), anchor="ma"
        )
        y += 58
    for line in _wrap(data.get("title") or "未命名", 10, 2):
        draw.text((width // 2, y), line, font=_font(88), fill=(248, 246, 240), anchor="ma")
        y += 104
    tagline = data.get("tagline") or ""
    if tagline:
        lines = _wrap(tagline, 24, 1)
        if lines:
            draw.text((width // 2, y + 12), lines[0], font=_font(32), fill=(185, 185, 200), anchor="ma")
    rating = data.get("rating")
    if rating:
        draw.text(
            (width // 2, height - 228), f"★ {float(rating):.1f}", font=_font(40), fill=accent, anchor="ma"
        )
    draw.text(
        (width // 2, height - 90), "自托管媒体中心 · MIT", font=_font(24), fill=(120, 120, 135), anchor="ma"
    )
    return base


def _render_minimal(
    base: Image.Image,
    draw: ImageDraw.ImageDraw,
    data: dict[str, Any],
    source: Image.Image | None,
    accent: tuple[int, int, int],
) -> Image.Image:
    width, height = POSTER_SIZE
    base = Image.new("RGB", POSTER_SIZE, (246, 242, 233))
    draw = ImageDraw.Draw(base)
    # Subtle corner shapes and hairline rules.
    draw.ellipse((width - 360, -160, width + 160, 360), fill=(238, 231, 216))
    draw.ellipse((-200, height - 320, 320, height + 200), fill=(241, 234, 220))
    draw.rectangle((76, 96, width - 76, 99), fill=(32, 30, 27))
    brand = data.get("brand") or "Solune · 拾光"
    draw.text((76, 122), brand, font=_font(34), fill=(32, 30, 27))
    draw.text((width - 76, 128), "SHIGUANG", font=_font(22), fill=(120, 112, 100), anchor="ra")

    base = _draw_poster_card(
        base, source, card_w=400, card_h=600, card_x=604, card_y=250, radius=8, shadow=False
    )
    draw = ImageDraw.Draw(base)
    meta_parts = [str(data["year"])] if data.get("year") else []
    meta_parts.extend((data.get("genres") or [])[:2])
    if meta_parts:
        draw.text((76, 760), " / ".join(meta_parts), font=_font(28), fill=accent)
    y = _draw_title(
        draw,
        data.get("title") or "未命名",
        x=76,
        y=820,
        color=(28, 26, 23),
        font_size=94,
        limit=5,
        step=108,
    )
    draw.rectangle((76, y + 24, 196, y + 29), fill=accent)
    tagline = data.get("tagline") or ""
    if tagline:
        ty = y + 62
        for line in _wrap(tagline, 18, 3):
            draw.text((76, ty), line, font=_font(32), fill=(92, 86, 76))
            ty += 46
    rating = data.get("rating")
    if rating:
        draw.text((76, height - 218), f"★ {float(rating):.1f}", font=_font(44), fill=accent)
    draw.text((width - 76, height - 128), "自托管媒体中心", font=_font(26), fill=(92, 86, 76), anchor="ra")
    draw.rectangle((76, height - 100, width - 76, height - 98), fill=(190, 182, 166))
    return base


def _render_aurora(
    base: Image.Image,
    draw: ImageDraw.ImageDraw,
    data: dict[str, Any],
    source: Image.Image | None,
    accent: tuple[int, int, int],
) -> Image.Image:
    width, height = POSTER_SIZE
    base = Image.new("RGB", POSTER_SIZE, (11, 10, 26))
    draw = ImageDraw.Draw(base)
    for y in range(height):
        t = y / height
        draw.line(
            [(0, y), (width, y)],
            fill=_mix((18, 16, 46), (7, 10, 24), t),
        )
    glow = Image.new("RGBA", POSTER_SIZE, (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    gdraw.polygon([(0, 140), (width, -80), (width, 280), (0, 520)], fill=(91, 140, 255, 90))
    gdraw.polygon(
        [(width, height - 520), (width, height), (width - 520, height), (width - 120, height - 340)],
        fill=(*accent, 100),
    )
    gdraw.ellipse((width * 0.5, -200, width * 1.2, 420), fill=(139, 108, 255, 80))
    base = Image.alpha_composite(base.convert("RGBA"), glow.filter(ImageFilter.GaussianBlur(60))).convert(
        "RGB"
    )
    draw = ImageDraw.Draw(base)

    brand = data.get("brand") or "Solune · 拾光"
    draw.text((76, 74), brand, font=_font(38), fill=(232, 226, 255))
    draw.text((width - 76, 82), "AURORA EDITION", font=_font(22), fill=(178, 182, 220), anchor="ra")

    # Glass information panel at the bottom.
    panel = Image.new("RGBA", POSTER_SIZE, (0, 0, 0, 0))
    pdraw = ImageDraw.Draw(panel)
    pdraw.rounded_rectangle(
        (54, height - 610, width - 54, height - 54),
        radius=42,
        fill=(16, 18, 42, 150),
        outline=(255, 255, 255, 46),
        width=2,
    )
    base = Image.alpha_composite(base.convert("RGBA"), panel).convert("RGB")
    draw = ImageDraw.Draw(base)

    base = _draw_poster_card(
        base,
        source,
        card_w=270,
        card_h=405,
        card_x=width - 54 - 270 - 66,
        card_y=height - 610 - 300,
        radius=22,
    )
    draw = ImageDraw.Draw(base)
    meta_parts = [str(data["year"])] if data.get("year") else []
    meta_parts.extend((data.get("genres") or [])[:3])
    if meta_parts:
        draw.text((108, height - 552), " · ".join(meta_parts), font=_font(30), fill=(190, 196, 236))
    y = _draw_title(
        draw,
        data.get("title") or "未命名",
        x=108,
        y=height - 486,
        color=(248, 247, 255),
        font_size=82,
        limit=7,
        step=96,
    )
    tagline = data.get("tagline") or ""
    if tagline:
        lines = _wrap(tagline, 26, 1)
        if lines:
            draw.text(
                (108, min(y + 16, height - 180)),
                lines[0],
                font=_font(28),
                fill=(196, 202, 238),
            )
    rating = data.get("rating")
    if rating:
        draw.rounded_rectangle((108, height - 132, 272, height - 86), radius=23, fill=accent)
        draw.text(
            (190, height - 109), f"★ {float(rating):.1f}", font=_font(28), fill=(15, 12, 30), anchor="mm"
        )
    draw.text((width - 108, height - 108), "Solune · MIT", font=_font(24), fill=(160, 168, 200), anchor="ra")
    return base


_RENDERERS = {
    "classic": _render_classic,
    "cinema": _render_cinema,
    "minimal": _render_minimal,
    "aurora": _render_aurora,
}


def _safe_rating(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number) or number <= 0:
        return None
    return max(0.0, min(10.0, number))


def render_share_poster(
    *,
    title: str,
    year: int | None = None,
    rating: float | None = None,
    genres: list[str] | None = None,
    tagline: str = "",
    image_path: Path | None = None,
    brand: str = "Solune · 拾光",
    template: str = "classic",
    accent: str | None = None,
) -> bytes:
    """Return JPEG bytes of a shareable poster card."""

    width, height = POSTER_SIZE
    chosen = template if template in _RENDERERS else "classic"
    accent_rgb = _hex_rgb(accent, DEFAULT_ACCENTS.get(chosen, "#F6B64B"))
    data = {
        "title": title,
        "year": year,
        "rating": _safe_rating(rating),
        "genres": genres or [],
        "tagline": tagline,
        "brand": brand,
    }
    # Suppress unused argument warnings; dimensions are kept for renderer parity.
    _ = width, height
    source = _load_image(image_path)
    base = Image.new("RGB", POSTER_SIZE, (10, 12, 24))
    draw = ImageDraw.Draw(base)
    if chosen in {"classic", "cinema"} and source is not None:
        background = _cover(source, POSTER_SIZE).filter(ImageFilter.GaussianBlur(38))
        base = Image.blend(background, Image.new("RGB", POSTER_SIZE, (7, 8, 16)), 0.55)
        draw = ImageDraw.Draw(base)
        overlay = Image.new("RGBA", POSTER_SIZE, (0, 0, 0, 0))
        odraw = ImageDraw.Draw(overlay)
        for y in range(height // 2, height):
            t = (y - height // 2) / (height / 2)
            odraw.line([(0, y), (width, y)], fill=(5, 6, 14, int(230 * (t**1.4))))
        base = Image.alpha_composite(base.convert("RGBA"), overlay).convert("RGB")
    elif chosen == "classic":
        for y in range(height):
            t = y / height
            draw.line(
                [(0, y), (width, y)],
                fill=(int(12 + 16 * t), int(14 + 8 * t), int(30 + 26 * t)),
            )
        draw.ellipse((width * 0.55, -120, width * 1.15, 420), fill=(246, 182, 75, 40))
        draw.ellipse((-160, height * 0.45, 360, height * 0.85), fill=(91, 140, 255, 36))
    draw = ImageDraw.Draw(base)
    result = _RENDERERS[chosen](base, draw, data, source, accent_rgb)

    buffer = io.BytesIO()
    result.save(buffer, "JPEG", quality=88, optimize=True, progressive=True)
    return buffer.getvalue()


def poster_metadata(item: Any) -> dict[str, Any]:
    """Extract the text fields used by the poster from a MediaItem."""

    return {
        "title": item.title or "未命名",
        "year": item.year,
        "rating": _safe_rating(item.rating_value),
        "genres": list(item.genres or []),
        "tagline": (item.overview or "").strip().split("\n")[0][:80],
    }
