"""Final 8-direction walk: Krea2 grey-clay strips where they hold, textured mesh where Krea invents a face.

2026-11-25 (owner "go").  Krea2 views (S, SE, SW, E, W) come from krea_strips.py --grey; back views
(N, NE, NW) from the textured-mesh renders (clay_color.py --save-renders).  ONE palette (k-means over
all chosen 512 frames) so both sources share colours, then the Idol v2 sprite step unchanged.

  python hybrid_sprites.py <renders dir> <krea dir> <out dir> [--krea S,SE,SW,E,W] [--gate 1.6] [--name walk|idle]
Writes <out>/sprites/<view>/sprite_XX.png, walk_<view>.gif, walk_8dir_sheet.png, walk_8dir.gif,
sources.json.  Run with the Idol venv.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import binary_dilation, gaussian_filter

SKIN = Path(__file__).resolve().parent
sys.path.insert(0, str(SKIN))
import mn_v2         # noqa: E402
import animate_v2 as AV  # noqa: E402

ORDER = ["S", "SE", "E", "NE", "N", "NW", "W", "SW"]


def load(d):
    fr = []
    for f in sorted(Path(d).glob("f_*.png")):
        a = np.asarray(Image.open(f).convert("RGBA")).astype(np.float32) / 255.0
        fr.append((a[..., :3], (a[..., 3] > 0.5).astype(np.float32)))
    return fr


def blur(x):
    return np.stack([gaussian_filter(x[..., i], 6) for i in range(3)], -1)


ALIGN = True
LAST_SHIFTS = []


def align_shift(k, m, al, rx=16, ry=8):
    """Krea drifts the CONTENT inside the locked silhouette (2026-11-25: chibi idle S, eyes slide 13 px left
    over each strip of 4, then jump back).  The 3D render is geometrically right: find the integer shift
    (dy, dx) of the Krea frame that best matches the render's edge map (luminance gradient, inside the
    eroded alpha), at half resolution, and return it in full-resolution pixels."""
    from scipy.ndimage import binary_erosion, sobel
    def edges(x):
        l = x[::2, ::2] @ np.array([0.299, 0.587, 0.114])
        g = np.hypot(sobel(l, 0), sobel(l, 1))
        g = gaussian_filter(g, 1.5)
        return g / (g.max() + 1e-6)
    a = binary_erosion(al[::2, ::2] > 0.5, iterations=4)
    ek, em = edges(k), edges(m)
    best, arg = None, (0, 0)
    for dy in range(-ry // 2, ry // 2 + 1):
        for dx in range(-rx // 2, rx // 2 + 1):
            s = np.roll(ek, (dy, dx), axis=(0, 1))
            c = float((s * em)[a].sum() / (np.sqrt((s[a] ** 2).sum() * (em[a] ** 2).sum()) + 1e-9))
            if best is None or c > best:
                best, arg = c, (dy, dx)
    return arg[0] * 2, arg[1] * 2


def fix_krea(kfr, mfr, ratio):
    """White halo: near-white Krea pixels inside the render alpha (Krea's figure narrower than the 3D one)
    take the mesh colour.  Gate: a frame whose blurred colour drifts from the mesh render more than
    ratio x the view median (another character, e.g. archer E frame 0) falls back to the mesh frame."""
    out, diffs, nwhite = [], [], 0
    shifts = []
    for (k, al), (m, _) in zip(kfr, mfr):
        if ALIGN:
            dy, dx = align_shift(k, m, al)
            shifts.append((dy, dx))
            if dy or dx:
                k = np.roll(k, (dy, dx), axis=(0, 1))
                inval = np.ones(al.shape, bool)       # pixels rolled in from the other side: take the mesh colour
                inval[max(dy, 0):al.shape[0] + min(dy, 0), max(dx, 0):al.shape[1] + min(dx, 0)] = False
                k = np.where(inval[..., None], m, k)
        w = binary_dilation((k > 0.92).all(-1), iterations=1) & (al > 0.5)
        k = np.where(w[..., None], m, k)
        nwhite += int(w.sum())
        diffs.append(float(np.abs(blur(k) - blur(m))[al > 0.5].mean()))
        out.append((k, al))
    med = float(np.median(diffs))
    bad = [f for f, d in enumerate(diffs) if d > ratio * med]
    for f in bad:
        out[f] = mfr[f]
    LAST_SHIFTS[:] = shifts
    return out, bad, diffs, nwhite


def main(argv):
    rd, kd, out = Path(argv[1]), Path(argv[2]), Path(argv[3])
    kv = argv[argv.index("--krea") + 1].split(",") if "--krea" in argv else ["S", "SE", "SW", "E", "W"]
    nm = argv[argv.index("--name") + 1] if "--name" in argv else "walk"
    global ALIGN
    ALIGN = "--no-align" not in argv
    ratio = float(argv[argv.index("--gate") + 1]) if "--gate" in argv else 1.6
    src, data, report = {}, {}, {}
    for v in ORDER:
        src[v] = "krea" if v in kv and len(list((kd / v).glob("f_*.png"))) == 16 else "mesh"
        data[v] = load(rd / v)
        if src[v] == "krea":
            data[v], bad, diffs, nw = fix_krea(load(kd / v), data[v], ratio)
            report[v] = {"align_shifts_dy_dx": list(LAST_SHIFTS), "mesh_fallback_frames": bad, "diff": [round(d, 4) for d in diffs], "white_fixed_px": nw}
            print(v, "shifts", [s[1] for s in LAST_SHIFTS], "fallback", bad, "white px fixed", nw, flush=True)
    samples = np.concatenate([rgb[al >= 0.5] for v in ORDER for rgb, al in data[v]], 0)
    rng = np.random.default_rng(mn_v2.SEED)
    if len(samples) > 200000:
        samples = samples[rng.choice(len(samples), 200000, replace=False)]
    centres, _ = mn_v2.kmeans_rgb(samples, k=mn_v2.PALETTE_K, seed=mn_v2.SEED)
    sprites = {}
    for v in ORDER:
        d = out / "sprites" / v
        d.mkdir(parents=True, exist_ok=True)
        sp = []
        for f, (rgb, al) in enumerate(data[v]):
            r128, a128 = mn_v2.area_downsample(rgb, al, mn_v2.SPRITE_SIZE)
            rgba, _ = AV.sprite_from(r128, a128, centres)
            Image.fromarray(rgba).save(d / ("sprite_%02d.png" % f))
            sp.append(rgba)
        sprites[v] = sp
        ims = [Image.fromarray(s).resize((384, 384), Image.NEAREST) for s in sp]
        ims[0].save(out / ((nm + "_%s.gif") % v), save_all=True, append_images=ims[1:], duration=100, loop=0, disposal=2)
    n, c = len(sprites["S"]), 256
    sheet = Image.new("RGB", (n * c + 120, 8 * c), (255, 255, 255))
    dr = ImageDraw.Draw(sheet)
    for r, v in enumerate(ORDER):
        dr.text((4, r * c + c // 2), "%s\n%s" % (v, src[v]), fill=(200, 0, 0))
        for f, s in enumerate(sprites[v]):
            sheet.paste(AV.paste_on_bg(s).resize((c, c), Image.NEAREST), (120 + f * c, r * c))
    sheet.save(out / (nm + "_8dir_sheet.png"))
    g = 192
    frames = []
    for f in range(n):
        im = Image.new("RGB", (4 * g, 2 * g), (255, 255, 255))
        for i, v in enumerate(ORDER):
            im.paste(AV.paste_on_bg(sprites[v][f]).resize((g, g), Image.NEAREST), ((i % 4) * g, (i // 4) * g))
        frames.append(im)
    frames[0].save(out / (nm + "_8dir.gif"), save_all=True, append_images=frames[1:], duration=100, loop=0)
    (out / "sources.json").write_text(json.dumps({"renders": str(rd), "krea": str(kd), "source": src,
                                                  "palette_k": mn_v2.PALETTE_K, "gate_ratio": ratio, "krea_fix": report}, indent=1))
    print("hybrid done:", src, flush=True)


if __name__ == "__main__":
    main(sys.argv)
