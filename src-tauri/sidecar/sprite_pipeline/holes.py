"""Hole filling + border noise stripping (PixelRefiner ideas).

fill_holes:   interior transparent pockets -> filled with the mode of
              the surrounding ring (e.g. inside of a donut).
strip_border: single-cell noise touching the grid border, when the
              subject is otherwise interior (background speckle).
"""
import numpy as np
import cv2


def fill_holes(grid: np.ndarray, max_area: int = 8) -> np.ndarray:
    """Fill transparent pockets up to max_area cells with nearest color.

    Flood from the border: transparent NOT reachable from outside is an
    interior hole. Small holes get the mode color of their boundary.
    """
    m = (grid < 0).astype(np.uint8)
    if m.max() == 0:
        return grid
    # flood fill from border
    ff_mask = np.zeros((m.shape[0] + 2, m.shape[1] + 2), np.uint8)
    border_seed = None
    for y in range(m.shape[0]):
        for x in (0, m.shape[1] - 1):
            if m[y, x]:
                border_seed = (y, x)
                break
        if border_seed:
            break
    if border_seed is None:
        for x in range(m.shape[1]):
            if m[0, x]:
                border_seed = (0, x)
                break
    if border_seed is None and m[0].any():
        border_seed = (0, int(np.argmax(m[0])))
    if border_seed is None:
        return grid  # no exterior transparency at all
    _flood, exterior_mask, _inv, _rect = cv2.floodFill(
        m.copy(), ff_mask, border_seed[::-1], 1)
    holes = (m == 1) & (exterior_mask[: m.shape[0], : m.shape[1]] == 0)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(holes.astype(np.uint8), 4)
    out = grid.copy()
    for i in range(1, n):
        if stats[i, cv2.CC_STAT_AREA] > max_area:
            continue
        hole = labels == i
        dil = cv2.dilate(hole.astype(np.uint8), np.ones((3, 3), np.uint8))
        ring = (dil > 0) & (grid >= 0)
        if not ring.any():
            continue
        vals = grid[ring]
        mode = np.bincount(vals[vals >= 0]).argmax()
        out[hole] = mode
    return out


def strip_border_noise(grid: np.ndarray, max_area: int = 3) -> np.ndarray:
    """Drop tiny opaque specks attached to the grid border."""
    m = (grid >= 0).astype(np.uint8)
    border = np.zeros_like(m)
    border[0, :] = border[-1, :] = border[:, 0] = border[:, -1] = 1
    touching = m & border
    if not touching.any():
        return grid
    n, labels, stats, _ = cv2.connectedComponentsWithStats(m, 8)
    out = grid.copy()
    for i in range(1, n):
        comp = labels == i
        if (comp & touching).any() and stats[i, cv2.CC_STAT_AREA] <= max_area:
            out[comp] = -1
    return out


def prune_grid_palette(grid: np.ndarray, pal: np.ndarray,
                       min_frac: float = 0.02) -> tuple[np.ndarray, np.ndarray]:
    """Remap palette colors whose grid coverage is below min_frac.

    The mottle critics flag is many small same-color patches from
    16-color voting; regions this small are gradient residue, not
    shading. Colors covering < min_frac of opaque cells are remapped
    to their nearest surviving color (RGB distance) and dropped from
    the palette. Returns (new_grid, new_pal).
    """
    from .oklab import rgb_to_oklab

    op = grid[grid >= 0]
    if len(op) == 0:
        return grid, pal
    counts = np.bincount(op, minlength=len(pal))
    frac = counts / len(op)
    keep = frac >= min_frac
    if keep.sum() < 2 or keep.all():
        return grid, pal
    remap = np.full(len(pal), -1, dtype=np.int32)
    kept_idx = np.where(keep)[0]
    lab_all = rgb_to_oklab(pal)
    for i in range(len(pal)):
        if keep[i]:
            remap[i] = int(np.where(kept_idx == i)[0][0])
        else:
            d = ((lab_all[kept_idx] - lab_all[i]) ** 2).sum(-1)
            remap[i] = int(np.argmin(d))  # position in kept_idx, not orig index
    new_grid = np.where(grid >= 0, remap[np.clip(grid, 0, None)], -1)
    new_pal = pal[kept_idx]
    return new_grid.astype(np.int32), new_pal


def despeckle(grid: np.ndarray, passes: int = 1) -> np.ndarray:
    """Isolated minority pixels -> local majority (4-neighborhood).

    A pixel whose color appears 0 times among its 4 opaque neighbors,
    while some other color appears >= 2 times, is an orphan of voting
    noise: flip it to the majority. Interior mottle + wingtip dust both
    die here without touching deliberate 1px details (those have at
    least one same-color neighbor or no 2+ majority against them).
    """
    out = grid.copy()
    H, W = grid.shape
    for _ in range(passes):
        g = out.copy()
        for y in range(H):
            for x in range(W):
                v = g[y, x]
                if v < 0:
                    continue
                nb = []
                for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    yy, xx = y + dy, x + dx
                    if 0 <= yy < H and 0 <= xx < W and g[yy, xx] >= 0:
                        nb.append(g[yy, xx])
                if not nb:
                    continue
                counts = np.bincount(nb)
                same = counts[v] if v < len(counts) else 0
                if same == 0 and counts.max() >= 2:
                    out[y, x] = int(counts.argmax())
        # changes only where a strict majority exists
    return out
