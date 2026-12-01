"""Sprite pipeline configuration.

Every knob of the V8 pipeline in one place. These defaults are the exact
values validated by the v8 run (outputs/v8_pixelart_birefnet):

  fire_dragon s42: 31.6% cov, 1 comp, maskparts=2 (wing recovered)
  knight      s42: 22.4% cov, 1 comp (silver armor fixed by BiRefNet)

The V8 recipe (validated 2026-08-14):
  1. All-In-One-Pixel-Model generates a 512x512 concept on plain white bg
  2. rembg birefnet-portrait (ONNX) segments subject; weak-alpha components
     are recovered via connectivity + KMeans color match
  3. KMeans-16 palette from subject pixels; per-cell mode downscale to 64x64
"""
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class PipelineConfig:
    # ── Stage 1: concept generation ─────────────────────────
    concept_size: int = 512          # SD generation resolution (square)
    steps: int = 30
    guidance: float = 7.5
    bg_style: str = "plain white background"

    # ── Stage 2: subject masking ────────────────────────────
    mask_model: str = "birefnet-portrait"   # rembg session name
    strong_alpha: int = 110          # alpha > this = certain subject
    weak_alpha: int = 25             # 25 < alpha <= strong = uncertain (wings)
    min_core_pixels: int = 500       # below this the mask is "empty"
    recovery_area: int = 600         # min area for color-rescue candidates
    recovery_color_dist: float = 60.0  # max KMeans palette distance
    palette_clusters_core: int = 8   # KMeans clusters for color rescue

    # ── Stage 3: palette + downscale ────────────────────────
    sprite_size: int = 64            # final sprite grid (64x64)
    cell: int = 8                    # 512 / 64 = 8px cells
    palette_colors: int = 16         # KMeans palette size
    min_component_px: int = 3        # drop sprite components < 3px

    # ── Phase 1 refinements (2026-08-31; defaults = exact V8) ─
    color_space: str = "rgb"         # "rgb" (V8) | "oklab"
    grid_refine_window: int = 0      # 0 = off (V8); px, e.g. 2
    grid_refine_min_cell: int = 5    # min cell size when refining
    vote_edge_lambda: float = 0.0    # 0 = V8 plain mode; e.g. 0.5
    fill_holes_max: int = 0          # 0 = off (V8); max hole area in cells
    strip_border_max: int = 0        # 0 = off (V8); max border speck area
    outline_mode: str = "off"        # "off" (V8) | "4way" | "8way"
    vote_pre_median: int = 0         # 0 = off; odd k, e.g. 5 (speckle kill)
    despeckle_passes: int = 0        # 0 = off; e.g. 1 (orphan majority flip)
    prune_min_frac: float = 0.0      # 0 = off; e.g. 0.02 palette coverage prune

    # ── Retry policy ────────────────────────────────────────
    max_attempts: int = 3            # retries when mask empty / coverage bad
    coverage_too_high: float = 0.60  # >60% coverage = generation filled frame
    coverage_too_low: float = 0.02   # <2% = mask collapse

    # ── Paths (resolved at runtime, not literals) ───────────
    u2net_home: Path = field(default_factory=lambda: Path.home() / ".u2net")

    def validate(self) -> None:
        """Raise ValueError if config is inconsistent."""
        if self.concept_size != self.sprite_size * self.cell:
            raise ValueError(
                f"concept_size ({self.concept_size}) must equal "
                f"sprite_size * cell ({self.sprite_size} * {self.cell})"
            )


# ── Prompt builders (V8 verbatim) ───────────────────────────

SUBJECT_SUFFIX = ", full body, single character, standing pose, {bg}, in pixelsprite style"

NEGATIVE_PROMPT = (
    "multiple characters, group, scenery, landscape, gradient background, "
    "white background, light background, colored background, "
    "text, watermark, blurry, deformed, cropped, border, frame"
)
