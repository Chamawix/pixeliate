"""Stage 3b: mode-downscale — the core of crisp pixel sprites.

512x512 concept -> 64x64 grid:
  1. Every pixel is snapped to its nearest palette color (squared distance).
  2. The 8x8 cell becomes opaque iff mean alpha > 0.5.
  3. Opaque cells take the MODE palette index of their 64 pixels.
  4. Connected components < min_component_px are dropped (dust removal).

This is the "pixelating tool" the All-In-One-Pixel-Model card asks for —
it turns a loose pixel-style image into true indexed pixel art.
"""
import numpy as np
import cv2


def snap_to_palette(rgb_f: np.ndarray, pal: np.ndarray) -> np.ndarray:
    """Per-pixel nearest palette color index.

    Args:
        rgb_f: (H, W, 3) float64 image.
        pal: (K, 3) palette.

    Returns:
        (H, W) int index map.
    """
    d = ((rgb_f[:, :, None, :] - pal[None, None, :, :].astype(np.float64)) ** 2).sum(-1)
    return d.argmin(-1)


def mode_downscale(rgb_f: np.ndarray, alpha: np.ndarray, pal: np.ndarray, cfg):
    """Downscale a concept + mask + palette into an indexed sprite grid.

    Args:
        rgb_f: (H, W, 3) float64.
        alpha: (H, W) bool subject mask.
        pal: (K, 3) palette.
        cfg: PipelineConfig (sprite_size, cell, min_component_px).

    Returns:
        (sprite_size, sprite_size) int32 grid; -1 = transparent.
    """
    S, F = cfg.sprite_size, cfg.cell
    snap = snap_to_palette(rgb_f, pal)
    a_c = alpha.reshape(S, F, S, F)
    i_c = np.where(alpha, snap, -1).reshape(S, F, S, F)
    grid = np.full((S, S), -1, dtype=np.int32)
    for y in range(S):
        for x in range(S):
            if a_c[y, :, x, :].mean() > 0.5:
                vals = i_c[y, :, x, :].ravel()
                vals = vals[vals >= 0]
                if len(vals):
                    grid[y, x] = np.bincount(vals, minlength=len(pal)).argmax()
    return _drop_dust(grid, cfg.min_component_px)


def _drop_dust(grid: np.ndarray, min_px: int) -> np.ndarray:
    """Remove connected components smaller than min_px cells."""
    m = (grid >= 0).astype(np.uint8)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(m, 8)
    for i in range(1, n):
        if stats[i, cv2.CC_STAT_AREA] < min_px:
            grid[labels == i] = -1
    return grid


def grid_to_image(grid: np.ndarray, pal: np.ndarray):
    """Indexed grid -> RGBA PIL image."""
    from PIL import Image
    img = np.zeros((grid.shape[0], grid.shape[1], 4), dtype=np.uint8)
    m = grid >= 0
    img[m, :3] = pal[grid[m]].astype(np.uint8)
    img[m, 3] = 255
    return Image.fromarray(img, "RGBA")
