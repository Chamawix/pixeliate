"""SpritePipeline — the V8 orchestrator.

    generate_sprite(description, seed)
        │
        ├─ 1. ConceptGenerator.generate()      concept.py
        │     All-In-One-Pixel-Model @512, white bg, fp32
        │
        ├─ 2. Masker.mask()                    masker.py
        │     BiRefNet → strong/weak split → component recovery
        │
        ├─ 3. extract_palette()                palette.py
        │     KMeans-16 over subject pixels
        │
        ├─ 4. mode_downscale()                 downscale.py
        │     8x8 cells → mode index → dust removal
        │
        └─ 5. sprite_metrics()                 qa.py
              coverage verdict → retry with next seed if bad

Each stage is an injectable object (constructor arg), so any of them can
be swapped: different SD model, different segmentation network, custom
palette, alternative downscaler. The sidecar passes its already-loaded
pipeline into ConceptGenerator — no duplicate VRAM.
"""
from __future__ import annotations

import gc
import time

import numpy as np

from .config import PipelineConfig, NEGATIVE_PROMPT
from .concept import ConceptGenerator, build_prompt
from .masker import get_masker
from .palette import extract_palette
from .downscale import mode_downscale, grid_to_image
from .qa import sprite_metrics, verdict


class SpritePipeline:
    """Compose the 5 stages. All stages are swappable via kwargs."""

    def __init__(self, generator=None, masker=None, config=None):
        self.cfg = config or PipelineConfig()
        self.cfg.validate()
        self.generator = generator
        self._masker = masker          # lazy: may need rembg download
        self._masker_instance = None

    # ── Masker lazy init (may download birefnet ONNX on first use) ──
    def _get_masker(self):
        if self._masker_instance is None:
            self._masker_instance = self._masker or get_masker(self.cfg)
        return self._masker_instance

    def generate_sprite(self, description: str, seed: int = -1,
                        progress_callback=None):
        """Run the full pipeline. Retries with new seeds on bad coverage.

        Returns dict: status, sprite (PIL RGBA), grid, palette, metrics,
        seed, attempts, mask_parts, color_recovered_px.
        """
        t0 = time.time()
        prompt = build_prompt(description, self.cfg)
        attempts = 0
        last_err = None

        while attempts < self.cfg.max_attempts:
            attempts += 1
            attempt_seed = (int(seed) if attempts == 1 and seed is not None
                            and int(seed) >= 0
                            else int(np.random.randint(0, 2**31)))

            def _prog(s, t, _a=attempts):
                if progress_callback:
                    progress_callback(s, t, stage="concept", attempt=_a)

            # ── Stage 1: concept ──
            concept, used_seed = self.generator.generate(
                prompt, NEGATIVE_PROMPT, attempt_seed, self.cfg,
                progress_callback=_prog)
            rgb = np.array(concept.convert("RGB"))

            # ── Stage 2: mask ──
            try:
                mr = self._get_masker().mask(rgb)
            except RuntimeError as e:
                # rembg ONNX missing → degrade to Otsu, keep going
                last_err = f"masker error: {e}"
                from .masker import OtsuMasker
                mr = OtsuMasker(self.cfg).mask(rgb)

            if mr.mask.sum() <= self.cfg.min_core_pixels:
                last_err = f"mask empty ({mr.mask.sum()}px)"
                self._cleanup()
                continue

            # ── Stage 3: palette ──
            if getattr(self.cfg, "color_space", "rgb") == "oklab":
                from .oklab import palette_oklab
                pal = palette_oklab(rgb, mr.mask, self.cfg.palette_colors,
                                    min_px=self.cfg.min_core_pixels)
            else:
                pal = extract_palette(rgb, mr.mask, self.cfg)
            if len(pal) == 0:
                last_err = "palette empty"
                self._cleanup()
                continue

            # ── Stage 4: downscale (+ optional refinements) ──
            cols = rows = None
            if getattr(self.cfg, "grid_refine_window", 0) > 0:
                from .grid_refine import refine_grid
                cols, rows = refine_grid(rgb, self.cfg.sprite_size,
                                         window=self.cfg.grid_refine_window,
                                         min_cell=self.cfg.grid_refine_min_cell)
            lam = getattr(self.cfg, "vote_edge_lambda", 0.0)
            if lam > 0 or cols is not None:
                from .weighted_vote import weighted_mode_downscale
                grid = weighted_mode_downscale(
                    rgb.astype(np.float64), mr.mask, pal, self.cfg,
                    cols=cols, rows=rows)
            else:
                grid = mode_downscale(rgb.astype(np.float64), mr.mask, pal, self.cfg)

            # ── Stage 4b: optional post passes ──
            if getattr(self.cfg, "despeckle_passes", 0) > 0:
                from .holes import despeckle
                grid = despeckle(grid, passes=self.cfg.despeckle_passes)
            if getattr(self.cfg, "fill_holes_max", 0) > 0:
                from .holes import fill_holes
                grid = fill_holes(grid, max_area=self.cfg.fill_holes_max)
            if getattr(self.cfg, "strip_border_max", 0) > 0:
                from .holes import strip_border_noise
                grid = strip_border_noise(grid, max_area=self.cfg.strip_border_max)
            if getattr(self.cfg, "outline_mode", "off") != "off":
                from .outline import add_outline
                grid = add_outline(grid, pal, mode=self.cfg.outline_mode)

            # ── Stage : QA verdict ──
            sprite = grid_to_image(grid, pal)
            metrics = sprite_metrics(grid, np.array(sprite))
            v = verdict(metrics, self.cfg)
            self._cleanup()
            if v == "ok":
                return {
                    "status": "ok",
                    "sprite": sprite,
                    "grid": grid,
                    "palette": pal,
                    "metrics": metrics,
                    "seed": used_seed,
                    "attempts": attempts,
                    "mask_parts": mr.parts,
                    "color_recovered_px": mr.color_recovered_px,
                    "gen_time": round(time.time() - t0, 2),
                    "message": (f"Sprite {self.cfg.sprite_size}x{self.cfg.sprite_size} "
                                f"in {time.time() - t0:.1f}s "
                                f"(seed {used_seed}, attempt {attempts}, "
                                f"cov {metrics['coverage']*100:.1f}%)"),
                }
            last_err = f"coverage {metrics['coverage']*100:.1f}% out of band"

        return {
            "status": "error",
            "message": f"Pipeline failed after {attempts} attempts: {last_err}",
            "attempts": attempts,
        }

    def _cleanup(self):
        gc.collect()
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass
