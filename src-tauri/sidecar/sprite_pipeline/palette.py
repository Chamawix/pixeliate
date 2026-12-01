"""Stage 3a: color palette extraction (KMeans over subject pixels).

V8 recipe: KMeans(n_clusters=16, n_init=4) fitted on subject pixels
(stride 7), centers sorted by luminance (sum of channels) so palettes
are deterministic and comparable between runs.
"""
import numpy as np
from sklearn.cluster import KMeans


def extract_palette(rgb: np.ndarray, alpha: np.ndarray, cfg) -> np.ndarray:
    """Build a palette from the subject pixels.

    Args:
        rgb: (H, W, 3) uint8 concept image.
        alpha: (H, W) bool subject mask.
        cfg: PipelineConfig with palette_colors.

    Returns:
        (palette_colors, 3) int array of RGB centers, sorted by
        luminance (dark -> bright). Empty array if too few pixels.
    """
    px = rgb[alpha]
    if len(px) < cfg.min_core_pixels:
        return np.empty((0, 3), dtype=int)
    km = KMeans(n_clusters=cfg.palette_colors, n_init=4, random_state=0)
    km.fit(px[::7].astype(np.float64))
    return _sort_by_luminance(km.cluster_centers_.astype(int))


def _sort_by_luminance(cols: np.ndarray) -> np.ndarray:
    """Order palette entries dark -> bright (deterministic)."""
    return cols[np.argsort(cols.sum(axis=1))]
