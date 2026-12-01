"""Outline pass (PixelRefiner idea): 4-way or 8-way outline on indexed grid.

LPC-style sprites read best with a dark outline. Works on the indexed
grid so palette stays exact. Pure numpy/cv2.
"""
import numpy as np
import cv2


def add_outline(grid: np.ndarray, pal: np.ndarray, color_idx: int = None,
                mode: str = "8way", opaque_threshold: float = 0.5):
    """Add an outline around opaque cells.

    Args:
        grid: (S, S) int32 index grid, -1 transparent.
        pal: (K, 3) palette (only len used).
        color_idx: palette index for the outline. None = darkest entry
            (palettes are luminance-sorted, so 0).
        mode: "8way" (rounded) or "4way" (sharp).

    Returns:
        new grid with outline applied.
    """
    if color_idx is None:
        color_idx = 0  # luminance-sorted palettes: darkest
    m = (grid >= 0).astype(np.uint8)
    if mode == "8way":
        k = np.ones((3, 3), np.uint8)
    else:
        k = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
    dil = cv2.dilate(m, k)
    ring = (dil > 0) & (m == 0)
    out = grid.copy()
    out[ring] = color_idx
    return out
