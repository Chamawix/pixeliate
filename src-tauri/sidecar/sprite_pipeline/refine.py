"""Stage 3c: pixelation refinements (Phase 1 upgrade, 2026-08-31).

Inspired by (NOT depending on) two MIT projects:
  - spritefusion-pixel-snapper: gradient-profile grid snapping
  - PixelRefiner: Oklab quantization, weighted (AA-removal) voting

All features are flag-gated; PipelineConfig defaults keep exact V8
behavior. Everything is pure numpy/cv2/sklearn - no new dependencies.

Sub-modules:
  oklab        - sRGB <-> Oklab conversion, distance in perceptual space
  grid_refine  - elastic grid cut refinement (moves cuts onto gradient
                 ridges before cell voting; bounded +/-window px)
  weighted_vote- alpha*gradient-weighted color vote per cell
  outline      - 4-way/8-way outline pass on the indexed grid
  holes        - interior hole filling, border noise strip
"""
from .oklab import rgb_to_oklab, oklab_to_rgb, oklab_dist_sq, palette_oklab
from .grid_refine import refine_grid, column_profiles
from .weighted_vote import weighted_mode_downscale
from .outline import add_outline
from .holes import fill_holes, strip_border_noise

__all__ = [
    "rgb_to_oklab", "oklab_to_rgb", "oklab_dist_sq", "palette_oklab",
    "refine_grid", "column_profiles",
    "weighted_mode_downscale",
    "add_outline",
    "fill_holes", "strip_border_noise",
]
