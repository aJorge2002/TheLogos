"""Compose finished marketing images: exact text in brand fonts, colours and logo.

Image models cannot write reliably, so the words are never generated: they are typeset here
with Pillow, which guarantees exact spelling, the brand's fonts and legible contrast.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont, ImageOps

from backend.poiesis.brand import FALLBACK_BODY, FALLBACK_HEADING, BrandKit, font_path

FORMATS: dict[str, tuple[int, int]] = {
    "instagram_post": (1080, 1080),
    "instagram_portrait": (1080, 1350),
    "story": (1080, 1920),
    "facebook_post": (1200, 630),
    "linkedin_post": (1200, 627),
    "x_post": (1600, 900),
    "youtube_thumbnail": (1280, 720),
    "web_banner": (1500, 500),
}
LAYOUTS = ("bottom", "top", "center", "left")


@dataclass
class Copy:
    headline: str
    subline: str = ""
    call_to_action: str = ""


def _rgb(hex_colour: str) -> tuple[int, int, int]:
    return tuple(int(hex_colour[i : i + 2], 16) for i in (1, 3, 5))  # type: ignore[return-value]


def _luminance(rgb: tuple[int, int, int]) -> float:
    def channel(c: int) -> float:
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font: Any, width: int) -> list[str]:
    lines: list[str] = []
    for paragraph in text.splitlines() or [""]:
        line = ""
        for word in paragraph.split():
            candidate = f"{line} {word}".strip()
            if draw.textlength(candidate, font=font) <= width or not line:
                line = candidate
            else:
                lines.append(line)
                line = word
        lines.append(line)
    return lines


def _fit_text(draw: ImageDraw.ImageDraw, text: str, path: Path, start: int, width: int, max_lines: int, minimum: int) -> tuple[Any, list[str]]:
    """The largest size (down to minimum) at which the text fits in max_lines lines."""
    size = start
    while True:
        font = ImageFont.truetype(str(path), size)
        lines = _wrap(draw, text, font, width)
        if (len(lines) <= max_lines and all(draw.textlength(l, font=font) <= width for l in lines)) or size <= minimum:
            return font, lines
        size = max(minimum, int(size * 0.9))


def compose(
    base: Image.Image,
    fmt: str,
    copy: Copy,
    brand: BrandKit,
    *,
    layout: str = "bottom",
    logo: Image.Image | None = None,
    library: Any = None,
) -> Image.Image:
    if fmt not in FORMATS:
        raise ValueError(f"format must be one of: {', '.join(FORMATS)}")
    if layout not in LAYOUTS:
        raise ValueError(f"layout must be one of: {', '.join(LAYOUTS)}")
    width, height = FORMATS[fmt]
    canvas = ImageOps.fit(base.convert("RGB"), (width, height)).convert("RGBA")
    short = min(width, height)
    margin = int(short * 0.07)
    text_width = int((width * (0.5 if layout == "left" else 1.0)) - 2 * margin)

    heading_path = font_path(brand.heading_font, library, FALLBACK_HEADING)
    body_path = font_path(brand.body_font, library, FALLBACK_BODY)
    measure = ImageDraw.Draw(canvas)
    head_font, head_lines = _fit_text(measure, copy.headline, heading_path, int(short * 0.11), text_width, 3, int(short * 0.045))
    sub_font, sub_lines = (None, [])
    if copy.subline:
        sub_font, sub_lines = _fit_text(measure, copy.subline, body_path, int(short * 0.045), text_width, 3, int(short * 0.028))
    cta_font = ImageFont.truetype(str(body_path), int(short * 0.04)) if copy.call_to_action else None

    def line_height(font: Any) -> int:
        top, bottom = font.getbbox("Hg")[1], font.getbbox("Hg")[3]
        return int((bottom - top) * 1.25)

    block = len(head_lines) * line_height(head_font)
    if sub_lines:
        block += int(short * 0.025) + len(sub_lines) * line_height(sub_font)
    cta_height = 0
    if cta_font:
        cta_height = int(line_height(cta_font) * 1.9)
        block += int(short * 0.04) + cta_height

    # A panel in the brand colour, fading into the picture, keeps text legible on any image.
    primary = _rgb(brand.primary)
    panel = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    pdraw = ImageDraw.Draw(panel)
    pad = int(short * 0.06)
    if layout == "left":
        x0, y_top = margin, (height - block) // 2
        span = int(width * 0.62)
        for x in range(span):
            # Solid behind the text, then a fade that reaches zero: no visible edge.
            alpha = int(225 * max(0.0, min(1.0, (1 - x / span) * 1.8)))
            pdraw.line([(x, 0), (x, height)], fill=(*primary, alpha))
    else:
        if layout == "bottom":
            y_top = height - margin - block
            band_start, band_end = max(0, y_top - pad * 3), height
        elif layout == "top":
            y_top = margin
            band_start, band_end = 0, min(height, y_top + block + pad * 3)
        else:  # center
            y_top = (height - block) // 2
            band_start, band_end = max(0, y_top - pad * 2), min(height, y_top + block + pad * 2)
        fade = max(1, pad * 2)
        for y in range(band_start, band_end):
            if layout == "bottom":
                alpha = min(1.0, (y - band_start) / fade)
            elif layout == "top":
                alpha = min(1.0, (band_end - y) / fade)
            else:
                alpha = min(1.0, (y - band_start) / fade, (band_end - y) / fade)
            pdraw.line([(0, y), (width, y)], fill=(*primary, int(215 * alpha)))
        x0 = margin
    canvas = Image.alpha_composite(canvas, panel)
    draw = ImageDraw.Draw(canvas)

    # Text colour: the brand's, unless it would not read against the panel.
    text_rgb = _rgb(brand.text)
    if contrast(text_rgb, primary) < 4.5:
        text_rgb = (255, 255, 255) if contrast((255, 255, 255), primary) >= contrast((17, 17, 17), primary) else (17, 17, 17)
    center = layout == "center"

    def draw_lines(lines: list[str], font: Any, y: int, fill: tuple[int, int, int]) -> int:
        for line in lines:
            x = (width - draw.textlength(line, font=font)) / 2 if center else x0
            draw.text((x, y), line, font=font, fill=fill)
            y += line_height(font)
        return y

    y = draw_lines(head_lines, head_font, y_top, text_rgb)
    if sub_lines:
        y = draw_lines(sub_lines, sub_font, y + int(short * 0.025), text_rgb)
    if cta_font:
        y += int(short * 0.04)
        accent = _rgb(brand.accent)
        label_rgb = (17, 17, 17) if contrast((17, 17, 17), accent) >= contrast((255, 255, 255), accent) else (255, 255, 255)
        label_width = draw.textlength(copy.call_to_action, font=cta_font)
        button_w, button_h = int(label_width + cta_height * 1.1), cta_height
        bx = (width - button_w) / 2 if center else x0
        draw.rounded_rectangle([bx, y, bx + button_w, y + button_h], radius=button_h // 2, fill=accent)
        ty = y + (button_h - (cta_font.getbbox("Hg")[3] - cta_font.getbbox("Hg")[1])) / 2 - cta_font.getbbox("Hg")[1]
        draw.text((bx + (button_w - label_width) / 2, ty), copy.call_to_action, font=cta_font, fill=label_rgb)

    if logo is not None:
        mark = logo.convert("RGBA")
        target = int(short * 0.16)
        mark.thumbnail((target, target))
        # Opposite corner from the text.
        lx = width - margin - mark.width
        ly = margin if layout in ("bottom", "center", "left") else height - margin - mark.height
        canvas.alpha_composite(mark, (int(lx), int(ly)))

    return canvas.convert("RGB")
