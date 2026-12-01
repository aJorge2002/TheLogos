"""The image engine: local image generation with OpenVINO GenAI on this computer's GPU.

Two models, chosen by measuring on the owner's laptop (Core Ultra 7 258V, Arc 140V, 32 GB):

- **Creating** (new images, variations of a reference): Z-Image Turbo, 8-bit - the most
  photorealistic model that runs here, ~39 s per 1024 px image. OpenVINO GenAI cannot inpaint
  with it, and cannot build its text-to-image pipeline from a shared one, so a single
  image-to-image pipeline does both jobs: image-to-image from pure noise (strength 1) is
  text-to-image, verified pixel for pixel.
- **Editing a region** (remove/replace part of a picture): Juggernaut-XL (SDXL), whose
  pipelines are built *from its inpainting pipeline*: building inpainting from a shared
  image-to-image pipeline crashes OpenVINO GenAI 2026.5 natively (access violation).

Only one model is held in memory at a time (switching lets the other go), unloaded after a
period of idleness so chat models get the memory back. Without the creation model, the edit
model does everything. Generations run one at a time in a worker thread and can be stopped
between steps.

Two problems found by measuring on the owner's hardware are handled here:

- Some SDXL conversions ship ``timestep_spacing: trailing``; with OpenVINO GenAI 2026.5 that
  produced pure noise at certain step counts (12, 18, 22, 30, 35, 36…). ``ensure_scheduler_fix``
  switches it to ``leading`` (SDXL's standard), keeping the original config beside it.
- As a safety net every result is checked for noise and regenerated once with one more step.
"""

from __future__ import annotations

import gc
import json
import logging
import math
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import anyio
import numpy as np

log = logging.getLogger("logos.images")

DEFAULT_MODEL = "z-image-turbo-int8-ov"  # creates images and variations
DEFAULT_EDIT_MODEL = "juggernaut-xl-v9-int8-ov"  # edits regions (inpainting)
NOISE_THRESHOLD = 15.0  # mean neighbouring-pixel difference: photos ≈ 1, failed runs ≈ 17

SIZES: dict[str, tuple[int, int]] = {
    "square": (1024, 1024),
    "portrait": (832, 1216),
    "landscape": (1216, 832),
    "story": (768, 1344),
    "banner": (1344, 768),
}
QUALITY_STEPS = {"draft": 15, "standard": 25, "high": 35}  # SDXL; other models: see FAMILIES


@dataclass(frozen=True)
class Family:
    """How to drive one kind of model, measured on this laptop."""

    name: str
    steps: dict[str, int]
    guidance: float
    negative_prompt: bool  # distilled models without guidance ignore negative prompts
    inpainting: bool  # OpenVINO GenAI can edit regions with it
    high_scale: float = 1.0  # "high" quality: this many times the width and height (more detail)


SDXL = Family("sdxl", QUALITY_STEPS, 6.0, True, True)
FAMILIES = {
    # 9 steps is the model's design point; "high" renders ~1.56x the pixels.
    "ZImagePipeline": Family("z-image", {"draft": 6, "standard": 9, "high": 9}, 0.0, False, False, 1.25),
    "Flux2KleinPipeline": Family("flux2-klein", {"draft": 4, "standard": 4, "high": 4}, 1.0, False, False, 1.25),
}


def family_of(model_dir: Path) -> Family:
    try:
        name = json.loads((model_dir / "model_index.json").read_text(encoding="utf-8")).get("_class_name", "")
    except (OSError, ValueError):
        name = ""
    return FAMILIES.get(name, SDXL)


EDIT_PIXELS = 1024 * 1024  # the edit model's working size (SDXL is trained around one megapixel)


def edit_region(
    size: tuple[int, int], box: tuple[float, float, float, float]
) -> tuple[tuple[int, int, int, int], tuple[int, int], tuple[float, float, float, float]]:
    """Where to repaint for a region edit ("inpaint only the masked area").

    Returns the cut-out (the box plus surrounding context, in the photo's own pixels), the size
    the model works at (about one megapixel, multiples of 64, the cut-out's shape), and the box
    inside the cut-out as fractions. A small box is enlarged, so it gets more detail; the rest of
    the photo never goes through the model at all.
    """
    width, height = size
    x0, y0, x1, y1 = box[0] * width, box[1] * height, box[2] * width, box[3] * height
    context = max(0.5 * max(x1 - x0, y1 - y0), 0.08 * min(width, height))  # so it matches its surroundings
    left, top = max(0, int(x0 - context)), max(0, int(y0 - context))
    right, bottom = min(width, math.ceil(x1 + context)), min(height, math.ceil(y1 + context))
    crop_w, crop_h = right - left, bottom - top
    scale = min(math.sqrt(EDIT_PIXELS / (crop_w * crop_h)), 4.0)
    work = (max(256, int(crop_w * scale) // 64 * 64), max(256, int(crop_h * scale) // 64 * 64))
    inner = ((x0 - left) / crop_w, (y0 - top) / crop_h, (x1 - left) / crop_w, (y1 - top) / crop_h)
    return (left, top, right, bottom), work, inner


def _scaled(width: int, height: int, scale: float) -> tuple[int, int]:
    return max(64, round(width * scale / 64) * 64), max(64, round(height * scale / 64) * 64)
DEFAULT_NEGATIVE = (
    "blurry, low quality, distorted, deformed, extra fingers, bad anatomy, watermark, text, letters, logo, signature"
)


class ImageEngineError(Exception):
    pass


class GenerationStopped(ImageEngineError):
    pass


@dataclass
class ImageRequest:
    prompt: str
    negative_prompt: str = DEFAULT_NEGATIVE
    size: str = "square"
    quality: str = "standard"
    seed: int | None = None
    reference: Path | None = None  # image-to-image: start from this image
    strength: float = 0.6  # how far to move away from the reference (0 = keep, 1 = ignore)
    edit_area: tuple[float, float, float, float] | None = None  # inpainting box, fractions of the image
    guidance: float = 6.0


@dataclass
class GeneratedImage:
    image: Any  # PIL.Image.Image
    meta: dict[str, Any] = field(default_factory=dict)


def ensure_scheduler_fix(model_dir: Path) -> bool:
    """Use SDXL's standard step spacing instead of 'trailing' (see module docstring)."""
    config = model_dir / "scheduler" / "scheduler_config.json"
    if not config.is_file():
        return False
    data = json.loads(config.read_text(encoding="utf-8"))
    if data.get("timestep_spacing") != "trailing":
        return False
    original = config.with_suffix(".json.original")
    if not original.exists():
        original.write_text(config.read_text(encoding="utf-8"), encoding="utf-8")
    data["timestep_spacing"] = "leading"
    config.write_text(json.dumps(data, indent=2), encoding="utf-8")
    log.info("Switched %s to 'leading' timestep spacing", model_dir.name)
    return True


def noise_score(pixels: np.ndarray) -> float:
    return float(np.abs(np.diff(pixels.astype(np.float32), axis=1)).mean())


def _fit(image: Any, width: int, height: int) -> Any:
    """Scale and centre-crop an image to exactly width × height."""
    from PIL import ImageOps

    return ImageOps.fit(image.convert("RGB"), (width, height))


def _tensor(image: Any) -> Any:
    import openvino as ov

    return ov.Tensor(np.ascontiguousarray(np.asarray(image, dtype=np.uint8)[None]))


def _mask(width: int, height: int, box: tuple[float, float, float, float]) -> Any:
    from PIL import Image, ImageDraw, ImageFilter

    x0, y0, x1, y1 = box
    mask = Image.new("RGB", (width, height), "black")
    ImageDraw.Draw(mask).rectangle([x0 * width, y0 * height, x1 * width, y1 * height], fill="white")
    return mask.filter(ImageFilter.GaussianBlur(max(8, min(width, height) // 48)))  # soft edge blends the repainted area


class ImageEngine:
    def __init__(
        self,
        models_dir: Path,
        model_name: str = DEFAULT_MODEL,
        device: str = "GPU",
        idle_unload_s: float = 600.0,
        edit_model: str = DEFAULT_EDIT_MODEL,
    ) -> None:
        self.models_dir = Path(models_dir)
        self.model_name = model_name
        self.edit_model = edit_model
        self.device = device
        self.idle_unload_s = idle_unload_s
        self._loaded: tuple[str, dict[str, Any]] | None = None  # (model name, its pipelines)
        self._thread_lock = threading.Lock()  # one generation at a time, even after a Stop
        self._lock = anyio.Lock()
        self._unload_timer: threading.Timer | None = None
        self._generating = False
        self.last: dict[str, Any] | None = None

    @property
    def model_dir(self) -> Path:
        return self.models_dir / self.model_name

    def _has(self, name: str) -> bool:
        return (self.models_dir / name / "model_index.json").is_file()

    @property
    def installed(self) -> bool:
        return self._has(self.model_name) or self._has(self.edit_model)

    def _model_for(self, edit: bool) -> str:
        if not edit:
            if self._has(self.model_name):
                return self.model_name
            if self._has(self.edit_model):
                return self.edit_model
            raise ImageEngineError(f"No image model is installed in {self.models_dir}")
        for name in (self.edit_model, self.model_name):
            if self._has(name) and family_of(self.models_dir / name).inpainting:
                return name
        raise ImageEngineError("No installed image model can edit part of a picture")

    def status(self) -> dict[str, Any]:
        return {
            "installed": self.installed,
            "model": self.model_name if self._has(self.model_name) else self.edit_model,
            "edit_model": self.edit_model,
            "device": self.device,
            "loaded": self._loaded[0] if self._loaded else None,
            "generating": self._generating,
            "last": self.last,
            "sizes": {name: f"{w}×{h}" for name, (w, h) in SIZES.items()},
        }

    # --- loading ------------------------------------------------------------------------

    def _load(self, name: str) -> dict[str, Any]:
        if self._loaded is not None and self._loaded[0] == name:
            return self._loaded[1]
        if self._loaded is not None:
            self._loaded = None  # one model in memory at a time
            gc.collect()
        import openvino_genai as ov_genai

        model_dir = self.models_dir / name
        started = time.monotonic()
        cache = self.models_dir / ".cache"
        cache.mkdir(parents=True, exist_ok=True)
        if family_of(model_dir).inpainting:
            ensure_scheduler_fix(model_dir)
            inpainting = ov_genai.InpaintingPipeline(str(model_dir), self.device, CACHE_DIR=str(cache))
            pipes = {
                "inpainting": inpainting,
                "text2image": ov_genai.Text2ImagePipeline(inpainting),
                "image2image": ov_genai.Image2ImagePipeline(inpainting),
            }
        else:
            pipes = {"image2image": ov_genai.Image2ImagePipeline(str(model_dir), self.device, CACHE_DIR=str(cache))}
        self._loaded = (name, pipes)
        log.info("Image model %s loaded on %s in %.1fs", name, self.device, time.monotonic() - started)
        return pipes

    def unload(self) -> None:
        with self._thread_lock:
            self._loaded = None
            gc.collect()
        log.info("Image model unloaded (idle)")

    def _schedule_unload(self) -> None:
        if self._unload_timer is not None:
            self._unload_timer.cancel()
        if self.idle_unload_s > 0:
            self._unload_timer = threading.Timer(self.idle_unload_s, self.unload)
            self._unload_timer.daemon = True
            self._unload_timer.start()

    # --- generation ---------------------------------------------------------------------

    def _run(self, request: ImageRequest, stop: threading.Event) -> GeneratedImage:
        from PIL import Image

        editing = request.edit_area is not None
        name = self._model_for(editing)
        family = family_of(self.models_dir / name)
        width, height = SIZES[request.size]
        if request.quality == "high" and not editing:
            width, height = _scaled(width, height, family.high_scale)
        steps = family.steps[request.quality]
        seed = request.seed if request.seed is not None else secrets.randbelow(2**31)

        def callback(step: int, num_steps: int, latent: Any) -> bool:
            return stop.is_set()  # True asks the pipeline to stop

        with self._thread_lock:
            pipes = self._load(name)
            common: dict[str, Any] = dict(
                num_inference_steps=steps,
                guidance_scale=family.guidance,
                rng_seed=seed,
                callback=callback,
            )
            if family.negative_prompt:
                common["negative_prompt"] = request.negative_prompt
            mode = "text-to-image"
            started = time.monotonic()
            if editing:
                with Image.open(request.reference) as reference:  # type: ignore[arg-type]
                    original = reference.convert("RGB")
                width, height = original.size  # an edit keeps the photo's own size
                crop, work, inner = edit_region(original.size, request.edit_area)  # type: ignore[arg-type]
                piece = original.crop(crop)
            for attempt in (1, 2):
                if editing:
                    mode = "edit"
                    output = pipes["inpainting"].generate(
                        request.prompt, _tensor(piece.resize(work, Image.LANCZOS)), _tensor(_mask(*work, inner)),
                        width=work[0], height=work[1], strength=max(request.strength, 0.75), **common,
                    )
                elif request.reference is not None:
                    with Image.open(request.reference) as reference:
                        base = _fit(reference, width, height)
                    mode = "from reference"
                    output = pipes["image2image"].generate(
                        request.prompt, _tensor(base), strength=request.strength, **common
                    )
                elif "text2image" in pipes:
                    output = pipes["text2image"].generate(request.prompt, width=width, height=height, **common)
                else:
                    # Image-to-image from pure noise is text-to-image (see module docstring).
                    blank = Image.new("RGB", (width, height), (128, 128, 128))
                    output = pipes["image2image"].generate(request.prompt, _tensor(blank), strength=1.0, **common)
                if stop.is_set():
                    raise GenerationStopped("The image was stopped before it finished")
                pixels = output.data[0]
                score = noise_score(pixels)
                if score < NOISE_THRESHOLD:
                    break
                log.warning("Generated image looks like noise (score %.1f); retrying with %d steps", score, steps + 1)
                if attempt == 2:
                    raise ImageEngineError("The image engine produced noise twice; try a different quality or size")
                steps += 1
                common["num_inference_steps"] = steps
            elapsed = round(time.monotonic() - started, 1)
            if editing:
                # Back to the photo's own pixels: the repainted cut-out is blended in through a
                # soft-edged mask, and everything outside it is the original, exactly.
                painted = Image.fromarray(np.asarray(pixels)).resize(piece.size, Image.LANCZOS)
                merged = Image.composite(painted, piece, _mask(*piece.size, inner).convert("L"))
                result = original.copy()
                result.paste(merged, crop[:2])
                pixels = np.asarray(result)

        self.last = {"seconds": elapsed, "size": f"{width}×{height}", "steps": steps, "model": name}
        meta = {
            "tool": "generate_image",
            "mode": mode,
            "prompt": request.prompt,
            "size": f"{width}×{height}",
            "quality": request.quality,
            "steps": steps,
            "seed": seed,
            "model": name,
            "seconds": elapsed,
        }
        if family.negative_prompt:
            meta["negative_prompt"] = request.negative_prompt
        if request.reference is not None:
            meta["strength"] = request.strength
        if request.edit_area is not None:
            meta["edit_area"] = list(request.edit_area)
        return GeneratedImage(Image.fromarray(np.asarray(pixels)), meta)

    async def generate(self, request: ImageRequest) -> GeneratedImage:
        if request.size not in SIZES:
            raise ImageEngineError(f"size must be one of: {', '.join(SIZES)}")
        if request.quality not in QUALITY_STEPS:
            raise ImageEngineError(f"quality must be one of: {', '.join(QUALITY_STEPS)}")
        stop = threading.Event()
        async with self._lock:
            self._generating = True
            try:
                return await anyio.to_thread.run_sync(self._run, request, stop, abandon_on_cancel=True)
            except anyio.get_cancelled_exc_class():
                stop.set()  # the worker stops at its next step; the thread lock holds the next run back
                raise
            finally:
                self._generating = False
                self._schedule_unload()
