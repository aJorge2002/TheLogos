"""The marketing kit: brand settings and composing finished images with exact text."""

import io

import numpy as np
import pytest
from PIL import Image

from backend.poiesis.brand import BrandKit, FontChoice, save_brand
from backend.poiesis.compose import FORMATS, Copy, compose, contrast
from backend.praxis import FileSandbox, ToolContext, ToolError, default_tools

TOOLS = {tool.name: tool for tool in default_tools()}


def photo(size=(1200, 900)) -> Image.Image:
    """A smooth, colourful stand-in for a generated picture."""
    x = np.linspace(0, 255, size[0], dtype=np.uint8)
    y = np.linspace(0, 255, size[1], dtype=np.uint8)
    pixels = np.stack([np.tile(x, (size[1], 1)), np.tile(y[:, None], (1, size[0])), np.full((size[1], size[0]), 140, np.uint8)], axis=2)
    return Image.fromarray(pixels)


def png_bytes(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def changed(before: np.ndarray, after: np.ndarray, box: tuple[int, int, int, int]) -> float:
    x0, y0, x1, y1 = box
    return float(np.abs(before[y0:y1, x0:x1].astype(float) - after[y0:y1, x0:x1].astype(float)).mean())


# --- brand ---------------------------------------------------------------------------------------


def test_brand_validation():
    brand = BrandKit(name="Logos Coffee", primary="#1a1a1a", accent="#b49b6a")
    assert brand.primary == "#1A1A1A"
    with pytest.raises(ValueError, match="hex"):
        BrandKit(accent="bronze")
    with pytest.raises(ValueError, match="font file name"):
        FontChoice(system_file="..\\..\\secret.ttf")


# --- compose -------------------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", list(FORMATS))
def test_every_format_has_its_exact_size(fmt):
    result = compose(photo(), fmt, Copy("Mornings, perfected"), BrandKit())
    assert result.size == FORMATS[fmt]


def test_text_goes_where_the_layout_says():
    base = compose(photo(), "instagram_post", Copy(" "), BrandKit())  # same crop and panel, no words
    bottom = np.asarray(compose(photo(), "instagram_post", Copy("Mornings, perfected", "Small-batch roasts"), BrandKit()))
    reference = np.asarray(base)
    assert changed(reference, bottom, (60, 800, 1020, 1040)) > 5  # words at the bottom
    assert changed(reference, bottom, (60, 40, 1020, 300)) < 1  # nothing at the top
    top = np.asarray(compose(photo(), "instagram_post", Copy("Mornings, perfected"), BrandKit(), layout="top"))
    assert changed(np.asarray(compose(photo(), "instagram_post", Copy(" "), BrandKit(), layout="top")), top, (60, 40, 1020, 300)) > 5


def test_call_to_action_button_uses_the_accent_colour():
    result = np.asarray(compose(photo(), "instagram_post", Copy("Headline", call_to_action="Shop now"), BrandKit(accent="#00FF00")))
    green = (result[..., 0] < 40) & (result[..., 1] > 215) & (result[..., 2] < 40)
    assert green.sum() > 2000  # a solid accent-coloured button was drawn


def test_logo_goes_in_the_opposite_corner():
    logo = Image.new("RGBA", (400, 400), (255, 0, 255, 255))
    result = np.asarray(compose(photo(), "instagram_post", Copy("Headline"), BrandKit(), logo=logo))
    magenta = (result[..., 0] > 240) & (result[..., 1] < 20) & (result[..., 2] > 240)
    ys, xs = np.nonzero(magenta)
    assert magenta.sum() > 10_000
    assert xs.min() > 1080 / 2 and ys.max() < 1080 / 2  # top-right, away from bottom text


def test_unreadable_text_colour_is_replaced():
    brand = BrandKit(primary="#FFFFFF", text="#FAFAFA")  # white on white
    assert contrast((250, 250, 250), (255, 255, 255)) < 1.1
    result = np.asarray(compose(photo(), "instagram_post", Copy("Readable"), brand))
    dark = (result[800:1040, 60:1020].sum(axis=2) < 100).sum()
    assert dark > 500  # switched to dark text


@pytest.mark.parametrize("layout", ["left", "bottom", "top", "center"])
def test_text_panels_fade_without_a_hard_edge(layout):
    # Found visually: the left panel used to stop at 25% opacity, leaving a vertical line.
    flat = Image.new("RGB", (1500, 500), (200, 200, 200))
    result = np.asarray(compose(flat, "web_banner", Copy(" "), BrandKit(primary="#000000"), layout=layout)).astype(float)
    columns, rows = result.mean(axis=(0, 2)), result.mean(axis=(1, 2))
    assert np.abs(np.diff(columns)).max() < 3
    assert np.abs(np.diff(rows)).max() < 6


def test_long_headlines_shrink_and_wrap_to_fit():
    long = "An unusually long headline that would never fit on a single line of a square post at full size"
    result = compose(photo(), "instagram_post", Copy(long), BrandKit())
    assert result.size == (1080, 1080)  # rendered without overflowing or failing


# --- the tool ------------------------------------------------------------------------------------


def add_image(app, name="picture.png", image=None):
    path = app.state.library.folder.parent / name
    path.write_bytes(png_bytes(image or photo()))
    return app.state.library.add_generated(path, name, {"tool": "test"})


@pytest.mark.anyio
async def test_compose_tool_saves_a_finished_image(app):
    picture = add_image(app)
    logo = add_image(app, "logo.png", Image.new("RGBA", (300, 300), (255, 0, 255, 255)))
    save_brand(app.state.store, BrandKit(name="Logos Coffee", logo=logo["id"]))
    context = ToolContext(sandbox=FileSandbox([]), library=app.state.library)
    result = await TOOLS["compose_marketing"].run(
        {"image": picture["id"], "headline": "Mornings, perfected", "call_to_action": "Order now", "format": "story"}, context
    )
    item = app.state.library.get(result.attachments[0]["id"])
    assert item["profile"]["width"] == 1080 and item["profile"]["height"] == 1920
    assert item["meta"]["headline"] == "Mornings, perfected"
    assert item["meta"]["logo"] == logo["id"] and item["meta"]["brand"] == "Logos Coffee"
    assert item["name"] == "story-mornings-perfected.png"


@pytest.mark.anyio
@pytest.mark.parametrize(
    "arguments, message",
    [
        ({"image": 999, "headline": "x"}, "does not exist"),
        ({"image": 1, "headline": "   "}, "headline"),
        ({"image": 1, "headline": "x", "format": "billboard"}, "format"),
        ({"image": 1, "headline": "x" * 200}, "Keep it short"),
    ],
)
async def test_compose_tool_validation(app, arguments, message):
    add_image(app)
    context = ToolContext(sandbox=FileSandbox([]), library=app.state.library)
    with pytest.raises(ToolError, match=message):
        await TOOLS["compose_marketing"].run(arguments, context)


def test_compose_is_a_create_tool():
    assert TOOLS["compose_marketing"].risk == "create"


# --- API ------------------------------------------------------------------------------------------


def test_brand_api(client, app):
    assert client.get("/api/brand").json()["accent"] == "#B49B6A"
    logo = add_image(app, "logo.png")
    body = {**client.get("/api/brand").json(), "name": "Logos Coffee", "accent": "#c0645a", "logo": logo["id"]}
    response = client.put("/api/brand", json=body)
    assert response.status_code == 200
    assert client.get("/api/brand").json()["accent"] == "#C0645A"

    not_an_image = client.post("/api/library", params={"name": "n.md"}, content=b"# x", headers={"Content-Type": "application/octet-stream"}).json()["item"]
    bad = client.put("/api/brand", json={**body, "logo": not_an_image["id"]})
    assert bad.status_code == 422 and "logo" in bad.json()["detail"]


def test_fonts_api_lists_windows_fonts(client):
    body = client.get("/api/brand/fonts").json()
    files = {f["file"] for f in body["system"]}
    if not files:
        pytest.skip("no Windows font folder")
    assert "georgia.ttf" in files
    assert body["formats"]["story"] == "1080×1920"
