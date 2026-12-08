"""mn_v2.py : v2 paths + small shared helpers (CPU only: numpy / PIL / scipy).

    python -c "import mn_v2"   # from the skin/ folder

Everything is derived from mn.py (the v1 conventions) so that v1 and v2 stay comparable:
same world (512-px mannequin units), same camera, same rasteriser.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import numpy as np
import mn

V2 = mn.SKIN / "v2"              # out/idol_probe/skin/v2/
SPRITES = V2 / "sprites"         # the 128-px RGBA pixel sprites
SMOOTH = V2 / "smooth"           # the 512-px renders kept for the comparison sheets

VIEWS = [("S", 0), ("SE", 45), ("E", 90), ("NE", 135), ("N", 180)]
VIEW_AZ = dict(VIEWS)
SPRITE_SIZE = 128                # the pixel sprite
RENDER_SIZE = 512                # the smooth render (downsampled to 128)
PALETTE_K = 40                   # colours of the clip palette
SEED = 20241123                  # fixed seed (k-means + every random choice)


def smoothstep(t):
    """classic smoothstep, clamped on [0,1]."""
    t = np.clip(np.asarray(t, float), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def kmeans_rgb(pixels, k=PALETTE_K, seed=SEED, iters=40):
    """k-means++ in RGB with a fixed seed (no sklearn in this venv).

    pixels -> (n,3) float32 in [0,1].  -> (centres (k,3) float32, labels (n,) int32)
    """
    rng = np.random.default_rng(seed)
    x = np.ascontiguousarray(pixels, dtype=np.float32)
    n = len(x)
    if n <= k:
        pad = np.zeros((k - n, 3), np.float32)
        return np.vstack([x, pad]) if n else np.zeros((k, 3), np.float32), np.arange(n, dtype=np.int32)
    # ---- k-means++ init
    centres = np.empty((k, 3), np.float32)
    i0 = int(rng.integers(n))
    centres[0] = x[i0]
    d2 = ((x - centres[0]) ** 2).sum(1)
    for j in range(1, k):
        p = d2 / max(float(d2.sum()), 1e-12)
        centres[j] = x[int(rng.choice(n, p=p))]
        d2 = np.minimum(d2, ((x - centres[j]) ** 2).sum(1))
    # ---- Lloyd
    lab = np.full(n, -1, np.int32)
    for _ in range(iters):
        d = _assign(x, centres)
        new = d
        if np.array_equal(new, lab):
            break
        lab = new
        for j in range(k):
            m = lab == j
            if m.any():
                centres[j] = x[m].mean(0)
    return centres, lab


def _assign(x, centres):
    """nearest centre (no (n,k,3) tensor: use the ||x||^2 - 2xc + ||c||^2 expansion)."""
    a = (x * x).sum(1)[:, None]
    b = 2.0 * (x @ centres.T)
    c = (centres * centres).sum(1)[None, :]
    return (a - b + c).argmin(1).astype(np.int32)


def quantise(rgb, centres):
    """-> (labels, quantised rgb) for a (n,3) float array."""
    lab = _assign(np.ascontiguousarray(rgb, dtype=np.float32), centres)
    return lab, centres[lab]


def area_downsample(rgb, alpha, size):
    """512 -> 128: the colour is area-averaged, the coverage is area-averaged too
    (so the 0.5 threshold is a true area coverage, not a point sample).

    rgb   (H,W,3) float 0..1 ; alpha (H,W) float 0..1  -> (size,size,3), (size,size)
    """
    h, w = alpha.shape
    f = h // size
    if w % size or h % size:
        raise ValueError("render size must be a multiple of the sprite size")
    a = alpha.reshape(size, f, size, f).mean(axis=(1, 3))
    c = rgb.reshape(size, f, size, f, 3).mean(axis=(1, 3))
    # the colour of the covered pixels only (the background is white, it must not
    # wash the edges out): recompute the average over the covered sub-pixels
    cov = alpha.reshape(size, f, size, f)
    num = (rgb.reshape(size, f, size, f, 3) * cov[..., None]).sum(axis=(1, 3))
    den = cov.sum(axis=(1, 3))[..., None]
    out = np.where(den > 1e-6, num / np.maximum(den, 1e-9), c)
    return out, a


def outline_alpha(mask):
    """1-px outline drawn OUTSIDE the silhouette (the classic pixel-art outline):
    the dilated ring, minus the silhouette itself."""
    from scipy import ndimage
    return ndimage.binary_dilation(mask, structure=np.ones((3, 3), bool)) & ~mask
