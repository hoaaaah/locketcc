"""Bộ filter render bằng Pillow — dùng cho chế độ AI filter 'local' (không cần API ngoài)."""
from __future__ import annotations

import io
import math
import random

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps


def _load(data: bytes) -> Image.Image:
    img = Image.open(io.BytesIO(data))
    img = ImageOps.exif_transpose(img)
    return img.convert("RGB")


def _save(img: Image.Image, quality: int = 92) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=True)
    return buf.getvalue()


def _fit(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    return ImageOps.fit(img, size, method=Image.LANCZOS)


def _square(img: Image.Image, side: int = 1080) -> Image.Image:
    return _fit(img, (side, side))


def _font(size: int = 34):
    """Pillow cu khong co load_default(size=) -> fallback ve font he thong."""
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        pass
    for path in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/TTF/DejaVuSans.ttf",
    ):
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            continue
    return ImageFont.load_default()


# ---------------------------------------------------------------- các preset
def p_bw(img: Image.Image) -> Image.Image:
    g = ImageOps.grayscale(img)
    g = ImageEnhance.Contrast(g).enhance(1.25)
    return g.convert("RGB")


def p_sepia(img: Image.Image) -> Image.Image:
    g = ImageOps.grayscale(img)
    sep = ImageOps.colorize(g, "#3b2314", "#ffe0b3")
    return sep.convert("RGB")


def p_vintage(img: Image.Image) -> Image.Image:
    base = p_sepia(img)
    base = ImageEnhance.Color(base).enhance(1.15)
    base = base.filter(ImageFilter.GaussianBlur(0.4))
    noise = Image.effect_noise(base.size, 12).convert("L").point(lambda v: int(v * 0.25))
    return Image.composite(base, Image.new("RGB", base.size, (255, 255, 255)), noise.point(lambda v: 255 - v))


def p_film(img: Image.Image) -> Image.Image:
    out = ImageEnhance.Contrast(img).enhance(1.15)
    out = ImageEnhance.Color(out).enhance(0.85)
    w, h = out.size
    vig = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(vig)
    d.ellipse((-w * 0.2, -h * 0.2, w * 1.2, h * 1.2), fill=255)
    vig = vig.filter(ImageFilter.GaussianBlur(min(w, h) // 8))
    dark = ImageEnhance.Brightness(out).enhance(0.55)
    return Image.composite(out, dark, vig)


def p_warm(img: Image.Image) -> Image.Image:
    r, g, b = img.split()
    r = r.point(lambda v: min(255, int(v * 1.12)))
    b = b.point(lambda v: int(v * 0.92))
    return Image.merge("RGB", (r, g, b)).filter(ImageFilter.SMOOTH_MORE)


def p_cool(img: Image.Image) -> Image.Image:
    r, g, b = img.split()
    b = b.point(lambda v: min(255, int(v * 1.15)))
    r = r.point(lambda v: int(v * 0.9))
    return Image.merge("RGB", (r, g, b))


def p_soft(img: Image.Image) -> Image.Image:
    blur = img.filter(ImageFilter.GaussianBlur(6))
    return Image.blend(img, blur, 0.35)


def p_pop(img: Image.Image) -> Image.Image:
    out = ImageEnhance.Color(img).enhance(1.5)
    out = ImageEnhance.Contrast(out).enhance(1.2)
    out = ImageEnhance.Sharpness(out).enhance(1.4)
    return out


def p_noir(img: Image.Image) -> Image.Image:
    out = ImageOps.grayscale(img)
    out = ImageEnhance.Contrast(out).enhance(1.8)
    out = ImageEnhance.Brightness(out).enhance(0.95)
    return out.convert("RGB")


def p_cyber(img: Image.Image) -> Image.Image:
    # glow tím/xanh kiểu Y2K
    base = ImageEnhance.Contrast(img).enhance(1.1)
    glow = base.filter(ImageFilter.GaussianBlur(3))
    tint = Image.new("RGB", base.size, (70, 0, 120))
    glow = Image.blend(glow, tint, 0.35)
    return Image.blend(base, glow, 0.45)


def p_fisheye(img: Image.Image) -> Image.Image:
    """Giả hiệu ứng mắt cá (photobooth kiểu máy cũ)."""
    w, h = img.size
    cx, cy = w / 2.0, h / 2.0
    strength = 0.22
    step = max(8, min(w, h) // 40)

    def src_pt(x: float, y: float) -> tuple[float, float]:
        nx, ny = (x - cx) / cx, (y - cy) / cy
        r = min(1.0, math.hypot(nx, ny))
        f = 1.0 - strength * (1.0 - r * r)
        # kéo điểm nguồn ra/vào để tạo cong viền
        sx = cx + nx * (1.0 / f) * cx
        sy = cy + ny * (1.0 / f) * cy
        return sx, sy

    cells = []
    for y in range(0, h, step):
        for x in range(0, w, step):
            x1, y1 = min(x + step, w), min(y + step, h)
            if x1 <= x or y1 <= y:
                continue
            nw = src_pt(x, y)
            sw = src_pt(x, y1)
            se = src_pt(x1, y1)
            ne = src_pt(x1, y)
            quad = (nw[0], nw[1], sw[0], sw[1], se[0], se[1], ne[0], ne[1])
            cells.append(((x, y, x1, y1), quad))
    return img.transform((w, h), Image.MESH, cells, Image.BILINEAR)


def p_photobooth(img: Image.Image) -> Image.Image:
    """Strip 4 tấm đen trắng kiểu photobooth, có viền trắng + grain."""
    src = _square(img, 900)
    frames = []
    variants = [
        (1.0, 0.0),
        (1.05, 1.5),
        (1.12, 0.8),
        (0.98, 2.5),
    ]
    for zoom, blur in variants:
        f = _fit(src, (760, 760))
        if zoom != 1.0:
            side = int(760 / zoom)
            f = ImageOps.fit(src, (side, side)).resize((760, 760), Image.LANCZOS)
        f = p_bw(f)
        if blur:
            f = f.filter(ImageFilter.GaussianBlur(blur))
        f = ImageEnhance.Contrast(f).enhance(1.12)
        frames.append(f)

    pad, gap, top, bottom = 40, 24, 110, 70
    w = 760 + pad * 2
    h = top + 760 * 4 + gap * 3 + bottom
    strip = Image.new("RGB", (w, h), (250, 250, 246))
    d = ImageDraw.Draw(strip)
    y = top
    for f in frames:
        strip.paste(f, (pad, y))
        y += 760 + gap
    d.rectangle((6, 6, w - 6, h - 6), outline=(225, 220, 210), width=6)
    d.text((pad, 42), "L O C K E T   B O O T H", fill=(60, 60, 60), font=_font(30))
    d.text((pad, h - 52), "local kit", fill=(150, 150, 150), font=_font(22))
    # grain nhẹ
    noise = Image.effect_noise(strip.size, 8).convert("L")
    strip = Image.composite(strip, Image.new("RGB", strip.size, (255, 255, 255)), noise.point(lambda v: 235 + v // 8))
    return strip


PRESETS = {
    "photobooth": p_photobooth,
    "strip": p_photobooth,
    "bw": p_bw,
    "blackwhite": p_bw,
    "sepia": p_sepia,
    "vintage": p_vintage,
    "retro": p_vintage,
    "film": p_film,
    "warm": p_warm,
    "cool": p_cool,
    "soft": p_soft,
    "glow": p_soft,
    "pop": p_pop,
    "vivid": p_pop,
    "noir": p_noir,
    "cyber": p_cyber,
    "y2k": p_cyber,
    "fisheye": p_fisheye,
    "eye": p_fisheye,
}


def apply_preset(data: bytes, preset: str) -> bytes:
    img = _load(data)
    key = (preset or "photobooth").strip().lower().replace(" ", "")
    fn = PRESETS.get(key)
    if fn is None:
        for name, f in PRESETS.items():
            if name in key:
                fn = f
                break
    if fn is None:
        fn = p_photobooth
    out = fn(img)
    if out.size[0] > 1600:
        out = out.resize((1600, int(out.size[1] * 1600 / out.size[0])), Image.LANCZOS)
    return _save(out)
