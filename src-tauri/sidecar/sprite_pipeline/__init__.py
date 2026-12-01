"""Pixeliate sprite pipeline — V8 generation framework (validated 2026-08-14).

The low-VRAM character sprite pipeline:

    prompt ──> SD concept (512) ──> BiRefNet mask + recovery ──>
               KMeans-16 palette ──> mode-downscale 64x64 ──> sprite

All stages are swappable modules. Typical sidecar usage:

    from sprite_pipeline import SpritePipeline, ConceptGenerator
    pipe = SpritePipeline(generator=ConceptGenerator(engine.pipeline, engine.device))
    result = pipe.generate_sprite("cute fire dragon with spread wings")
    if result["status"] == "ok":
        pixels = list(result["sprite"].getdata())  # RGBA tuples

Standalone (CLI / validation):

    python -m sprite_pipeline.cli --model <models dir>/All-In-One-Pixel-Model
"""
from .config import PipelineConfig, NEGATIVE_PROMPT, SUBJECT_SUFFIX
from .concept import ConceptGenerator, build_prompt
from .masker import BiRefNetMasker, OtsuMasker, get_masker
from .palette import extract_palette
from .downscale import mode_downscale, grid_to_image
from .qa import sprite_metrics, verdict
from .pipeline import SpritePipeline
from .deps import missing_deps, install_deps, prefetch_birefnet

__all__ = [
    "PipelineConfig", "NEGATIVE_PROMPT", "SUBJECT_SUFFIX",
    "ConceptGenerator", "build_prompt",
    "BiRefNetMasker", "OtsuMasker", "get_masker",
    "extract_palette", "mode_downscale", "grid_to_image",
    "sprite_metrics", "verdict",
    "SpritePipeline",
    "missing_deps", "install_deps", "prefetch_birefnet",
]
