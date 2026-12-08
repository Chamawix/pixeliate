"""register.py : bring the Idol Gaussian splat into the mannequin world (512-px units).

    python register.py                 # -> out/idol_probe/skin/register_check.png + registration.json

How the rotation is found
-------------------------
The fit (align_view.fit) gives, in the PLY's own coordinates:
  * the vertical axis   : up_axis / up_sign  -> the world "up" of the splat
  * the camera yaw      : yaw_deg            -> the camera direction of the input view
The input image is the SE view of the character (azimuth 45 = 3/4 front), so the character's forward
is the camera direction turned by 45 deg. Two candidates remain (the character faces down-right or
down-left in the input image); the face colour decides (skin patch of the head, offset towards the
screen right -> the character faces down-right).
The rotation R (splat -> mannequin) is then the unique proper rotation with
    R * forward_splat = +x   (mannequin forward)      R * up_splat = -y   (mannequin up, y is down)

Scale / translation
-------------------
uniform scale k so that the splat's 1st-99th percentile height (along up) matches the mannequin's
body height (primitive bbox in 512-px units), then a translation so that
    * the splat's lowest percentile sits on the mannequin's ground line,
    * the splat's mass centre in x / z sits on the mannequin's bone centre in x / z.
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
import mn  # noqa: E402

R = mn.R
AV = mn.AV
SKIN = mn.SKIN


# --------------------------------------------------------------------------- forward direction
def decide_forward(splat, d, right, up):
    """-> (forward unit vector in the splat frame, stats).  The face colour of the head decides the side."""
    xyz, rgb = splat["xyz"], splat["rgb"]
    u = xyz @ right
    v = xyz @ up
    r, g, b = rgb[:, 0], rgb[:, 1], rgb[:, 2]
    face = (r > 0.55) & (g > 0.40) & (b > 0.30) & (r > g) & (g > b) & ((r - g) < 0.40)
    head = v > np.percentile(v, 82)
    fh = head & face
    if fh.sum() < 20:
        raise RuntimeError("no skin-coloured Gaussians found in the head region")
    d_u = float(np.median(u[fh]) - np.median(u[head]))
    c, s = math.cos(math.radians(45.0)), math.sin(math.radians(45.0))
    f_right = c * d + s * right            # the character faces down-right in the input image
    f_left = c * d - s * right             # the character faces down-left
    forward = f_right if d_u > 0 else f_left
    stats = dict(n_face_in_head=int(fh.sum()), n_head=int(head.sum()),
                 head_u_median=round(float(np.median(u[head])), 5),
                 face_u_median=round(float(np.median(u[fh])), 5),
                 face_offset_u=round(d_u, 5),
                 decided="down-right (facing the screen right)" if d_u > 0 else "down-left (facing the screen left)",
                 candidate_phi_deg=round(math.degrees(math.atan2(forward[2], forward[0])), 2))
    return forward, stats


def rotation_for(forward, up_splat):
    """proper rotation splat -> mannequin: forward -> +x, up_splat -> -y."""
    f = np.asarray(forward, float)
    f = f / np.linalg.norm(f)
    u = np.asarray(up_splat, float)
    u = u / np.linalg.norm(u)
    w = np.cross(f, u)
    Ms = np.stack([f, u, w], 1)
    Mm = np.stack([np.array([1.0, 0.0, 0.0]), np.array([0.0, -1.0, 0.0]), np.array([0.0, 0.0, -1.0])], 1)
    return Mm @ Ms.T


# --------------------------------------------------------------------------- registration
def depth_boost(xyz, cov, opacity, rgb):
    """planner 2026-11-24: Idol reconstructs a single-image character too flat front-to-back
    (chibi: depth/width 0.32 head, 0.36 torso, 0.38 legs).  IDOL_DEPTH_SCALE="head,torso,legs"
    stretches mannequin x (= forward axis) about the per-height median x, with a factor that is
    piecewise linear in normalised height (head <=0.40, torso 0.50-0.70, legs >=0.80).
    Covariances get J cov J^T with J = diag(s(y), 1, 1).  Unset / "1,1,1" = unchanged."""
    import os as _os
    raw = _os.environ.get("IDOL_DEPTH_SCALE", "").strip()
    if not raw:
        if _os.environ.get("IDOL_SEAM_CLEAN", "1") == "1" and _os.environ.get("IDOL_SEAM_ALWAYS", "0") == "1":
            rgb2, n = seam_clean(xyz, rgb, np.asarray(opacity).ravel())
            return xyz, cov, rgb2, dict(n_seam_recoloured=n)
        return xyz, cov, rgb, None
    sh, st, sl = [float(v) for v in raw.split(",")]
    op = np.asarray(opacity).ravel()
    solid = op > 0.3
    y = xyz[:, 1]
    y0, y1 = np.percentile(y[solid], [1, 99])
    t = np.clip((y - y0) / max(y1 - y0, 1e-9), 0.0, 1.0)
    s = np.interp(t, [0.0, 0.40, 0.50, 0.70, 0.80, 1.0], [sh, sh, st, st, sl, sl])
    # per-height centre line: median x of the solid Gaussians in 40 bins, interpolated
    edges = np.linspace(0.0, 1.0, 41)
    mids, cx = [], []
    for a, b in zip(edges[:-1], edges[1:]):
        m = solid & (t >= a) & (t < b)
        if m.sum() >= 20:
            mids.append((a + b) / 2.0)
            cx.append(float(np.median(xyz[m, 0])))
    c = np.interp(t, mids, cx)
    u = xyz[:, 0] - c
    # core radius front / back per height (IDOL_DEPTH_CORE percentile of |u|, default 80):
    # inside the core u is stretched by s, outside it is only shifted (a nose keeps its length)
    q = float(_os.environ.get("IDOL_DEPTH_CORE", "80"))
    rf_m, rb_m, mid2 = [], [], []
    for a, b in zip(edges[:-1], edges[1:]):
        m = solid & (t >= a) & (t < b)
        mf, mb = m & (u > 0), m & (u < 0)
        if mf.sum() >= 10 and mb.sum() >= 10:
            mid2.append((a + b) / 2.0)
            rf_m.append(float(np.percentile(u[mf], q)))
            rb_m.append(float(np.percentile(-u[mb], q)))
    rf = np.interp(t, mid2, rf_m)
    rb = np.interp(t, mid2, rb_m)
    r = np.where(u > 0, rf, rb)
    au = np.abs(u)
    inside = au <= r
    f = np.where(inside, s * au, s * r + (au - r))
    out = xyz.copy()
    out[:, 0] = c + np.sign(u) * f
    s = np.where(inside, s, 1.0)
    J = np.zeros((len(s), 3, 3))
    J[:, 0, 0] = s
    J[:, 1, 1] = 1.0
    J[:, 2, 2] = 1.0
    cov2 = np.einsum("nij,njk,nlk->nil", J, cov, J)
    # fill: the front / back shells were thin along x, the stretch opens a gap between them that
    # shows the background in profile.  Thicken the core Gaussians along x by
    # IDOL_DEPTH_FILL * (s - 1) * r (std, px).
    fill = float(_os.environ.get("IDOL_DEPTH_FILL", "0"))
    if fill > 0:
        sig = fill * np.maximum(s - 1.0, 0.0) * r
        cov2[:, 0, 0] += sig * sig
    rgb2, n_seam = seam_clean(out, rgb, op, au / np.maximum(r, 1e-6))
    return out, cov2, rgb2, dict(head=sh, torso=st, legs=sl, core_pct=q, n_seam_recoloured=n_seam)


def seam_clean(xyz, rgb, op, rel_depth=None, k=12):
    """planner 2026-11-24: the input image had its outline stripped, which leaves a pale halo on
    the silhouette; Idol paints it on the rim Gaussians, i.e. on the silhouette seen from the input
    camera.  In profile that rim is the side seam (a white dotted line), and the depth stretch makes
    it more visible.  Recolour the pale low-saturation Gaussians within IDOL_RIM_PX (default 5) world
    px of the input-view silhouette edge with the median colour of their k nearest non-pale
    neighbours.  Interior whites (eyes, cuffs) are kept.  IDOL_SEAM_CLEAN=0 disables it;
    IDOL_INPUT_AZ (default 45) = the mannequin azimuth of the input camera."""
    import os as _os
    if _os.environ.get("IDOL_SEAM_CLEAN", "1") != "1":
        return rgb, 0
    from scipy.spatial import cKDTree
    from scipy import ndimage
    c = np.clip(rgb, 0.0, 1.0)
    mx, mn_ = c.max(1), c.min(1)
    sat = (mx - mn_) / np.maximum(mx, 1e-6)
    lum = c @ np.array([0.299, 0.587, 0.114])
    pale = (sat < float(_os.environ.get("IDOL_SEAM_SAT", "0.22"))) & (lum > float(_os.environ.get("IDOL_SEAM_LUM", "0.55")))
    solid = op > 0.3
    _d, right, up = mn.camera_basis(float(_os.environ.get("IDOL_INPUT_AZ", "45")))
    uv = np.stack([xyz @ right, xyz @ up], 1)
    res = 1.5                                               # world px per grid cell
    lo = uv[solid].min(0) - 10.0
    ij = np.floor((uv - lo) / res).astype(int)
    shape = tuple(ij[solid].max(0) + 12)
    occ = np.zeros(shape, bool)
    occ[ij[solid, 0], ij[solid, 1]] = True
    occ = ndimage.binary_closing(occ, iterations=2)
    occ = ndimage.binary_fill_holes(occ)
    dist = ndimage.distance_transform_edt(occ) * res        # inside distance to the edge, world px
    ijc = np.clip(ij, 0, np.array(shape) - 1)
    d_edge = dist[ijc[:, 0], ijc[:, 1]]
    rim = d_edge <= float(_os.environ.get("IDOL_RIM_PX", "5"))
    tgt = np.where(pale & rim & (op > 0.05))[0]
    src = (op > 0.05) & ~pale
    out = rgb.copy()
    if len(tgt) and src.sum() >= k:
        _, j = cKDTree(xyz[src]).query(xyz[tgt], k=k)
        out[tgt] = np.median(rgb[src][j], axis=1)
    return out, int(len(tgt))


def register(ply=mn.PLY, fit_json=mn.FIT, verbose=True):
    t0 = time.time()
    splat = R.read_ply(str(ply))
    fit = json.loads(Path(fit_json).read_text(encoding="utf-8"))
    d, right, up = AV.basis(fit["up_axis"], fit["up_sign"], math.radians(fit["yaw_deg"]))

    import os as _os
    if _os.environ.get("IDOL_FORWARD"):    # planner 2026-11-24: known facing (e.g. a TripoSG shape, faces +z)
        forward = np.array([float(v) for v in _os.environ["IDOL_FORWARD"].split(",")])
        forward = forward / np.linalg.norm(forward)
        fstats = dict(decided="IDOL_FORWARD", forward=forward.tolist(), candidate_phi_deg=0.0,
                      face_offset_u=0.0, n_face_in_head=0)
    else:
        forward, fstats = decide_forward(splat, d, right, up)                    # planner 2026-11-23: manual correction (deg, about the up axis) when the fit yaw is off
    off = float(_os.environ.get("IDOL_FWD_OFFSET", "0"))
    if off:
        k_ = np.asarray(up, float) / np.linalg.norm(up); t_ = math.radians(off)
        forward = forward * math.cos(t_) + np.cross(k_, forward) * math.sin(t_) + k_ * np.dot(k_, forward) * (1 - math.cos(t_))
        fstats["manual_offset_deg"] = off
    Rm = rotation_for(forward, up)

    xyz_rot = splat["xyz"] @ Rm.T
    cov_rot = np.einsum("ij,njk,lk->nil", Rm, splat["cov"], Rm)

    sp, rest, s_man, T_man, ox, ground_u = mn.mannequin()
    lo, hi = mn.prim_bbox_px(rest, s_man, T_man)
    bones_px = mn.bone_px(rest, s_man, T_man)
    bpts = np.array([p for pair in bones_px.values() for p in pair])

    # --- scale: the splat's 1-99 percentile height (along y, down) vs the mannequin's body height
    py1, py99 = np.percentile(xyz_rot[:, 1], [1, 99])
    k = float((hi[1] - lo[1]) / max(py99 - py1, 1e-9))
    # --- translation: feet on the ground line, mass centre on the bone centre (x, z)
    Tx = float(np.median(bpts[:, 0]) - k * np.median(xyz_rot[:, 0]))
    Ty = float(hi[1] - k * py99)                       # the lowest percentile sits on the ground
    Tz = float(np.median(bpts[:, 2]) - k * np.median(xyz_rot[:, 2]))
    T = np.array([Tx, Ty, Tz])

    xyz = xyz_rot * k + T
    cov = cov_rot * (k * k)
    xyz, cov, rgb_reg, dstats = depth_boost(xyz, cov, splat["opacity"], splat["rgb"])
    if dstats:
        fstats["depth_boost"] = dstats

    reg = dict(splat=dict(xyz=xyz, cov=cov, rgb=rgb_reg, opacity=splat["opacity"]),
               R=Rm, k=k, T=T, fit=fit, forward=forward, forward_stats=fstats,
               man=dict(scale=s_man, T=T_man, ox=ox, ground_u=ground_u, lo=lo, hi=hi),
               bones_px=bones_px, rest=rest, spec=sp)
    if verbose:
        print("[register] forward decision: %s  (face offset u = %+.5f, %d skin points in the head)"
              % (fstats["decided"], fstats["face_offset_u"], fstats["n_face_in_head"]))
        print("[register] forward in splat coords %s (phi = %.2f deg)" % (np.round(forward, 4), fstats["candidate_phi_deg"]))
        print("[register] R splat->mannequin:\n%s" % np.round(Rm, 5))
        print("[register] splat  x 1/50/99 px: %s" % np.round(np.percentile(xyz[:, 0], [1, 50, 99]), 1))
        print("[register] splat  y 1/50/99 px: %s" % np.round(np.percentile(xyz[:, 1], [1, 50, 99]), 1))
        print("[register] splat  z 1/50/99 px: %s" % np.round(np.percentile(xyz[:, 2], [1, 50, 99]), 1))
        print("[register] mannequin bone pts x 1/50/99: %s" % np.round(np.percentile(bpts[:, 0], [1, 50, 99]), 1))
        print("[register] mannequin bone pts y 1/50/99: %s" % np.round(np.percentile(bpts[:, 1], [1, 50, 99]), 1))
        print("[register] mannequin bone pts z 1/50/99: %s" % np.round(np.percentile(bpts[:, 2], [1, 50, 99]), 1))
        print("[register] mannequin body bbox (prims) lo %s hi %s  (ground y = %.1f)" % (np.round(lo, 1), np.round(hi, 1), hi[1]))
        print("[register] scale k = %.2f px per splat unit   translation T = %s" % (k, np.round(T, 1)))
        print("[register] %.1fs" % (time.time() - t0))
    return reg


# --------------------------------------------------------------------------- check image
def draw_check(reg, path=SKIN / "register_check.png", size=512):
    xyz = reg["splat"]["xyz"]
    rgb = reg["splat"]["rgb"]
    bones_px = reg["bones_px"]
    cols, _ = mn.core.palette(sorted({b["region"] for b in reg["rest"]}))

    # the registered splat lives in the 512-px mannequin canvas: draw it in place
    def canvas_panel(axis, title):
        im = Image.new("RGB", (size, size), (250, 250, 252))
        px = np.asarray(im).copy()
        sel = np.random.default_rng(7).choice(len(xyz), min(30000, len(xyz)), replace=False)
        col = (np.clip(rgb[sel] * 255, 0, 255)).astype(np.uint8)
        ix = np.clip(xyz[sel][:, axis].astype(int), 0, size - 2)
        iy = np.clip(xyz[sel][:, 1].astype(int), 0, size - 2)
        for dx in (0, 1):
            for dy in (0, 1):
                px[iy + dy, ix + dx] = col
        im = Image.fromarray(px)
        from PIL import ImageDraw
        dr = ImageDraw.Draw(im)
        for b in reg["rest"]:
            a, bpt = bones_px[b["name"]]
            c = cols.get(b["region"], (0, 0, 0))
            dr.line([(a[axis], a[1]), (bpt[axis], bpt[1])], fill=c, width=3)
            dr.ellipse([a[axis] - 3, a[1] - 3, a[axis] + 3, a[1] + 3], fill=c)
        dr.text((10, 10), title, fill=(20, 20, 20))
        dr.line([(0, 468), (size, 468)], fill=(220, 0, 0), width=1)
        dr.text((10, 26), "red = ground line y=468", fill=(200, 0, 0))
        return im

    side = canvas_panel(0, "SIDE  (x right, y down)")
    front = canvas_panel(2, "FRONT  (z right, y down)")
    sheet = Image.new("RGB", (size * 2, size), (255, 255, 255))
    sheet.paste(side, (0, 0))
    sheet.paste(front, (size, 0))
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    sheet.save(path)
    return path


def draw_view_overlay(reg, path=SKIN / "register_views.png", size=256, half_extent=240.0):
    """the 5 mannequin views of the registered rest pose, with the bones drawn on top."""
    from PIL import ImageDraw
    xyz = reg["splat"]["xyz"]
    s_man, T_man = reg["man"]["scale"], reg["man"]["T"]
    shift = np.array([np.median(xyz[:, 0]), (reg["man"]["hi"][1] + reg["man"]["lo"][1]) / 2.0, np.median(xyz[:, 2])])
    splat = dict(xyz=xyz - shift, cov=reg["splat"]["cov"], rgb=reg["splat"]["rgb"], opacity=reg["splat"]["opacity"])
    cols, _ = mn.core.palette(sorted({b["region"] for b in reg["rest"]}))
    strip = Image.new("RGB", (size * 5, size), (255, 255, 255))
    for i, (name, az) in enumerate((("S", 0), ("SE", 45), ("E", 90), ("NE", 135), ("N", 180))):
        img, _ = mn.render_view(splat, az, size, half_extent)
        im = Image.fromarray(img)
        dr = ImageDraw.Draw(im)
        for b in reg["rest"]:
            a = np.asarray(b["start"], float) * s_man + T_man - shift
            e = np.asarray(b["end"], float) * s_man + T_man - shift
            c = cols.get(b["region"], (0, 0, 0))
            ax, ay = mn.project(a, az, size, half_extent)
            bx, by = mn.project(e, az, size, half_extent)
            dr.line([ax, ay, bx, by], fill=c, width=2)
            dr.ellipse([ax - 3, ay - 3, ax + 3, ay + 3], fill=c)
        dr.text((8, 8), name, fill=(0, 0, 0))
        strip.paste(im, (i * size, 0))
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    strip.save(path)
    return path


def main():
    reg = register()
    p = draw_check(reg)
    pv = draw_view_overlay(reg)
    out = {
        "ply": str(mn.PLY), "fit": reg["fit"],
        "forward_splat": [round(float(v), 6) for v in reg["forward"]],
        "forward_stats": reg["forward_stats"],
        "R_splat_to_mannequin": np.round(reg["R"], 6).tolist(),
        "scale_px_per_splat_unit": round(reg["k"], 4),
        "translate_px": np.round(reg["T"], 2).tolist(),
        "mannequin": dict(scale_px_per_u=reg["man"]["scale"], translate_px512=np.round(reg["man"]["T"], 2).tolist(),
                          ground_y=reg["man"]["hi"][1], body_bbox_lo=np.round(reg["man"]["lo"], 1).tolist(),
                          body_bbox_hi=np.round(reg["man"]["hi"], 1).tolist()),
        "check_image": str(p),
        "view_overlay_image": str(pv),
    }
    (SKIN / "registration.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print("[register] wrote", p)
    print("[register] wrote", pv)
    print("[register] wrote", SKIN / "registration.json")


if __name__ == "__main__":
    main()
