"""skin.py : bind every Gaussian of the registered splat to one bone of the REST mannequin.

    python skin.py      # -> out/idol_probe/skin/skin_check.png + skin.json

Metric: distance from the Gaussian centre to the bone segment (3D, 512-px mannequin units).
Zero-length bones (pelvis, head, hand, foot) use the distance to their start point minus a radius
bonus (the radius of their primitives), so a Gaussian inside the head blob counts as "on the head".
Gaussians above the neck line are restricted to the head / neck bones.
Exact ties (a Gaussian on a joint) are broken with the primitive SDF, the same criterion the
mannequin renderer uses to decide which body part a pixel belongs to.
Weights are hard (one bone per Gaussian) in this v1.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import mn  # noqa: E402
import register as REG  # noqa: E402


def seg_distance(p, a, b):
    """distance from each point to the segment a->b (vectorised)."""
    ab = b - a
    L2 = float(ab @ ab)
    if L2 < 1e-9:
        return np.linalg.norm(p - a, axis=1)
    t = np.clip(((p - a) @ ab) / L2, 0.0, 1.0)
    proj = a + t[:, None] * ab
    return np.linalg.norm(p - proj, axis=1)


def bone_radius(rest, bone, s, T):
    """radius of the bone's volume around its own axis (512-px units): the perpendicular distance
    from the bone segment (or its start point for a zero-length bone) to the corners of the
    primitive bounding boxes.  It is the 'radius bonus' of the metric: inside that radius a
    Gaussian is at distance 0 of the bone."""
    prims = mn.core.make_prims(bone, s, T)
    if not prims:
        return 0.0
    a = np.asarray(bone["start"], float) * s + T
    e = np.asarray(bone["end"], float) * s + T
    ab = e - a
    L2 = float(ab @ ab)
    r = 0.0
    for p in prims:
        lo, hi = p.bbox
        corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
        if L2 < 1e-9:
            d = np.linalg.norm(corners - a, axis=1)
        else:
            t = np.clip(((corners - a) @ ab) / L2, 0.0, 1.0)
            d = np.linalg.norm(corners - (a + t[:, None] * ab), axis=1)
        r = max(r, float(d.max()))
    return r


def assign(reg):
    """-> (bone index per Gaussian, list of bones, distance matrix, n Gaussians above the neck)

    Distance = point-to-segment, minus the bone's cross-section radius (the 'radius bonus'), so a
    Gaussian inside a bone's volume is at distance 0 from that bone.  Ties (joints, overlaps) are
    broken with the primitive SDF: the bone the Gaussian is deepest inside wins.
    """
    xyz = reg["splat"]["xyz"]
    rest, s, T = reg["rest"], reg["man"]["scale"], reg["man"]["T"]
    bones = rest
    n, nb = len(xyz), len(bones)

    D = np.empty((n, nb))
    SDF = np.empty((n, nb))
    for i, b in enumerate(bones):
        a = np.asarray(b["start"], float) * s + T
        e = np.asarray(b["end"], float) * s + T
        r = bone_radius(rest, b, s, T)
        if b["len"] > 1e-6:
            D[:, i] = np.maximum(seg_distance(xyz, a, e) - r, 0.0)
        else:
            D[:, i] = np.maximum(np.linalg.norm(xyz - a, axis=1) - r, 0.0)
        prims = mn.core.make_prims(b, s, T)
        SDF[:, i] = np.min([pr.sd(xyz[:, 0], xyz[:, 1], xyz[:, 2]) for pr in prims], axis=0)

    # head restriction: above the neck end only the head / neck can take the Gaussian
    neck = [b for b in bones if b["name"] == "neck"][0]
    head_bone = [b for b in bones if b["name"] == "head"][0]
    neck_y = float(np.asarray(neck["end"], float)[1] * s + T[1])
    head_like = {"head", "neck"}
    mask = xyz[:, 1] < neck_y
    D0 = D.copy()
    for i, b in enumerate(bones):
        if b["name"] not in head_like:
            D[mask, i] = np.inf
    if mask.sum():
        # a Gaussian above the neck that is far from the head blob keeps the normal assignment
        hc = np.asarray(head_bone["start"], float) * s + T
        far = np.linalg.norm(xyz[mask] - hc, axis=1) > 1.2 * bone_radius(rest, head_bone, s, T)
        if far.any():
            idx = np.nonzero(mask)[0][far]
            for i, b in enumerate(bones):
                if b["name"] not in head_like:
                    D[idx, i] = D0[idx, i]
    # score = point-to-segment distance (with the radius bonus) + the signed distance to the bone
    # volume: the segment distance decides, the SDF breaks the joints / overlaps and stops a fat
    # bone (the hood) from swallowing what belongs to a thin one.
    score = np.where(np.isfinite(D), D + SDF, np.inf)
    choice = np.argmin(score, axis=1)
    return choice, bones, D, int(mask.sum())


def ground_shadow_mask(reg, y_min=455.0, flat_ratio=0.25):
    """the splat's ground shadow: a flat disc lying on the floor under the feet (recovered from the
    dark contact shadow of the input image).  Seen edge-on in an orthographic side view it is a
    white line, and animated with a foot it streaks, so it is dropped from the character render.
    Detection: on the floor AND (flat - a horizontal disc has a tiny variance along the vertical -
    OR outside the boots' footprint).  The boot soles are kept."""
    xyz, cov = reg["splat"]["xyz"], reg["splat"]["cov"]
    s, T = reg["man"]["scale"], reg["man"]["T"]
    vy = np.maximum(cov[:, 1, 1], 0.0)
    vh = np.maximum(np.maximum(cov[:, 0, 0], cov[:, 2, 2]), 1e-18)
    flat = np.sqrt(vy / vh) < flat_ratio
    fx = float(np.asarray([b for b in reg["rest"] if b["name"] == "foot"][0]["start"], float)[0]) * s + T[0]
    fz = float(np.asarray([b for b in reg["rest"] if b["name"] == "foot"][0]["start"], float)[2]) * s + T[2]
    near_foot = (np.abs(np.abs(xyz[:, 2]) - abs(fz)) < 30) & (np.abs(xyz[:, 0] - fx) < 32)
    return (xyz[:, 1] > y_min) & (flat | ~near_foot)


def draw_check(reg, choice, bones, path=mn.SKIN / "skin_check.png", size=512):
    xyz = reg["splat"]["xyz"]
    cols, _ = mn.core.palette(sorted({b["region"] for b in reg["rest"]}))
    per_bone = {b["name"]: cols.get(b["region"], (0, 0, 0)) for b in bones}
    # far twins are drawn darker (same rule as the mannequin palette)
    for b in bones:
        if b["name"].startswith("far_"):
            c = per_bone[b["name"]]
            per_bone[b["name"]] = tuple(int(v * mn.core.FAR_K) for v in c)

    def panel(axis, title):
        im = Image.new("RGB", (size, size), (250, 250, 252))
        px = np.asarray(im).copy()
        col = np.array([per_bone[bones[i]["name"]] for i in choice], dtype=np.uint8)
        ix = np.clip(xyz[:, axis].astype(int), 0, size - 2)
        iy = np.clip(xyz[:, 1].astype(int), 0, size - 2)
        for dx in (0, 1):
            for dy in (0, 1):
                px[iy + dy, ix + dx] = col
        im = Image.fromarray(px)
        dr = ImageDraw.Draw(im)
        for b in bones:
            a = np.asarray(b["start"], float) * reg["man"]["scale"] + reg["man"]["T"]
            e = np.asarray(b["end"], float) * reg["man"]["scale"] + reg["man"]["T"]
            c = per_bone[b["name"]]
            dr.line([(a[axis], a[1]), (e[axis], e[1])], fill=(0, 0, 0), width=1)
        dr.text((10, 10), title, fill=(0, 0, 0))
        dr.line([(0, 468), (size, 468)], fill=(220, 0, 0), width=1)
        return im

    side = panel(0, "SIDE  (x right, y down) - one colour per bone")
    front = panel(2, "FRONT (z right, y down) - one colour per bone")
    sheet = Image.new("RGB", (size * 2, size), (255, 255, 255))
    sheet.paste(side, (0, 0))
    sheet.paste(front, (size, 0))
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    sheet.save(path)
    return path


def main():
    t0 = time.time()
    reg = REG.register(verbose=False)
    choice, bones, D, n_above = assign(reg)
    counts = {b["name"]: int((choice == i).sum()) for i, b in enumerate(bones)}
    p = draw_check(reg, choice, bones)
    total = int(sum(counts.values()))
    cols, _ = mn.core.palette(sorted({b["region"] for b in bones}))
    shadow = ground_shadow_mask(reg)
    out = dict(total_gaussians=int(len(choice)), n_above_neck=n_above,
               n_ground_shadow_dropped=int(shadow.sum()),
               per_bone=counts,
               per_bone_pct={k: round(100.0 * v / max(total, 1), 2) for k, v in counts.items()},
               bone_colour_rgb={b["name"]: list(cols.get(b["region"], (0, 0, 0))) for b in bones},
               check_image=str(p))
    (mn.SKIN / "skin.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print("[skin] %d Gaussians bound to %d bones (%.1fs)" % (total, len(bones), time.time() - t0))
    for k in sorted(counts, key=lambda k: -counts[k]):
        print("[skin]   %-14s %7d  %5.2f%%" % (k, counts[k], 100.0 * counts[k] / max(total, 1)))
    print("[skin] wrote", p)


if __name__ == "__main__":
    main()
