"""The brand kit: name, tagline, colours, fonts and logo, used for marketing images."""

from __future__ import annotations

import functools
import os
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, field_validator

SETTINGS_KEY = "brand"
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
SYSTEM_FONTS_DIR = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
# Fallbacks present on every Windows installation.
FALLBACK_HEADING = "georgiab.ttf"
FALLBACK_BODY = "segoeui.ttf"


class FontChoice(BaseModel):
    """A font: a library font item, or a font file installed in Windows."""

    library_id: int | None = None
    system_file: str | None = Field(None, max_length=128)

    @field_validator("system_file")
    @classmethod
    def _plain_name(cls, value: str | None) -> str | None:
        if value is not None and (Path(value).name != value or not value.lower().endswith((".ttf", ".otf", ".ttc"))):
            raise ValueError("system_file must be a font file name such as georgia.ttf")
        return value


class BrandKit(BaseModel):
    name: str = Field("", max_length=120)
    tagline: str = Field("", max_length=200)
    primary: str = "#111111"  # backgrounds and text panels
    secondary: str = "#242424"
    accent: str = "#B49B6A"  # buttons and highlights
    text: str = "#FFFFFF"  # text on images
    heading_font: FontChoice = Field(default_factory=lambda: FontChoice(system_file=FALLBACK_HEADING))
    body_font: FontChoice = Field(default_factory=lambda: FontChoice(system_file=FALLBACK_BODY))
    logo: int | None = None  # library image id

    @field_validator("primary", "secondary", "accent", "text")
    @classmethod
    def _hex(cls, value: str) -> str:
        if not HEX.match(value):
            raise ValueError("colours must be hex, like #B49B6A")
        return value.upper()


def load_brand(store: Any) -> BrandKit:
    try:
        return BrandKit.model_validate(store.get_settings().get(SETTINGS_KEY) or {})
    except ValueError:
        return BrandKit()


def save_brand(store: Any, brand: BrandKit) -> None:
    store.save_settings({SETTINGS_KEY: brand.model_dump()})


@functools.lru_cache(maxsize=1)
def system_fonts() -> list[dict[str, str]]:
    """Fonts installed in Windows: file name, family and style (scanned once)."""
    from PIL import ImageFont

    fonts = []
    if not SYSTEM_FONTS_DIR.is_dir():
        return fonts
    for path in sorted(SYSTEM_FONTS_DIR.iterdir()):
        if path.suffix.lower() not in (".ttf", ".otf"):
            continue
        try:
            family, style = ImageFont.truetype(str(path), 12).getname()
        except OSError:
            continue
        fonts.append({"file": path.name, "family": family, "style": style})
    return fonts


def font_path(choice: FontChoice, library: Any, fallback: str) -> Path:
    """Resolve a font choice to a file, falling back to a Windows font that always exists."""
    if choice.library_id is not None and library is not None:
        item = library.get(choice.library_id)
        if item is not None and item["kind"] == "font":
            return library.path_of(item)
    if choice.system_file and (SYSTEM_FONTS_DIR / choice.system_file).is_file():
        return SYSTEM_FONTS_DIR / choice.system_file
    return SYSTEM_FONTS_DIR / fallback
