"""Animate the TripoSG clay MESH (not the Gaussian splat) with the mannequin skeleton, render grey clay.

Why (owner 2026-11-24): the static clay is an excellent Krea2 support (95 %+), but the animated
splat has too many errors (body mush in profile, streaks) that Krea cannot erase.  A connected mesh
cannot tear or streak; the errors left are pure skinning errors, visible without any colour.

Skinning modes (--skin):
  idol : the Idol path rule (skin.assign nearest bone + skin_v2 soft joint capsules), on vertices
  heat : bone-heat diffusion (Pinocchio): the same nearest-bone seed, smoothed along the SURFACE
         by solving (L + M H) w_b = M H p_b (cotan Laplacian L, lumped areas M, H = 1/d^2),
         so weights follow the mesh and blend over a width that grows with the distance to the bone.

Run with the project's Python (the app's embedded runtime in an install) and the same env
as the splat run (IDOL_SPEC, IDOL_CLIP).  Inputs: mesh.npz from mesh_export.py, registration.json
of the splat run (same coordinates).

  python clay_anim.py <mesh.npz> <registration.json> <out dir> [--skin heat|idol] [--frames 16]
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
import scipy.sparse as sps
import scipy.sparse.linalg as spla
from PIL import Image, ImageDraw
from scipy import ndimage

SKIN_DIR = Path(__file__).resolve().parent       # package layout: the modules are together
sys.path.insert(0, str(SKIN_DIR))
import mn            # noqa: E402
import mn_v2         # noqa: E402
import skin as SK    # noqa: E402
import skin_v2 as S2  # noqa: E402
import animate as A1  # noqa: E402

RENDER = 512
GROUND_PCT = 98.0
BG = (214, 214, 214)


# ----------------------------------------------------------------------------- mesh helpers
def vertex_normals(V, F):
    fn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])     # area-weighted
    vn = np.zeros_like(V)
    for k in range(3):
        np.add.at(vn, F[:, k], fn)
    return vn / np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-12)


def cotan_laplacian(V, F):
    n = len(V)
    I, J, W = [], [], []
    area = np.zeros(n)
    for k in range(3):
        i, j, o = F[:, (k + 1) % 3], F[:, (k + 2) % 3], F[:, k]       # edge (i, j), opposite vertex o
        u, v = V[i] - V[o], V[j] - V[o]
        cr = np.linalg.norm(np.cross(u, v), axis=1)
        cot = (u * v).sum(1) / np.maximum(cr, 1e-12)
        w = 0.5 * np.clip(cot, 1e-3, 1e3)
        I += [i, j]; J += [j, i]; W += [w, w]
    fa = 0.5 * np.linalg.norm(np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]), axis=1)
    for k in range(3):
        np.add.at(area, F[:, k], fa / 3.0)
    I, J, W = np.concatenate(I), np.concatenate(J), np.concatenate(W)
    Wm = sps.coo_matrix((W, (I, J)), shape=(n, n)).tocsr()
    L = sps.diags(np.asarray(Wm.sum(1)).ravel()) - Wm
    return L.tocsc(), np.maximum(area, 1e-9)


# ----------------------------------------------------------------------------- skinning
def seed_assign(xyz, rest, s, T):
    reg = dict(splat=dict(xyz=xyz), rest=rest, man=dict(scale=s, T=T))
    choice, bones, D, _ = SK.assign(reg)
    return choice, bones, D


def weights_idol(xyz, choice, bones, s, T):
    axes = [S2.axis_of(b, s, T) for b in bones]
    radii = S2.bone_radii(xyz, choice, bones, axes)
    W, _ = S2.soft_joint_weights(xyz, choice, bones, axes, radii, verbose=False)
    return W


def weights_heat(V, F, xyz, choice, bones, s, T, c=1.0):
    n, nb = len(xyz), len(bones)
    axes = [S2.axis_of(b, s, T) for b in bones]
    # distance of every vertex to its seed bone (point-to-segment)
    d = np.empty(n)
    for b in range(nb):
        idx = np.nonzero(choice == b)[0]
        if len(idx):
            a, e, dd, L = axes[b]
            d[idx] = S2.perp_dist(xyz[idx], a, dd, L)
    d = np.maximum(d, 2.0)
    L, area = cotan_laplacian(xyz, F)
    h = c / d ** 2
    A = (L + sps.diags(area * h)).tocsc()
    solve = spla.factorized(A)
    W = np.zeros((n, nb))
    for b in range(nb):
        p = (choice == b).astype(np.float64)
        if p.any():
            W[:, b] = solve(area * h * p)
    W = np.clip(W, 0.0, None)
    W /= np.maximum(W.sum(1, keepdims=True), 1e-12)
    # keep the 4 biggest, drop crumbs, renormalise
    order = np.argsort(-W, axis=1)
    mask = np.zeros_like(W, bool)
    np.put_along_axis(mask, order[:, :4], True, axis=1)
    W = np.where(mask & (W > 0.02), W, 0.0)
    W /= np.maximum(W.sum(1, keepdims=True), 1e-12)
    return W


def lbs(xyz, W, bones, posed, Rw, s, T):
    posed_by = {b["name"]: b for b in posed}
    out = np.zeros_like(xyz)
    for i, b in enumerate(bones):
        w = W[:, i]
        m = w > 0
        if not m.any():
            continue
        M = Rw[b["name"]]
        rs = np.asarray(b["start"], float) * s + T
        ps = np.asarray(posed_by[b["name"]]["start"], float) * s + T
        out[m] += w[m, None] * ((xyz[m] - rs) @ M.T + ps)
    return out


# ----------------------------------------------------------------------------- rasteriser
_PAT = {}


def bary(m):
    if m not in _PAT:
        pts = [(i / m, j / m) for i in range(m + 1) for j in range(m + 1 - i)]
        a = np.array(pts)
        _PAT[m] = np.stack([1 - a[:, 0] - a[:, 1], a[:, 0], a[:, 1]], 1)
    return _PAT[m]


def render_clay(V, F, az, ext, size=RENDER):
    d, right, up = mn.camera_basis(az)
    sc = size / (2.0 * ext)
    VN = vertex_normals(V, F)
    X = V @ right * sc + size / 2.0
    Y = size / 2.0 - V @ up * sc
    Z = V @ d
    P2 = np.stack([X, Y], 1)
    e = np.max([np.linalg.norm(P2[F[:, k]] - P2[F[:, (k + 1) % 3]], axis=1) for k in range(3)], 0)
    mm = np.clip(np.ceil(e / 0.6).astype(int), 1, 40)
    xs, ys, zs, ns = [], [], [], []
    for m in np.unique(mm):
        fi = F[mm == m]
        B = bary(int(m))                                    # (k, 3)
        for arr, store in ((X, xs), (Y, ys), (Z, zs)):
            store.append((arr[fi] @ B.T).ravel())
        nrm = np.einsum("fvc,kv->fkc", VN[fi], B).reshape(-1, 3)
        ns.append(nrm)
    x, y, z, nr = np.concatenate(xs), np.concatenate(ys), np.concatenate(zs), np.concatenate(ns)
    xi, yi = np.floor(x).astype(int), np.floor(y).astype(int)
    ok = (xi >= 0) & (xi < size) & (yi >= 0) & (yi < size)
    xi, yi, z, nr = xi[ok], yi[ok], z[ok], nr[ok]
    pix = yi * size + xi
    order = np.lexsort((-z, pix))
    pix, nr = pix[order], nr[order]
    first = np.ones(len(pix), bool)
    first[1:] = pix[1:] != pix[:-1]
    pix, nr = pix[first], nr[first]
    nr /= np.maximum(np.linalg.norm(nr, axis=1, keepdims=True), 1e-12)
    flip = (nr @ d) < 0
    nr[flip] *= -1
    light = -0.45 * right + 0.6 * up + 0.66 * d
    light /= np.linalg.norm(light)
    lam = np.clip(nr @ light, 0, 1)
    rim = np.clip(nr @ d, 0, 1)
    g = 62 + 178 * (0.22 + 0.6 * lam + 0.18 * rim)
    img = np.full(size * size, 255.0)
    img[pix] = np.clip(g, 0, 255)
    alpha = np.zeros(size * size, bool)
    alpha[pix] = True
    alpha = alpha.reshape(size, size)
    alpha = ndimage.binary_closing(alpha, iterations=1) | alpha
    img = img.reshape(size, size)
    # fill 1-px pinholes inside the silhouette with the local median
    holes = alpha & (img >= 254.5)
    if holes.any():
        med = ndimage.median_filter(img, 3)
        img[holes] = med[holes]
    ring = ndimage.binary_dilation(alpha, iterations=2) & ~alpha
    img[ring] = 40
    return img.astype(np.uint8), alpha


# ----------------------------------------------------------------------------- main
def main(argv):
    mesh_p, reg_p, out = Path(argv[1]), Path(argv[2]), Path(argv[3])
    mode = argv[argv.index("--skin") + 1] if "--skin" in argv else "heat"
    nfr = int(argv[argv.index("--frames") + 1]) if "--frames" in argv else 16
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    mz = np.load(mesh_p)
    V0, F = mz["V"], mz["F"]
    rj = json.loads(reg_p.read_text(encoding="utf-8"))
    R = np.array(rj["R_splat_to_mannequin"]); k = rj["scale_px_per_splat_unit"]; T = np.array(rj["translate_px"])
    xyz = V0 @ R.T * k + T
    if np.linalg.det(R) < 0:
        F = F[:, [0, 2, 1]]

    sp, rest, s_man, T_man, ox, ground_u = mn.mannequin()
    clip = mn.CL.load(str(mn.CLIP))
    choice, bones, D = seed_assign(xyz, rest, s_man, T_man)
    if mode == "idol":
        W = weights_idol(xyz, choice, bones, s_man, T_man)
    else:
        W = weights_heat(V0, F, xyz, choice, bones, s_man, T_man)
    names = [b["name"] for b in bones]
    dom = W.argmax(1)
    foot_idx = np.nonzero(dom == names.index("foot"))[0]
    far_idx = np.nonzero(dom == names.index("far_foot"))[0]
    rest_ground = float(max(np.percentile(xyz[foot_idx, 1], GROUND_PCT), np.percentile(xyz[far_idx, 1], GROUND_PCT)))
    shift = np.array([np.median(xyz[:, 0]), rest_ground - 0.0, np.median(xyz[:, 2])])
    shift[1] = (xyz[:, 1].max() + xyz[:, 1].min()) / 2.0
    ext = A1.half_extent(xyz - shift, margin=1.25)
    print("[clay] %s skin: %d verts, %d faces, %d bones, blended verts %.1f%%  (%.1fs)" % (
        mode, len(xyz), len(F), len(bones), 100.0 * ((W > 0).sum(1) > 1).mean(), time.time() - t0), flush=True)

    # weight check image: dominant bone colours, S and E views
    rng = np.random.default_rng(3)
    pal = rng.integers(40, 230, (len(bones), 3))
    views = mn_v2.VIEWS
    frames = list(range(min(nfr, int(clip.get("frames", 16)))))
    renders = {nm: [] for nm, _ in views}
    for f in frames:
        ang, root = mn.CL.angles_at(clip, f)
        posed, Rw = A1.pose_bones_R(rest, ang)
        P = lbs(xyz, W, bones, posed, Rw, s_man, T_man)
        P[:, 1] += rest_ground - float(max(np.percentile(P[foot_idx, 1], GROUND_PCT),
                                            np.percentile(P[far_idx, 1], GROUND_PCT)))
        for nm, az in views:
            img, _ = render_clay(P - shift, F, az, ext)
            renders[nm].append(img)
        print("[clay] frame %2d (%.0fs)" % (f, time.time() - t0), flush=True)

    cell = 192
    sheet = Image.new("RGB", (cell * len(frames[::2]) + 40, cell * len(views)), (255, 255, 255))
    dr = ImageDraw.Draw(sheet)
    for r, (nm, _) in enumerate(views):
        dr.text((4, r * cell + 4), nm, fill=(200, 0, 0))
        for c, f in enumerate(frames[::2]):
            im = Image.fromarray(renders[nm][f]).resize((cell, cell), Image.LANCZOS)
            sheet.paste(im, (40 + c * cell, r * cell))
        gif = [Image.fromarray(x).resize((256, 256), Image.LANCZOS).convert("P") for x in renders[nm]]
        gif[0].save(out / ("clay_walk_%s.gif" % nm), save_all=True, append_images=gif[1:], duration=90, loop=0)
    sheet.save(out / "clay_walk_sheet.png")
    np.savez_compressed(out / "skin_weights.npz", W=W.astype(np.float32), bone_names=np.array(names))
    (out / "clay_anim.json").write_text(json.dumps(dict(mode=mode, verts=len(xyz), faces=len(F), frames=len(frames),
                                                        seconds=round(time.time() - t0, 1)), indent=1))
    print("[clay] done %.0fs -> %s" % (time.time() - t0, out), flush=True)


if __name__ == "__main__":
    main(sys.argv)
