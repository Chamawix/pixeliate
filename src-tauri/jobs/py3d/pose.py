"""mannequin.pose : REAL 3D motion of the generic mannequin (forward kinematics on the spec's bones), rendered in the 5 views per frame.

Prototype (2026-11-23, owner question: "use 3D to get a better motion skeleton?"). The motion lives in 3D once, for every view:
foreshortening, depth order and occlusion of the front / back / 3-4 walks come out of the renderer, no per-view 2D trick.

    python pose.py [spec=specs/human_chibi.json] [clip=walk|idle|path.json] [frames=16] [pitch=20] [out=<dir>]   (pitch = camera looking down, deg)
    -> out/mannequins/<name>/walk3d/ : walk3d_<V>.gif (guide colours, 128 px x3), walk3d_sheet.png, frames_<V>.npz (labels, depth, joints per frame)

Conventions = core.py: x forward, y DOWN, z = near side (+z right). Local joint angle theta (deg) = rotation about the lateral z axis,
positive swings a hanging limb FORWARD (+x): hip / shoulder flexion > 0, knee flexion < 0, elbow flexion > 0 (same signs as the spec limits).
Limits: pillows (pelvis, torso, foot, hood) only translate, hand / head ellipsoids keep their rest orientation (v1).
"""
from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import core    # noqa: E402
import spec as SP    # noqa: E402

OUT = HERE.parents[1] / "out" / "mannequins"


def Rz(deg):
    t = math.radians(deg)
    c, s = math.cos(t), math.sin(t)
    return np.array([[c, s, 0.0], [-s, c, 0.0], [0.0, 0.0, 1.0]])     # (0,1,0) -> (sin t, cos t, 0)


def pose_bones(rest, ang, root=(0.0, 0.0, 0.0)):
    """rest = core.expand(spec); ang {bone instance name: theta deg}; root offset in u. -> posed copies (start / end / dir rotated)."""
    byname = {b["name"]: b for b in rest}
    Rw, out = {}, {}
    for b in rest:
        R = Rz(ang.get(b["name"], 0.0))
        p = b["parent"]
        q = dict(b)
        if p is None:
            Rw[b["name"]] = R
            q["start"] = b["start"] + np.array(root, float)
        else:
            Rp = Rw[p]
            Rw[b["name"]] = Rp @ R
            q["start"] = out[p]["end"] + Rp @ (b["start"] - byname[p]["end"])
        q["dir"] = Rw[b["name"]] @ b["dir"]
        q["end"] = q["start"] + q["dir"] * b["len"]
        out[b["name"]] = q
    return [out[b["name"]] for b in rest]


def fit(sp, rest):
    """same scale / translation as core.build for the rest pose (kept fixed for every frame)."""
    ones = [p for b in rest for p in core.make_prims(b, 1.0, (0, 0, 0))]
    gnames = set(sp.get("ground_contact") or [])
    lo = np.min([p.bbox[0] for p in ones], 0)
    hi = np.max([p.bbox[1] for p in ones], 0)
    s = sp["height_px128"] * core.SCALE / max(hi[1] - lo[1], 1e-6)
    wd = (hi[0] - lo[0]) * s
    wmax = sp.get("max_width_px128", 120) * core.SCALE
    if wd > wmax:
        s *= wmax / wd
    gb = [p.bbox[1][1] for b in rest for p in core.make_prims(b, 1.0, (0, 0, 0)) if (b["name"] in gnames or b["base"] in gnames)]
    bottom = max(gb) if gb else hi[1]
    ox, oy = sp.get("origin_px128", [64, 117])
    ox, oy = ox * core.SCALE, oy * core.SCALE
    tx = ox - (0.0 if sp.get("anchor", "bbox") == "origin" else (lo[0] + hi[0]) / 2 * s)
    return s, np.array((tx, oy - bottom * s, 0.0)), ox


class Tilted:
    """primitive seen through a camera pitched DOWN by `pitch` deg for the view `angle`: the world is rotated about the screen-right axis
    through `pivot` (px). sd(p) = prim.sd(R^T (p - pivot) + pivot)."""
    def __init__(self, prim, angle_deg, pitch_deg, pivot):
        a = math.radians(angle_deg)
        k = np.array([math.sin(a), 0.0, -math.cos(a)])               # screen-right axis (core.render rv)
        t = math.radians(pitch_deg)
        K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
        self.R = np.eye(3) + math.sin(t) * K + (1 - math.cos(t)) * K @ K  # Rodrigues
        self.pv = np.array(pivot, float)
        self.p = prim
        c, r = prim.sph
        self.sph = (self.R @ (c - self.pv) + self.pv, r)

    def sd(self, x, y, z):
        q = np.stack([x, y, z], -1) - self.pv
        q = q @ self.R + self.pv                                       # rows: R^T q
        return self.p.sd(q[:, 0], q[:, 1], q[:, 2])


def _bump(p, c, w):
    d = (p - c + 0.5) % 1.0 - 0.5
    return math.exp(-(d / w) ** 2)


def walk_angles(p, amp=1.0):
    """gait phase p in [0,1) of the NEAR leg (heel strike at 0, toe-off ~0.6); far leg = p + 0.5. Classic walk curves (deg)."""
    A = {}
    for side, ph in (("", p), ("far_", (p + 0.5) % 1.0)):
        c = math.cos(2 * math.pi * ph)
        A[side + "thigh"] = amp * (6 + 22 * c)                                            # +28 flexion at contact, -16 extension at push-off
        A[side + "shin"] = -amp * (14 * _bump(ph, 0.12, 0.08) + 58 * _bump(ph, 0.72, 0.13) + 3)
        A[side + "upper_arm"] = -amp * 18 * c                                             # arm opposite to the same-side leg
        A[side + "forearm"] = amp * (14 + 12 * max(0.0, -c))                              # more elbow bend when the arm swings forward
    A["torso"] = -3.0                                                                     # slight forward lean (arms / head follow)
    return A


def render_frame(sp, rest, ang, s, T, ox, angles=core.ANGLES, ground_y=None, pitch=0.0):
    posed = pose_bones(rest, ang)
    if ground_y is not None:                                                              # plant: lowest ankle back on the ground line
        gc = set(sp.get("ground_contact") or ["foot"])
        feet = [b for b in posed if b["base"] in gc or b["name"] in gc]
        dy = ground_y - max(b["end"][1] for b in feet)
        posed = pose_bones(rest, ang, root=(0.0, dy, 0.0))
    order = {}
    for i, b in enumerate(rest):
        if b["region"] not in order:
            order[b["region"]] = b["rank"] if b["rank"] is not None else (i * 10 + (0 if b["twin"] else 5))
    regions = sorted(order, key=lambda r: order[r])
    rpos = {r: i for i, r in enumerate(regions)}
    bias_k = min(0.6, 10.0 / max(len(regions), 1))
    prims = [(b["region"], p) for b in posed for p in core.make_prims(b, s, T)]
    views = {}
    pivot = (ox, 117 * core.SCALE, 0.0)     # ground line under the body centre
    for a in angles:
        pr = prims if not pitch else [(r, Tilted(p, a, pitch, pivot)) for r, p in prims]
        lab, near = core.render(pr, rpos, a, ox, bias_k)
        joints = {b["name"]: dict(start=core.project(b["start"] * s + T, a, ox), end=core.project(b["end"] * s + T, a, ox)) for b in posed}
        views[core.VIEW_NAME[a]] = dict(labels=lab, depth=near, joints=joints)
    return regions, views


def main(argv):
    kv = dict(a.split("=", 1) for a in argv if "=" in a)
    sp, _, errs = SP.finalize(json.loads(Path(kv.get("spec", HERE / "specs" / "human_chibi.json")).read_text(encoding="utf-8")))
    import clip as CL
    cl = CL.load(kv["clip"]) if "clip" in kv else None
    n = int(kv.get("frames", cl["frames"] if cl else 16))
    if cl:
        cl = dict(cl, frames=n)
    pitch = float(kv.get("pitch", 0))
    out = Path(kv.get("out", OUT / sp["name"] / ((cl["name"] if cl else "walk") + "3d" + ("_pitch%d" % pitch if pitch else ""))))
    out.mkdir(parents=True, exist_ok=True)
    rest = core.expand(sp)
    s, T, ox = fit(sp, rest)
    gc = set(sp.get("ground_contact") or ["foot"])
    ground = max((b["end"][1] for b in rest if b["base"] in gc or b["name"] in gc), default=None)
    M = core.build(sp)
    cols = [M.colours[r] for r in M.regions]
    per_view = {V: [] for V in core.VIEW_NAME.values()}
    t0 = time.time()
    for f in range(n):
        if cl:
            ang, root = CL.angles_at(cl, f)
        else:
            ang = walk_angles(f / n)
        plant = (cl or {}).get("plant", True)
        regions, views = render_frame(sp, rest, ang, s, T, ox, ground_y=ground if plant else None, pitch=pitch)
        assert regions == M.regions
        for V, v in views.items():
            per_view[V].append(v)
        print("frame", f, "%.1fs" % (time.time() - t0), flush=True)
    gifs = {}
    for V, fr in per_view.items():
        np.savez_compressed(out / ("frames_%s.npz" % V), labels=np.stack([v["labels"] for v in fr]), depth=np.stack([v["depth"] for v in fr]))
        (out / ("joints_%s.json" % V)).write_text(json.dumps([v["joints"] for v in fr]), encoding="utf-8")
        ims = []
        for v in fr:
            _, g = core.colourise(v["labels"], cols)
            im = Image.fromarray(g).resize((128, 128), Image.NEAREST).resize((384, 384), Image.NEAREST)
            ims.append(im)
        ims[0].save(out / ("walk3d_%s.gif" % V), save_all=True, append_images=ims[1:], duration=90, loop=0)
        gifs[V] = ims
    # sheet: 8 directions (W/SW/NW = mirrors) x frames 0,4,8,12  + one 8-dir animated gif
    order8 = [("NW", "NE", True), ("N", "N", False), ("NE", "NE", False), ("W", "E", True), ("E", "E", False), ("SW", "SE", True), ("S", "S", False), ("SE", "SE", False)]
    cell = 192
    frames8 = []
    for f in range(n):
        im = Image.new("RGB", (cell * 4, cell * 2), (214, 214, 214))
        for i, (nm, src, mir) in enumerate(order8):
            g = gifs[src][f].convert("RGB").resize((cell, cell), Image.NEAREST)
            if mir:
                g = g.transpose(Image.FLIP_LEFT_RIGHT)
            im.paste(g, ((i % 4) * cell, (i // 4) * cell))
        frames8.append(im)
    frames8[0].save(out / "walk3d_8dir.gif", save_all=True, append_images=frames8[1:], duration=90, loop=0)
    sheet = Image.new("RGB", (cell * 5, cell * 4), (214, 214, 214))
    for r, f in enumerate(range(0, n, max(1, n // 4))):
        for c, V in enumerate(["S", "SE", "E", "NE", "N"]):
            sheet.paste(gifs[V][f].convert("RGB").resize((cell, cell), Image.NEAREST), (c * cell, r * cell))
    sheet.save(out / "walk3d_sheet.png")
    print("done", out, "%.1fs" % (time.time() - t0), "schema_errors", errs)


if __name__ == "__main__":
    main(sys.argv[1:])
