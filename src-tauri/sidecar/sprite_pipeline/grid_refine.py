"""Elastic grid refinement (inspired by spritefusion-pixel-snapper's walker).

Unlike the original (which must DETECT an unknown grid), our grid count
is fixed (sprite_size x sprite_size) and only cut POSITIONS move, by at
most +/- window px, onto the strongest gradient ridge. One pass, per
axis, no cross-axis stabilization needed.

Pipeline position: after palette snap, before cell voting. The 512x512
concept is rarely grid-aligned; snapping cuts to feature edges means a
sword edge at x=88.5 stops bleeding into the neighbor cell's vote.
"""
import numpy as np


def column_profiles(img: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Gradient projection profiles per axis.

    Args:
        img: (H, W, 3) uint8 RGB.

    Returns:
        (prof_x[W], prof_y[H]): sum of |central-difference gradient| per
        column / row (Pixel Snapper's [-1, 0, 1] kernel).
    """
    gray = img.astype(np.float64) @ np.array([0.299, 0.587, 0.114])
    gx = np.abs(np.diff(gray, axis=1, append=gray[:, -1:])) \
        + np.abs(np.diff(gray, axis=1, prepend=gray[:, :1]))
    gy = np.abs(np.diff(gray, axis=0, append=gray[-1:, :])) \
        + np.abs(np.diff(gray, axis=0, prepend=gray[:1, :]))
    return gx.sum(axis=0), gy.sum(axis=1)


def _walk_axis(prof: np.ndarray, n_cells: int, window: int,
               min_cell: int) -> np.ndarray:
    """Move each of n_cells+1 uniform cuts onto the local gradient peak.

    Conservative: ties stay put; min cell size enforced; monotonic.
    Returns int array of length n_cells+1 (0 .. limit).
    """
    limit = len(prof)
    uniform = np.linspace(0, limit, n_cells + 1)
    cuts = [0]
    for i in range(1, n_cells):
        c = int(round(uniform[i]))
        lo = max(c - window, cuts[-1] + min_cell)
        hi = min(c + window, limit - min_cell * (n_cells - i))
        if hi <= lo:
            cuts.append(c)
            continue
        seg = prof[lo:hi + 1]
        best = lo + int(np.argmax(seg))
        # tie-break toward the uniform position (stay-put bias)
        if prof[best] == prof[c] if lo <= c <= hi else False:
            best = c
        cuts.append(max(best, cuts[-1] + min_cell))
    cuts.append(limit)
    return np.array(cuts, dtype=np.int32)


def refine_grid(img: np.ndarray, sprite_size: int, window: int = 2,
                min_cell: int = 5) -> tuple[np.ndarray, np.ndarray]:
    """Refine cut positions on both axes.

    Args:
        img: (H, W, 3) uint8 concept (512x512).
        sprite_size: target grid dimension (64).
        window: max cut displacement in px (+/-).
        min_cell: minimum cell width/height in px (never collapse).

    Returns:
        (col_cuts, row_cuts): int32 arrays len sprite_size+1.
    """
    prof_x, prof_y = column_profiles(img)
    cols = _walk_axis(prof_x, sprite_size, window, min_cell)
    rows = _walk_axis(prof_y, sprite_size, window, min_cell)
    return cols, rows
