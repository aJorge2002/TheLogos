"""Poiesis: the image engine and the generate_image tool."""

import io
import json
import os
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from backend.nous import ToolCall
from backend.poiesis import GeneratedImage, ImageEngine, ImageRequest, ensure_scheduler_fix, noise_score
from backend.praxis import FileSandbox, Permissions, ToolContext, ToolError, decide, default_tools, offered_tools
from backend.tests.conftest import read_events

TOOLS = {tool.name: tool for tool in default_tools()}


class FakeEngine:
    installed = True

    def __init__(self):
        self.requests = []

    def status(self):
        return {"installed": True, "model": "fake"}

    async def generate(self, request):
        self.requests.append(request)
        image = Image.new("RGB", (64, 64), (180, 155, 106))
        meta = {"tool": "generate_image", "mode": "from reference" if request.reference else "text-to-image",
                "prompt": request.prompt, "size": "1024×1024", "seed": 7, "seconds": 1.0, "steps": 25}
        return GeneratedImage(image, meta)


def png(color=(10, 20, 30)):
    buffer = io.BytesIO()
    Image.new("RGB", (32, 32), color).save(buffer, "PNG")
    return buffer.getvalue()


# --- engine internals ------------------------------------------------------------------------


def test_scheduler_fix(tmp_path):
    config = tmp_path / "scheduler" / "scheduler_config.json"
    config.parent.mkdir()
    config.write_text(json.dumps({"timestep_spacing": "trailing", "beta_end": 0.012}), encoding="utf-8")
    assert ensure_scheduler_fix(tmp_path) is True
    assert json.loads(config.read_text())["timestep_spacing"] == "leading"
    assert json.loads(config.read_text())["beta_end"] == 0.012
    assert json.loads((config.parent / "scheduler_config.json.original").read_text())["timestep_spacing"] == "trailing"
    assert ensure_scheduler_fix(tmp_path) is False  # already fixed


def test_noise_score_tells_photos_from_noise():
    smooth = np.tile(np.linspace(0, 255, 256, dtype=np.uint8), (256, 1))[..., None].repeat(3, axis=2)
    noise = np.random.default_rng(1).integers(0, 255, (256, 256, 3), dtype=np.uint8)
    assert noise_score(smooth) < 2
    assert noise_score(noise) > 50


def test_engine_reports_missing_model(tmp_path):
    engine = ImageEngine(tmp_path)
    assert engine.installed is False
    assert engine.status()["installed"] is False


# --- two models: one to create, one to edit regions ----------------------------------------------


class FakeGenAI:
    """Stands in for openvino_genai: records which pipeline of which model handles each request."""

    def __init__(self):
        self.calls = []
        self.loaded = []
        fake = self

        class Pipe:
            def __init__(self, source, device=None, **kwargs):
                self.model = source if isinstance(source, str) else source.model
                self.kind = type(self).__name__
                fake.loaded.append((self.kind, Path(self.model).name))

            def generate(self, prompt, *args, **kwargs):
                width = kwargs.get("width") or (args[0].shape[2] if args else 64)
                height = kwargs.get("height") or (args[0].shape[1] if args else 64)
                fake.calls.append({"model": Path(self.model).name, "pipeline": self.kind, "args": args, **kwargs})
                smooth = np.tile(np.linspace(0, 255, width, dtype=np.uint8), (height, 1))[..., None].repeat(3, axis=2)
                return type("Out", (), {"data": [smooth]})()

        self.Text2ImagePipeline = type("Text2ImagePipeline", (Pipe,), {})
        self.Image2ImagePipeline = type("Image2ImagePipeline", (Pipe,), {})
        self.InpaintingPipeline = type("InpaintingPipeline", (Pipe,), {})


def _model(root, name, pipeline_class):
    folder = root / name
    folder.mkdir(parents=True)
    (folder / "model_index.json").write_text(json.dumps({"_class_name": pipeline_class}), encoding="utf-8")
    return folder


@pytest.fixture
def two_models(tmp_path, monkeypatch):
    import sys
    import types

    fake = FakeGenAI()
    module = types.ModuleType("openvino_genai")
    module.Text2ImagePipeline, module.Image2ImagePipeline, module.InpaintingPipeline = (
        fake.Text2ImagePipeline, fake.Image2ImagePipeline, fake.InpaintingPipeline)
    monkeypatch.setitem(sys.modules, "openvino_genai", module)
    monkeypatch.setattr("backend.poiesis.engine._tensor", lambda image: np.asarray(image)[None])
    _model(tmp_path, "z-image-turbo-int8-ov", "ZImagePipeline")
    _model(tmp_path, "juggernaut-xl-v9-int8-ov", "StableDiffusionXLPipeline")
    reference = tmp_path / "ref.png"
    Image.new("RGB", (300, 200), (90, 120, 160)).save(reference)
    engine = ImageEngine(tmp_path, "z-image-turbo-int8-ov", edit_model="juggernaut-xl-v9-int8-ov", idle_unload_s=0)
    return engine, fake, reference


@pytest.mark.anyio
async def test_new_images_and_variations_use_the_creation_model(two_models):
    engine, fake, reference = two_models
    created = await engine.generate(ImageRequest("a lighthouse"))
    varied = await engine.generate(ImageRequest("at night", reference=reference, strength=0.5, size="landscape"))
    first, second = fake.calls
    # One pipeline does both: image-to-image from pure noise (strength 1) is text-to-image.
    assert (first["model"], first["pipeline"], first["strength"]) == ("z-image-turbo-int8-ov", "Image2ImagePipeline", 1.0)
    assert (second["pipeline"], second["strength"]) == ("Image2ImagePipeline", 0.5)
    assert first["num_inference_steps"] == 9 and first["guidance_scale"] == 0.0
    assert "negative_prompt" not in first  # this model ignores negative prompts
    assert created.meta["model"] == varied.meta["model"] == "z-image-turbo-int8-ov"
    assert fake.loaded == [("Image2ImagePipeline", "z-image-turbo-int8-ov")]  # loaded once


@pytest.mark.anyio
async def test_region_edits_use_the_edit_model_and_only_one_model_is_kept_loaded(two_models):
    engine, fake, reference = two_models
    await engine.generate(ImageRequest("a lighthouse"))
    edited = await engine.generate(ImageRequest("calm water", reference=reference, edit_area=(0.2, 0.2, 0.8, 0.9), negative_prompt="dock"))
    call = fake.calls[-1]
    assert (call["model"], call["pipeline"]) == ("juggernaut-xl-v9-int8-ov", "InpaintingPipeline")
    assert call["negative_prompt"] == "dock" and call["num_inference_steps"] == 25
    assert edited.meta["model"] == "juggernaut-xl-v9-int8-ov" and edited.meta["mode"] == "edit"
    assert engine.status()["loaded"] == "juggernaut-xl-v9-int8-ov"  # the creation model was let go


def _photo(path, size=(1600, 1200)):
    rng = np.random.default_rng(7)
    pixels = rng.integers(0, 255, (size[1] // 8, size[0] // 8, 3), dtype=np.uint8)
    Image.fromarray(pixels).resize(size, Image.NEAREST).save(path)
    return path


@pytest.mark.anyio
async def test_edits_keep_the_photo_full_size_and_leave_the_rest_untouched(two_models, tmp_path):
    engine, fake, _ = two_models
    photo = _photo(tmp_path / "photo.png")
    edited = await engine.generate(ImageRequest("a flower", reference=photo, edit_area=(0.1, 0.1, 0.3, 0.3)))
    assert edited.image.size == (1600, 1200) and edited.meta["size"] == "1600×1200"
    before, after = np.asarray(Image.open(photo)).astype(int), np.asarray(edited.image).astype(int)
    assert np.array_equal(before[600:, 800:], after[600:, 800:])  # far from the edit: the original, exactly
    assert np.abs(before[150:300, 200:400] - after[150:300, 200:400]).mean() > 5  # inside: repainted
    call = fake.calls[-1]
    width, height = call["width"], call["height"]
    assert width % 64 == 0 and height % 64 == 0 and 0.5e6 < width * height <= 1.1 * 1024 * 1024
    assert call["args"][0].shape[1:3] == (height, width)  # the model sees the cut-out, at its working size


@pytest.mark.anyio
async def test_small_edits_are_repainted_with_more_detail(two_models, tmp_path):
    engine, fake, _ = two_models
    photo = _photo(tmp_path / "photo.png")
    await engine.generate(ImageRequest("a small bird", reference=photo, edit_area=(0.45, 0.45, 0.55, 0.55)))
    call = fake.calls[-1]
    # The area around a 160x120 px box is cut out and enlarged, not squeezed into a 1024 px whole picture.
    assert call["width"] >= 768 and call["args"][0].shape[2] == call["width"]


@pytest.mark.anyio
async def test_edits_of_odd_shapes_are_not_cropped(two_models, tmp_path):
    engine, fake, _ = two_models
    photo = _photo(tmp_path / "wide.png", size=(2400, 800))
    edited = await engine.generate(ImageRequest("sea", reference=photo, edit_area=(0.0, 0.0, 1.0, 1.0)))
    assert edited.image.size == (2400, 800)
    call = fake.calls[-1]
    assert abs(call["width"] / call["height"] - 3.0) < 0.25  # the whole picture keeps its shape


@pytest.mark.anyio
async def test_high_quality_means_more_detail_from_the_creation_model(two_models):
    engine, fake, _ = two_models
    result = await engine.generate(ImageRequest("a lighthouse", quality="high", size="portrait"))
    width, height = result.image.size
    assert width * height > 1.4 * 832 * 1216 and width % 64 == 0 and height % 64 == 0
    draft = await engine.generate(ImageRequest("a lighthouse", quality="draft"))
    assert draft.image.size == (1024, 1024) and fake.calls[-1]["num_inference_steps"] < 9


@pytest.mark.anyio
async def test_without_the_creation_model_the_edit_model_does_everything(tmp_path, two_models):
    engine, fake, _ = two_models
    import shutil

    shutil.rmtree(tmp_path / "z-image-turbo-int8-ov")
    assert engine.installed
    result = await engine.generate(ImageRequest("a lighthouse"))
    assert (fake.calls[-1]["model"], fake.calls[-1]["pipeline"]) == ("juggernaut-xl-v9-int8-ov", "Text2ImagePipeline")
    assert result.meta["model"] == "juggernaut-xl-v9-int8-ov"


def test_status_names_both_models(two_models):
    engine, _, _ = two_models
    status = engine.status()
    assert status["model"] == "z-image-turbo-int8-ov" and status["edit_model"] == "juggernaut-xl-v9-int8-ov"
    assert status["installed"] is True and status["loaded"] is None


# --- policy ------------------------------------------------------------------------------------


def test_creating_images_is_allowed_and_stays_allowed_after_untrusted_content():
    tool = TOOLS["generate_image"]
    assert tool.risk == "create"
    assert decide(tool, Permissions(), tainted=False).mode == "allow"
    assert decide(tool, Permissions(), tainted=True).mode == "allow"  # it cannot change or send anything
    assert decide(tool, Permissions(tool_modes={"generate_image": "ask"}), tainted=False).mode == "ask"


def test_offered_only_with_an_installed_model():
    tools = list(TOOLS.values())
    assert "generate_image" not in [t.name for t in offered_tools(tools, Permissions())]
    assert "generate_image" in [t.name for t in offered_tools(tools, Permissions(), images_ready=True)]


# --- the tool -----------------------------------------------------------------------------------


def context(app, engine):
    return ToolContext(sandbox=FileSandbox([]), library=app.state.library, images=engine)


@pytest.mark.anyio
async def test_generate_saves_to_the_library(app):
    engine = FakeEngine()
    result = await TOOLS["generate_image"].run({"prompt": "A Greek temple at dusk, cinematic", "size": "banner"}, context(app, engine))
    assert engine.requests[0].size == "banner"
    item = app.state.library.get(result.attachments[0]["id"])
    assert (item["kind"], item["origin"]) == ("image", "generated")
    assert item["name"] == "a-greek-temple-at-dusk-cinematic.png"
    assert item["meta"]["prompt"] == "A Greek temple at dusk, cinematic"
    assert f"item {item['id']}" in result.text


@pytest.mark.anyio
async def test_reference_image_is_passed_to_the_engine(app):
    ref = app.state.library.add_generated(_write(app, "ref.png"), "ref.png", {"tool": "test"})
    engine = FakeEngine()
    result = await TOOLS["generate_image"].run(
        {"prompt": "same mug, in a forest", "reference_image": ref["id"], "strength": 0.4}, context(app, engine)
    )
    request = engine.requests[0]
    assert request.reference == app.state.library.path_of(ref)
    assert request.strength == 0.4
    assert app.state.library.get(result.attachments[0]["id"])["meta"]["reference_image"] == ref["id"]



@pytest.mark.anyio
@pytest.mark.parametrize(
    "dimensions, expected",
    [((5306, 3770), "landscape"), ((3770, 5306), "portrait"), ((800, 800), "square"), ((1920, 1080), "banner"), ((1080, 1920), "story")],
)
async def test_edits_keep_the_reference_shape_unless_a_size_is_given(app, dimensions, expected):
    path = app.state.library.folder.parent / f"ref-{dimensions[0]}x{dimensions[1]}.png"
    buffer = io.BytesIO()
    Image.new("RGB", dimensions, (20, 40, 80)).save(buffer, "PNG")
    path.write_bytes(buffer.getvalue())
    ref = app.state.library.add_generated(path, path.name, {"tool": "test"})
    engine = FakeEngine()
    tool = TOOLS["generate_image"]
    await tool.run({"prompt": "calm lake", "reference_image": ref["id"], "edit_area": [0.3, 0.4, 0.7, 1]}, context(app, engine))
    await tool.run({"prompt": "calm lake", "reference_image": ref["id"], "size": "square"}, context(app, engine))
    assert [r.size for r in engine.requests] == [expected, "square"]


@pytest.mark.anyio
async def test_remove_keeps_the_object_out_and_repaints_fully(app):
    ref = app.state.library.add_generated(_write(app, "dock.png"), "dock.png", {"tool": "test"})
    engine = FakeEngine()
    await TOOLS["generate_image"].run(
        {"prompt": "calm lake water", "reference_image": ref["id"], "edit_area": [0.3, 0.4, 0.7, 1], "remove": "wooden dock", "strength": 0.6},
        context(app, engine),
    )
    request = engine.requests[0]
    assert request.negative_prompt.startswith("wooden dock")
    assert request.strength == 1.0
    assert request.edit_area == pytest.approx((0.2, 0.4, 0.8, 1.0))  # wider sideways: tight boxes leave edges; top kept


@pytest.mark.anyio
async def test_remove_cleans_the_prompt_of_what_should_disappear(app):
    ref = app.state.library.add_generated(_write(app, "dock3.png"), "dock3.png", {"tool": "test"})
    engine = FakeEngine()
    result = await TOOLS["generate_image"].run(
        {
            "prompt": "A serene mountain lake at night with a wooden dock, calm blue water with reflections. No bridge or dock structure in the center.",
            "reference_image": ref["id"], "edit_area": [0.3, 0.4, 0.7, 1], "remove": "wooden dock, bridge",
        },
        context(app, engine),
    )
    prompt = engine.requests[0].prompt.lower()
    assert "dock" not in prompt and "bridge" not in prompt and "no " not in prompt
    assert "calm blue water with reflections" in prompt
    assert "not seen" in result.text.lower()


@pytest.mark.anyio
async def test_remove_needs_an_edit_area(app):
    ref = app.state.library.add_generated(_write(app, "dock2.png"), "dock2.png", {"tool": "test"})
    with pytest.raises(ToolError, match="edit_area"):
        await TOOLS["generate_image"].run({"prompt": "lake", "reference_image": ref["id"], "remove": "dock"}, context(app, FakeEngine()))


def test_description_teaches_removing_and_replacing_objects():
    tool = TOOLS["generate_image"]
    text = (tool.description + json.dumps(tool.parameters)).lower()
    assert "remove" in tool.parameters["properties"] and "edit_area" in text
    assert "run_python" in text  # never edit photos pixel by pixel with code


def _write(app, name):
    path = app.state.library.folder.parent / name
    path.write_bytes(png())
    return path


@pytest.mark.anyio
@pytest.mark.parametrize(
    "arguments, message",
    [
        ({"prompt": "x", "reference_image": 999}, "does not exist"),
        ({"prompt": "x", "reference_image": "logo"}, "library id"),
        ({"prompt": "x", "edit_area": [0, 0, 1, 1]}, "needs a reference_image"),
        ({"prompt": "x", "strength": 3}, "strength"),
        ({"prompt": "   "}, "describe the image"),
    ],
)
async def test_invalid_requests(app, arguments, message):
    with pytest.raises(ToolError, match=message):
        await TOOLS["generate_image"].run(arguments, context(app, FakeEngine()))


@pytest.mark.anyio
async def test_reference_must_be_an_image(app, client):
    item = client.post("/api/library", params={"name": "a.md"}, content=b"# x", headers={"Content-Type": "application/octet-stream"}).json()["item"]
    with pytest.raises(ToolError, match="not an image"):
        await TOOLS["generate_image"].run({"prompt": "x", "reference_image": item["id"]}, context(app, FakeEngine()))


@pytest.mark.anyio
async def test_edit_area_is_validated(app):
    ref = app.state.library.add_generated(_write(app, "r2.png"), "r2.png", {"tool": "test"})
    for bad in ([0.5, 0.5, 0.2, 0.9], [0, 0, 1], "top half"):
        with pytest.raises(ToolError, match="edit_area"):
            await TOOLS["generate_image"].run({"prompt": "x", "reference_image": ref["id"], "edit_area": bad}, context(app, FakeEngine()))


def test_generated_image_reaches_the_chat(client, provider, app):
    app.state.images = FakeEngine()
    provider.script = [
        {"tool_calls": [ToolCall("c1", "generate_image", {"prompt": "a lighthouse at dawn"})]},
        {"chunks": ["Here it is."]},
    ]
    cid = client.post("/api/conversations").json()["id"]
    events = read_events(client.post(f"/api/conversations/{cid}/messages", json={"content": "make a lighthouse"}))
    assert "generate_image" in events[0]["tools"]
    result = next(e for e in events if e["type"] == "tool_result")
    assert result["status"] == "ok"
    assert result["message"]["attachments"][0]["kind"] == "image"
    entry = app.state.store.list_audit()[0]
    assert (entry["tool"], entry["decision"], entry["status"]) == ("generate_image", "allowed", "ok")


# --- the real engine, on this computer's GPU (opt-in: LOGOS_TEST_GPU=1) --------------------------


@pytest.mark.anyio
@pytest.mark.skipif(os.environ.get("LOGOS_TEST_GPU") != "1", reason="set LOGOS_TEST_GPU=1 to run the real image model")
async def test_real_engine_text_reference_and_edit():
    from pathlib import Path

    engine = ImageEngine(Path("data/models"), idle_unload_s=0)
    if not engine.installed:
        pytest.skip("image model not installed")
    first = await engine.generate(ImageRequest("a red apple on a wooden table, studio light", quality="draft", seed=3))
    assert first.image.size == (1024, 1024)
    assert first.meta["model"] == engine.model_name  # Z-Image Turbo creates
    assert noise_score(np.asarray(first.image)) < 15
    reference = Path("data/workspace/test-reference.png")
    first.image.save(reference)
    variant = await engine.generate(ImageRequest("a green apple on a wooden table", reference=reference, strength=0.5, quality="draft", seed=3))
    assert variant.meta["mode"] == "from reference"
    edited = await engine.generate(
        ImageRequest("a small blue flower", reference=reference, edit_area=(0.0, 0.0, 0.4, 0.4), quality="draft", seed=3)
    )
    assert edited.meta["mode"] == "edit"
    assert edited.meta["model"] == engine.edit_model  # Juggernaut edits regions
    assert noise_score(np.asarray(edited.image)) < 15
    # Only the edit area changes: the rest of the picture is the original, pixel for pixel.
    before, after = np.asarray(first.image).astype(float), np.asarray(edited.image).astype(float)
    assert np.abs(before[:400, :400] - after[:400, :400]).mean() > 5
    assert np.abs(before[700:, 700:] - after[700:, 700:]).mean() < 0.5
    edited.image.save("data/workspace/test-edit.png")
    reference.unlink()
