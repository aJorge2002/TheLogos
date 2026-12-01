"""Tools for making things: generate_image."""

from __future__ import annotations

import re
import tempfile
from pathlib import Path
from typing import Any

from backend.poiesis.engine import QUALITY_STEPS, SIZES, GenerationStopped, ImageEngineError, ImageRequest
from backend.praxis.tools import Tool, ToolContext, ToolError, ToolResult


def _file_name(prompt: str) -> str:
    words = re.findall(r"[A-Za-z0-9]+", prompt.lower())[:6]
    return ("-".join(words) or "image") + ".png"


def _reference(context: ToolContext, item_id: Any) -> Path:
    if context.library is None:
        raise ToolError("The library is not available")
    if not isinstance(item_id, int):
        raise ToolError("reference_image must be the library id (a number) of an image")
    item = context.library.get(item_id)
    if item is None:
        raise ToolError(f"Library item {item_id} does not exist; check library_catalog")
    if item["kind"] != "image":
        raise ToolError(f"Library item {item_id} ('{item['name']}') is not an image")
    return context.library.path_of(item)


def _edit_area(value: Any) -> tuple[float, float, float, float]:
    if not (isinstance(value, list) and len(value) == 4 and all(isinstance(v, (int, float)) for v in value)):
        raise ToolError("edit_area must be [left, top, right, bottom] as fractions between 0 and 1")
    x0, y0, x1, y1 = (float(v) for v in value)
    if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
        raise ToolError("edit_area must satisfy 0 ≤ left < right ≤ 1 and 0 ≤ top < bottom ≤ 1")
    return x0, y0, x1, y1


async def generate_image(arguments: dict[str, Any], context: ToolContext) -> ToolResult:
    engine = context.images
    if engine is None or not engine.installed:
        raise ToolError("No image model is installed")
    reference = _reference(context, arguments["reference_image"]) if "reference_image" in arguments else None
    edit_area = _edit_area(arguments["edit_area"]) if "edit_area" in arguments else None
    if edit_area is not None and reference is None:
        raise ToolError("edit_area needs a reference_image to edit")
    strength = float(arguments.get("strength", 0.6))
    if not 0.05 <= strength <= 1.0:
        raise ToolError("strength must be between 0.05 and 1")
    request = ImageRequest(
        prompt=arguments["prompt"].strip(),
        negative_prompt=arguments.get("negative_prompt") or ImageRequest.negative_prompt,
        size=arguments.get("size", "square"),
        quality=arguments.get("quality", "standard"),
        seed=arguments.get("seed"),
        reference=reference,
        strength=strength,
        edit_area=edit_area,
    )
    if not request.prompt:
        raise ToolError("prompt must describe the image")
    try:
        result = await engine.generate(request)
    except GenerationStopped:
        raise
    except ImageEngineError as exc:
        raise ToolError(str(exc)) from None

    meta = dict(result.meta)
    if "reference_image" in arguments:
        meta["reference_image"] = arguments["reference_image"]
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / _file_name(request.prompt)
        result.image.save(path, "PNG")
        item = context.library.add_generated(path, path.name, meta)
    return ToolResult(
        f"Created {meta['mode']} image {meta['size']} in {meta['seconds']} s (seed {meta['seed']}) and saved it "
        f"to the Library as item {item['id']} ('{item['name']}'). It is shown to the user. To refine it, call "
        f"generate_image with reference_image={item['id']}.",
        [context.library.attachment(item)],
    )


def image_tools() -> list[Tool]:
    return [
        Tool(
            name="generate_image",
            description=(
                "Create an image on this computer from a description (about 20–60 seconds). Describe the "
                "subject, setting, lighting, style and camera, as for a photographer. Optionally start from "
                "a library image (reference_image + strength), or repaint only part of it (edit_area). "
                "The image model cannot write legible text: leave words, logos and slogans out of the prompt."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "prompt": {"type": "string", "description": "What the image shows, in detail"},
                    "negative_prompt": {"type": "string", "description": "What to avoid (optional)"},
                    "size": {"type": "string", "enum": list(SIZES), "description": "square (default), portrait, landscape, story or banner"},
                    "quality": {"type": "string", "enum": list(QUALITY_STEPS), "description": "draft (fastest), standard (default) or high"},
                    "reference_image": {"type": "integer", "description": "Library id of an image to start from"},
                    "strength": {"type": "number", "description": "0.1–1: how much to change the reference (default 0.6)"},
                    "edit_area": {"type": "array", "description": "[left, top, right, bottom] fractions: repaint only this part of the reference"},
                    "seed": {"type": "integer", "description": "Repeat a previous image exactly (optional)"},
                },
                "required": ["prompt"],
            },
            risk="create",
            run=generate_image,
            needs_images=True,
            timeout_s=300,
        ),
    ]


# --- compose_marketing ------------------------------------------------------------------------


async def compose_marketing(arguments: dict[str, Any], context: ToolContext) -> ToolResult:
    import anyio
    from PIL import Image

    from backend.poiesis.brand import load_brand
    from backend.poiesis.compose import FORMATS, LAYOUTS, Copy, compose

    if context.library is None:
        raise ToolError("The library is not available")
    base_path = _reference(context, arguments["image"])
    fmt = arguments.get("format", "instagram_post")
    layout = arguments.get("layout", "bottom")
    if fmt not in FORMATS:
        raise ToolError(f"format must be one of: {', '.join(FORMATS)}")
    if layout not in LAYOUTS:
        raise ToolError(f"layout must be one of: {', '.join(LAYOUTS)}")
    copy = Copy(
        headline=arguments["headline"].strip(),
        subline=(arguments.get("subline") or "").strip(),
        call_to_action=(arguments.get("call_to_action") or "").strip(),
    )
    if not copy.headline:
        raise ToolError("headline must not be empty")
    if len(copy.headline) > 120 or len(copy.subline) > 240 or len(copy.call_to_action) > 40:
        raise ToolError("Keep it short: headline ≤ 120, subline ≤ 240, call_to_action ≤ 40 characters")

    brand = load_brand(context.library.store)
    logo_path = None
    if arguments.get("include_logo", True) and brand.logo is not None:
        logo_item = context.library.get(brand.logo)
        if logo_item is not None and logo_item["kind"] == "image":
            logo_path = context.library.path_of(logo_item)

    def render() -> Path:
        with Image.open(base_path) as base:
            logo = Image.open(logo_path) if logo_path else None
            try:
                result = compose(base, fmt, copy, brand, layout=layout, logo=logo, library=context.library)
            finally:
                if logo is not None:
                    logo.close()
        folder = Path(tempfile.mkdtemp())
        path = folder / f"{fmt.replace('_', '-')}-{_file_name(copy.headline)}"
        result.save(path, "PNG")
        return path

    path = await anyio.to_thread.run_sync(render)
    try:
        meta = {
            "tool": "compose_marketing",
            "format": fmt,
            "size": "×".join(str(v) for v in FORMATS[fmt]),
            "headline": copy.headline,
            "subline": copy.subline,
            "call_to_action": copy.call_to_action,
            "layout": layout,
            "base_image": arguments["image"],
            "logo": brand.logo if logo_path else None,
            "brand": brand.name or None,
        }
        item = context.library.add_generated(path, path.name, {k: v for k, v in meta.items() if v not in (None, "")})
    finally:
        path.unlink(missing_ok=True)
        path.parent.rmdir()
    return ToolResult(
        f"Composed a {fmt} image ({meta['size']}) with the exact text and saved it to the Library as item "
        f"{item['id']} ('{item['name']}'). It is shown to the user.",
        [context.library.attachment(item)],
    )


def marketing_tools() -> list[Tool]:
    from backend.poiesis.compose import FORMATS, LAYOUTS

    return [
        Tool(
            name="compose_marketing",
            description=(
                "Turn a library image into a finished marketing image: the exact headline, optional subline "
                "and call-to-action button typeset in the brand's fonts and colours, the brand logo placed, "
                "cropped to the platform's size. Use this for any words on an image; never put text in "
                "generate_image prompts. Typical flow: generate_image (no text), then compose_marketing."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "image": {"type": "integer", "description": "Library id of the picture to use"},
                    "headline": {"type": "string", "description": "Main text, exactly as it should appear"},
                    "subline": {"type": "string", "description": "Smaller supporting text (optional)"},
                    "call_to_action": {"type": "string", "description": "Button text such as Shop now (optional)"},
                    "format": {"type": "string", "enum": list(FORMATS), "description": "Platform size (default instagram_post)"},
                    "layout": {"type": "string", "enum": list(LAYOUTS), "description": "Where the text goes (default bottom)"},
                    "include_logo": {"type": "boolean", "description": "Place the brand logo (default true, if one is set)"},
                },
                "required": ["image", "headline"],
            },
            risk="create",
            run=compose_marketing,
            timeout_s=60,
        ),
    ]
