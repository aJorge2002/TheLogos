"""Poiesis — making things: images now; marketing material next.

V1 scope: local image generation (text-to-image, from a reference image, editing a region)
and composing finished marketing images with exact brand text.
"""

from backend.poiesis.engine import (
    DEFAULT_MODEL,
    QUALITY_STEPS,
    SIZES,
    GeneratedImage,
    GenerationStopped,
    ImageEngine,
    ImageEngineError,
    ImageRequest,
    ensure_scheduler_fix,
    noise_score,
)

__all__ = [
    "DEFAULT_MODEL",
    "QUALITY_STEPS",
    "SIZES",
    "GeneratedImage",
    "GenerationStopped",
    "ImageEngine",
    "ImageEngineError",
    "ImageRequest",
    "ensure_scheduler_fix",
    "noise_score",
]
