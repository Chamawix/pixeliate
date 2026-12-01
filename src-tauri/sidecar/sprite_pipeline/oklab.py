"""Oklab color space (Bjorn Ottosson, public domain reference implementation).

Why: RGB squared distance wastes palette slots on visually identical
colors and merges visually distinct dark colors. KMeans in Oklab +
nearest-color in Oklab fix both. Pure numpy - no dependency.
"""
import numpy as np


def _srgb_to_linear(c: np.ndarray) -> np.ndarray:
    """sRGB gamma -> linear, elementwise. c in [0,1]."""
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _linear_to_srgb(c: np.ndarray) -> np.ndarray:
    """linear -> sRGB gamma, elementwise."""
    return np.where(c <= 0.0031308, 12.92 * c, 1.055 * np.clip(c, 0, None) ** (1 / 2.4) - 0.055)


def rgb_to_oklab(rgb: np.ndarray) -> np.ndarray:
    """(..., 3) uint8/float RGB -> (..., 3) float Oklab (L in ~[0,1], a/b small)."""
    c = np.asarray(rgb, dtype=np.float64) / 255.0
    lin = _srgb_to_linear(c)
    r, g, b = lin[..., 0], lin[..., 1], lin[..., 2]
    l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
    l_, m_, s_ = np.cbrt(l), np.cbrt(m), np.cbrt(s)
    L = 0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_
    a = 1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_
    b2 = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_
    return np.stack([L, a, b2], axis=-1)


def oklab_to_rgb(lab: np.ndarray) -> np.ndarray:
    """(..., 3) float Oklab -> (..., 3) uint8 RGB (clipped + rounded)."""
    L, a, b = lab[..., 0], lab[..., 1], lab[..., 2]
    l_ = L + 0.3963377774 * a + 0.2158037573 * b
    m_ = L - 0.1055613458 * a - 0.0638541728 * b
    s_ = L - 0.0894841775 * a - 1.2914855480 * b
    l, m, s = l_ ** 3, m_ ** 3, s_ ** 3
    r = +4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s
    g = -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s
    b2 = -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s
    rgb = _linear_to_srgb(np.stack([r, g, b2], axis=-1))
    return np.clip(np.round(rgb * 255.0), 0, 255).astype(np.uint8)


def oklab_dist_sq(rgb_a: np.ndarray, pal_rgb: np.ndarray) -> np.ndarray:
    """Nearest-palette index map using Oklab distance.

    Args:
        rgb_a: (H, W, 3) float/uint8 RGB image.
        pal_rgb: (K, 3) RGB palette.

    Returns:
        (H, W) int index of nearest palette entry (Oklab).
    """
    img = rgb_to_oklab(rgb_a).reshape(-1, 3)
    pal = rgb_to_oklab(pal_rgb)
    d = ((img[:, None, :] - pal[None, :, :]) ** 2).sum(-1)
    return d.argmin(-1).reshape(rgb_a.shape[:2])


def oklab_palette_ramp(rgb: np.ndarray, mask: np.ndarray, k: int,
                       stride: int = 7, seed: int = 0,
                       min_px: int = 500, core_erode: int = 9,
                       ramp_buckets: int = 0) -> np.ndarray:
    """KMeans in Oklab, then optionally snap to a luminance ramp.

    ramp_buckets > 0: within each hue-cluster's luminance span, replace
    the arbitrary KMeans shades with evenly spaced buckets so adjacent
    shades form a deliberate value ramp (pixel-art shading convention)
    instead of scrambled near-identical reds (the 'confetti' defect).
    When disabled (0) behaves like palette_oklab with merge off.
    """
    px = rgb[mask]
    if len(px) < min_px:
        return np.empty((0, 3), dtype=int)
    import cv2
    from sklearn.cluster import KMeans

    if core_erode > 0:
        core = cv2.erode(mask.astype(np.uint8),
                         np.ones((core_erode, core_erode), np.uint8))
        if core.sum() >= min_px:
            px = rgb[core > 0]

    lab = rgb_to_oklab(px[::stride])
    km = KMeans(n_clusters=k, n_init=4, random_state=seed).fit(lab)
    centers = km.cluster_centers_

    if ramp_buckets > 0:
        centers = _snap_to_ramps(lab, km.labels_, centers, ramp_buckets)

    centers_rgb = oklab_to_rgb(centers)
    order = np.argsort(centers_rgb.sum(axis=1))
    return centers_rgb[order].astype(int)


def _snap_to_ramps(lab: np.ndarray, labels: np.ndarray,
                   centers: np.ndarray, buckets: int) -> np.ndarray:
    """Group centers into hue families, snap shades to value buckets.

    Hue family = shared chroma direction (angle of (a,b)); shades =
    luminance steps within the family. Snapping centers onto evenly
    spaced L-buckets per family turns scrambled shades into ramps.
    """
    new = centers.copy()
    # family = quantized hue angle + dark outline cluster
    ang = np.degrees(np.arctan2(centers[:, 2], centers[:, 1]))
    chroma = np.hypot(centers[:, 1], centers[:, 2])
    dark = chroma < 0.04
    fam = np.round(ang / 25.0).astype(int)  # ~25deg bins
    fam_ids = np.unique(fam[~dark])
    for f in fam_ids:
        idx = np.where((fam == f) & ~dark)[0]
        if len(idx) < 2:
            continue
        Ls = centers[idx, 0]
        lo, hi = Ls.min(), Ls.max()
        if hi - lo < 0.05:
            continue
        # evenly spaced buckets across the family's L span
        steps = np.linspace(lo, hi, min(buckets, len(idx)))
        for j, i in enumerate(idx):
            b = int(np.clip(round((centers[i, 0] - lo) / (hi - lo)
                                  * (len(steps) - 1)), 0, len(steps) - 1))
            new[i, 0] = steps[b]
    return new


def palette_oklab(rgb: np.ndarray, mask: np.ndarray, k: int,
                  stride: int = 7, seed: int = 0,
                  min_px: int = 500,
                  core_erode: int = 9,
                  merge_de: float = 0.0) -> np.ndarray:
    """KMeans palette in Oklab with halo-proofing + consolidation.

    Two additions over plain KMeans (both fix real critic-flagged bugs):
      core_erode — palette is fitted on an ERODED mask core, excluding
        the soft halo rim BiRefNet leaves around subjects on colored
        backgrounds (knight_s137: 6 near-black slots wasted on halo).
      merge_de — after clustering, centers closer than this Oklab
        delta-E are merged (weighted by cluster size) and KMeans is
        re-run with the freed slots on the residuals, so visually
        identical colors don't starve the palette.

    Returns luminance-sorted RGB centers (V8-compatible contract).
    """
    px = rgb[mask]
    if len(px) < min_px:
        return np.empty((0, 3), dtype=int)
    import cv2
    from sklearn.cluster import KMeans

    if core_erode > 0:
        core = cv2.erode(mask.astype(np.uint8),
                         np.ones((core_erode, core_erode), np.uint8))
        if core.sum() >= min_px:
            px = rgb[core > 0]

    lab = rgb_to_oklab(px[::stride])
    km = KMeans(n_clusters=k, n_init=4, random_state=seed).fit(lab)
    centers = km.cluster_centers_.copy()
    sizes = np.bincount(km.labels_, minlength=k).astype(np.float64)

    if merge_de > 0:
        merged = _merge_close(centers, sizes, merge_de)
        if 2 <= len(merged) < k:
            # freed slots -> re-cluster residual pixels that are far
            # from any surviving center
            surv_lab = merged[:, :3]
            d = ((lab[:, None, :] - surv_lab[None, :, :]) ** 2).sum(-1)
            dist = np.sqrt(d.min(-1))
            far = lab[dist > merge_de]
            slots = k - len(merged)
            if slots >= 2 and len(far) >= slots * 4:
                km2 = KMeans(n_clusters=slots, n_init=2,
                             random_state=seed).fit(far)
                extra = km2.cluster_centers_
                sizes2 = np.bincount(km2.labels_, minlength=slots)
                centers = np.vstack([surv_lab, extra])
                sizes = np.concatenate([merged[:, 3], sizes2.astype(np.float64)])
                # final consolidation pass
                m2 = _merge_close(centers, sizes, merge_de)
                centers = m2[:, :3]
            else:
                centers = merged[:, :3]
        else:
            centers = merged[:, :3]

    centers_rgb = oklab_to_rgb(centers)
    order = np.argsort(centers_rgb.sum(axis=1))  # luminance sort, V8-compatible
    return centers_rgb[order].astype(int)


def _merge_close(centers: np.ndarray, sizes: np.ndarray,
                 de: float) -> np.ndarray:
    """Greedy weighted merge of centers closer than de (Oklab delta-E).

    Returns (n', 4): columns [L, a, b, size].
    """
    order = np.argsort(-sizes)  # largest first
    kept: list[np.ndarray] = []
    for i in order:
        c = centers[i]
        placed = False
        for krow in kept:
            if np.sqrt(((c - krow[:3]) ** 2).sum()) < de:
                w0, w1 = krow[3], sizes[i]
                krow[:3] = (krow[:3] * w0 + c * w1) / (w0 + w1)
                krow[3] = w0 + w1
                placed = True
                break
        if not placed:
            kept.append(np.append(c.copy(), sizes[i]))
    return np.array(kept)
