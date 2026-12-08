"""mannequin.core : GENERIC creature mannequin from a declarative spec (skeleton graph + primitives). numpy only, CPU only, no model.

    spec (dict, see schema/creature_spec.schema.json)  ->  expand()  ->  bones (3D, mirrored twins)  ->  build()  ->  Mannequin
    Mannequin.views[<V>] : labels (512,512) uint8 (0 = background, idx = position in Mannequin.regions + 1), depth (512,512) float32 (nearness, nan =
                           background), joints {bone: {start:[x,y], end:[x,y]}} in 512 canvas px, draw_order [region, ...] back to front.

Conventions (identical to archer_hd_v3/body_template3d.py so the validated views / rig code read the same files):
  world axes: x = forward (the creature faces +x = right in the E view), y = DOWN, z = towards the camera of the E view. "near" (right side) = +z,
  "far" (left side) = -z, far twins are named "far_<name>", far colours = near colour x FAR_K. Camera angles (deg, rotation of the camera around the
  vertical axis through the origin x, from the FRONT view): S 0, SE 45, E 90, NE 135, N 180; W / SW / NW = horizontal flips of E / SE / NE.
  Canvas 512 px (= 4 x the 128 px sprite canvas); spec lengths are in free units "u" (1 u ~ one head height by convention), the fit step scales the
  rest pose so that its height = height_px128 * 4 px, then places it on the ground line (lowest ground-contact primitive = origin y).
"""
from __future__ import annotations

import colorsys
import math

import numpy as np

W = 512
SCALE = 4                                       # 512 / 128
ANGLES = (0, 45, 90, 135, 180)
VIEW_NAME = {0: "S", 45: "SE", 90: "E", 135: "NE", 180: "N"}
FAR_K = 0.72
T0 = 400.0


# ------------------------------------------------------------------ primitives (px, arrays x, y, z)
def _round_cone(px, py, pz, a, b, r1, r2):
    ba = np.array(b, float) - np.array(a, float)
    l2 = float(ba @ ba)
    rr = r1 - r2
    a2 = l2 - rr * rr
    il2 = 1.0 / l2
    pa = np.stack([px - a[0], py - a[1], pz - a[2]], -1)
    y = pa @ ba
    z = y - l2
    x2 = ((pa * l2 - y[:, None] * ba) ** 2).sum(-1)
    y2 = y * y * l2
    z2 = z * z * l2
    k = np.sign(rr) * rr * rr * x2
    d_top = np.sqrt(x2 + z2) * il2 - r2
    d_bot = np.sqrt(x2 + y2) * il2 - r1
    d_mid = (np.sqrt(np.maximum(x2 * a2 * il2, 0)) + y * rr) * il2 - r1
    return np.where(np.sign(z) * a2 * z2 > k, d_top, np.where(np.sign(y) * a2 * y2 < k, d_bot, d_mid))


class Capsule:
    """tapered capsule a -> b (3D points), radii r0, r1 in the cross-section, elliptic: depth-axis radius = kz * r (z squeezed about the segment's mid z)"""
    def __init__(self, a, b, r0, r1, kz=1.0):
        a, b = np.array(a, float), np.array(b, float)
        L = float(np.linalg.norm(b - a))
        if L < 1e-3:                                   # degenerate -> sphere
            b = a + np.array([0.0, 1e-2 * max(r0, r1, 1), 0.0])
            L = float(np.linalg.norm(b - a))
        if abs(r0 - r1) > 0.92 * L:                    # round cone formula needs |dr| < L: shrink the small end
            if r0 > r1:
                r1 = r0 - 0.92 * L
            else:
                r0 = r1 - 0.92 * L
        self.a, self.b, self.r0, self.r1, self.kz = a, b, r0, r1, kz
        self.zc = (a[2] + b[2]) / 2
        self.sph = ((a + b) / 2, L / 2 + max(r0, r1) * max(1.0, kz))
        e = np.array([max(r0, r1), max(r0, r1), max(r0, r1) * kz])
        self.bbox = (np.minimum(a, b) - e, np.maximum(a, b) + e)

    def sd(self, x, y, z):
        d = _round_cone(x, y, (z - self.zc) / self.kz, (self.a[0], self.a[1], (self.a[2] - self.zc) / self.kz),
                        (self.b[0], self.b[1], (self.b[2] - self.zc) / self.kz), self.r0, self.r1)
        return d * min(1.0, self.kz)


def euler(rot):
    rx, ry, rz = (math.radians(v) for v in rot)
    c1, s1, c2, s2, c3, s3 = math.cos(rx), math.sin(rx), math.cos(ry), math.sin(ry), math.cos(rz), math.sin(rz)
    Rx = np.array([[1, 0, 0], [0, c1, -s1], [0, s1, c1]])
    Ry = np.array([[c2, 0, s2], [0, 1, 0], [-s2, 0, c2]])
    Rz = np.array([[c3, -s3, 0], [s3, c3, 0], [0, 0, 1]])
    return Rz @ Ry @ Rx


def bone_frame(d):
    """columns e1 = bone direction, e2 = in-plane width axis, e3 = thickness axis (~ world z)"""
    e1 = np.array(d, float)
    e1 /= np.linalg.norm(e1) + 1e-12
    ref = np.array([0.0, 0.0, 1.0]) if abs(e1[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    e3 = ref - (ref @ e1) * e1
    e3 /= np.linalg.norm(e3)
    e2 = np.cross(e3, e1)
    return np.stack([e1, e2, e3], 1)


class Ellipsoid:
    def __init__(self, c, r, R=None):
        self.c, self.r = np.array(c, float), np.maximum(np.array(r, float), 1e-6)
        self.R = np.eye(3) if R is None else R
        self.sph = (self.c, float(self.r.max()))
        h = np.sqrt(((self.R * self.r[None, :]) ** 2).sum(1))
        self.bbox = (self.c - h, self.c + h)

    def sd(self, x, y, z):
        q = np.stack([x - self.c[0], y - self.c[1], z - self.c[2]], -1) @ self.R
        k0 = np.linalg.norm(q / self.r, axis=-1)
        k1 = np.linalg.norm(q / (self.r * self.r), axis=-1)
        return np.where(k1 > 1e-9, k0 * (k0 - 1.0) / np.maximum(k1, 1e-9), -self.r.min())


class RBox:
    """oriented rounded box (flattened box: fins, ears, flukes, tail blades), half extents h, corner rounding rd"""
    def __init__(self, c, h, rd, R):
        self.c, self.h, self.R = np.array(c, float), np.maximum(np.array(h, float), 1e-6), R
        self.rd = min(rd, float(self.h.min()) * 0.98)
        e = np.abs(self.R) @ self.h
        self.sph = (self.c, float(np.linalg.norm(self.h)))
        self.bbox = (self.c - e, self.c + e)

    def sd(self, x, y, z):
        q = np.abs(np.stack([x - self.c[0], y - self.c[1], z - self.c[2]], -1) @ self.R) - (self.h - self.rd)
        return np.linalg.norm(np.maximum(q, 0), axis=-1) + np.minimum(q.max(-1), 0) - self.rd


def _poly_sdf(px, py, V):
    d = np.full(px.shape, 1e18)
    s = np.ones(px.shape)
    n = len(V)
    for i in range(n):
        a, b = V[i], V[(i + 1) % n]
        e = (b[0] - a[0], b[1] - a[1])
        ee = e[0] ** 2 + e[1] ** 2 + 1e-12
        wx, wy = px - a[0], py - a[1]
        t = np.clip((wx * e[0] + wy * e[1]) / ee, 0.0, 1.0)
        dx, dy = wx - e[0] * t, wy - e[1] * t
        d = np.minimum(d, dx * dx + dy * dy)
        c1, c2, c3 = py >= a[1], py < b[1], e[0] * wy > e[1] * wx
        s = np.where((c1 & c2 & c3) | (~c1 & ~c2 & ~c3), -s, s)
    return s * np.sqrt(d)


class Pillow:
    """side-view polygon (x, y) with thickness |z - zc| <= hz(y) * quarter-circle roll-off over `rr` px from the edge (side silhouette = the polygon)"""
    def __init__(self, poly, zc, hz, rr, prof=None):
        self.V = [tuple(map(float, p)) for p in poly]
        self.zc, self.hz, self.rr, self.prof = zc, hz, max(rr, 1e-6), prof
        P = np.array(self.V)
        lo, hi = P.min(0), P.max(0)
        self.bbox = (np.array([lo[0], lo[1], zc - hz]), np.array([hi[0], hi[1], zc + hz]))
        c = (self.bbox[0] + self.bbox[1]) / 2
        self.sph = (c, float(np.linalg.norm(self.bbox[1] - c)))

    def sd(self, x, y, z):
        d2 = _poly_sdf(x, y, self.V)
        u = np.maximum(-d2, 0.0)
        hz = self.hz if self.prof is None else self.hz * np.interp(y, self.prof[0], self.prof[1])
        h = hz * np.sqrt(np.maximum(0.0, 1.0 - (1.0 - np.minimum(u / self.rr, 1.0)) ** 2))
        dz = np.abs(z - self.zc)
        ins = dz - h
        return np.where(d2 > 0, np.hypot(np.maximum(d2, 0.0), dz), np.where(ins > 0, ins * 0.55, ins))


# ------------------------------------------------------------------ spec -> bones -> primitives
def _v(x):
    return np.array(x, float)


def expand(spec):
    """-> list of bone instances in topological order: dict(name, base, twin, region, parent, start, end, dir, len, prims, rank, limits, side, sgn).
    Positions in spec units u; near = +z; mirror creates 'far_<name>' (z negated, optional extra twin offset)."""
    bones = {b["name"]: b for b in spec["bones"]}
    order, seen = [], set()

    def visit(n):
        if n in seen:
            return
        seen.add(n)
        p = bones[n].get("parent")
        if p:
            visit(p)
        order.append(n)
    for n in bones:
        visit(n)
    inst, out = {}, []
    for n in order:
        b = bones[n]
        mir = b.get("mirror")
        tw = (mir.get("dx", 0.0), mir.get("dy", 0.0)) if isinstance(mir, dict) else (0.0, 0.0)
        for twin in ([False, True] if mir else [False]):
            nm = ("far_" + n) if twin else n
            sgn = -1.0 if twin else 1.0
            par = b.get("parent")
            if par:
                pn = ("far_" + par) if (twin and bones[par].get("mirror")) else par
                pe = inst[pn]["end"]
            else:
                pn, pe = None, np.zeros(3)
            off = _v(b.get("offset", [0, 0, 0]))
            at = _v(b.get("at", [0, 0, 0])) if not par else np.zeros(3)
            m3 = np.array([1, 1, sgn])
            start = pe + at * m3 + off * m3
            if twin:
                start = start + np.array([tw[0], tw[1], 0.0])
            d = _v(b.get("dir", [0, 1, 0])) * m3
            d = d / (np.linalg.norm(d) + 1e-12)
            L = float(b.get("len", 0.0))
            region = b.get("region") or n
            rank = b.get("rank")
            frank = b.get("far_rank", None if rank is None else rank - 0.5)
            I = dict(name=nm, base=n, twin=twin, region=("far_" + region) if twin else region, parent=pn, start=start, end=start + d * L, dir=d, len=L,
                     prims=b.get("prims", []), rank=(frank if twin else rank), limits=b.get("limits"), side=("left" if twin else ("right" if mir else "center")),
                     sgn=sgn)
            inst[nm] = I
            out.append(I)
    return out


def make_prims(bone, s, T):
    """primitives (px objects) of one bone instance; world u -> px: p * s + T"""
    sg, S = bone["sgn"], s
    T = np.array(T, float)
    a, d, L = bone["start"], bone["dir"], bone["len"]
    res = []
    for p in bone["prims"]:
        t = p.get("t", "capsule")
        off = _v(p.get("off", [0, 0, 0])) * np.array([1, 1, sg])
        if t == "capsule":
            t0, t1 = p.get("t0", 0.0), p.get("t1", 1.0)
            r0 = p.get("r0", p.get("r", 0.2))
            r1 = p.get("r1", p.get("r", r0))
            res.append(Capsule((a + d * L * t0 + off) * S + T, (a + d * L * t1 + off) * S + T, r0 * S, r1 * S, p.get("kz", 1.0)))
        elif t in ("ellipsoid", "box"):
            c = a + d * L * p.get("c", 0.5) + off
            rot = _v(p.get("rot", [0, 0, 0]))
            if bone["twin"]:
                rot = rot * np.array([-1, -1, 1])           # reflection z -> -z: rotations about x and y flip, about z stays
            R0 = bone_frame(d) if p.get("align", t == "box") else np.eye(3)
            R = euler(rot) @ R0
            if t == "ellipsoid":
                res.append(Ellipsoid(c * S + T, _v(p.get("r", [0.3, 0.3, 0.3])) * S, R))
            else:
                res.append(RBox(c * S + T, _v(p.get("h", [0.3, 0.2, 0.05])) * S, p.get("round", 0.03) * S, R))
        elif t == "pillow":
            poly = [(a[0] * S + T[0] + q[0] * S, a[1] * S + T[1] + q[1] * S) for q in p["poly"]]
            prof = p.get("hz_profile")
            if prof:
                prof = ([a[1] * S + T[1] + y * S for y, _ in prof], [k for _, k in prof])
            res.append(Pillow(poly, (a[2] + p.get("z", 0.0) * sg) * S + T[2], p.get("hz", 0.3) * S, p.get("round", 0.2) * S, prof))
        else:
            raise ValueError("unknown primitive " + str(t))
    return res


# ------------------------------------------------------------------ rendering
def render(prims, rpos, angle_deg, cx, bias_k):
    """prims [(region, primitive)], rpos region -> rank position. Per-primitive sphere tracing inside its projected bounding sphere, z-buffer with the
    same tie rule as body_template3d (a higher rank wins when its surface is less than bias_k * rank gap behind).
    -> labels (rank position + 1), nearness (T0 - t, larger = nearer the camera)"""
    a = math.radians(angle_deg)
    cam = np.array([math.cos(a), 0.0, math.sin(a)])
    rv = np.array([math.sin(a), 0.0, -math.cos(a)])
    best = np.full((W, W), 1e9)
    lab = np.zeros((W, W), np.uint8)
    near = np.full((W, W), np.nan, np.float32)
    dirv = -cam
    for reg, pr in prims:
        c, R = pr.sph
        uc = rv[0] * (c[0] - cx) + rv[2] * c[2] + cx
        x0, x1 = int(max(0, math.floor(uc - R - 1))), int(min(W, math.ceil(uc + R + 2)))
        y0, y1 = int(max(0, math.floor(c[1] - R - 1))), int(min(W, math.ceil(c[1] + R + 2)))
        if x1 <= x0 or y1 <= y0:
            continue
        gy, gx = np.mgrid[y0:y1, x0:x1]
        u = gx.ravel() + 0.5 - cx
        v = gy.ravel() + 0.5
        org = np.stack([cx + rv[0] * u + cam[0] * T0, v + cam[1] * T0, rv[2] * u + cam[2] * T0], -1)
        oc = c[None, :] - org
        tc = oc @ dirv
        perp2 = (oc * oc).sum(-1) - tc * tc
        ok = perp2 < R * R
        half = np.sqrt(np.maximum(R * R - perp2, 0))
        t = np.where(ok, tc - half, 0.0)
        tmax = np.where(ok, tc + half, -1.0)
        alive = ok.copy()
        hit = np.zeros(u.size, bool)
        for _ in range(70):
            ids = np.nonzero(alive)[0]
            if ids.size == 0:
                break
            p = org[ids] + t[ids, None] * dirv
            d = pr.sd(p[:, 0], p[:, 1], p[:, 2])
            h = d < 0.15
            hit[ids[h]] = True
            alive[ids[h]] = False
            t[ids] += np.maximum(d, 0.08) * 0.8
            alive[ids[t[ids] > tmax[ids]]] = False
        ids = np.nonzero(hit)[0]
        if ids.size == 0:
            continue
        key = t[ids] - bias_k * rpos[reg]
        py, px_ = gy.ravel()[ids], gx.ravel()[ids]
        win = key < best[py, px_]
        py, px_, key, tt = py[win], px_[win], key[win], t[ids][win]
        best[py, px_] = key
        lab[py, px_] = rpos[reg] + 1
        near[py, px_] = (T0 - tt).astype(np.float32)
    return lab, near


def project(pt, angle_deg, cx):
    a = math.radians(angle_deg)
    rv = np.array([math.sin(a), 0.0, -math.cos(a)])
    return [round(float(rv[0] * (pt[0] - cx) + rv[2] * pt[2] + cx), 1), round(float(pt[1]), 1)]


def palette(regions):
    """neutral categorical theme: golden-angle hues, alternating saturation / value; far twins x FAR_K. -> {region: (r,g,b)}, {region: grey}"""
    cols, greys = {}, {}
    base = [r for r in regions if not r.startswith("far_")]
    for i, r in enumerate(base):
        h = (i * 0.381966) % 1.0
        cols[r] = tuple(int(255 * c) for c in colorsys.hsv_to_rgb(h, 0.52 if i % 2 else 0.40, 0.92 if i % 3 else 0.80))
        greys[r] = int(round(44 + 200 * ((i * 0.618034) % 1.0)))
    for r in regions:
        if r.startswith("far_"):
            b = r[4:]
            cols[r] = tuple(int(round(v * FAR_K)) for v in cols.get(b, (128, 128, 128)))
            greys[r] = int(round(greys.get(b, 128) * FAR_K))
    return cols, greys


def colourise(labels, colours):
    """-> (flat, guide): soft guide, same shading as body_template (two value blocks per mass + blur). colours[i-1] = RGB of label i"""
    from PIL import Image, ImageFilter
    from scipy import ndimage
    flat = np.full((W, W, 3), 255, np.uint8)
    for i, c in enumerate(colours, 1):
        flat[labels == i] = c
    out = flat.astype(np.float32)
    for i in range(1, len(colours) + 1):
        m = labels == i
        if m.sum() < 200:
            continue
        ul = ndimage.shift(m.astype(np.uint8), (-9, -9), order=0, mode="constant") > 0
        dr = ndimage.shift(m.astype(np.uint8), (9, 9), order=0, mode="constant") > 0
        dark, light = m & ~ul, m & ~dr
        out[dark] *= 0.86
        out[light & ~dark] = out[light & ~dark] * 0.92 + 255 * 0.08
    fg = labels > 0
    shaded = flat.astype(np.float32)
    shaded[fg] = np.clip(out[fg], 0, 255)
    blur = np.asarray(Image.fromarray(shaded.astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.6)))
    near = ndimage.binary_dilation(fg, iterations=2)
    return flat, np.where(near[..., None], blur, 255).astype(np.uint8)


class Mannequin:
    pass


def build(spec, angles=ANGLES):
    """spec (validated / repaired) -> Mannequin: regions, fit, colours, views{V: labels, depth, flat, guide, grey, joints, draw_order}"""
    bones = expand(spec)
    ones = []
    for b in bones:
        ones += [(b, p) for p in make_prims(b, 1.0, (0, 0, 0))]
    if not ones:
        raise ValueError("spec has no primitive")
    gnames = set(spec.get("ground_contact") or [])
    lo = np.min([p.bbox[0] for _, p in ones], 0)
    hi = np.max([p.bbox[1] for _, p in ones], 0)
    s = spec["height_px128"] * SCALE / max(hi[1] - lo[1], 1e-6)
    wd = (hi[0] - lo[0]) * s
    wmax = spec.get("max_width_px128", 120) * SCALE
    shrunk = wd > wmax
    if shrunk:
        s *= wmax / wd
    gb = [p.bbox[1][1] for b, p in ones if (b["name"] in gnames or b["base"] in gnames)]
    bottom = max(gb) if gb else hi[1]
    ox, oy = spec.get("origin_px128", [64, 117])
    ox, oy = ox * SCALE, oy * SCALE
    tx = ox - (0.0 if spec.get("anchor", "bbox") == "origin" else (lo[0] + hi[0]) / 2 * s)
    T = (tx, oy - bottom * s, 0.0)
    order = {}
    for i, b in enumerate(bones):
        if b["region"] not in order:
            order[b["region"]] = b["rank"] if b["rank"] is not None else (i * 10 + (0 if b["twin"] else 5))
    regions = sorted(order, key=lambda r: order[r])
    rpos = {r: i for i, r in enumerate(regions)}
    bias_k = min(0.6, 10.0 / max(len(regions), 1))
    prims = [(b["region"], p) for b in bones for p in make_prims(b, s, T)]
    cols, greys = palette(regions)
    for r in regions:
        base = r[4:] if r.startswith("far_") else r
        if base in (spec.get("theme") or {}):
            c = spec["theme"][base]
            cols[r] = tuple(c) if r == base else tuple(int(round(v * FAR_K)) for v in c)
    M = Mannequin()
    M.spec, M.bones, M.regions, M.colours, M.greys, M.cx = spec, bones, regions, cols, greys, ox
    M.fit = dict(scale_px_per_u=round(s, 3), shrunk_to_max_width=bool(shrunk), height_px512=round(float((hi[1] - lo[1]) * s), 1),
                 width_px512=round(float(wd), 1), translate_px512=[round(float(v), 2) for v in T], rank_bias_k=round(bias_k, 3))
    M.views = {}
    col_list = [cols[r] for r in regions]
    grey_list = [(greys[r],) * 3 for r in regions]
    for ang in angles:
        lab, near = render(prims, rpos, ang, ox, bias_k)
        flat, guide = colourise(lab, col_list)
        _, gguide = colourise(lab, grey_list)
        joints = {b["name"]: dict(start=project(b["start"] * s + np.array(T), ang, ox), end=project(b["end"] * s + np.array(T), ang, ox)) for b in bones}
        ordv = sorted((float(np.nanmean(near[lab == i + 1])), r) for i, r in enumerate(regions) if (lab == i + 1).any())
        M.views[VIEW_NAME[ang]] = dict(angle=ang, labels=lab, depth=near, flat=flat, guide=guide, grey=gguide, joints=joints, draw_order=[r for _, r in ordv])
    return M
