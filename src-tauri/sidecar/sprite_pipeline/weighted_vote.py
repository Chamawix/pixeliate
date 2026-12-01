"""Weighted cell voting (PixelRefiner's AA-removal idea, block domain).

V8 mode vote: every opaque pixel in the cell weighs 1.
Weighted vote: w = alpha_confidence * (1 + lambda * local_gradient).

Edge pixels then decide their cell's color, so a feature boundary
running through a cell dominates the vote instead of being averaged
away. Opacity rule (mean alpha > 0.5) is unchanged.
"""
import numpy as np
import cv2

from .oklab import rgb_to_oklab


def weighted_mode_downscale(rgb_f: np.ndarray, alpha: np.ndarray,
                            pal: np.ndarray, cfg,
                            cols: np.ndarray = None,
                            rows: np.ndarray = None) -> np.ndarray:
    """Downscale with alpha*gradient weighted voting, optional refined cuts.

    Args:
        rgb_f: (H, W, 3) float concept.
        alpha: (H, W) bool subject mask.
        pal: (K, 3) palette.
        cfg: PipelineConfig (sprite_size, cell, min_component_px,
             vote_edge_lambda).
        cols/rows: optional refined cut arrays (from refine_grid). None =
            uniform grid (V8 geometry).

    Returns:
        (S, S) int32 grid; -1 = transparent.
    """
    from .downscale import snap_to_palette, _drop_dust

    lam = getattr(cfg, "vote_edge_lambda", 0.5)
    S = cfg.sprite_size
    if cols is None or rows is None:
        F = cfg.cell
        cols = np.arange(0, rgb_f.shape[1] + 1, F, dtype=np.int32)
        rows = np.arange(0, rgb_f.shape[0] + 1, F, dtype=np.int32)

    src = rgb_f
    pre = getattr(cfg, "vote_pre_median", 0)
    if pre > 0:
        # kill gradient speckle at source before edge weighting
        src = cv2.medianBlur(src.astype(np.float32), pre).astype(np.float64) \
            if pre % 2 == 1 else src
    snap = snap_to_palette(src, pal)

    gray = (src @ np.array([0.299, 0.587, 0.114])).astype(np.float32)
    g = cv2.Laplacian(gray, cv2.CV_32F, ksize=1)
    gmag = np.abs(g)
    gmax = gmag.max() if gmag.size else 1.0
    gnorm = gmag / (gmax + 1e-9)

    a_f = alpha.astype(np.float64)
    w = a_f * (1.0 + lam * gnorm)
    w = np.where(alpha, w, 0.0)

    grid = np.full((S, S), -1, dtype=np.int32)
    for y in range(S):
        y0, y1 = rows[y], rows[y + 1]
        for x in range(S):
            x0, x1 = cols[x], cols[x + 1]
            if x1 <= x0 or y1 <= y0:
                continue
            cell_a = alpha[y0:y1, x0:x1]
            if cell_a.mean() <= 0.5:
                continue
            cell_w = w[y0:y1, x0:x1]
            cell_i = snap[y0:y1, x0:x1]
            votes = np.bincount(
                cell_i[cell_a].ravel(),
                weights=cell_w[cell_a].ravel(),
                minlength=len(pal),
            )
            grid[y, x] = int(votes.argmax())
    return _drop_dust(grid, cfg.min_component_px)
