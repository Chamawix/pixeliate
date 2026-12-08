"""animate.py : drive the splat with the mannequin walk clip and render the 5 views (+ an 8-direction gif).

    python animate.py                 # 16 frames x 5 views -> gifs + sheet
    python animate.py --frame 0       # only frame 0 (quick check)

Motion: the mannequin's own forward kinematics (pose.pose_bones, copied here so the accumulated
world rotation is available - pose.py is NOT modified).  Every Gaussian is rigidly moved with the
bone it is bound to:
    p' = Rw_bone @ (p - rest_start_px) + posed_start_px
    cov' = Rw_bone @ cov @ Rw_bone.T
with Rw_bone the accumulated rotation of the bone (the local joint angle is a rotation about the
lateral z axis, so Rw is a rotation about z).  The ground planting is the one of pose.render_frame:
the lowest foot is put back on the ground line.

Rendering: the same numpy splat rasteriser as render_views.py, with the mannequin camera
(S 0, SE 45, E 90, NE 135, N 180), screen up = world up (-y), 160 px.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import mn  # noqa: E402
import register as REG  # noqa: E402
import skin as SK  # noqa: E402

VIEWS = [("S", 0), ("SE", 45), ("E", 90), ("NE", 135), ("N", 180)]
SIZE = 160


def pose_bones_R(rest, ang, root=(0.0, 0.0, 0.0)):
    """copy of pose.pose_bones that also returns the accumulated world rotation Rw per bone."""
    byname = {b["name"]: b for b in rest}
    Rw, out = {}, {}
    for b in rest:
        R = mn.pose.Rz(ang.get(b["name"], 0.0))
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
    return [out[b["name"]] for b in rest], Rw


def pose_frame(sp, rest, ang, s, T, ground_y):
    """-> (posed bones, accumulated rotations).  Same planting rule as pose.render_frame."""
    posed, Rw = pose_bones_R(rest, ang)
    if ground_y is not None:
        gc = set(sp.get("ground_contact") or ["foot"])
        feet = [b for b in posed if b["base"] in gc or b["name"] in gc]
        dy = ground_y - max(b["end"][1] for b in feet)
        posed, Rw = pose_bones_R(rest, ang, root=(0.0, dy, 0.0))
    return posed, Rw


def skin_rig(reg, choice, bones):
    """-> list of (idx array, rest_start_px, M placeholder) to transform each frame."""
    s, T = reg["man"]["scale"], reg["man"]["T"]
    out = []
    for i, b in enumerate(bones):
        idx = np.nonzero(choice == i)[0]
        rest_start = np.asarray(b["start"], float) * s + T
        out.append((idx, rest_start, b["name"]))
    return out


def apply_pose(rig, bones, posed, Rw, xyz_rest, cov_rest, s, T):
    """move every Gaussian with its bone."""
    xyz = np.empty_like(xyz_rest)
    cov = np.empty_like(cov_rest)
    posed_by = {b["name"]: b for b in posed}
    for (idx, rest_start, name) in rig:
        M = Rw[name]
        posed_start = np.asarray(posed_by[name]["start"], float) * s + T
        xyz[idx] = (xyz_rest[idx] - rest_start) @ M.T + posed_start
        cov[idx] = np.einsum("ij,njk,lk->nil", M, cov_rest[idx], M)
    return xyz, cov


def half_extent(xyz, margin=1.10):
    """the camera half-extent that frames the character in every view (the same for all frames)."""
    e = 0.0
    for name, az in VIEWS:
        d, right, up = mn.camera_basis(az)
        A = np.stack([right, up])
        p2 = xyz @ A.T
        e = max(e, float(np.abs(p2).max()))
    return e * margin


def main(argv):
    frames_only = None
    if "--frame" in argv:
        frames_only = int(argv[argv.index("--frame") + 1])
    t0 = time.time()
    reg = REG.register(verbose=False)
    choice, bones, D, n_above = SK.assign(reg)
    sp, rest, s_man, T_man, ox, ground_u = mn.mannequin()
    clip = mn.CL.load(str(mn.CLIP))
    n_frames = int(clip.get("frames", 16))
    frame_list = list(range(n_frames)) if frames_only is None else [frames_only]
    plant = bool(clip.get("plant", True))
    ground_y = ground_u if plant else None

    xyz_rest = reg["splat"]["xyz"]
    cov_rest = reg["splat"]["cov"]
    rig = skin_rig(reg, choice, bones)
    shadow = SK.ground_shadow_mask(reg)
    print("[animate] ground shadow Gaussians dropped: %d (%.1f%%)" % (int(shadow.sum()), 100.0 * shadow.mean()))
    keep = ~shadow
    newid = np.cumsum(keep) - 1
    xyz_rest = xyz_rest[keep]
    cov_rest = cov_rest[keep]
    rgb = reg["splat"]["rgb"][keep]
    opacity = reg["splat"]["opacity"][keep]
    rig = [(newid[idx], rs, nm) for (idx, rs, nm) in rig]

    # the character is centred on the world origin (the rasteriser centres the origin)
    shift = np.array([np.median(xyz_rest[:, 0]), (reg["man"]["hi"][1] + reg["man"]["lo"][1]) / 2.0, np.median(xyz_rest[:, 2])])
    ext = half_extent(xyz_rest - shift)

    per_view = {name: [] for name, _ in VIEWS}
    t_render = 0.0
    for f in frame_list:
        ang, root = mn.CL.angles_at(clip, f)
        posed, Rw = pose_frame(sp, rest, ang, s_man, T_man, ground_y)
        xyz, cov = apply_pose(rig, bones, posed, Rw, xyz_rest, cov_rest, s_man, T_man)
        # the character keeps a fixed place in the frame (a sprite sheet must not jitter)
        sp_frame = dict(xyz=xyz - shift, cov=cov, rgb=rgb, opacity=opacity)
        for name, az in VIEWS:
            t1 = time.time()
            img, alpha = mn.render_view(sp_frame, az, SIZE, ext)
            per_view[name].append(Image.fromarray(img))
            t_render += time.time() - t1
        print("[animate] frame %2d  angles %s  (%.1fs, render %.1fs)" % (
            f, {k: round(v, 1) for k, v in list(ang.items())[:4]}, time.time() - t0, t_render), flush=True)

    out = mn.SKIN
    out.mkdir(parents=True, exist_ok=True)
    if frames_only is not None:
        f = frames_only
        strip = Image.new("RGB", (SIZE * 5, SIZE), "white")
        for i, (name, az) in enumerate(VIEWS):
            strip.paste(per_view[name][0], (i * SIZE, 0))
        p = out / ("frame%d_views.png" % f)
        strip.save(p)
        print("[animate] wrote", p)
        print("[animate] total %.1fs (render %.1fs)" % (time.time() - t0, t_render))
        return

    gifs = {}
    for name, az in VIEWS:
        ims = per_view[name]
        p = out / ("walk_%s.gif" % name)
        ims[0].save(p, save_all=True, append_images=ims[1:], duration=90, loop=0)
        gifs[name] = ims
        print("[animate] wrote", p)
    # 8 directions: W / SW / NW = horizontal flips of E / SE / NE
    order8 = [("NW", "NE", True), ("N", "N", False), ("NE", "NE", False), ("W", "E", True),
              ("E", "E", False), ("SW", "SE", True), ("S", "S", False), ("SE", "SE", False)]
    cell = SIZE
    frames8 = []
    for f in range(n_frames):
        im = Image.new("RGB", (cell * 4, cell * 2), (214, 214, 214))
        for i, (nm, src, mir) in enumerate(order8):
            g = gifs[src][f].convert("RGB").resize((cell, cell), Image.LANCZOS)
            if mir:
                g = g.transpose(Image.FLIP_LEFT_RIGHT)
            im.paste(g, ((i % 4) * cell, (i // 4) * cell))
        frames8.append(im)
    p8 = out / "walk_8dir.gif"
    frames8[0].save(p8, save_all=True, append_images=frames8[1:], duration=90, loop=0)
    print("[animate] wrote", p8)
    # sheet: 5 views x frames 0,4,8,12
    sheet = Image.new("RGB", (cell * 5, cell * 4), (214, 214, 214))
    for r, f in enumerate(range(0, n_frames, max(1, n_frames // 4))):
        for c, (name, az) in enumerate(VIEWS):
            sheet.paste(gifs[name][f].convert("RGB").resize((cell, cell), Image.LANCZOS), (c * cell, r * cell))
    ps = out / "walk_sheet.png"
    sheet.save(ps)
    print("[animate] wrote", ps)
    (out / "animate_info.json").write_text(json.dumps(dict(
        frames=n_frames, size=SIZE, half_extent=round(ext, 2), clip=str(mn.CLIP),
        render_seconds=round(t_render, 1), total_seconds=round(time.time() - t0, 1),
        gaussians=int(len(xyz_rest))), indent=2), encoding="utf-8")
    print("[animate] total %.1fs (render %.1fs for %d images)" % (time.time() - t0, t_render, n_frames * 5))


if __name__ == "__main__":
    main(sys.argv[1:])
