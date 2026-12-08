"""ONE Krea-painted key frame warped over a small-motion clip (idle) through the exact mesh correspondence.

2026-11-25.  Krea strips repaint each group of 4 frames independently and drift the content inside the locked
silhouette (chibi idle S: eyes slide 13 px over each strip, then jump back), which reads as a left-right sway.
For an idle the motion is small, so one painted key frame is enough: clay_color.py --flow-maps gives, for every
pixel of every frame, where that surface point sits in the key frame (x0, y0, visible-in-key).  Each frame is the
key frame sampled there (bilinear).  Pixels the key frame does not show fall back to the Krea frame of that time.

  python krea_warp.py <flow dir> <krea dir> <renders dir> <out dir> [--key 0] [--views S,SE,SW,E,W] [--no-shift] [--key-alpha]
Writes <out>/<view>/f_XX.png (512 RGBA, alpha = the 3D render's), ready for hybrid_sprites.py --no-align.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import map_coordinates

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hybrid_sprites import align_shift, load  # noqa: E402


def shifted(k, m, al):
    if "--no-shift" in sys.argv:      # key already fitted to the render silhouette (krea_fit.py)
        return k, (0, 0)
    dy, dx = align_shift(k, m, al)
    if dy or dx:
        k = np.roll(k, (dy, dx), axis=(0, 1))
    return k, (dy, dx)


KEY_ALPHA = "--key-alpha" in sys.argv   # use the painted key's own alpha (krea_fit output) as an extra mask


def main(argv):
    fd, kd, rd, out = (Path(a) for a in argv[1:5])
    key = int(argv[argv.index("--key") + 1]) if "--key" in argv else 0
    views = argv[argv.index("--views") + 1].split(",") if "--views" in argv else ["S", "SE", "SW", "E", "W"]
    for v in views:
        kfr, mfr = load(kd / v), load(rd / v)
        if not kfr or (len(kfr) != len(mfr) and len(kfr) != 1):   # 1 = a single painted key image (blob, 2026-11-25)
            print("skip", v)
            continue
        K, sk = shifted(kfr[key][0], mfr[key][0], mfr[key][1])
        KA = kfr[key][1].astype(np.float64)
        # 2026-12-02 --key-renders <dir>: the renders of the pose the key was painted on (the REST pose of a rig
        # clip, rig_clay.py), when it is not frame <key> of this clip; their alpha is the key silhouette
        key_sil = mfr[key][1]
        if "--key-renders" in argv:
            kr = load(Path(argv[argv.index("--key-renders") + 1]) / v)
            key_sil = kr[0][1]
        H, W = K.shape[:2]
        od = out / v
        od.mkdir(parents=True, exist_ok=True)
        fallback = 0.0
        for f in range(len(mfr)):
            fl = np.load(fd / v / ("f_%02d.npy" % f))
            al = mfr[f][1] > 0.5
            x0, y0 = fl[..., 0] * W - 0.5, fl[..., 1] * H - 0.5
            # the z-buffer visibility flag is noisy along folds and edges (thin lines, even on the key frame itself):
            # use the key colour wherever the point lands inside the key silhouette; Krea's own frame otherwise
            vis = map_coordinates(key_sil.astype(np.float64), [y0, x0], order=0, mode="constant") > 0.5
            warped = np.stack([map_coordinates(K[..., c], [y0, x0], order=1, mode="nearest") for c in range(3)], -1)
            own = K if len(kfr) == 1 else shifted(kfr[f][0], mfr[f][0], mfr[f][1])[0]
            img = np.where((vis & al)[..., None], warped, own)
            img = np.where(al[..., None], img, 1.0)
            if KEY_ALPHA:
                # blob 2026-11-26: where Krea left the silhouette unpainted (white between the fire flames), the
                # pixel is transparent, NOT filled by hybrid_sprites with the grey clay (the mannequin showed through)
                ka = map_coordinates(KA, [y0, x0], order=0, mode="constant") > 0.5
                al = al & ka
                img = np.where(al[..., None], img, 0.0)   # 0, not white: white would make fix_krea grey the rim
            fallback += float((al & ~vis).sum()) / max(al.sum(), 1)
            rgba = np.dstack([(np.clip(img, 0, 1) * 255).astype(np.uint8), (al * 255).astype(np.uint8)])
            Image.fromarray(rgba).save(od / ("f_%02d.png" % f))
        print("%s key %d shift %s, pixels not seen in the key frame %.1f%%" % (v, key, sk, 100 * fallback / len(mfr)), flush=True)


if __name__ == "__main__":
    main(sys.argv)
