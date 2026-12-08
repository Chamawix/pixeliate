"""Render an Idol splat in the 5 views after align_view.fit (vertical axis / yaw / handedness fitted on the input silhouette).
  python render_aligned.py --ply X.ply --image input.png --input-az 90 --out-dir DIR --prefix A [--size 256] [--sign 1]"""
import argparse, json, math, sys
from pathlib import Path
import numpy as np
from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parent))
import render_views as R
import align_view as AV

VIEWS = {"S": 0, "SE": 45, "E": 90, "NE": 135, "N": 180}


def render_b(splat, d, right, up, size, ext, mirror, floor=0.25):
    if mirror:
        right = -right
    old = R.camera_basis
    R.camera_basis = lambda yaw, pitch: (d, right, up)                 # reuse the rasteriser with our basis
    try:
        return R.render(splat, 0.0, 0.0, size, ext, floor)
    finally:
        R.camera_basis = old


def main():
    ap = argparse.ArgumentParser()
    for k in ("--ply", "--image", "--out-dir", "--prefix"):
        ap.add_argument(k, required=True)
    ap.add_argument("--input-az", type=float, required=True)
    ap.add_argument("--size", type=int, default=256)
    ap.add_argument("--no-refine", dest="no_refine", action="store_true")
    ap.add_argument("--sign", type=float, default=None, help="default: -1 without mirror, +1 with mirror (checked on the archer, 2026-11-23)")
    a = ap.parse_args()
    f = AV.fit(a.ply, a.image)
    if not a.no_refine:
        f = AV.refine_yaw(a.ply, a.image, f)
    if a.sign is None:
        a.sign = 1.0 if f["mirror"] else -1.0
    s = R.read_ply(a.ply)
    c = (np.percentile(s["xyz"], 1, 0) + np.percentile(s["xyz"], 99, 0)) / 2
    s["xyz"] = s["xyz"] - c
    out = Path(a.out_dir); out.mkdir(parents=True, exist_ok=True)
    ext = 1.08 * float(np.percentile(np.abs(s["xyz"]), 99.7))
    ims = []
    for v, az in VIEWS.items():
        yaw = math.radians(f["yaw_deg"] + a.sign * (az - a.input_az))
        d, right, up = AV.basis(f["up_axis"], f["up_sign"], yaw)
        img, alpha, _ = render_b(s, d, right, up, a.size, ext, f["mirror"])
        Image.fromarray(img).save(out / ("%s_al_%s.png" % (a.prefix, v)))
        ims.append(Image.fromarray(img))
    strip = Image.new("RGB", (a.size * len(ims), a.size), "white")
    for i, im in enumerate(ims):
        strip.paste(im, (i * a.size, 0))
    strip.save(out / ("%s_al_strip_sign%+d.png" % (a.prefix, int(a.sign))))
    (out / ("%s_al_fit.json" % a.prefix)).write_text(json.dumps(f))
    print(json.dumps(f), out / ("%s_al_strip_sign%+d.png" % (a.prefix, int(a.sign))))


if __name__ == "__main__":
    main()
