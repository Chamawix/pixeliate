"""Grey test mesh of the generic blob guide (mannequin spec blob_base: two ellipsoids on the base bone, flat bottom),
painted clay grey with two dark eyes on the front (+x), in the painted.npz format of mesh_paint.py.
Used to preview the blob clips (clay_color.py --blob idle|hop) before any Krea2 / TripoSG step.  2026-11-25.

  python blob_dome.py <out dir>      -> painted.npz, registration.json (identity)
"""
import json
import sys
from pathlib import Path

import numpy as np

ELL = [((0.0, -0.42, 0.0), (0.8, 0.62, 0.8)), ((0.0, -0.18, 0.0), (0.86, 0.38, 0.86))]   # specs/blob_base.json
C = np.array([0.0, -0.42, 0.0])
GROUND = 0.14            # y is down: flatten the bottom bulge into a contact patch


def ray_exit(u, e, r):
    o = (C - np.array(e)) / np.array(r)
    d = u / np.array(r)
    a, b, c = (d * d).sum(1), 2 * (o * d).sum(1), (o * o).sum() - 1.0
    return (-b + np.sqrt(b * b - 4 * a * c)) / (2 * a)


def main(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    nt, npn = 96, 192
    th = np.linspace(0, np.pi, nt)
    ph = np.linspace(0, 2 * np.pi, npn, endpoint=False)
    T, P = np.meshgrid(th, ph, indexing="ij")
    u = np.stack([np.sin(T) * np.cos(P), -np.cos(T), np.sin(T) * np.sin(P)], -1).reshape(-1, 3)   # th=0 -> top (y up = -y)
    rad = np.max([ray_exit(u, e, r) for e, r in ELL], 0).reshape(nt, npn)
    from scipy.ndimage import gaussian_filter1d    # smooth the profile: no rim where the two ellipsoids meet
    rad = np.maximum(gaussian_filter1d(rad, 7, axis=0, mode='nearest'), np.max([ray_exit(u, e, r) for e, r in ELL], 0).reshape(nt, npn) * 0.97).ravel()
    V = C + u * rad[:, None]
    V[:, 1] = np.minimum(V[:, 1], GROUND)
    F = []
    for i in range(nt - 1):
        for j in range(npn):
            a, b = i * npn + j, i * npn + (j + 1) % npn
            c, d = a + npn, b + npn
            F += [(a, c, b), (b, c, d)]
    F = np.array(F)
    e1, e2 = V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]
    area = 0.5 * np.linalg.norm(np.cross(e1, e2), axis=1)
    rng = np.random.default_rng(7)
    ns = 2_500_000
    fi = rng.choice(len(F), ns, p=area / area.sum())
    r1, r2 = rng.random(ns), rng.random(ns)
    s = np.sqrt(r1)
    B = np.stack([1 - s, s * (1 - r2), s * r2], 1).astype(np.float32)
    X = np.einsum("sk,skc->sc", B, V[F[fi]])
    rgb = np.full((ns, 3), 0.74, np.float32)
    rgb[X[:, 1] > GROUND - 0.02] = 0.55                    # contact patch a bit darker
    for zc in (-0.24, 0.24):                                # two eyes on the front (+x faces the S camera)
        eye = (X[:, 0] > 0.3) & (((X[:, 2] - zc) / 0.075) ** 2 + ((X[:, 1] + 0.62) / 0.11) ** 2 < 1)
        rgb[eye] = 0.12
    np.savez_compressed(out / "painted.npz", V=V, F=F, fi=fi, B=B, rgb=rgb)
    (out / "registration.json").write_text(json.dumps({"R_splat_to_mannequin": np.eye(3).tolist(), "scale_px_per_splat_unit": 1.0,
                                                       "translate_px": [0, 0, 0], "note": "blob_dome.py: built in mannequin units"}, indent=1))
    print("dome: %d verts, %d faces, %d samples -> %s" % (len(V), len(F), ns, out))


if __name__ == "__main__":
    main(sys.argv[1])
