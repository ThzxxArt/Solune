#!/usr/bin/env python3
"""Generate a polished, fully synthetic demo media library for Solune.

Everything is produced locally: gradient poster art (Pillow), short synthetic videos
(ffmpeg), tagged MP3 tracks, abstract "photos", Jellyfin/Kodi-compatible NFO files.

Usage:
    python scripts/seed_demo.py --out demo-media --force
"""

from __future__ import annotations

import argparse
import math
import random
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "C:/Windows/Fonts/msyhbd.ttc",
)
_FONT_PATH: str | None = None


def font(size: int) -> ImageFont.ImageFont:
    global _FONT_PATH
    if _FONT_PATH is None:
        for candidate in FONT_CANDIDATES:
            if Path(candidate).exists():
                _FONT_PATH = candidate
                break
        else:
            _FONT_PATH = ""
    if _FONT_PATH:
        try:
            return ImageFont.truetype(_FONT_PATH, size)
        except OSError:
            pass
    return ImageFont.load_default()


PALETTES: list[tuple[str, str, str]] = [
    ("#0E1A3C", "#5A3AA6", "#FFD27A"),  # 夜蓝紫
    ("#2A0F12", "#8C3324", "#FFB65C"),  # 暗红金
    ("#052A2B", "#0F6166", "#8BF0D4"),  # 青绿
    ("#231038", "#6E2E97", "#FF9AD5"),  # 紫粉
    ("#0B1B30", "#1E4E8C", "#93D6FF"),  # 深海蓝
    ("#2B1C08", "#8F4E12", "#FFE08A"),  # 琥珀
    ("#101418", "#39485A", "#E6ECF5"),  # 石墨
    ("#1B0E2E", "#3B2C8F", "#7CD9FF"),  # 星夜
]


def hex_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def mix(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))  # type: ignore[return-value]


def vertical_gradient(
    size: tuple[int, int], top: tuple[int, int, int], bottom: tuple[int, int, int]
) -> Image.Image:
    width, height = size
    img = Image.new("RGB", size)
    draw = ImageDraw.Draw(img)
    for y in range(height):
        t = y / max(1, height - 1)
        # ease-in-out for a richer falloff
        t = t * t * (3 - 2 * t)
        draw.line([(0, y), (width, y)], fill=mix(top, bottom, t))
    return img.convert("RGBA")


def add_glow(
    img: Image.Image, cx: float, cy: float, radius: float, color: tuple[int, int, int], alpha: float = 0.55
) -> None:
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=(*color, int(255 * alpha)))
    layer = layer.filter(ImageFilter.GaussianBlur(radius * 0.42))
    img.alpha_composite(layer)


def add_vignette(img: Image.Image, strength: int = 160) -> None:
    width, height = img.size
    mask = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(mask)
    draw.ellipse((-width * 0.25, -height * 0.25, width * 1.25, height * 1.25), fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(width * 0.12))
    dark = Image.new("RGBA", (width, height), (4, 5, 12, strength))
    dark.putalpha(Image.eval(mask, lambda v: int((255 - v) * strength / 255)))
    img.alpha_composite(dark)


def crescent_mask(
    size: tuple[int, int], big: tuple[float, float, float], cut: tuple[float, float, float]
) -> Image.Image:
    mask = Image.new("L", size, 0)
    draw = ImageDraw.Draw(mask)
    bx, by, br = big
    cx, cy, cr = cut
    draw.ellipse((bx - br, by - br, bx + br, by + br), fill=255)
    draw.ellipse((cx - cr, cy - cr, cx + cr, cy + cr), fill=0)
    return mask


def draw_art(img: Image.Image, palette: tuple[str, str, str], style: int, wide: bool) -> None:
    width, height = img.size
    _, c2, accent = palette
    accent_rgb = hex_rgb(accent)
    c2_rgb = hex_rgb(c2)
    light = mix(accent_rgb, (255, 255, 255), 0.35)
    random.seed(style * 97 + width + height)

    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)

    if style % 4 == 0:  # sun + crescent ("日月同辉")
        ax = width * (0.70 if not wide else 0.62)
        ay = height * 0.32
        r = min(width, height) * 0.20
        add_glow(img, ax, ay, r * 2.3, accent_rgb, 0.42)
        od.ellipse((ax - r, ay - r, ax + r, ay + r), fill=(*light, 255))
        for i, rr in enumerate((r * 1.55, r * 1.95, r * 2.4)):
            box = (ax - rr, ay - rr, ax + rr, ay + rr)
            od.arc(
                box,
                start=-70 + i * 18,
                end=40 + i * 6,
                fill=(255, 255, 255, 90 - i * 22),
                width=max(2, int(r * 0.035)),
            )
        # crescent
        big = (ax + r * 0.85, ay + r * 0.95, r * 0.92)
        cut = (ax + r * 0.52, ay + r * 0.56, r * 0.86)
        mask = crescent_mask(img.size, big, cut)
        moon = Image.new("RGBA", img.size, (*mix(accent_rgb, (255, 255, 255), 0.15), 0))
        moon.putalpha(mask.point(lambda v: int(v * 0.92)))
        overlay.alpha_composite(moon)
        # horizon hills
        pts = [(0, height)]
        for x in range(0, width + 1, 24):
            y = height * 0.74 + math.sin(x / width * math.pi * 1.6 + style) * height * 0.045
            pts.append((x, y))
        pts.append((width, height))
        od.polygon(pts, fill=(6, 8, 18, 215))
        pts2 = [(0, height)]
        for x in range(0, width + 1, 24):
            y = height * 0.82 + math.sin(x / width * math.pi * 2.2 + 1.4) * height * 0.035
            pts2.append((x, y))
        pts2.append((width, height))
        od.polygon(pts2, fill=(4, 5, 12, 240))

    elif style % 4 == 1:  # layered waves / mountains
        add_glow(img, width * 0.22, height * 0.24, min(width, height) * 0.5, accent_rgb, 0.34)
        # moon ring
        mx, my, mr = width * 0.72, height * 0.26, min(width, height) * 0.12
        od.ellipse((mx - mr, my - mr, mx + mr, my + mr), fill=(*mix(accent_rgb, (255, 255, 255), 0.3), 220))
        od.ellipse((mx - mr * 0.62, my - mr * 0.72, mx + mr * 1.5, my + mr * 1.5), fill=(*c2_rgb, 0))
        for layer in range(5):
            base = height * (0.56 + layer * 0.075)
            pts = [(0, height)]
            for x in range(0, width + 1, 16):
                y = base + math.sin(x / width * (3.0 + layer * 0.7) + layer * 1.3) * height * (
                    0.055 - layer * 0.006
                )
                pts.append((x, y))
            pts.append((width, height))
            alpha = 120 + layer * 28
            od.polygon(pts, fill=(*mix(c2_rgb, (5, 6, 14), 0.35 + layer * 0.12), min(245, alpha + 40)))
        for _ in range(36):
            sx, sy = random.randint(0, width), random.randint(0, int(height * 0.5))
            sr = random.choice((1, 1, 2, 2, 3))
            od.ellipse((sx - sr, sy - sr, sx + sr, sy + sr), fill=(255, 255, 255, random.randint(70, 170)))

    elif style % 4 == 2:  # kinetic diagonal bands + big character
        for i in range(5):
            x0 = width * (0.15 + i * 0.2)
            od.polygon(
                [(x0, 0), (x0 + width * 0.11, 0), (x0 - width * 0.28, height), (x0 - width * 0.39, height)],
                fill=(*mix(accent_rgb, c2_rgb, i / 5), 26 + i * 12),
            )
        add_glow(img, width * 0.78, height * 0.30, min(width, height) * 0.42, accent_rgb, 0.36)
        r = min(width, height) * 0.16
        cx, cy = width * 0.72, height * 0.30
        od.ellipse(
            (cx - r, cy - r, cx + r, cy + r), outline=(255, 255, 255, 150), width=max(3, int(r * 0.05))
        )
        od.ellipse((cx - r * 0.45, cy - r * 0.45, cx + r * 0.45, cy + r * 0.45), fill=(*light, 220))

    else:  # concentric arcs / ripples
        add_glow(img, width * 0.5, height * 0.3, min(width, height) * 0.55, accent_rgb, 0.36)
        cx, cy = width * (0.5 if not wide else 0.64), height * 0.36
        for i in range(9):
            rr = min(width, height) * (0.07 + i * 0.062)
            start = -160 + i * 6
            od.arc(
                (cx - rr, cy - rr, cx + rr, cy + rr),
                start=start,
                end=start + 140,
                fill=(255, 255, 255, 130 - i * 12),
                width=max(2, int(rr * 0.02)),
            )
        rr = min(width, height) * 0.085
        od.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=(*light, 235))
        for _ in range(24):
            sx, sy = random.randint(0, width), random.randint(0, int(height * 0.6))
            od.ellipse((sx, sy, sx + 2, sy + 2), fill=(255, 255, 255, random.randint(60, 160)))

    img.alpha_composite(overlay)


def fit_font(
    draw: ImageDraw.ImageDraw, text: str, max_width: float, start_size: int, min_size: int = 24
) -> ImageFont.ImageFont:
    size = start_size
    while size > min_size:
        f = font(size)
        if draw.textlength(text, font=f) <= max_width:
            return f
        size -= 4
    return font(min_size)


def draw_tracked(
    draw: ImageDraw.ImageDraw,
    xy: tuple[float, float],
    text: str,
    f: ImageFont.ImageFont,
    fill,
    tracking: float = 4.0,
) -> float:
    x, y = xy
    for ch in text:
        draw.text((x, y), ch, font=f, fill=fill)
        x += draw.textlength(ch, font=f) + tracking
    return x


def bottom_shade(img: Image.Image, from_ratio: float = 0.5, strength: int = 235) -> None:
    width, height = img.size
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    start = int(height * from_ratio)
    for y in range(start, height):
        t = (y - start) / max(1, height - start)
        draw.line([(0, y), (width, y)], fill=(4, 5, 12, int(strength * t**1.4)))
    img.alpha_composite(layer)


def wrap_title(title: str, max_chars: int) -> list[str]:
    chars = list(title)
    return ["".join(chars[i : i + max_chars]) for i in range(0, len(chars), max_chars)] or [title]


def make_clean_art(
    out: Path,
    palette: tuple[str, str, str],
    style: int,
    *,
    size: tuple[int, int] = (1280, 720),
    wide: bool = True,
) -> None:
    """Textless artwork used as hero backdrops and synthetic video frames."""

    img = vertical_gradient(size, hex_rgb(palette[0]), hex_rgb(palette[1]))
    draw_art(img, palette, style, wide=wide)
    add_vignette(img, 130)
    img.convert("RGB").save(out, "JPEG", quality=92, optimize=True, progressive=True)


def make_poster(
    out: Path,
    title: str,
    *,
    tagline: str = "",
    meta: str = "",
    badge: str = "SOLUNE ORIGINALS",
    palette: tuple[str, str, str] = PALETTES[0],
    style: int = 0,
    size: tuple[int, int] = (600, 900),
) -> None:
    width, height = size
    img = vertical_gradient(size, hex_rgb(palette[0]), hex_rgb(palette[1]))
    draw_art(img, palette, style, wide=False)
    bottom_shade(img, 0.52)
    add_vignette(img, 120)
    overlay = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    margin = 44
    accent = hex_rgb(palette[2])

    # top row
    small = font(17)
    draw_tracked(draw, (margin, margin), badge, small, (255, 255, 255, 170), 3.2)
    if meta:
        draw.text(
            (width - margin, margin),
            meta.split("·")[0].strip(),
            font=small,
            fill=(255, 255, 255, 170),
            anchor="ra",
        )

    # title block (bottom-left)
    per_line = len(title) if len(title) <= 5 else math.ceil(len(title) / 2)
    lines = wrap_title(title, per_line)
    max_width = width - margin * 2
    longest = max(lines, key=len)
    title_font = fit_font(draw, longest, max_width, 118, 48)
    ascent, descent = title_font.getmetrics()
    line_height = int((ascent + descent) * 1.02)
    gap = 6
    tag_font = font(22)
    meta_font = font(20)
    meta_line = f"{meta}" if meta else ""
    baseline_extra = 58 if meta_line else 18
    text_height = line_height * len(lines) + gap * (len(lines) - 1)
    y = height - margin - baseline_extra - text_height - (36 if tagline else 0)
    if tagline:
        draw.text((margin, y - 36), tagline, font=tag_font, fill=(*accent, 255))
    for line in lines:
        draw.text((margin, y), line, font=title_font, fill=(250, 250, 252, 255))
        y += line_height + gap
    if meta_line:
        draw.text((margin, height - margin - 24), meta_line, font=meta_font, fill=(255, 255, 255, 190))
    img.alpha_composite(overlay)
    img.convert("RGB").save(out, "JPEG", quality=92, optimize=True, progressive=True)


def make_fanart(
    out: Path,
    title: str,
    *,
    tagline: str = "",
    meta: str = "",
    palette: tuple[str, str, str] = PALETTES[0],
    style: int = 0,
    size: tuple[int, int] = (1280, 720),
    per_line: int | None = None,
) -> None:
    width, height = size
    img = vertical_gradient(size, hex_rgb(palette[0]), hex_rgb(palette[1]))
    draw_art(img, palette, style, wide=True)
    # left-side shade for legibility
    shade = Image.new("RGBA", size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shade)
    for x in range(0, int(width * 0.72)):
        t = 1 - x / (width * 0.72)
        sd.line([(x, 0), (x, height)], fill=(4, 5, 12, int(150 * t**1.5)))
    img.alpha_composite(shade)
    bottom_shade(img, 0.72, 150)
    add_vignette(img, 110)
    overlay = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    margin = 72
    accent = hex_rgb(palette[2])
    small = font(18)
    draw_tracked(draw, (margin, margin), "SOLUNE ORIGINALS", small, (255, 255, 255, 165), 3.4)
    per_line = per_line or (len(title) if len(title) <= 7 else math.ceil(len(title) / 2))
    lines = wrap_title(title, per_line)
    title_font = fit_font(draw, max(lines, key=len), width * 0.56, 104, 48)
    ascent, descent = title_font.getmetrics()
    line_height = int((ascent + descent) * 1.04)
    if tagline:
        draw.text((margin, height * 0.36 - 44), tagline, font=font(24), fill=(*accent, 255))
    y = height * 0.36
    for line in lines:
        draw.text((margin, y), line, font=title_font, fill=(250, 250, 252, 255))
        y += line_height
    if meta:
        draw.text((margin, min(height - 64, y + 18)), meta, font=font(23), fill=(255, 255, 255, 190))
    img.alpha_composite(overlay)
    img.convert("RGB").save(out, "JPEG", quality=91, optimize=True, progressive=True)


def make_photo(
    out: Path, title: str, palette: tuple[str, str, str], seed: int, size: tuple[int, int] = (1600, 1067)
) -> None:
    width, height = size
    random.seed(seed * 131 + 7)
    img = vertical_gradient(size, hex_rgb(palette[0]), hex_rgb(palette[1]))
    accent = hex_rgb(palette[2])
    # sky glow + celestial body
    add_glow(img, width * 0.28, height * 0.32, height * 0.42, accent, 0.5)
    overlay = Image.new("RGBA", size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    cx, cy, r = width * 0.28, height * 0.32, height * 0.075
    od.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(*mix(accent, (255, 255, 255), 0.45), 240))
    for _ in range(70):
        sx, sy = random.randint(0, width), random.randint(0, int(height * 0.55))
        sr = random.choice((1, 1, 1, 2))
        od.ellipse((sx, sy, sx + sr, sy + sr), fill=(255, 255, 255, random.randint(50, 170)))
    # distant ridge
    ridge = [(0, height * 0.62)]
    for x in range(0, width + 1, 40):
        ridge.append(
            (
                x,
                height * 0.62
                - abs(math.sin(x / width * 6.3 + seed)) * height * 0.16
                - math.sin(x / width * 19 + seed) * 8,
            )
        )
    ridge += [(width, height * 0.7), (0, height * 0.7)]
    od.polygon(ridge, fill=(*mix(hex_rgb(palette[1]), (8, 10, 22), 0.55), 230))
    # near ridge
    ridge2 = [(0, height * 0.72)]
    for x in range(0, width + 1, 36):
        ridge2.append(
            (
                x,
                height * 0.72
                - math.sin(x / width * 4.4 + seed * 1.7) * height * 0.11
                - math.cos(x / width * 11 + seed) * 10,
            )
        )
    ridge2 += [(width, height * 0.8), (0, height * 0.8)]
    od.polygon(ridge2, fill=(*mix(hex_rgb(palette[1]), (5, 7, 16), 0.78), 245))
    # lake
    od.rectangle((0, height * 0.76, width, height), fill=(*mix(hex_rgb(palette[0]), (5, 7, 16), 0.45), 235))
    # reflection column
    for i in range(46):
        yy = height * 0.77 + i * (height * 0.23 / 46)
        width_f = r * (2.2 - i * 0.03) * random.uniform(0.6, 1.15)
        od.rounded_rectangle(
            (cx - width_f, yy, cx + width_f, yy + 5),
            radius=3,
            fill=(*mix(accent, (255, 255, 255), 0.25), int(150 - i * 2.4)),
        )
    img.alpha_composite(overlay)
    add_vignette(img, 130)
    overlay2 = Image.new("RGBA", size, (0, 0, 0, 0))
    d2 = ImageDraw.Draw(overlay2)
    d2.text((44, height - 70), title, font=fit_font(d2, title, width - 88, 34, 20), fill=(255, 255, 255, 200))
    img.alpha_composite(overlay2)
    img.convert("RGB").save(out, "JPEG", quality=90, optimize=True, progressive=True)


def run(cmd: list[str]) -> None:
    result = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"command failed: {' '.join(cmd[:4])}…\n{result.stderr[-400:]}")


def make_video(
    frame: Path, out: Path, *, duration: float, size: tuple[int, int] = (1280, 720), fps: int = 24
) -> None:
    width, height = size
    vf = f"scale={width}:{height}:force_original_color=1"  # placeholder replaced below
    vf = f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},fps={fps},format=yuv420p"
    run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-loop",
            "1",
            "-i",
            str(frame),
            "-f",
            "lavfi",
            "-i",
            "anullsrc=channel_layout=stereo:sample_rate=44100",
            "-t",
            f"{duration}",
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "30",
            "-c:a",
            "aac",
            "-b:a",
            "64k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(out),
        ]
    )


def make_mp3(
    out: Path, *, title: str, artist: str, album: str, track: int, year: int, duration: float = 96
) -> None:
    # gentle arpeggio pad, distinct per track
    base = 220 + track * 14
    expr = (
        f"0.10*sin(2*PI*{base}*t)*exp(-1.6*mod(t\\,2))"
        f"+0.08*sin(2*PI*{base * 1.25:.2f}*t)*exp(-1.6*mod(t+0.66\\,2))"
        f"+0.07*sin(2*PI*{base * 1.5:.2f}*t)*exp(-1.6*mod(t+1.33\\,2))"
    )
    run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"aevalsrc='{expr}':s=44100:d={duration}",
            "-af",
            "volume=0.8",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "128k",
            str(out),
        ]
    )
    from mutagen.id3 import ID3, TALB, TIT2, TPE1, TRCK, TYER

    tags = ID3()
    tags.add(TIT2(encoding=3, text=title))
    tags.add(TPE1(encoding=3, text=artist))
    tags.add(TALB(encoding=3, text=album))
    tags.add(TRCK(encoding=3, text=str(track)))
    tags.add(TYER(encoding=3, text=str(year)))
    tags.save(str(out))


def nfo_movie(
    *,
    title: str,
    original: str,
    year: int,
    plot: str,
    rating: float,
    genres: list[str],
    country: str,
    runtime: int,
    director: str,
    actors: list[tuple[str, str]],
    tmdb: str = "",
) -> str:
    actors_xml = "\n".join(
        f"    <actor><name>{name}</name><role>{role}</role></actor>" for name, role in actors
    )
    genres_xml = "\n".join(f"    <genre>{g}</genre>" for g in genres)
    uid = f'\n    <uniqueid type="tmdb" default="true">{tmdb}</uniqueid>' if tmdb else ""
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<movie>
    <title>{title}</title>
    <originaltitle>{original}</originaltitle>
    <year>{year}</year>
    <rating>{rating}</rating>
    <plot>{plot}</plot>
    <runtime>{runtime}</runtime>
{genres_xml}
    <country>{country}</country>
    <premiered>{year}-06-18</premiered>
    <director>{director}</director>
{actors_xml}{uid}
</movie>
"""


def nfo_tvshow(
    *,
    title: str,
    original: str,
    year: int,
    plot: str,
    rating: float,
    genres: list[str],
    country: str,
    actors: list[tuple[str, str]],
    tmdb: str = "",
) -> str:
    actors_xml = "\n".join(
        f"    <actor><name>{name}</name><role>{role}</role></actor>" for name, role in actors
    )
    genres_xml = "\n".join(f"    <genre>{g}</genre>" for g in genres)
    uid = f'\n    <uniqueid type="tmdb" default="true">{tmdb}</uniqueid>' if tmdb else ""
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<tvshow>
    <title>{title}</title>
    <originaltitle>{original}</originaltitle>
    <year>{year}</year>
    <rating>{rating}</rating>
    <plot>{plot}</plot>
{genres_xml}
    <country>{country}</country>
    <premiered>{year}-04-22</premiered>
{actors_xml}{uid}
</tvshow>
"""


# --------------------------------------------------------------------------- #
# Demo library definition
# --------------------------------------------------------------------------- #

MOVIES = [
    dict(
        title="让子弹飞",
        original="Let the Bullets Fly",
        year=2010,
        rating=9.0,
        runtime=132,
        genres=["剧情", "喜剧", "动作", "西部"],
        country="中国大陆",
        palette=1,
        style=0,
        tagline="站着，还把钱挣了",
        director="姜文",
        actors=[("姜文", "张麻子"), ("葛优", "马邦德"), ("周润发", "黄四郎"), ("刘嘉玲", "县长夫人")],
        plot="民国年间，土匪头子张麻子劫下赴任的马邦德，摇身一变冒充县长来到鹅城，与当地恶霸黄四郎展开一场步步惊心的智斗。",
    ),
    dict(
        title="流浪地球",
        original="The Wandering Earth",
        year=2019,
        rating=7.9,
        runtime=125,
        genres=["科幻", "冒险", "灾难"],
        country="中国大陆",
        palette=4,
        style=3,
        tagline="希望，是这个时代像钻石一样珍贵的东西",
        director="郭帆",
        actors=[("吴京", "刘培强"), ("屈楚萧", "刘启"), ("李光洁", "王磊"), ("吴孟达", "韩子昂")],
        plot="太阳即将膨胀吞噬太阳系，人类倾尽全力建造上万座行星发动机，带着地球一起逃离，踏上一场跨越两千五百年的流浪之旅。",
    ),
    dict(
        title="千与千寻",
        original="千と千尋の神隠し",
        year=2001,
        rating=9.4,
        runtime=125,
        genres=["动画", "奇幻", "冒险"],
        country="日本",
        palette=2,
        style=1,
        tagline="不要回头，一直往前走",
        director="宫崎骏",
        actors=[("柊瑠美", "荻野千寻"), ("入野自由", "白龙"), ("夏木真理", "汤婆婆")],
        plot="十岁的少女千寻随父母误入神灵世界，为了拯救变成猪的父母，她在汤屋工作，在冒险中找回名字与勇气。",
    ),
    dict(
        title="盗梦空间",
        original="Inception",
        year=2010,
        rating=9.4,
        runtime=148,
        genres=["科幻", "悬疑", "冒险"],
        country="美国",
        palette=0,
        style=2,
        tagline="梦境深处，何为真实",
        director="克里斯托弗·诺兰",
        actors=[
            ("莱昂纳多·迪卡普里奥", "多姆·柯布"),
            ("约瑟夫·高登-莱维特", "亚瑟"),
            ("艾伦·佩吉", "艾里阿德妮"),
        ],
        plot="造梦师柯布带领团队潜入他人梦境深处，执行一项几乎不可能完成的植入意念任务。",
    ),
]

SERIES = [
    dict(
        title="漫长的季节",
        original="The Long Season",
        year=2023,
        rating=9.4,
        palette=5,
        style=1,
        genres=["剧情", "悬疑", "家庭"],
        country="中国大陆",
        tagline="往前看，别回头",
        actors=[("范伟", "王响"), ("秦昊", "龚彪"), ("陈明昊", "马德胜"), ("李庚希", "沈墨")],
        plot="桦林小城，一桩碎尸案横跨十八年。出租车司机王响与老伙计们被时间困住，在秋天的尾声里追寻一个迟到的答案。",
        seasons={1: ["意外", "沉默的证词", "秋天总会来"]},
    ),
    dict(
        title="庆余年",
        original="Joy of Life",
        year=2019,
        rating=8.0,
        palette=6,
        style=0,
        genres=["古装", "剧情", "权谋"],
        country="中国大陆",
        tagline="人生在世，总得有点念想",
        actors=[("张若昀", "范闲"), ("李沁", "林婉儿"), ("陈道明", "庆帝"), ("吴刚", "陈萍萍")],
        plot="身世神秘的少年范闲自澹州入京，在庙堂与江湖之间周旋，一步步揭开身世之谜。",
        seasons={1: ["澹州少年", "初入京都", "夜宴诗会"], 2: ["抱月楼", "春闱风云"]},
    ),
    dict(
        title="三体",
        original="Three-Body",
        year=2023,
        rating=8.7,
        palette=4,
        style=3,
        genres=["科幻", "悬疑", "剧情"],
        country="中国大陆",
        tagline="给岁月以文明，而不是给文明以岁月",
        actors=[("张鲁一", "汪淼"), ("于和伟", "史强"), ("陈瑾", "叶文洁"), ("王子文", "青年叶文洁")],
        plot="纳米科学家汪淼被卷入一连串离奇事件，在一款名为《三体》的游戏与倒计时之间，触碰到人类文明与三体文明的第一缕回响。",
        seasons={1: ["科学边界", "射手与农场主", "三体游戏"]},
    ),
]

VARIETY = dict(
    title="奔跑吧",
    original="Keep Running",
    year=2024,
    rating=7.2,
    palette=2,
    style=2,
    genres=["真人秀", "竞技"],
    country="中国大陆",
    tagline="一起奔跑，一起欢笑",
    actors=[("李晨", "成员"), ("郑恺", "成员"), ("沙溢", "成员"), ("白鹿", "成员")],
    plot="兄弟团奔赴各地完成充满趣味与挑战的任务，在接力与协作中传递快乐与能量。",
    episodes=["2024-05-12", "2024-05-19", "2024-05-26"],
)

SHORT_DRAMA = dict(
    title="总裁的替身新娘",
    original="",
    year=2025,
    rating=7.8,
    palette=3,
    style=1,
    genres=["都市", "甜宠", "短剧"],
    country="中国大陆",
    tagline="一纸契约，两颗真心",
    actors=[("林知夏", "苏晚"), ("顾言深", "陆景琛")],
    plot="为救家人，苏晚成为豪门总裁陆景琛的契约新娘，却在日复一日的相处里，发现这场交易背后藏着不为人知的真心。",
    episode_count=4,
)

SHORT_VIDEOS = {
    "旅行日记": [
        ("在洱海边等一场日落", 0, 0),
        ("古城清晨的第一缕光", 1, 1),
        ("坐上开往雪山的慢车", 4, 3),
    ],
    "猫咪日常": [
        ("午后的纸箱哲学", 5, 2),
        ("窗台晒太阳的一百种姿势", 6, 0),
        ("深夜跑酷现场", 3, 1),
    ],
}

ALBUMS = [
    dict(
        artist="林深",
        album="夜航",
        year=2023,
        palette=0,
        style=3,
        tracks=["夜航星", "沿途的光", "给未来的信"],
    ),
    dict(
        artist="周予安",
        album="晴天备忘录",
        year=2024,
        palette=2,
        style=0,
        tracks=["晴天备忘录", "晚风告白", "小城夏天"],
    ),
]

PHOTO_ALBUMS = [
    (
        "2024 京都之行",
        [
            ("哲学之道", 1),
            ("清水寺的黄昏", 3),
            ("岚山竹林", 2),
            ("鸭川夜色", 0),
            ("伏见稻荷", 5),
            ("宇治川的午后", 4),
        ],
    ),
    ("城市夜景", [("天桥之上", 0), ("霓虹雨夜", 3), ("末班地铁", 4), ("远处的灯塔", 6)]),
]


def build(out: Path, *, force: bool = False) -> None:
    if out.exists():
        resolved = out.expanduser().resolve()
        protected: set[Path] = {Path(resolved.anchor), Path.home().resolve(), Path.cwd().resolve()}
        for base in (Path.home().resolve(), Path.cwd().resolve()):
            protected.update(base.parents)
        system_dirs = {
            "/bin",
            "/boot",
            "/dev",
            "/etc",
            "/home",
            "/lib",
            "/lib32",
            "/lib64",
            "/media",
            "/mnt",
            "/opt",
            "/proc",
            "/root",
            "/run",
            "/sbin",
            "/srv",
            "/sys",
            "/tmp",
            "/usr",
            "/var",
        }
        if resolved in protected or str(resolved) in system_dirs:
            raise RuntimeError(f"refusing to remove protected directory with --force: {out}")
        if not force and any(out.iterdir()):
            raise RuntimeError(
                f"output directory already exists and is not empty: {out} (pass --force to replace it)"
            )
        shutil.rmtree(out)
    out.mkdir(parents=True)
    tmp = out / ".frames"
    tmp.mkdir()
    video_count = 0

    # ---- movies ------------------------------------------------------------
    movies_dir = out / "movies"
    for movie in MOVIES:
        title = movie["title"]
        folder = movies_dir / f"{title} ({movie['year']})"
        folder.mkdir(parents=True)
        palette = PALETTES[movie["palette"]]
        meta = f"{movie['year']} · {movie['rating']} 分 · {movie['country']}"
        make_poster(
            folder / "poster.jpg",
            title,
            tagline=movie["tagline"],
            meta=meta,
            palette=palette,
            style=movie["style"],
        )
        make_clean_art(folder / "fanart.jpg", palette, movie["style"], size=(1280, 720), wide=True)
        (folder / "movie.nfo").write_text(
            nfo_movie(
                title=title,
                original=movie["original"],
                year=movie["year"],
                plot=movie["plot"],
                rating=movie["rating"],
                genres=movie["genres"],
                country=movie["country"],
                runtime=movie["runtime"],
                director=movie["director"],
                actors=movie["actors"],
            ),
            encoding="utf-8",
        )
        make_video(folder / "fanart.jpg", folder / f"{title}.{movie['year']}.1080p.x264.mp4", duration=14)
        video_count += 1

    # ---- series ------------------------------------------------------------
    series_dir = out / "series"
    for show in SERIES:
        title = show["title"]
        palette = PALETTES[show["palette"]]
        folder = series_dir / title
        folder.mkdir(parents=True)
        make_poster(
            folder / "poster.jpg",
            title,
            tagline=show["tagline"],
            meta=f"{show['year']} · {show['rating']} 分 · {show['country']}",
            palette=palette,
            style=show["style"],
        )
        make_clean_art(folder / "fanart.jpg", palette, show["style"], size=(1280, 720), wide=True)
        (folder / "tvshow.nfo").write_text(
            nfo_tvshow(
                title=title,
                original=show["original"],
                year=show["year"],
                plot=show["plot"],
                rating=show["rating"],
                genres=show["genres"],
                country=show["country"],
                actors=show["actors"],
            ),
            encoding="utf-8",
        )
        for season_no, episode_titles in show["seasons"].items():
            season_dir = folder / f"Season {season_no}"
            season_dir.mkdir()
            for ep_index, ep_title in enumerate(episode_titles, start=1):
                frame = tmp / f"{title}-S{season_no}E{ep_index}.jpg"
                make_clean_art(
                    frame, palette, show["style"] + season_no + ep_index, size=(1280, 720), wide=True
                )
                out_file = season_dir / f"{title}.S{season_no:02d}E{ep_index:02d}.1080p.mkv"
                make_video(frame, out_file, duration=8)
                (season_dir / f"{title}.S{season_no:02d}E{ep_index:02d}.zh-Hans.srt").write_text(
                    f"1\n00:00:00,500 --> 00:00:06,000\n{title} 第{season_no}季 第{ep_index}集 {ep_title}\n\n"
                    f"2\n00:00:06,000 --> 00:00:08,000\n（示例字幕 · 由 Solune 演示数据生成）\n",
                    encoding="utf-8",
                )
                video_count += 1

    # ---- variety -----------------------------------------------------------
    variety = VARIETY
    palette = PALETTES[variety["palette"]]
    vfolder = out / "variety" / variety["title"]
    vfolder.mkdir(parents=True)
    make_poster(
        vfolder / "poster.jpg",
        variety["title"],
        tagline=variety["tagline"],
        meta=f"{variety['year']} · {variety['rating']} 分 · 综艺",
        palette=palette,
        style=variety["style"],
    )
    make_clean_art(vfolder / "fanart.jpg", palette, variety["style"], size=(1280, 720), wide=True)
    (vfolder / "tvshow.nfo").write_text(
        nfo_tvshow(
            title=variety["title"],
            original=variety["original"],
            year=variety["year"],
            plot=variety["plot"],
            rating=variety["rating"],
            genres=variety["genres"],
            country=variety["country"],
            actors=variety["actors"],
        ),
        encoding="utf-8",
    )
    for ep_index, air_date in enumerate(variety["episodes"], start=1):
        frame = tmp / f"variety-{ep_index}.jpg"
        make_clean_art(frame, palette, variety["style"] + ep_index, size=(1280, 720), wide=True)
        make_video(frame, vfolder / f"{variety['title']}.{air_date.replace('-', '')}.1080p.mp4", duration=8)
        video_count += 1

    # ---- short drama (vertical) ------------------------------------------------
    drama = SHORT_DRAMA
    palette = PALETTES[drama["palette"]]
    dfolder = out / "short-dramas" / drama["title"]
    dfolder.mkdir(parents=True)
    make_poster(
        dfolder / "poster.jpg",
        drama["title"],
        tagline=drama["tagline"],
        meta=f"{drama['year']} · {drama['rating']} 分 · 短剧",
        palette=palette,
        style=drama["style"],
        size=(540, 960),
    )
    make_clean_art(dfolder / "fanart.jpg", palette, drama["style"], size=(1280, 720), wide=True)
    (dfolder / "tvshow.nfo").write_text(
        nfo_tvshow(
            title=drama["title"],
            original=drama["original"] or drama["title"],
            year=drama["year"],
            plot=drama["plot"],
            rating=drama["rating"],
            genres=drama["genres"],
            country=drama["country"],
            actors=drama["actors"],
        ),
        encoding="utf-8",
    )
    for ep_index in range(1, drama["episode_count"] + 1):
        frame = tmp / f"drama-{ep_index}.jpg"
        make_clean_art(frame, palette, drama["style"] + ep_index, size=(540, 960), wide=False)
        make_video(
            frame, dfolder / f"{drama['title']}.第{ep_index:02d}集.1080p.mp4", duration=6, size=(540, 960)
        )
        video_count += 1

    # ---- short videos (vertical) -------------------------------------------------
    for author, videos in SHORT_VIDEOS.items():
        folder = out / "short-videos" / author
        folder.mkdir(parents=True)
        for index, (vtitle, palette_index, style) in enumerate(videos, start=1):
            palette = PALETTES[palette_index]
            frame = tmp / f"short-{author}-{index}.jpg"
            make_clean_art(frame, palette, style + index, size=(540, 960), wide=False)
            make_video(frame, folder / f"{vtitle}.mp4", duration=6, size=(540, 960))
            video_count += 1

    # ---- music -------------------------------------------------------------------
    for album in ALBUMS:
        folder = out / "music" / album["artist"] / album["album"]
        folder.mkdir(parents=True)
        palette = PALETTES[album["palette"]]
        for track_no, track in enumerate(album["tracks"], start=1):
            make_mp3(
                folder / f"{track_no:02d} {track}.mp3",
                title=track,
                artist=album["artist"],
                album=album["album"],
                track=track_no,
                year=album["year"],
                duration=72 + track_no * 12,
            )
        cover_frame = tmp / f"album-{album['album']}.jpg"
        make_poster(
            cover_frame,
            album["album"],
            tagline=album["artist"],
            meta=f"{album['year']} · 专辑",
            badge="SOLUNE RECORDS",
            palette=palette,
            style=album["style"],
            size=(900, 900),
        )
        cover_frame.replace(folder / "cover.jpg")

    # ---- photos --------------------------------------------------------------------
    for album_name, photos in PHOTO_ALBUMS:
        folder = out / "photos" / album_name
        folder.mkdir(parents=True)
        for index, (photo_title, palette_index) in enumerate(photos, start=1):
            make_photo(
                folder / f"{index:02d} {photo_title}.jpg",
                photo_title,
                PALETTES[palette_index],
                seed=index + len(album_name),
            )

    shutil.rmtree(tmp, ignore_errors=True)
    movie_n = len(MOVIES)
    episode_n = sum(len(v) for s in SERIES for v in s["seasons"].values())
    print(f"Demo library generated at: {out.resolve()}")
    print(
        f"  movies: {movie_n} · series: {len(SERIES)} ({episode_n} episodes) · variety: 3 · short drama: {drama['episode_count']} · short videos: {sum(len(v) for v in SHORT_VIDEOS.values())} · albums: {len(ALBUMS)} · photos: {sum(len(p) for _, p in PHOTO_ALBUMS)}"
    )
    print(f"  synthetic videos encoded: {video_count}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Solune demo media library")
    parser.add_argument("--out", default="demo-media", help="output directory (default: demo-media)")
    parser.add_argument("--force", action="store_true", help="replace an existing non-empty output directory")
    args = parser.parse_args()
    try:
        build(Path(args.out), force=args.force)
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
