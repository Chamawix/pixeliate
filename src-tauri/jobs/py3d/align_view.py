"""Find the vertical axis and the yaw of an Idol splat by silhouette matching against the input image (fast point projection, CPU).
Idol PLYs came out Y-up here although decode_camera reads as Z-up: we do not trust the axis, we fit it.
  python align_view.py --ply X.ply --image input.png  -> prints / returns best (up_axis, up_sign, yaw_deg, mirror, iou)"""
import argparse, json, math
from pathlib import Path
import numpy as np
from PIL import Image
import sys; sys.path.insert(0, str(Path(__file__).resolve().parent))
import render_views as R

N = 96


def basis(up_axis, up_sign, yaw):
    up = np.zeros(3); up[up_axis] = up_sign
    # a horizontal reference axis orthogonal to up
    ref = np.zeros(3); ref[(up_axis + 1) % 3] = 1.0
    ref2 = np.cross(up, ref)
    d = math.cos(yaw) * ref + math.sin(yaw) * ref2              # camera direction (from object to camera), horizontal
    right = np.cross(-d, up); right /= np.linalg.norm(right)
    return d, right, up


def sil_points(xyz, right, up, ext, mirror=False):
    u = xyz @ right * (-1 if mirror else 1); v = xyz @ up
    occ = np.zeros((N, N), bool)
    i = np.clip(((u / ext) * 0.5 + 0.5) * N, 0, N - 1).astype(int)
    j = np.clip((0.5 - (v / ext) * 0.5) * N, 0, N - 1).astype(int)
    occ[j, i] = True
    return occ


def sil_image(path):
    a = np.asarray(Image.open(path).convert("RGB")).astype(int)
    bgc = np.median(np.concatenate([a[:4, :4].reshape(-1, 3), a[:4, -4:].reshape(-1, 3), a[-4:, :4].reshape(-1, 3), a[-4:, -4:].reshape(-1, 3)]), 0)
    m = (np.abs(a - bgc).sum(-1) > 30)                       # background = corner colour (Idol's input copy is on black)
    ys, xs = np.nonzero(m)
    y0, y1, x0, x1 = ys.min(), ys.max(), xs.min(), xs.max()
    h = max(y1 - y0, x1 - x0) * 1.08
    cy, cx = (y0 + y1) / 2, (x0 + x1) / 2
    crop = Image.fromarray(m.astype(np.uint8) * 255).crop((int(cx - h / 2), int(cy - h / 2), int(cx + h / 2), int(cy + h / 2)))
    return np.asarray(crop.resize((N, N), Image.BILINEAR)) > 127


def img_rgb(path):
    """input image cropped like sil_image -> (N, N, 3) float, mask"""
    a = np.asarray(Image.open(path).convert("RGB")).astype(np.float32)
    bgc = np.median(np.concatenate([a[:4, :4].reshape(-1, 3), a[-4:, -4:].reshape(-1, 3)]), 0)
    m = (np.abs(a - bgc).sum(-1) > 30)
    ys, xs = np.nonzero(m)
    y0, y1, x0, x1 = ys.min(), ys.max(), xs.min(), xs.max()
    h = max(y1 - y0, x1 - x0) * 1.08
    cy, cx = (y0 + y1) / 2, (x0 + x1) / 2
    box = (int(cx - h / 2), int(cy - h / 2), int(cx + h / 2), int(cy + h / 2))
    return np.asarray(Image.fromarray(a.astype(np.uint8)).crop(box).resize((N, N), Image.BILINEAR)).astype(np.float32) / 255


def colour_err(xyz, rgb, d, right, up, mirror, target_rgb, target_m):
    """front-most point colour per pixel (point splat) vs the input colours, mean abs error inside both masks"""
    u = xyz @ right * (-1 if mirror else 1); v = xyz @ up
    ext = 1.08 * max(np.ptp(u), np.ptp(v)) / 2
    i = np.clip(((u / ext) * 0.5 + 0.5) * N, 0, N - 1).astype(int)
    j = np.clip((0.5 - (v / ext) * 0.5) * N, 0, N - 1).astype(int)
    depth = xyz @ d
    o = np.argsort(depth)                                   # far first, near last overwrite
    img = np.full((N, N, 3), np.nan, np.float32)
    img[j[o], i[o]] = rgb[o]
    ok = ~np.isnan(img[..., 0]) & target_m
    return float(np.abs(img[ok] - target_rgb[ok]).mean()) if ok.sum() > 50 else 9.0


def fit(ply, image, allow_mirror=False):
    """allow_mirror=False: Idol PLYs all came out with the same handedness (A, CS, CSE, 2026-11-23) - a mirror candidate is a false match"""
    s = R.read_ply(ply)
    xyz = s["xyz"][s["opacity"] > 0.3]
    xyz = xyz - (np.percentile(xyz, 1, 0) + np.percentile(xyz, 99, 0)) / 2
    target = sil_image(image)
    best = None
    allc = []
    for ax in range(3):
        for sg in (1, -1):
            for yd in range(0, 360, 5):
                for mir in ((False, True) if allow_mirror else (False,)):
                    d, right, up = basis(ax, sg, math.radians(yd))
                    u, v = xyz @ right, xyz @ up
                    ext = 1.08 * max(np.ptp(u), np.ptp(v)) / 2
                    occ = sil_points(xyz, right, up, ext, mir)
                    # dilate the point cloud a little
                    occ = occ | np.roll(occ, 1, 0) | np.roll(occ, -1, 0) | np.roll(occ, 1, 1) | np.roll(occ, -1, 1)
                    iou = (occ & target).sum() / max((occ | target).sum(), 1)
                    allc.append((ax, sg, yd, mir, float(iou)))
                    if best is None or iou > best[-1]:
                        best = (ax, sg, yd, mir, float(iou))
    # silhouettes cannot tell a view from its mirror rotated by 180 deg: among the candidates within 0.03 IoU of the best,
    # keep the one whose visible colours match the input
    rgb = s["rgb"][s["opacity"] > 0.3]
    trgb, tm = img_rgb(image), target
    cands = [c for c in allc if c[-1] >= best[-1] - 0.03]
    scored = []
    for ax, sg, yd, mir, iou in cands:
        d, right, up = basis(ax, sg, math.radians(yd))
        scored.append((colour_err(xyz, rgb, d, right, up, mir, trgb, tm), ax, sg, yd, mir, iou))
    ce, ax, sg, yd, mir, iou = min(scored)
    return dict(up_axis=ax, up_sign=sg, yaw_deg=yd, mirror=mir, iou=round(iou, 3), colour_err=round(ce, 4), n_candidates=len(cands))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--ply", required=True); ap.add_argument("--image", required=True)
    a = ap.parse_args()
    print(json.dumps(fit(a.ply, a.image)))


def _crop_obj(rgb, mask, size):
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return None, None
    y0, y1, x0, x1 = ys.min(), ys.max(), xs.min(), xs.max()
    h = max(y1 - y0, x1 - x0) * 1.08
    cy, cx = (y0 + y1) / 2, (x0 + x1) / 2
    box = (int(cx - h / 2), int(cy - h / 2), int(cx + h / 2), int(cy + h / 2))
    im = Image.fromarray((np.clip(rgb, 0, 1) * 255).astype(np.uint8)).crop(box).resize((size, size), Image.BILINEAR)
    m = Image.fromarray(mask.astype(np.uint8) * 255).crop(box).resize((size, size), Image.BILINEAR)
    return np.asarray(im).astype(np.float32) / 255, np.asarray(m) > 127


def refine_yaw(ply, image, coarse, span=60, step=5, size=96):
    """fine yaw search with the real splat rasteriser: mean |RGB| error vs the input over the union of masks (objects cropped alike)"""
    import render_aligned as RA
    s = R.read_ply(ply)
    s["xyz"] = s["xyz"] - (np.percentile(s["xyz"], 1, 0) + np.percentile(s["xyz"], 99, 0)) / 2
    ext = 1.08 * float(np.percentile(np.abs(s["xyz"]), 99.7))
    a = np.asarray(Image.open(image).convert("RGB")).astype(np.float32) / 255
    bgc = np.median(np.concatenate([a[:4, :4].reshape(-1, 3), a[-4:, -4:].reshape(-1, 3)]), 0)
    ti, tm = _crop_obj(a, np.abs(a - bgc).sum(-1) > 30 / 255, size)
    ti = np.where(tm[..., None], ti, 1.0)
    best = None
    for yd in range(int(coarse["yaw_deg"] - span), int(coarse["yaw_deg"] + span) + 1, step):
        d, right, up = basis(coarse["up_axis"], coarse["up_sign"], math.radians(yd))
        img, alpha, _ = RA.render_b(s, d, right, up, 2 * size, ext, False)
        ri, rm = _crop_obj(img.astype(np.float32) / 255, alpha > 0.5, size)
        if ri is None:
            continue
        ri = np.where(rm[..., None], ri, 1.0)
        u = rm | tm
        err = float(np.abs(ri - ti)[u].mean())
        if best is None or err < best[0]:
            best = (err, yd)
    out = dict(coarse, coarse_yaw_deg=coarse["yaw_deg"], yaw_deg=best[1] % 360, fine_err=round(best[0], 4))
    return out
