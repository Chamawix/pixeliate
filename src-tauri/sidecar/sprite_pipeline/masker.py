"""Stage 2: subject masking — the validated V8 algorithm.

BiRefNet-portrait (via rembg ONNX) produces a soft alpha map. The V8
recovery keeps components that BiRefNet would otherwise drop (dragon
wings on light bg, thin limbs):

  strong = alpha > 110              (certain subject)
  weak   = 25 < alpha <= 110        (uncertain — wings, edges)
  keep a component iff:
    (a) it contains ANY strong pixel, OR
    (b) it is large (> recovery_area) AND its mean color is within
        recovery_color_dist of the subject core palette (KMeans-8)

Rule (b) is what rescued the fire_dragon's second wing in v7→v8
(maskparts=2, wing region 0/48 -> 63%+ cell fill). The white halo
fails the color test, a cream/orange wing passes it.

OtsuMasker is the CPU-only fallback when rembg/onnxruntime are missing
(pure luminance threshold — weaker, but the app still works).
"""
from __future__ import annotations

import numpy as np
import cv2

from .config import PipelineConfig


class MaskResult:
    __slots__ = ("mask", "parts", "color_recovered_px", "model")

    def __init__(self, mask: np.ndarray, parts: int, color_recovered_px: int, model: str):
        self.mask = mask                # (H, W) bool
        self.parts = parts              # components kept
        self.color_recovered_px = color_recovered_px
        self.model = model


class BiRefNetMasker:
    """rembg birefnet-portrait session with V8 component recovery."""

    def __init__(self, cfg: PipelineConfig, session=None):
        self.cfg = cfg
        self._session = session

    @property
    def session(self):
        if self._session is None:
            from rembg import new_session
            # CRITICAL: force CPU for the ONNX session. rembg auto-selects
            # CUDAExecutionProvider when available, but BiRefNet-portrait
            # (~1GB) + SD1.5 fp32 (~4GB) exceeds 6GB VRAM — the ONNX
            # inference then deadlocks after diffusion (torch's caching
            # allocator holds its peak). CPU inference takes ~10-30s and
            # never competes for VRAM.
            self._session = new_session(
                self.cfg.mask_model, providers=["CPUExecutionProvider"])
        return self._session

    def mask(self, rgb: np.ndarray) -> MaskResult:
        from rembg import remove
        from PIL import Image as PILImage

        cfg = self.cfg
        soft = np.array(remove(PILImage.fromarray(rgb), session=self.session,
                               alpha_matting=False))[:, :, 3]
        strong = soft > cfg.strong_alpha
        weak = (soft > cfg.weak_alpha) & ~strong

        core_px = rgb[strong].astype(np.float64)
        centers = None
        if len(core_px) > 500:
            from sklearn.cluster import KMeans
            km = KMeans(n_clusters=cfg.palette_clusters_core, n_init=3,
                        random_state=0).fit(core_px[::13])
            centers = km.cluster_centers_

        n, labels = cv2.connectedComponents((strong | weak).astype(np.uint8), 8)
        keep = np.zeros_like(strong)
        parts, color_saved = 0, 0
        for i in range(1, n):
            comp = labels == i
            if comp[strong].any():
                keep[comp] = True
                parts += 1
                continue
            area = comp.sum()
            if area > cfg.recovery_area and centers is not None:
                mean_col = rgb[comp].mean(axis=0)
                dmin = np.sqrt(((centers - mean_col) ** 2).sum(axis=1)).min()
                if dmin < cfg.recovery_color_dist:
                    keep[comp] = True
                    parts += 1
                    color_saved += int(area)

        filled = cv2.morphologyEx(keep.astype(np.uint8),
                                  cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        cnts, _ = cv2.findContours(filled, cv2.RETR_EXTERNAL,
                                   cv2.CHAIN_APPROX_SIMPLE)
        out = np.zeros_like(filled)
        cv2.drawContours(out, cnts, -1, 1, -1)
        return MaskResult(out > 0, parts, color_saved, self.cfg.mask_model)


class OtsuMasker:
    """Luminance threshold fallback (no rembg). No wing recovery.

    Weaker than BiRefNet (killed the knight: silver armor ~= white bg)
    but keeps the app functional when onnxruntime is unavailable.
    """

    def __init__(self, cfg: PipelineConfig, session=None):
        self.cfg = cfg
        self.name = "otsu"

    def mask(self, rgb: np.ndarray) -> MaskResult:
        lum = rgb.max(axis=2).astype(np.uint8)
        t, _ = cv2.threshold(lum, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        subject = lum > max(t - 20, 80)
        m = subject.astype(np.uint8)
        n, labels, stats, _ = cv2.connectedComponentsWithStats(m, 8)
        clean = np.zeros_like(subject)
        if n > 1:
            sizes = stats[1:, cv2.CC_STAT_AREA]
            biggest = np.argsort(sizes)[-4:] + 1
            for i in biggest:
                if stats[i, cv2.CC_STAT_AREA] >= 30:
                    clean[labels == i] = True
        else:
            clean = subject.copy()
        closed = cv2.morphologyEx(clean.astype(np.uint8),
                                  cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        return MaskResult(closed > 0, int(clean.sum() > 0), 0, "otsu")


def get_masker(cfg: PipelineConfig, prefer: str | None = None,
               session=None) -> "BiRefNetMasker | OtsuMasker":
    """Pick the best available masker.

    prefer: "birefnet" (default) or "otsu". Falls back to Otsu when
    rembg / onnxruntime are not importable.
    """
    name = prefer or cfg.mask_model
    if name != "otsu":
        try:
            import onnxruntime  # noqa: F401
            import rembg  # noqa: F401
            return BiRefNetMasker(cfg, session=session)
        except ImportError:
            pass
    return OtsuMasker(cfg)
