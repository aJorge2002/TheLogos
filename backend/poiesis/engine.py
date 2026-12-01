"""The image engine: local image generation with OpenVINO GenAI on this computer's GPU.

One model is loaded at a time, shared by three pipelines (text-to-image, image-to-image and
inpainting), and unloaded after a period of idleness so chat models get the memory back.
The pipelines are built *from the inpainting pipeline*: building inpainting from a shared
image-to-image pipeline crashes OpenVINO GenAI 2026.5 natively (access violation), found by testing.
Generations run one at a time in a worker thread and can be stopped between steps.

Two problems found by measuring on the owner's hardware are handled here:

- Some SDXL conversions ship ``timestep_spacing: trailing``; with OpenVINO GenAI 2026.5 that
  produced pure noise at certain step counts (12, 18, 22, 30, 35, 36…). ``ensure_scheduler_fix``
  switches it to ``leading`` (SDXL's standard), keeping the original config beside it.
- As a safety net every result is checked for noise and regenerated once with one more step.
"""

from __future__ import annotations

import json
import logging
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import anyio
import numpy as np

log = logging.getLogger("logos.images")

DEFAULT_MODEL = "juggernaut-xl-v9-int8-ov"
NOISE_THRESHOLD = 15.0  # mean neighbouring-pixel difference: photos ≈ 1, failed runs ≈ 17

SIZES: dict[str, tuple[int, int]] = {
    "square": (1024, 1024),
    "portrait": (832, 1216),
    "landscape": (1216, 832),
    "story": (768, 1344),
    "banner": (1344, 768),
}
QUALITY_STEPS = {"draft": 15, "standard": 25, "high": 35}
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
    ) -> None:
        self.models_dir = Path(models_dir)
        self.model_name = model_name
        self.device = device
        self.idle_unload_s = idle_unload_s
        self._pipes: dict[str, Any] | None = None
        self._thread_lock = threading.Lock()  # one generation at a time, even after a Stop
        self._lock = anyio.Lock()
        self._unload_timer: threading.Timer | None = None
        self._generating = False
        self.last: dict[str, Any] | None = None

    @property
    def model_dir(self) -> Path:
        return self.models_dir / self.model_name

    @property
    def installed(self) -> bool:
        return (self.model_dir / "model_index.json").is_file()

    def status(self) -> dict[str, Any]:
        return {
            "installed": self.installed,
            "model": self.model_name,
            "device": self.device,
            "loaded": self._pipes is not None,
            "generating": self._generating,
            "last": self.last,
            "sizes": {name: f"{w}×{h}" for name, (w, h) in SIZES.items()},
        }

    # --- loading ------------------------------------------------------------------------

    def _load(self) -> dict[str, Any]:
        if self._pipes is not None:
            return self._pipes
        if not self.installed:
            raise ImageEngineError(f"The image model '{self.model_name}' is not installed in {self.models_dir}")
        import openvino_genai as ov_genai

        ensure_scheduler_fix(self.model_dir)
        started = time.monotonic()
        cache = self.models_dir / ".cache"
        cache.mkdir(parents=True, exist_ok=True)
        inpainting = ov_genai.InpaintingPipeline(str(self.model_dir), self.device, CACHE_DIR=str(cache))
        self._pipes = {
            "inpainting": inpainting,
            "text2image": ov_genai.Text2ImagePipeline(inpainting),
            "image2image": ov_genai.Image2ImagePipeline(inpainting),
        }
        log.info("Image model %s loaded on %s in %.1fs", self.model_name, self.device, time.monotonic() - started)
        return self._pipes

    def unload(self) -> None:
        with self._thread_lock:
            self._pipes = None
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

        width, height = SIZES[request.size]
        steps = QUALITY_STEPS[request.quality]
        seed = request.seed if request.seed is not None else secrets.randbelow(2**31)

        def callback(step: int, num_steps: int, latent: Any) -> bool:
            return stop.is_set()  # True asks the pipeline to stop

        with self._thread_lock:
            pipes = self._load()
            common = dict(
                negative_prompt=request.negative_prompt,
                num_inference_steps=steps,
                guidance_scale=request.guidance,
                rng_seed=seed,
                callback=callback,
            )
            mode = "text-to-image"
            started = time.monotonic()
            for attempt in (1, 2):
                if request.reference is not None:
                    with Image.open(request.reference) as reference:
                        base = _fit(reference, width, height)
                    if request.edit_area is not None:
                        mode = "edit"
                        mask = _mask(width, height, request.edit_area)
                        output = pipes["inpainting"].generate(
                            request.prompt, _tensor(base), _tensor(mask),
                            width=width, height=height, strength=max(request.strength, 0.75), **common,
                        )
                    else:
                        mode = "from reference"
                        output = pipes["image2image"].generate(
                            request.prompt, _tensor(base), strength=request.strength, **common
                        )
                else:
                    output = pipes["text2image"].generate(request.prompt, width=width, height=height, **common)
                if stop.is_set():
                    raise GenerationStopped("The image was stopped before it finished")
                pixels = output.data[0]
                if mode == "edit":
                    # A general model re-renders the whole picture; keep the original outside the
                    # edited area, blended through the soft-edged mask.
                    weight = np.asarray(mask.convert("L"), dtype=np.float32)[..., None] / 255.0
                    pixels = (np.asarray(base, dtype=np.float32) * (1 - weight) + pixels.astype(np.float32) * weight).astype(np.uint8)
                score = noise_score(pixels)
                if score < NOISE_THRESHOLD:
                    break
                log.warning("Generated image looks like noise (score %.1f); retrying with %d steps", score, steps + 1)
                if attempt == 2:
                    raise ImageEngineError("The image engine produced noise twice; try a different quality or size")
                steps += 1
                common["num_inference_steps"] = steps
            elapsed = round(time.monotonic() - started, 1)

        self.last = {"seconds": elapsed, "size": f"{width}×{height}", "steps": steps}
        meta = {
            "tool": "generate_image",
            "mode": mode,
            "prompt": request.prompt,
            "negative_prompt": request.negative_prompt,
            "size": f"{width}×{height}",
            "quality": request.quality,
            "steps": steps,
            "seed": seed,
            "model": self.model_name,
            "seconds": elapsed,
        }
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
