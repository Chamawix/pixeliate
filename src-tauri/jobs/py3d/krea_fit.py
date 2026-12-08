"""Fit each Krea key image to the 3D render's silhouette before baking (blob acide, 2026-11-25).

Krea painted the slime smaller than the locked silhouette (white band inside the render alpha) and, in E, put the eye
on the wrong side.  For each view: the painted figure (non-white pixels) is cropped to its body box (left/right taken
over the upper 80 % so the acid puddle does not widen it) and resampled onto the render alpha's box.  --mirror E:W
replaces a view by the horizontal mirror of another (symmetric body).

  python krea_fit.py <krea dir> <renders dir> <out dir> [--mirror E:W]
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image


def bbox(m, upper=1.0):
    ys = np.nonzero(m.any(1))[0]
    y0, y1 = ys.min(), ys.max()
    yc = y0 + int((y1 - y0) * upper)
    xs = np.nonzero(m[y0:yc + 1].any(0))[0]
    return y0, y1, xs.min(), xs.max()


def main(argv):
    kd, rd, od = Path(argv[1]), Path(argv[2]), Path(argv[3])
    mirror = dict(p.split(":") for p in argv[argv.index("--mirror") + 1].split(",")) if "--mirror" in argv else {}
    fitted = {}
    for v in sorted(p.name for p in kd.iterdir() if (p / "f_00.png").exists()):
        k = np.asarray(Image.open(kd / v / "f_00.png").convert("RGB"))
        al = np.asarray(Image.open(rd / v / "f_00.png").convert("RGBA"))[..., 3] > 127
        fig = (k < 235).any(-1) & al
        ky0, ky1, kx0, kx1 = bbox(fig, 0.8)
        ry0, ry1, rx0, rx1 = bbox(al)
        crop = Image.fromarray(k[ky0:ky1 + 1, kx0:kx1 + 1]).resize((rx1 - rx0 + 1, ry1 - ry0 + 1), Image.LANCZOS)
        out = np.full((512, 512, 4), 255, np.uint8)
        out[ry0:ry1 + 1, rx0:rx1 + 1, :3] = np.asarray(crop)
        out[..., 3] = al * 255
        out[~al, :3] = 255
        fitted[v] = out
        print(v, "krea box", (ky0, ky1, kx0, kx1), "-> render box", (ry0, ry1, rx0, rx1))
    for dst, src in mirror.items():
        al = np.asarray(Image.open(rd / dst / "f_00.png").convert("RGBA"))[..., 3] > 127
        m = fitted[src][:, ::-1].copy()
        m[..., 3] = al * 255
        m[~al, :3] = 255
        fitted[dst] = m
        print(dst, "= mirror of", src)
    for v, im in fitted.items():
        im[(im[..., :3] > 235).all(-1), 3] = 0     # Krea's white leftovers are not paint: let --bake-fill cover them
        (od / v).mkdir(parents=True, exist_ok=True)
        Image.fromarray(im, "RGBA").save(od / v / "f_00.png")


if __name__ == "__main__":
    main(sys.argv)
