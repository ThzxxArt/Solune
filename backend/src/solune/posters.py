"""Share poster renderer: composes a 1080×1440 social card from item metadata and artwork."""

from __future__ import annotations

import io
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


def render_share_poster(
    *,
    title: str,
    year: int | None = None,
    rating: float | None = None,
    genres: list[str] | None = None,
    tagline: str = "",
    image_path: Path | None = None,
    brand: str = "Solune · 拾光",
) -> bytes:
    """Return JPEG bytes of a shareable poster card."""

    width, height = POSTER_SIZE
    source = _load_image(image_path)
    if source is not None:
        background = _cover(source, POSTER_SIZE).filter(ImageFilter.GaussianBlur(38))
        base = Image.blend(background, Image.new("RGB", POSTER_SIZE, (7, 8, 16)), 0.55)
    else:
        base = Image.new("RGB", POSTER_SIZE, (10, 12, 24))
        draw_bg = ImageDraw.Draw(base)
        for y in range(height):
            t = y / height
            draw_bg.line(
                [(0, y), (width, y)],
                fill=(int(12 + 16 * t), int(14 + 8 * t), int(30 + 26 * t)),
            )
        draw_bg.ellipse((width * 0.55, -120, width * 1.15, 420), fill=(246, 182, 75, 40))
        draw_bg.ellipse((-160, height * 0.45, 360, height * 0.85), fill=(91, 140, 255, 36))

    # Bottom gradient for readable typography.
    overlay = Image.new("RGBA", POSTER_SIZE, (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    for y in range(height // 2, height):
        t = (y - height // 2) / (height / 2)
        odraw.line([(0, y), (width, y)], fill=(5, 6, 14, int(230 * (t**1.4))))
    base = Image.alpha_composite(base.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(base)

    # Brand row.
    draw.text((76, 74), brand, font=_font(38), fill=(246, 182, 75))
    draw.text((width - 76, 80), "把光影与旋律，收进一个家", font=_font(26), fill=(220, 224, 236), anchor="ra")

    # Optional cropped poster card on the right side.
    if source is not None:
        card_w, card_h = 360, 540
        card = _cover(source, (card_w, card_h))
        card_x, card_y = width - card_w - 76, 190
        shadow = Image.new("RGBA", POSTER_SIZE, (0, 0, 0, 0))
        sdraw = ImageDraw.Draw(shadow)
        sdraw.rounded_rectangle(
            (card_x - 6, card_y + 18, card_x + card_w + 6, card_y + card_h + 30),
            radius=30,
            fill=(0, 0, 0, 150),
        )
        base = Image.alpha_composite(
            base.convert("RGBA"), shadow.filter(ImageFilter.GaussianBlur(18))
        ).convert("RGB")
        base.paste(card, (card_x, card_y))
        draw = ImageDraw.Draw(base)
        draw.rounded_rectangle(
            (card_x, card_y, card_x + card_w, card_y + card_h),
            radius=26,
            outline=(255, 255, 255, 70),
            width=3,
        )

    # Text block.
    meta_parts = [str(year)] if year else []
    meta_parts.extend((genres or [])[:3])
    meta_line = " · ".join(meta_parts)
    if meta_line:
        draw.text((76, height - 560), meta_line, font=_font(36), fill=(210, 216, 232))
    title_font = _font(96)
    lines = _wrap(title, 9, 2)
    y = height - 500 if meta_line else height - 520
    for line in lines:
        draw.text((76, y), line, font=title_font, fill=(250, 248, 244))
        y += 112
    if tagline:
        for line in _wrap(tagline, 20, 2):
            draw.text((80, y + 18), line, font=_font(34), fill=(190, 196, 214))
            y += 48

    # Rating badge.
    if rating:
        badge_text = f"★ {float(rating):.1f}"
        bx, by = 76, height - 150
        draw.rounded_rectangle((bx, by, bx + 208, by + 74), radius=37, fill=(246, 182, 75))
        draw.text((bx + 104, by + 38), badge_text, font=_font(38), fill=(24, 18, 8), anchor="mm")

    draw.text((width - 76, height - 98), "Solune", font=_font(40), fill=(255, 255, 255), anchor="ra")
    draw.text(
        (width - 76, height - 54), "自托管媒体中心 · MIT", font=_font(24), fill=(160, 168, 188), anchor="ra"
    )

    buffer = io.BytesIO()
    base.save(buffer, "JPEG", quality=88, optimize=True, progressive=True)
    return buffer.getvalue()


def poster_metadata(item: Any) -> dict[str, Any]:
    """Extract the text fields used by the poster from a MediaItem."""

    return {
        "title": item.title or "未命名",
        "year": item.year,
        "rating": item.rating_value or None,
        "genres": list(item.genres or []),
        "tagline": (item.overview or "").strip().split("\n")[0][:80],
    }
