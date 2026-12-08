"""animate_v2.py : v2 animation of the Idol splat + the pixel-art sprites.

    python animate_v2.py              # the whole clip (16 frames x 5 views)
    python animate_v2.py --frames 2   # a quick check (2 frames)

Pipeline
--------
1. the v2 skin (skin_v2.npz): the floaters are out, the joints are soft (a Gaussian near a
   joint is a blend of the two bones of that joint).
2. per frame: forward kinematics -> the linear blend of the bone transforms -> the GROUND
   PLANT on the real splat feet (the 2nd percentile of the lowest foot is put back on the
   rest ground level) -> the 5 views rendered at 512 px on white.
3. the pixel sprite: the 512-px render is area-downsampled to 128, the alpha comes from the
   render coverage (threshold 0.5), the colours are quantised to a 40-colour palette
   computed ONCE for the whole clip (k-means in RGB, fixed seed) and a 1-px dark outline is
   drawn around the silhouette.
4. the deliverables: the per-view gifs, the 8-direction sheet + gif (same layout as
   out/characters/archer_chibi_generic/walks/walk_8dir_sheet.png), the v1|v2 comparison
   sheet and the elbow / knee zooms.

Outputs: out/idol_probe/skin/v2/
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
import mn
import mn_v2
import register as REG
import skin as SK
import skin_v2 as S2
import animate as A1

GRID = [["NW", "N", "NE"], ["W", None, "E"], ["SW", "S", "SE"]]   # the reference sheet layout
MIR = {"W": "E", "SW": "SE", "NW": "NE"}
BG = (214, 214, 214)
CMP_FRAMES = [0, 4, 8, 12]
GROUND_PCT = 98.0       # "the 2nd-percentile lowest point" = the 2% lowest (the world is y-down)


# --------------------------------------------------------------------------- the v2 transform
def transform_frame(data, posed, Rw, bones, s, T):
    """the linear blend of the bone transforms.

    pos = sum_b w_b * (Rw_b @ (p - rest_start_b) + posed_start_b)
    the covariance is rotated with the DOMINANT bone (the biggest weight).
    """
    xyz = data["xyz"]
    cov_rest = data["cov"]
    dom, b2, b3 = data["bone"], data["bone2"], data["bone3"]
    w2, w3 = data["w2"], data["w3"]
    posed_by = {b["name"]: b for b in posed}
    n = len(xyz)
    pos = np.zeros((n, 3))
    cov = np.zeros_like(cov_rest)
    dw = (1.0 - w2 - w3).astype(np.float32)

    for i, b in enumerate(bones):
        idx = np.nonzero(dom == i)[0]
        if not len(idx):
            continue
        M = Rw[b["name"]]
        rs = np.asarray(b["start"], float) * s + T
        ps = np.asarray(posed_by[b["name"]]["start"], float) * s + T
        pos[idx] = dw[idx][:, None] * ((xyz[idx] - rs) @ M.T + ps)
        cov[idx] = np.einsum("ij,njk,lk->nil", M, cov_rest[idx], M)
    for bidx, w in ((b2, w2), (b3, w3)):
        m = w > 0
        if not m.any():
            continue
        for i, b in enumerate(bones):
            idx = np.nonzero(m & (bidx == i))[0]
            if not len(idx):
                continue
            M = Rw[b["name"]]
            rs = np.asarray(b["start"], float) * s + T
            ps = np.asarray(posed_by[b["name"]]["start"], float) * s + T
            pos[idx] += w[idx][:, None] * ((xyz[idx] - rs) @ M.T + ps)
    return pos, cov


def plant_on_feet(pos, foot_idx, far_idx, ground_y):
    """shift the whole character down/up so that the lowest point of the stance foot sits on
    the rest ground level.

    The world is y-DOWN, so "the 2nd-percentile lowest point" = the 2% lowest = the 98th
    percentile of y (the foot's Gaussians are half boot-sole, half boot-shell: the 2nd
    percentile of y would fall in the sparse upper tail of the shell, which is not the ground).

    -> (dy, the name of the stance foot)
    """
    pf = float(np.percentile(pos[foot_idx, 1], GROUND_PCT)) if len(foot_idx) else -1e9
    pr = float(np.percentile(pos[far_idx, 1], GROUND_PCT)) if len(far_idx) else -1e9
    if pf >= pr:
        p, stance = pf, "foot"
    else:
        p, stance = pr, "far_foot"
    dy = ground_y - p
    pos[:, 1] += dy
    return dy, stance


def penetration(pos, foot_idx, far_idx, ground_y):
    """how deep the feet go under the ground line (0 = nothing under).

    -> (strict: the very lowest Gaussian, robust: the 2% lowest point)
    """
    sel = np.concatenate([foot_idx, far_idx])
    if not len(sel):
        return 0.0, 0.0
    y = pos[sel, 1]
    strict = float(max(0.0, y.max() - ground_y))
    robust = float(max(0.0, float(np.percentile(y, GROUND_PCT)) - ground_y))
    return strict, robust


# --------------------------------------------------------------------------- the pixel sprite
def sprite_from(rgb128, a128, centres):
    """-> (RGBA uint8 128x128).  The alpha is the 0.5 coverage threshold, the colours are
    quantised to the clip palette and a 1-px dark outline is drawn OUTSIDE the silhouette."""
    mask = a128 >= 0.5
    out = np.zeros((rgb128.shape[0], rgb128.shape[1], 4), np.uint8)
    if mask.any():
        lab, q = mn_v2.quantise(rgb128[mask], centres)
        out[mask, :3] = np.clip(q * 255.0 + 0.5, 0, 255).astype(np.uint8)
        out[mask, 3] = 255
    ring = mn_v2.outline_alpha(mask)
    if ring.any():
        lum = centres @ np.array([0.299, 0.587, 0.114])
        dark = centres[int(np.argmin(lum))]
        out[ring, :3] = np.clip(dark * 255.0 + 0.5, 0, 255).astype(np.uint8)
        out[ring, 3] = 255
    return out, mask


def paste_on_bg(rgba, bg=BG):
    b = Image.new("RGBA", rgba.shape[1::-1], bg + (255,))
    b.alpha_composite(Image.fromarray(rgba, "RGBA"))
    return b.convert("RGB")


# --------------------------------------------------------------------------- the 8-direction grid
def grid8(sprites, f, k, bg=BG):
    """the 3x3 grid of the reference sheet: NW N NE / W . E / SW S SE (W/SW/NW = mirrors)."""
    cell = mn_v2.SPRITE_SIZE * k
    G = Image.new("RGB", (3 * cell + 8, 3 * cell + 8), (255, 255, 255))
    dr = ImageDraw.Draw(G)
    for r, row in enumerate(GRID):
        for c, d in enumerate(row):
            x, y = c * (cell + 4), r * (cell + 4)
            if d is None:
                dr.text((x + 8, y + 8), "8 directions\nframe %d/16" % f, fill=(0, 0, 0))
                continue
            src = MIR.get(d, d)
            im = paste_on_bg(sprites[src][f])
            if d in MIR:
                im = im.transpose(Image.FLIP_LEFT_RIGHT)
            G.paste(im.resize((cell, cell), Image.NEAREST), (x, y))
            dr.text((x + 4, y + 2), d + (" (mirror)" if d in MIR else ""), fill=(200, 0, 0))
    return G


# --------------------------------------------------------------------------- the zooms
def zoom_panel(img, cx, cy, half, k=2):
    """a crop around (cx, cy) upscaled k times with NEAREST."""
    x0 = int(round(cx - half))
    y0 = int(round(cy - half))
    crop = Image.new("RGB", (2 * half, 2 * half), (255, 255, 255))
    src = img.crop((x0, y0, x0 + 2 * half, y0 + 2 * half))
    crop.paste(src, (0, 0))
    return crop.resize((2 * half * k, 2 * half * k), Image.NEAREST)


def main(argv):
    t0 = time.time()
    n_frames = 16
    for a in argv:
        if a.startswith("--frames="):
            n_frames = int(a.split("=")[1])

    reg = REG.register(verbose=False)
    sp, rest, s_man, T_man, ox, ground_u = mn.mannequin()
    clip = mn.CL.load(str(mn.CLIP))
    total_frames = int(clip.get("frames", 16))
    bones = reg["rest"]

    # ---- the framing is the v1 one (same shift, same half extent) so the sheets compare
    choice1, bones1, D1, _ = SK.assign(reg)
    shadow1 = SK.ground_shadow_mask(reg)
    keep1 = ~shadow1
    xyz1 = reg["splat"]["xyz"][keep1]
    cov1 = reg["splat"]["cov"][keep1]
    rgb1 = reg["splat"]["rgb"][keep1]
    op1 = reg["splat"]["opacity"][keep1]
    rig1 = A1.skin_rig(reg, choice1, bones1)
    newid = np.cumsum(keep1) - 1
    rig1 = [(newid[idx], rs, nm) for (idx, rs, nm) in rig1]
    choice1k = choice1[keep1]
    shift = np.array([np.median(xyz1[:, 0]), (reg["man"]["hi"][1] + reg["man"]["lo"][1]) / 2.0,
                      np.median(xyz1[:, 2])])
    ext = A1.half_extent(xyz1 - shift)

    # ---- the v2 skin
    npz = mn_v2.V2 / "skin_v2.npz"
    if not npz.exists():
        print("[v2] skin_v2.npz missing - run skin_v2.py first")
        return
    z = np.load(npz, allow_pickle=True)
    data = {k: z[k] for k in ("xyz", "cov", "rgb", "opacity", "bone", "bone2", "bone3", "w2", "w3")}
    names = [str(b) for b in z["bone_names"]]
    idx_of = {n: i for i, n in enumerate(names)}
    foot_idx = np.nonzero(data["bone"] == idx_of["foot"])[0]
    far_idx = np.nonzero(data["bone"] == idx_of["far_foot"])[0]
    foot1 = np.nonzero(choice1k == idx_of["foot"])[0]
    far1 = np.nonzero(choice1k == idx_of["far_foot"])[0]

    # ---- the ground reference: the 2% lowest point of the lower foot at rest
    rest_ground_v1 = float(max(np.percentile(xyz1[foot1, 1], GROUND_PCT),
                                np.percentile(xyz1[far1, 1], GROUND_PCT)))
    rest_ground = float(max(np.percentile(data["xyz"][foot_idx, 1], GROUND_PCT),
                             np.percentile(data["xyz"][far_idx, 1], GROUND_PCT)))
    print("[v2] rest ground (2%% lowest of the lower foot): v1 %.2f px, v2 %.2f px"
          "   (half extent %.2f px, mannequin ground line %.2f px)"
          % (rest_ground_v1, rest_ground, ext, reg["man"]["hi"][1]))
    print("[v2]   for reference, the 2nd percentile of y (the boot's sparse upper tail):"
          " v1 %.2f px, v2 %.2f px"
          % (np.percentile(xyz1[foot1, 1], 2), np.percentile(data["xyz"][foot_idx, 1], 2)))

    frames = list(range(min(n_frames, total_frames)))
    per_view_rgb = {n: [] for n, _ in mn_v2.VIEWS}
    per_view_alpha = {n: [] for n, _ in mn_v2.VIEWS}
    smooth = {}          # (view, frame) -> the 512-px render (only the comparison frames)
    stats = dict(frames=[], penetration_v1=[], penetration_v1_robust=[],
                 penetration_v2=[], penetration_v2_robust=[],
                 penetration_v2_boneplant=[], penetration_v2_boneplant_robust=[],
                 plant_dy=[], stance=[])
    t_render = 0.0

    for f in frames:
        ang, root = mn.CL.angles_at(clip, f)
        # --- v1 (hard skin, bone planting) : the "before"
        posed1, Rw1 = A1.pose_frame(sp, rest, ang, s_man, T_man, reg["man"]["ground_u"])
        p1, c1 = A1.apply_pose(rig1, bones1, posed1, Rw1, xyz1, cov1, s_man, T_man)
        pen1, pen1r = penetration(p1, foot1, far1, rest_ground)
        # --- v2 (soft skin) : the bone planting first, so the two differ only by the skinning
        posed2, Rw2 = A1.pose_frame(sp, rest, ang, s_man, T_man, reg["man"]["ground_u"])
        p2b, c2b = transform_frame(data, posed2, Rw2, bones, s_man, T_man)
        pen2b, pen2br = penetration(p2b, foot_idx, far_idx, rest_ground)
        # --- v2 with the splat planting
        posed3, Rw3 = A1.pose_bones_R(rest, ang)
        p2, c2 = transform_frame(data, posed3, Rw3, bones, s_man, T_man)
        dy, stance = plant_on_feet(p2, foot_idx, far_idx, rest_ground)
        pen2, pen2r = penetration(p2, foot_idx, far_idx, rest_ground)
        stats["frames"].append(f)
        stats["penetration_v1"].append(round(pen1, 2))
        stats["penetration_v1_robust"].append(round(pen1r, 2))
        stats["penetration_v2_boneplant"].append(round(pen2b, 2))
        stats["penetration_v2_boneplant_robust"].append(round(pen2br, 2))
        stats["penetration_v2"].append(round(pen2, 2))
        stats["penetration_v2_robust"].append(round(pen2r, 2))
        stats["plant_dy"].append(round(dy, 2))
        stats["stance"].append(stance)

        sp2 = dict(xyz=p2 - shift, cov=c2, rgb=data["rgb"], opacity=data["opacity"])
        sp1 = dict(xyz=p1 - shift, cov=c1, rgb=rgb1, opacity=op1)
        for name, az in mn_v2.VIEWS:
            t1 = time.time()
            img, alpha = mn.render_view(sp2, az, mn_v2.RENDER_SIZE, ext)
            t_render += time.time() - t1
            per_view_rgb[name].append(img.astype(np.float32) / 255.0)
            per_view_alpha[name].append(alpha.astype(np.float32))
            if f in CMP_FRAMES:
                smooth[("v2", name, f)] = Image.fromarray(img)
                img1, _ = mn.render_view(sp1, az, mn_v2.RENDER_SIZE, ext)
                smooth[("v1", name, f)] = Image.fromarray(img1)
        print("[v2] frame %2d  dy=%+6.2f  stance=%-8s  pen v1=%5.1f  v2=%5.1f  (%.0fs)"
              % (f, dy, stance, pen1, pen2, time.time() - t0), flush=True)

    # ---- the palette: k-means on every opaque pixel of every view and frame
    samples = []
    for name, _ in mn_v2.VIEWS:
        for f in range(len(frames)):
            rgb, a = per_view_rgb[name][f], per_view_alpha[name][f]
            m = a >= 0.5
            if m.any():
                samples.append(rgb[m])
    samples = np.concatenate(samples, 0)
    rng = np.random.default_rng(mn_v2.SEED)
    if len(samples) > 200000:
        samples = samples[rng.choice(len(samples), 200000, replace=False)]
    t1 = time.time()
    centres, _ = mn_v2.kmeans_rgb(samples, k=mn_v2.PALETTE_K, seed=mn_v2.SEED)
    print("[v2] palette: %d colours from %d opaque pixels (%.1fs)"
          % (len(centres), len(samples), time.time() - t1))
    lum = centres @ np.array([0.299, 0.587, 0.114])
    print("[v2] darkest palette entry: %s (lum %.3f)"
          % (np.round(centres[int(np.argmin(lum))] * 255).astype(int).tolist(), lum.min()))

    # ---- the sprites
    mn_v2.SPRITES.mkdir(parents=True, exist_ok=True)
    sprites = {}
    for name, _ in mn_v2.VIEWS:
        d = mn_v2.SPRITES / name
        d.mkdir(parents=True, exist_ok=True)
        lst = []
        for f in range(len(frames)):
            rgb, a = per_view_rgb[name][f], per_view_alpha[name][f]
            rgb128, a128 = mn_v2.area_downsample(rgb, a, mn_v2.SPRITE_SIZE)
            rgba, _ = sprite_from(rgb128, a128, centres)
            im = Image.fromarray(rgba, "RGBA")
            im.save(d / ("sprite_%02d.png" % f))
            lst.append(rgba)
        sprites[name] = lst

    # ---- the per-view gifs (128 px, x3 nearest)
    for name, _ in mn_v2.VIEWS:
        ims = [Image.fromarray(sprites[name][f], "RGBA").resize((384, 384), Image.NEAREST)
               for f in range(len(frames))]
        p = mn_v2.V2 / ("walk_%s.gif" % name)
        ims[0].save(p, save_all=True, append_images=ims[1:], duration=100, loop=0, disposal=2)
        print("[v2] wrote", p)

    # ---- the 8-direction sheet + gif (the reference layout)
    g4 = [grid8(sprites, f, 2) for f in CMP_FRAMES if f < len(frames)]
    w, h = g4[0].size
    sheet = Image.new("RGB", (2 * w + 6, 2 * h + 6), (255, 255, 255))
    for i, g in enumerate(g4):
        sheet.paste(g, ((i % 2) * (w + 6), (i // 2) * (h + 6)))
    p = mn_v2.V2 / "walk_8dir_sheet.png"
    sheet.save(p)
    print("[v2] wrote", p, sheet.size)
    gs = [grid8(sprites, f, 3) for f in range(len(frames))]
    p = mn_v2.V2 / "walk_8dir.gif"
    gs[0].save(p, save_all=True, append_images=gs[1:], duration=110, loop=0, disposal=2)
    print("[v2] wrote", p)
    p = mn_v2.V2 / "walk_8dir_frame0_x3.png"
    gs[0].save(p)
    print("[v2] wrote", p)

    # ---- the v1 | v2 comparison sheet (the smooth 512-px renders)
    cell = 256
    sheet = Image.new("RGB", (cell * 10 + 6, cell * 4 + 24), (255, 255, 255))
    dr = ImageDraw.Draw(sheet)
    for c, (name, _) in enumerate(mn_v2.VIEWS):
        dr.text((c * cell + 4, 4), "v1 " + name, fill=(200, 0, 0))
        dr.text((cell * 5 + c * cell + 4, 4), "v2 " + name, fill=(0, 120, 0))
    for r, f in enumerate(CMP_FRAMES):
        if f >= len(frames):
            continue
        for c, (name, _) in enumerate(mn_v2.VIEWS):
            a = smooth.get(("v1", name, f))
            b = smooth.get(("v2", name, f))
            if a is None:
                continue
            sheet.paste(a.resize((cell, cell), Image.LANCZOS), (c * cell, 24 + r * cell))
            sheet.paste(b.resize((cell, cell), Image.LANCZOS), ((5 + c) * cell, 24 + r * cell))
        dr.text((4, 24 + r * cell + 4), "f%d" % f, fill=(0, 0, 0))
    p = mn_v2.V2 / "compare_v1_v2.png"
    sheet.save(p)
    print("[v2] wrote", p, sheet.size)

    # ---- the elbow / knee zooms (v1 | v2)
    for jname, bone, f_list in (("elbow", "forearm", CMP_FRAMES), ("knee", "shin", CMP_FRAMES)):
        half = 90
        k = 2
        rows = []
        for f in f_list:
            if f >= len(frames):
                continue
            ang, root = mn.CL.angles_at(clip, f)
            posed, Rw = A1.pose_bones_R(rest, ang)
            jb = [b for b in posed if b["name"] == bone][0]
            jp = np.asarray(jb["start"], float) * s_man + T_man - shift
            px, py = mn.project(jp, 90, mn_v2.RENDER_SIZE, ext)
            a = smooth[("v1", "E", f)].copy()
            b = smooth[("v2", "E", f)].copy()
            for im in (a, b):
                dr = ImageDraw.Draw(im)
                dr.ellipse([px - 26, py - 26, px + 26, py + 26], outline=(255, 0, 255), width=3)
            rows.append((f, zoom_panel(a, px, py, half, k), zoom_panel(b, px, py, half, k)))
        if not rows:
            continue
        cw = rows[0][1].size[0]
        im = Image.new("RGB", (2 * cw + 30, len(rows) * cw + 20), (255, 255, 255))
        dr = ImageDraw.Draw(im)
        dr.text((4, 4), "v1", fill=(200, 0, 0))
        dr.text((cw + 24, 4), "v2", fill=(0, 120, 0))
        for r, (f, a, b) in enumerate(rows):
            im.paste(a, (0, 20 + r * cw))
            im.paste(b, (cw + 30, 20 + r * cw))
            dr.text((4, 20 + r * cw + 4), "f%d" % f, fill=(0, 0, 0))
        p = mn_v2.V2 / ("joint_zoom_%s.png" % jname)
        im.save(p)
        print("[v2] wrote", p, im.size)

    # ---- the report
    def mm(v):
        v = np.asarray(v, float)
        return dict(min=round(float(v.min()), 2), max=round(float(v.max()), 2),
                    mean=round(float(v.mean()), 2))
    out = dict(
        frames=len(frames), clip=str(mn.CLIP),
        render_size=mn_v2.RENDER_SIZE, sprite_size=mn_v2.SPRITE_SIZE,
        half_extent=round(float(ext), 2),
        palette=dict(k=mn_v2.PALETTE_K, seed=mn_v2.SEED,
                     n_opaque_samples=int(len(samples)),
                     centres=[[int(round(c * 255)) for c in row] for row in centres]),
        ground=dict(rest_ground_v1_px=round(rest_ground_v1, 2), rest_ground_v2_px=round(rest_ground, 2),
                    mannequin_ground_line_px=round(float(reg["man"]["hi"][1]), 2),
                    rule="the 2% lowest point (98th percentile of y, the world is y-down) of the lower foot at rest"),
        penetration_px=dict(
            v1_bone_plant=mm(stats["penetration_v1"]),
            v1_bone_plant_2pct_lowest=mm(stats["penetration_v1_robust"]),
            v2_soft_bone_plant=mm(stats["penetration_v2_boneplant"]),
            v2_soft_bone_plant_2pct_lowest=mm(stats["penetration_v2_boneplant_robust"]),
            v2_soft_splat_plant=mm(stats["penetration_v2"]),
            v2_soft_splat_plant_2pct_lowest=mm(stats["penetration_v2_robust"])),
        per_frame=stats,
        timings=dict(total_seconds=round(time.time() - t0, 1), render_seconds=round(t_render, 1),
                     n_v2_renders=len(frames) * 5,
                     n_v1_renders=len([f for f in CMP_FRAMES if f < len(frames)]) * 5),
    )
    (mn_v2.V2 / "v2_report.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print("[v2] wrote", mn_v2.V2 / "v2_report.json")
    print("[v2] total %.1fs (render %.1fs)" % (time.time() - t0, t_render))


if __name__ == "__main__":
    main(sys.argv[1:])
