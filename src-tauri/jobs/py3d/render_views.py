"""Small numpy Gaussian-splat rasterizer (no gsplat, no CUDA): orthographic views around the vertical axis.

Coordinate convention taken from the Idol SDK `decode_camera`: world is Z-up, the input camera sits in direction
d = (sin(yaw) cos(pitch), cos(yaw) cos(pitch), sin(pitch)) from the object centre. A view rotated by `theta`
degrees around Z is the same camera with yaw + theta.

Usage (venv python):
  render_views.py --ply a.ply --camera a_camera.json --out-dir DIR --prefix A --input-az 90 --sign 1
Views S 0, SE 45, E 90, NE 135, N 180 are the *target* azimuths of the character; the input image is assumed to show
azimuth --input-az, so the camera yaw offset is sign*(target - input_az).
White background, 512 px, front-to-back alpha compositing, 3-sigma truncation, half-pixel variance floor.
"""
import argparse
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image

VIEWS = {"S": 0, "SE": 45, "E": 90, "NE": 135, "N": 180}
SH0 = 0.28209479177387814


def read_ply(path):
    from plyfile import PlyData    # only this helper needs it
    v = PlyData.read(str(path))["vertex"].data
    xyz = np.column_stack([v["x"], v["y"], v["z"]]).astype(np.float64)
    opacity = 1 / (1 + np.exp(-np.clip(np.asarray(v["opacity"], np.float64), -80, 80)))
    rgb = np.clip(0.5 + SH0 * np.column_stack([v[f"f_dc_{i}"] for i in range(3)]).astype(np.float64), 0, 1)
    scale = np.exp(np.column_stack([v[f"scale_{i}"] for i in range(3)]).astype(np.float64))
    q = np.column_stack([v[f"rot_{i}"] for i in range(4)]).astype(np.float64)  # w, x, y, z
    q /= np.maximum(np.linalg.norm(q, axis=1, keepdims=True), 1e-12)
    w, x, y, z = q.T
    R = np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y),
                  2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x),
                  2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)], axis=1).reshape(-1, 3, 3)
    cov = (R * scale[:, None, :] ** 2) @ np.swapaxes(R, 1, 2)
    finite = np.isfinite(xyz).all(1) & np.isfinite(cov).all((1, 2)) & np.isfinite(opacity) & np.isfinite(rgb).all(1)
    return {"xyz": xyz[finite], "opacity": opacity[finite], "rgb": rgb[finite], "cov": cov[finite],
            "n": int(len(xyz)), "n_finite": int(finite.sum())}


def camera_basis(yaw, pitch):
    d = np.array([math.sin(yaw) * math.cos(pitch), math.cos(yaw) * math.cos(pitch), math.sin(pitch)])
    f = -d
    up = np.array([0.0, 0.0, 1.0])
    right = np.cross(f, up)
    right /= np.linalg.norm(right)
    upv = np.cross(right, f)
    return d, right, upv


def render(splat, yaw, pitch, size=512, half_extent=None, floor=0.25, bg=1.0):
    d, right, upv = camera_basis(yaw, pitch)
    A = np.stack([right, upv])  # 2x3
    p2 = splat["xyz"] @ A.T
    if half_extent is None:
        half_extent = 1.08 * np.percentile(np.abs(p2).max(axis=1), 99.7)
    s = size / (2 * half_extent)
    cx = p2[:, 0] * s + size / 2
    cy = size / 2 - p2[:, 1] * s  # image y goes down
    cov2 = np.einsum("ij,njk,lk->nil", A, splat["cov"], A) * s * s
    cov2[:, 0, 0] += floor
    cov2[:, 1, 1] += floor
    det = cov2[:, 0, 0] * cov2[:, 1, 1] - cov2[:, 0, 1] ** 2
    ia, ib, ic = cov2[:, 1, 1] / det, -cov2[:, 0, 1] / det, cov2[:, 0, 0] / det
    # image y is flipped: the off-diagonal term changes sign
    ib = -ib
    rx = 3 * np.sqrt(cov2[:, 0, 0])
    ry = 3 * np.sqrt(cov2[:, 1, 1])
    depth = splat["xyz"] @ d  # larger = closer to camera
    order = np.argsort(depth)[::-1]
    rgb = np.zeros((size, size, 3))
    trans = np.ones((size, size))
    op, col = splat["opacity"], splat["rgb"]
    for i in order:
        x, y = cx[i], cy[i]
        x0, x1 = max(0, int(x - rx[i])), min(size, int(x + rx[i]) + 2)
        y0, y1 = max(0, int(y - ry[i])), min(size, int(y + ry[i]) + 2)
        if x0 >= x1 or y0 >= y1:
            continue
        dx = np.arange(x0, x1)[None, :] + 0.5 - x
        dy = np.arange(y0, y1)[:, None] + 0.5 - y
        q = ia[i] * dx * dx + 2 * ib[i] * dx * dy + ic[i] * dy * dy
        alpha = np.where(q <= 9, np.minimum(0.99, op[i] * np.exp(-0.5 * q)), 0.0)
        t = trans[y0:y1, x0:x1]
        rgb[y0:y1, x0:x1] += (t * alpha)[:, :, None] * col[i]
        t *= 1 - alpha
    out = rgb + trans[:, :, None] * bg
    return (np.clip(out, 0, 1) * 255 + 0.5).astype(np.uint8), 1 - trans, half_extent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ply", type=Path, required=True)
    ap.add_argument("--camera", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--prefix", required=True)
    ap.add_argument("--input-az", type=float, required=True)
    ap.add_argument("--sign", type=float, default=1.0)
    ap.add_argument("--pitch", type=float, default=None, help="radians; default = predicted camera pitch")
    ap.add_argument("--size", type=int, default=512)
    ap.add_argument("--views", default="S,SE,E,NE,N")
    ap.add_argument("--also-input-camera", action="store_true", help="also render the predicted input camera (check)")
    a = ap.parse_args()
    cam = json.loads(a.camera.read_text())
    splat = read_ply(a.ply)
    a.out_dir.mkdir(parents=True, exist_ok=True)
    pitch = cam["pitch"] if a.pitch is None else a.pitch
    ext = None
    done = {}
    jobs = [(v, VIEWS[v], a.sign * (VIEWS[v] - a.input_az)) for v in a.views.split(",")]
    if a.also_input_camera:
        jobs.append(("input_cam", None, 0.0))
    for name, az, off in jobs:
        img, alpha, ext_ = render(splat, cam["yaw"] + math.radians(off), pitch if name != "input_cam" else cam["pitch"],
                                  a.size, ext)
        ext = ext or ext_
        p = a.out_dir / f"{a.prefix}_{name}.png"
        Image.fromarray(img).save(p)
        done[name] = {"path": str(p), "offset_deg": off, "coverage": float((alpha > 0.5).mean())}
        print(name, p, flush=True)
    (a.out_dir / f"{a.prefix}_render.json").write_text(json.dumps(
        {"n_gaussians": splat["n"], "n_finite": splat["n_finite"], "half_extent": ext, "camera": cam,
         "pitch_used": pitch, "views": done}, indent=2))


if __name__ == "__main__":
    main()
