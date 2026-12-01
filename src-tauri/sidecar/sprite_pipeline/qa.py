"""QA metrics for sprite validation (same formulas as the V8 run log).

These are the numbers we printed in the v8 roster run:
  cov      — fraction of the 64x64 grid covered by the sprite
  comps    — connected components in the final alpha (1 = healthy sprite)
  flat4    — % of subject pixels whose 4 neighbors share their color
             (measures "pixel art flatness"; higher = crisper)
  near_white — pixels with luminance > 225 (bg leftovers; lower = better)
"""
import numpy as np
import cv2


def sprite_metrics(grid: np.ndarray, sprite_rgba: np.ndarray) -> dict:
    """Compute QA metrics on the final sprite.

    Args:
        grid: (S, S) int32 index grid (-1 = transparent).
        sprite_rgba: (S, S, 4) uint8 RGBA sprite.
    """
    m = grid >= 0
    sa = sprite_rgba[:, :, 3] > 0
    comps = int(cv2.connectedComponentsWithStats(sa.astype(np.uint8), 8)[0] - 1)
    flat = tot = 0
    arr = sprite_rgba
    S = grid.shape[0]
    for y in range(1, S - 1):
        for x in range(1, S - 1):
            if sa[y, x]:
                tot += 1
                c = tuple(arr[y, x, :3])
                if all(tuple(arr[y + dy, x + dx, :3]) == c
                       for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0))):
                    flat += 1
    lum = arr[:, :, :3].mean(axis=2)
    near_white = int((sa & (lum > 225)).sum())
    return {
        "coverage": round(float(m.mean()), 4),
        "components": comps,
        "flat4": round(flat / max(tot, 1), 4),
        "near_white": near_white,
    }


def verdict(metrics: dict, cfg) -> str:
    """ok | retry (coverage outside healthy band) — drives seed retry."""
    cov = metrics["coverage"]
    if cov > cfg.coverage_too_high:
        return "retry"      # generation filled the frame (water_blob s137 case)
    if cov < cfg.coverage_too_low:
        return "retry"      # mask collapse
    return "ok"
