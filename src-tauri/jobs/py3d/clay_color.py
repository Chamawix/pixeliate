"""Animate the PAINTED TripoSG mesh (mesh_paint.py) with the mannequin skeleton -> 128-px pixel sprites.

The colours are fixed texture samples on the faces (barycentric), so they follow the surface:
the walk is the heat-skinned clay walk of clay_anim.py (owner: "animer l'argile correctement"),
now with the Krea2 clay-sheet colours. The sprite step is the Idol v2 one, unchanged (area
downsample 512 -> 128, one 40-colour k-means palette for the clip, 1-px dark outline), so the
result compares 1:1 with skin_*/v2/walk_8dir_sheet.png.

Run with the Idol venv, same env as clay_anim.py (IDOL_SPEC, IDOL_CLIP):
  python clay_color.py <painted.npz> <registration.json> <out dir> [--shade 0.15] [--frames 16]
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import clay_anim as CA          # noqa: E402  (also puts the skin dir on sys.path)
import mn                       # noqa: E402
import mn_v2                    # noqa: E402
import animate as A1            # noqa: E402
import animate_v2 as AV         # noqa: E402

RENDER = mn_v2.RENDER_SIZE if hasattr(mn_v2, "RENDER_SIZE") else 512
EIGHT = [("S", 0), ("SE", 45), ("E", 90), ("NE", 135), ("N", 180), ("NW", -135), ("W", -90), ("SW", -45)]


def grid8_real(sprites, f, k, bg=AV.BG):
    cell = mn_v2.SPRITE_SIZE * k
    G = Image.new("RGB", (3 * cell + 8, 3 * cell + 8), (255, 255, 255))
    dr = ImageDraw.Draw(G)
    for r, row in enumerate(AV.GRID):
        for c, d in enumerate(row):
            x, y = c * (cell + 4), r * (cell + 4)
            if d is None:
                dr.text((x + 8, y + 8), "8 directions (all real), frame %d/16" % f, fill=(0, 0, 0))
                continue
            G.paste(AV.paste_on_bg(sprites[d][f]).resize((cell, cell), Image.NEAREST), (x, y))
            dr.text((x + 4, y + 2), d, fill=(200, 0, 0))
    return G


def render_color(P, N, rgb, az, ext, shade, size=RENDER):
    d, right, up = mn.camera_basis(az)
    sc = size / (2.0 * ext)
    x = P @ right * sc + size / 2.0
    y = size / 2.0 - P @ up * sc
    z = P @ d
    xi, yi = np.floor(x).astype(int), np.floor(y).astype(int)
    ok = (xi >= 0) & (xi < size) & (yi >= 0) & (yi < size)
    pix = yi[ok] * size + xi[ok]
    order = np.lexsort((-z[ok], pix))
    pix_s = pix[order]
    first = np.ones(len(pix_s), bool)
    first[1:] = pix_s[1:] != pix_s[:-1]
    sel = np.nonzero(ok)[0][order][first]
    pix_s = pix_s[first]
    col = rgb[sel].astype(np.float64)
    if shade > 0:
        nr = N[sel] / np.maximum(np.linalg.norm(N[sel], axis=1, keepdims=True), 1e-12)
        nr[(nr @ d) < 0] *= -1
        light = -0.45 * right + 0.6 * up + 0.66 * d
        light /= np.linalg.norm(light)
        lam = np.clip(nr @ light, 0, 1)
        col = col * (1.0 - shade + 2 * shade * lam)[:, None]
    img = np.ones((size * size, 3))
    img[pix_s] = np.clip(col, 0, 1)
    alpha = np.zeros(size * size, bool)
    alpha[pix_s] = True
    alpha = alpha.reshape(size, size)
    img = img.reshape(size, size, 3)
    full = ndimage.binary_fill_holes(ndimage.binary_closing(alpha, iterations=2)) & ndimage.binary_closing(alpha, iterations=2)
    full |= alpha
    holes = full & ~alpha
    if holes.any():                                   # stretched faces: fill from the covered neighbours
        acc = np.zeros_like(img)
        cnt = np.zeros((size, size))
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                a_ = np.roll(np.roll(alpha, dy, 0), dx, 1)
                acc += np.roll(np.roll(img, dy, 0), dx, 1) * a_[..., None]
                cnt += a_
        fill = acc / np.maximum(cnt, 1)[..., None]
        img[holes] = fill[holes]
    return img, full


# 17 normal directions: facing, 8 at 45 deg, 8 at 70 deg (pixel-art lighting reads as bands, not gradients)
_QD = [np.array([0.0, 0.0, 1.0])]
for _el in (np.radians(45), np.radians(70)):
    for _k in range(8):
        _t = _k * np.pi / 4
        _QD.append(np.array([np.sin(_el) * np.cos(_t), np.sin(_el) * np.sin(_t), np.cos(_el)]))
QDIRS = np.stack(_QD)


def write_maps(out, views, frames, sprites, nmaps, dmaps, alphas):
    """per sprite: normal_XX.png (RGB = n*0.5+0.5, x right, y up, z to the viewer, 17 quantised directions)
    and depth_XX.png (grey, 255 = nearest), same 128 px silhouette as the colour sprite; relight test sheet."""
    tests = []
    for nm, _ in views:
        d = out / "maps" / nm
        d.mkdir(parents=True, exist_ok=True)
        for f in range(len(frames)):
            a = alphas[nm][f]
            n128, a128 = mn_v2.area_downsample(nmaps[nm][f], a, mn_v2.SPRITE_SIZE)
            z128, _ = mn_v2.area_downsample(np.repeat(dmaps[nm][f][..., None], 3, 2), a, mn_v2.SPRITE_SIZE)
            spr = sprites[nm][f]
            on = spr[..., 3] > 0
            n = n128 * 2 - 1
            n /= np.maximum(np.linalg.norm(n, axis=2, keepdims=True), 1e-9)
            q = QDIRS[np.argmax(n.reshape(-1, 3) @ QDIRS.T, 1)].reshape(n.shape)
            inside = a128 >= 0.5
            q[~inside] = [0.0, 0.0, 1.0]                      # outline ring: facing
            nimg = np.zeros(spr.shape, np.uint8)
            nimg[..., :3] = np.clip((q * 0.5 + 0.5) * 255 + 0.5, 0, 255).astype(np.uint8)
            nimg[..., 3] = np.where(on, 255, 0)
            Image.fromarray(nimg, "RGBA").save(d / ("normal_%02d.png" % f))
            zi = np.zeros(spr.shape, np.uint8)
            zv = np.where(inside, z128[..., 0], 0.0)
            zi[..., :3] = np.clip(zv * 255, 0, 255).astype(np.uint8)[..., None]
            zi[..., 3] = np.where(on, 255, 0)
            Image.fromarray(zi, "RGBA").save(d / ("depth_%02d.png" % f))
            if f == 0:
                tests.append((nm, spr, q))
    # relight test: albedo x (ambient + 3-band diffuse), light turning around the sprite
    k, c = 2, 256
    lights = [(np.cos(t), np.sin(t), 0.6) for t in np.linspace(0, 2 * np.pi, 8, endpoint=False)]
    sheet = Image.new("RGB", ((len(lights) + 1) * c, len(tests) * c + 20), (255, 255, 255))
    dr = ImageDraw.Draw(sheet)
    dr.text((4, 2), "col 1 = sprite ; then a point light turning around it (arrow = from), 3 light bands", fill=(200, 0, 0))
    for r, (nm, spr, q) in enumerate(tests):
        sheet.paste(AV.paste_on_bg(spr).resize((c, c), Image.NEAREST), (0, 20 + r * c))
        for i, L in enumerate(lights):
            L = np.array(L) / np.linalg.norm(L)
            lam = np.clip(q @ L, 0, 1)
            band = np.where(lam > 0.66, 1.0, np.where(lam > 0.33, 0.72, 0.45))
            lit = spr.astype(np.float32).copy()
            lit[..., :3] = np.clip(lit[..., :3] * (0.35 + 0.85 * band[..., None]), 0, 255)
            im = AV.paste_on_bg(lit.astype(np.uint8)).resize((c, c), Image.NEAREST)
            dd = ImageDraw.Draw(im)
            cx, cy = c // 2, c // 2
            dd.line([cx + L[0] * 110, cy - L[1] * 110, cx + L[0] * 80, cy - L[1] * 80], fill=(255, 200, 0), width=5)
            sheet.paste(im, ((i + 1) * c, 20 + r * c))
        dr.text((4, 22 + r * c), nm, fill=(200, 0, 0))
    sheet.save(out / "relight_test.png")


# Blob clips (2026-11-25, owner: "un blob acide de bout en bout").  No skeleton: the whole jelly squashes and stretches
# about its ground contact (volume kept: width x 1/sqrt(height)), leans (shear, top moves most), and hops (lift).
# Keys: t in [0, 1) -> (height scale, lift in body heights, forward lean in body heights at the top).  Periodic cubic.
BLOB_CLIPS = {
    "idle": [(0.0, 1.0, 0.0, 0.0), (0.25, 1.045, 0.0, 0.015), (0.5, 1.0, 0.0, 0.0), (0.75, 0.955, 0.0, -0.015)],
    "hop": [(0.0, 1.0, 0.0, 0.0), (0.12, 0.82, 0.0, -0.04), (0.25, 1.16, 0.06, 0.07), (0.42, 1.06, 0.30, 0.04),
            (0.58, 1.0, 0.22, -0.01), (0.70, 0.80, 0.0, -0.05), (0.82, 1.07, 0.0, 0.02), (0.92, 0.97, 0.0, 0.0)],
}


def blob_setup(xyz, F, fi, B, kind, nfr):
    from scipy.interpolate import CubicSpline
    keys = BLOB_CLIPS[kind]
    tk = np.array([k[0] for k in keys] + [1.0])
    vals = np.array([k[1:] for k in keys] + [keys[0][1:]])
    spl = CubicSpline(tk, vals, bc_type="periodic")
    g = float(xyz[:, 1].max())                       # y is DOWN: the ground is the largest y
    H = g - float(xyz[:, 1].min())
    cx, cz = float(np.median(xyz[:, 0])), float(np.median(xyz[:, 2]))
    h = (g - xyz[:, 1]) / H                          # 0 at the ground, 1 at the top

    def deform(f, s=spl, n=None):
        sy, lift, lean = s((f % (n or nfr)) / (n or nfr))
        lift = max(float(lift), 0.0)
        sxz = 1.0 / np.sqrt(sy)
        P = xyz.copy()
        P[:, 1] = g - (g - xyz[:, 1]) * sy - lift * H
        P[:, 0] = cx + (xyz[:, 0] - cx) * sxz + lean * H * h ** 1.5
        P[:, 2] = cz + (xyz[:, 2] - cz) * sxz
        return P

    # one framing for every blob clip (idle and hop line up, ground at the same height): it fits the hop
    hop = BLOB_CLIPS["hop"]
    spl_h = CubicSpline(np.array([k[0] for k in hop] + [1.0]), np.array([k[1:] for k in hop] + [hop[0][1:]]), bc_type="periodic")
    allP = np.concatenate([deform(f, spl_h, 32) for f in range(32)])   # framing independent of --frames
    shift = np.array([cx, g - 0.72 * H, cz])
    ext = A1.half_extent(allP - shift, margin=1.08)

    def posed_samples(f):
        P = deform(f)
        VN = CA.vertex_normals(P, F)
        S_ = np.einsum("sk,skc->sc", B, (P - shift)[F[fi]])
        N_ = np.einsum("sk,skc->sc", B, VN[F[fi]])
        return S_, N_ / np.maximum(np.linalg.norm(N_, axis=1, keepdims=True), 1e-12)

    return posed_samples, shift, ext, {"frames": nfr}


def main(argv):
    pnt_p, reg_p, out = Path(argv[1]), Path(argv[2]), Path(argv[3])
    shade = float(argv[argv.index("--shade") + 1]) if "--shade" in argv else 0.15
    nfr = int(argv[argv.index("--frames") + 1]) if "--frames" in argv else 16
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    # 2026-12-02 --rig <clip|rest>: <painted.npz> is a rig_clay.py rig.npz (a mannequin spec skinned to its bones),
    # <registration.json> is ignored ("-"); the flow key is the REST pose (the pose Krea2 painted), not frame 0
    RIG = argv[argv.index("--rig") + 1] if "--rig" in argv else None
    BLOB = None
    if RIG:
        import rig_clay as RC
        posed_samples, shift, ext, clip, rgb, rig = RC.clay_setup(pnt_p, RIG, nfr, A1.half_extent)
        xyz = fi = rig.P
        print("[color] rig %s (%s) clip %s, %d samples" % (rig.sp.get("name"), rig.locomotion, RIG, len(fi)), flush=True)
    else:
        z = np.load(pnt_p)
        V0, F, fi, B, rgb = z["V"], z["F"], z["fi"], z["B"].astype(np.float64), z["rgb"]
        rj = json.loads(reg_p.read_text(encoding="utf-8"))
        R = np.array(rj["R_splat_to_mannequin"]); k = rj["scale_px_per_splat_unit"]; T = np.array(rj["translate_px"])
        xyz = V0 @ R.T * k + T
        if np.linalg.det(R) < 0:
            F = F[:, [0, 2, 1]]
        BLOB = argv[argv.index("--blob") + 1] if "--blob" in argv else None
    if RIG:
        pass
    elif BLOB:
        posed_samples, shift, ext, clip = blob_setup(xyz, F, fi, B, BLOB, nfr)
        print("[color] blob clip %s, %d verts, %d samples" % (BLOB, len(xyz), len(fi)), flush=True)
    else:
        sp, rest, s_man, T_man, ox, ground_u = mn.mannequin()
        clip = mn.CL.load(str(mn.CLIP))
        choice, bones, D = CA.seed_assign(xyz, rest, s_man, T_man)
        W = CA.weights_heat(V0, F, xyz, choice, bones, s_man, T_man)
        names = [b["name"] for b in bones]
        dom = W.argmax(1)
        foot_idx = np.nonzero(dom == names.index("foot"))[0]
        far_idx = np.nonzero(dom == names.index("far_foot"))[0]
        rest_ground = float(max(np.percentile(xyz[foot_idx, 1], CA.GROUND_PCT), np.percentile(xyz[far_idx, 1], CA.GROUND_PCT)))
        shift = np.array([np.median(xyz[:, 0]), (xyz[:, 1].max() + xyz[:, 1].min()) / 2.0, np.median(xyz[:, 2])])
        ext = A1.half_extent(xyz - shift, margin=1.25)
        print("[color] heat skin %d verts, %d samples (%.0fs)" % (len(xyz), len(fi), time.time() - t0), flush=True)

    views = mn_v2.VIEWS
    if "--eight" in argv:       # every direction rendered for real (the mesh is 3D): no mirrored sprites
        views = EIGHT
    frames = list(range(min(nfr, int(clip.get("frames", 16)))))
    rgbs = {nm: [] for nm, _ in views}
    alphas = {nm: [] for nm, _ in views}
    maps = "--maps" in argv
    nmaps = {nm: [] for nm, _ in views}
    dmaps = {nm: [] for nm, _ in views}

    if not BLOB and not RIG:
        def posed_samples(f):
            ang, root = mn.CL.angles_at(clip, f)
            posed, Rw = A1.pose_bones_R(rest, ang)
            P = CA.lbs(xyz, W, bones, posed, Rw, s_man, T_man)
            P[:, 1] += rest_ground - float(max(np.percentile(P[foot_idx, 1], CA.GROUND_PCT),
                                                np.percentile(P[far_idx, 1], CA.GROUND_PCT)))
            VN = CA.vertex_normals(P, F)
            S_ = np.einsum("sk,skc->sc", B, (P - shift)[F[fi]])
            N_ = np.einsum("sk,skc->sc", B, VN[F[fi]])
            return S_, N_ / np.maximum(np.linalg.norm(N_, axis=1, keepdims=True), 1e-12)

    if "--bake-from" in argv:
        # Krea-repainted ANIMATED frames (krea_strips.py) baked back onto the texture samples through the exact
        # mesh correspondence (no optical flow), then every frame is re-rendered: consistent by construction,
        # and the walk poses show surfaces the rest pose hides (inner thighs).
        kd = Path(argv[argv.index("--bake-from") + 1])
        min_fac = float(argv[argv.index("--bake-min-facing") + 1]) if "--bake-min-facing" in argv else 0.35
        azd = dict(EIGHT)
        best = np.zeros(len(fi)); newc = rgb.astype(np.float64).copy()
        for f in frames:
            todo = [(v.name, azd[v.name]) for v in sorted(kd.iterdir())
                    if v.is_dir() and v.name in azd and (v / ("f_%02d.png" % f)).exists()
                    and ("--bake-views" not in argv or v.name in argv[argv.index("--bake-views") + 1].split(","))]
            if not todo:
                continue
            S_, N_ = posed_samples(f)
            for vname, az in todo:
                kim = np.asarray(Image.open(kd / vname / ("f_%02d.png" % f)).convert("RGBA")).astype(np.float64) / 255.0
                inner = ndimage.binary_erosion(kim[..., 3] > 0.5, iterations=3)
                d_, right_, up_ = mn.camera_basis(az)
                sc = RENDER / (2.0 * ext)
                x = S_ @ right_ * sc + RENDER / 2.0
                y = RENDER / 2.0 - S_ @ up_ * sc
                z = S_ @ d_
                xi, yi = np.floor(x).astype(int), np.floor(y).astype(int)
                ok = (xi >= 0) & (xi < RENDER) & (yi >= 0) & (yi < RENDER)
                zb = np.full((RENDER, RENDER), -np.inf)
                np.maximum.at(zb, (yi[ok], xi[ok]), z[ok])
                zb = ndimage.maximum_filter(zb, size=3)
                vis = ok.copy()
                vis[ok] = (z[ok] >= zb[yi[ok], xi[ok]] - 2.0) & inner[yi[ok], xi[ok]]
                w = (N_ @ d_) * vis
                w[w < min_fac] = 0
                better = w > best
                newc[better] = kim[yi[better], xi[better], :3]
                best[better] = w[better]
            print("[bake] frame %d views %s: %.1f%% of samples from Krea" % (f, [t[0] for t in todo], 100 * (best > 0).mean()), flush=True)
        if "--bake-fill" in argv and (best > 0).any() and (best == 0).any():
            from scipy.spatial import cKDTree
            S_r, _ = posed_samples(frames[0])
            seen = best > 0
            _, j = cKDTree(S_r[seen]).query(S_r[~seen], k=8)
            newc[~seen] = newc[seen][j].mean(1)
            print("[bake] filled %.1f%% unseen samples from the nearest painted ones" % (100 * (~seen).mean()), flush=True)
        rgb = newc.astype(np.float32)

    flow = "--flow-maps" in argv       # 2026-11-25: per pixel, where this surface point sits in the KEY frame (exact,
    key0 = {}                          # from the mesh), to warp ONE Krea-painted key frame over a small-motion clip (idle)
    if flow:
        kf = int(argv[argv.index("--flow-key") + 1]) if "--flow-key" in argv else 0
        S0, _ = posed_samples(None if RIG else kf)
        sc = RENDER / (2.0 * ext)
        for nm, az in views:
            d_, right_, up_ = mn.camera_basis(az)
            x0 = S0 @ right_ * sc + RENDER / 2.0
            y0 = RENDER / 2.0 - S0 @ up_ * sc
            z0 = S0 @ d_
            xi, yi = np.floor(x0).astype(int), np.floor(y0).astype(int)
            ok = (xi >= 0) & (xi < RENDER) & (yi >= 0) & (yi < RENDER)
            zb = np.full((RENDER, RENDER), -np.inf)
            np.maximum.at(zb, (yi[ok], xi[ok]), z0[ok])
            zb = ndimage.maximum_filter(zb, size=3)
            vis = ok.copy()
            vis[ok] = z0[ok] >= zb[yi[ok], xi[ok]] - 4.0 / sc     # 4 pixel widths: slanted surfaces pass, the far side does not
            key0[nm] = np.stack([x0 / RENDER, y0 / RENDER, vis.astype(np.float64)], 1)
    for f in frames:
        S, N = posed_samples(f)
        for nm, az in views:
            img, a = render_color(S, N, rgb, az, ext, shade)
            if maps:      # 2.5D lighting maps: camera-space normal (encoded as colour) and depth, same z-buffer
                d_, right_, up_ = mn.camera_basis(az)
                nn = N / np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-12)
                nc = np.stack([nn @ right_, nn @ up_, nn @ d_], 1)
                nc[nc[:, 2] < 0] *= -1
                nimg, _ = render_color(S, N, nc * 0.5 + 0.5, az, ext, 0.0)
                zz = S @ d_
                zn = (zz - zz.min()) / max(np.ptp(zz), 1e-9)
                dimg, _ = render_color(S, N, np.repeat(zn[:, None], 3, 1), az, ext, 0.0)
                nmaps[nm].append(nimg.astype(np.float32)); dmaps[nm].append(dimg[..., 0].astype(np.float32))
            if flow:
                fimg, _ = render_color(S, N, key0[nm], az, ext, 0.0)
                fd = out / "flow" / nm
                fd.mkdir(parents=True, exist_ok=True)
                np.save(fd / ("f_%02d.npy" % f), fimg.astype(np.float32))
            rgbs[nm].append(img.astype(np.float32))
            alphas[nm].append(a.astype(np.float32))
        print("[color] frame %2d (%.0fs)" % (f, time.time() - t0), flush=True)

    if "--save-renders" in argv:          # the 512 renders, RGBA, for the Krea strip pass (krea_strips.py)
        for nm, _ in views:
            d = out / "renders" / nm
            d.mkdir(parents=True, exist_ok=True)
            for f in range(len(frames)):
                a = (alphas[nm][f] > 0.5)
                im = np.dstack([(np.clip(rgbs[nm][f], 0, 1) * 255).astype(np.uint8), (a * 255).astype(np.uint8)])
                Image.fromarray(im, "RGBA").save(d / ("f_%02d.png" % f))
    # palette for the whole clip, then sprites (Idol v2 sprite step)
    samples = np.concatenate([rgbs[nm][f][alphas[nm][f] >= 0.5] for nm, _ in views for f in range(len(frames))], 0)
    rng = np.random.default_rng(mn_v2.SEED)
    if len(samples) > 200000:
        samples = samples[rng.choice(len(samples), 200000, replace=False)]
    centres, _ = mn_v2.kmeans_rgb(samples, k=mn_v2.PALETTE_K, seed=mn_v2.SEED)
    sprites = {}
    for nm, _ in views:
        d = out / "sprites" / nm
        d.mkdir(parents=True, exist_ok=True)
        lst = []
        for f in range(len(frames)):
            rgb128, a128 = mn_v2.area_downsample(rgbs[nm][f], alphas[nm][f], mn_v2.SPRITE_SIZE)
            rgba, _ = AV.sprite_from(rgb128, a128, centres)
            Image.fromarray(rgba, "RGBA").save(d / ("sprite_%02d.png" % f))
            lst.append(rgba)
        sprites[nm] = lst
        ims = [Image.fromarray(s, "RGBA").resize((384, 384), Image.NEAREST) for s in lst]
        ims[0].save(out / ("walk_%s.gif" % nm), save_all=True, append_images=ims[1:], duration=100, loop=0, disposal=2)
    if maps:
        write_maps(out, views, frames, sprites, nmaps, dmaps, alphas)
    g8 = grid8_real if "--eight" in argv else AV.grid8
    g4 = [g8(sprites, f, 2) for f in AV.CMP_FRAMES if f < len(frames)]
    w, h = g4[0].size
    sheet = Image.new("RGB", (2 * w + 6, 2 * h + 6), (255, 255, 255))
    for i, g in enumerate(g4):
        sheet.paste(g, ((i % 2) * (w + 6), (i // 2) * (h + 6)))
    sheet.save(out / "walk_8dir_sheet.png")
    gs = [g8(sprites, f, 3) for f in range(len(frames))]
    gs[0].save(out / "walk_8dir.gif", save_all=True, append_images=gs[1:], duration=110, loop=0, disposal=2)
    # smooth 512 renders, 5 views x every other frame
    cell = 192
    sm = Image.new("RGB", (cell * len(frames[::2]) + 40, cell * len(views)), (255, 255, 255))
    dr = ImageDraw.Draw(sm)
    for r, (nm, _) in enumerate(views):
        dr.text((4, r * cell + 4), nm, fill=(200, 0, 0))
        for c, f in enumerate(frames[::2]):
            im = (np.where(alphas[nm][f][..., None] > 0.5, rgbs[nm][f], 0.84) * 255).astype(np.uint8)
            sm.paste(Image.fromarray(im).resize((cell, cell), Image.LANCZOS), (40 + c * cell, r * cell))
    sm.save(out / "color_walk_smooth.png")
    (out / "clay_color.json").write_text(json.dumps(dict(shade=shade, verts=len(xyz), samples=int(len(fi)),
                                                         frames=len(frames), seconds=round(time.time() - t0, 1)), indent=1))
    print("[color] done %.0fs -> %s" % (time.time() - t0, out), flush=True)


if __name__ == "__main__":
    main(sys.argv)
