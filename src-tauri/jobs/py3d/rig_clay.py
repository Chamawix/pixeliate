"""A mannequin spec (charpipe/mannequin, the shape guides) as a skinned clay point cloud, for clay_color.py --rig.

2026-12-02. The blob chain animates ONE generic dome with hand-written squash curves (clay_color.py --blob). Every other
body plan (quadruped, serpent, flyer, swimmer, multiped, biped, hopper) has a skeleton in its spec: this module turns
the spec into surface samples skinned to its bones, and poses them with the bone-keyframe clips of the mannequin
(mannequin/clips/<locomotion>_<clip>.json). clay_color.py then renders the same outputs as for the blob (grey rest
renders for Krea2, 16-frame renders, exact flow maps to the rest pose), so krea_fit / krea_warp / hybrid_sprites run
unchanged.

    python rig_clay.py <spec.json> <out dir>          -> <out>/rig.npz (+ rig.json: counts, framing)
    python rig_clay.py <spec.json> <out dir> --preview walk   -> also a grey 8-direction GIF of that clip (no Krea)

rig.npz: P (n,3) rest points (spec units, x forward, y DOWN, z near side), N (n,3) normals, idx (n,3) int16 bone indices,
w (n,3) float32 weights (sum 1), rgb (n,3) clay grey with eyes, spec (the finalised spec as JSON text).

Clip channels (an extension of mannequin/clip.py, same keyframe format): "<bone>" = rotation about the lateral z axis
(pose.py convention: + swings a hanging limb forward), "<bone>@y" = yaw about the vertical axis (+ turns +x towards
+z, the near side), "<bone>@x" = roll about the forward axis (+ turns +y (down) towards +z). Far twins ("far_<bone>")
are mirrored through z: their @x and @y angles are negated here, so a clip writes the SAME value on both sides for a
symmetric motion (two wings flapping together). "root" = [x, y, z] offset in spec units (y down: negative = up).
"""
from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
MANNEQUIN = HERE
sys.path.insert(0, str(MANNEQUIN))
import core            # noqa: E402
import spec as SP      # noqa: E402
import clip as CL      # noqa: E402

CLIPS = HERE / "clips"
GREY = 0.74
EYE = 0.12
FRAMING_MARGIN = 1.12
# the clips of each locomotion: the framing is the union of all of them (and of the rest pose), so the rest renders
# (painted by Krea2) and every clip line up pixel for pixel
LOCOMOTION_CLIPS = {
    "quadruped": ("idle", "walk"), "multiped": ("idle", "walk"), "serpent": ("idle", "slither"),
    "flyer": ("idle", "fly"), "swimmer": ("idle", "swim"), "hopper": ("idle", "hop"), "biped": ("idle", "walk"),
    "blob": ("idle", "hop"),
}


def clip_path(locomotion: str, name: str) -> Path:
    return CLIPS / ("%s_%s.json" % (locomotion, name))


def load_clip(locomotion: str, name_or_path: str, frames: int):
    """'rest' -> None (no motion); a path to a JSON clip; or a clip name of this locomotion."""
    if name_or_path in (None, "", "rest"):
        return None
    p = Path(name_or_path)
    if not p.suffix:
        p = clip_path(locomotion, name_or_path)
    clip = json.loads(p.read_text(encoding="utf-8"))
    return dict(clip, frames=int(frames))


# ------------------------------------------------------------------ rotations
def _rz(deg):          # pose.Rz: (0,1,0) -> (sin t, cos t, 0)
    t = math.radians(deg)
    c, s = math.cos(t), math.sin(t)
    return np.array([[c, s, 0.0], [-s, c, 0.0], [0.0, 0.0, 1.0]])


def _ry(deg):          # (1,0,0) -> (cos t, 0, sin t)
    t = math.radians(deg)
    c, s = math.cos(t), math.sin(t)
    return np.array([[c, 0.0, -s], [0.0, 1.0, 0.0], [s, 0.0, c]])


def _rx(deg):          # (0,1,0) -> (0, cos t, sin t)
    t = math.radians(deg)
    c, s = math.cos(t), math.sin(t)
    return np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]])


def local_rotation(bone, ang):
    n = bone["name"]
    sg = -1.0 if bone["twin"] else 1.0
    return _rz(ang.get(n, 0.0)) @ _ry(sg * ang.get(n + "@y", 0.0)) @ _rx(sg * ang.get(n + "@x", 0.0))


def angles(clip, f):
    """-> ({channel: deg}, root[3]); mirror_phase applies to the @x / @y channels too."""
    if clip is None:
        return {}, [0.0, 0.0, 0.0]
    ang, root = CL.angles_at(clip, f)
    for ch in list(ang):                 # no far_ channel (no mirror_phase): the far twin moves like the near one
        if not ch.startswith("far_") and ("far_" + ch) not in ang:
            ang["far_" + ch] = ang[ch]
    return ang, root


def pose(rest, ang, root=(0.0, 0.0, 0.0)):
    """-> (start (B,3), R (B,3,3)) posed, for the bones of `rest` in order (rest = core.expand(spec))."""
    index = {b["name"]: i for i, b in enumerate(rest)}
    S = np.zeros((len(rest), 3))
    R = np.zeros((len(rest), 3, 3))
    for i, b in enumerate(rest):
        Rl = local_rotation(b, ang)
        p = b["parent"]
        if p is None:
            R[i] = Rl
            S[i] = b["start"] + np.asarray(root, float)
        else:
            j = index[p]
            R[i] = R[j] @ Rl
            pend_rest = rest[j]["end"]
            pend = S[j] + R[j] @ (pend_rest - rest[j]["start"])
            S[i] = pend + R[j] @ (b["start"] - pend_rest)
    return S, R


# ------------------------------------------------------------------ sampling
def _grad(prim, p, eps):
    g = np.empty_like(p)
    for k in range(3):
        a, b = p.copy(), p.copy()
        a[:, k] += eps
        b[:, k] -= eps
        g[:, k] = (prim.sd(a[:, 0], a[:, 1], a[:, 2]) - prim.sd(b[:, 0], b[:, 1], b[:, 2])) / (2 * eps)
    return g


def _overlap(b1, b2):
    return bool(np.all(b1[0] <= b2[1]) and np.all(b2[0] <= b1[1]))


def sample_surface(rest, h, rng, oversample=4.0):
    """-> P (n,3), N (n,3), bone (n,) : points on the union surface, about one per h x h patch."""
    prims = [(i, p) for i, b in enumerate(rest) for p in core.make_prims(b, 1.0, (0.0, 0.0, 0.0))]
    Ps, Ns, Bs = [], [], []
    for k, (bi, pr) in enumerate(prims):
        lo, hi = np.array(pr.bbox[0], float), np.array(pr.bbox[1], float)
        pad = 0.04 * (hi - lo).max() + 2 * h
        lo, hi = lo - pad, hi + pad
        e = hi - lo
        area = 2.0 * (e[0] * e[1] + e[1] * e[2] + e[0] * e[2]) * 0.6
        m = int(np.clip(oversample * area / (h * h), 2e4, 3e6))
        p = lo + rng.random((m, 3)) * e
        eps = max(1e-4, 0.25 * h)
        for _ in range(10):
            d = pr.sd(p[:, 0], p[:, 1], p[:, 2])
            g = _grad(pr, p, eps)
            gg = np.maximum((g * g).sum(1), 1e-12)
            p = p - (d / gg)[:, None] * g
        d = pr.sd(p[:, 0], p[:, 1], p[:, 2])
        keep = np.abs(d) < 0.5 * h
        p = p[keep]
        for k2, (_, other) in enumerate(prims):             # drop what is inside another primitive (the union surface)
            if k2 == k or not len(p) or not _overlap(pr.bbox, other.bbox):
                continue
            p = p[other.sd(p[:, 0], p[:, 1], p[:, 2]) > -0.5 * h]
        if not len(p):
            continue
        g = _grad(pr, p, eps)
        n = g / np.maximum(np.linalg.norm(g, axis=1, keepdims=True), 1e-12)
        Ps.append(p)
        Ns.append(n)
        Bs.append(np.full(len(p), bi, np.int32))
    P, N, Bn = np.concatenate(Ps), np.concatenate(Ns), np.concatenate(Bs)
    cells = np.floor(P / h).astype(np.int64)                 # thin to about one point per cell: even density
    _, first = np.unique(cells, axis=0, return_index=True)
    first.sort()
    return P[first], N[first], Bn[first]


def skin_weights(rest, P, own, sigma):
    """Rigid on the own bone, blended with the parent and the children near a joint: w = exp(-(d / sigma)^2)."""
    index = {b["name"]: i for i, b in enumerate(rest)}
    nb = len(rest)
    nbrs = {i: set() for i in range(nb)}
    for i, b in enumerate(rest):
        if b["parent"] is not None:
            j = index[b["parent"]]
            nbrs[i].add(j)
            nbrs[j].add(i)
    bone_prims = [core.make_prims(b, 1.0, (0.0, 0.0, 0.0)) for b in rest]
    n = len(P)
    cand = np.full((n, 3), -1, np.int64)
    cw = np.zeros((n, 3))
    cand[:, 0] = own
    cw[:, 0] = 1.0
    for i in range(nb):
        sel = np.nonzero(own == i)[0]
        if not len(sel) or not nbrs[i]:
            continue
        ws = []
        for j in sorted(nbrs[i]):
            q = P[sel]
            d = np.min([pr.sd(q[:, 0], q[:, 1], q[:, 2]) for pr in bone_prims[j]], 0) if bone_prims[j] else np.full(len(sel), np.inf)
            ws.append((j, np.exp(-(np.maximum(d, 0.0) / sigma) ** 2)))
        ws.sort(key=lambda t: -float(t[1].mean()))
        for slot, (j, wj) in enumerate(ws[:2], start=1):
            cand[sel, slot] = j
            cw[sel, slot] = wj
    cw[cand < 0] = 0.0
    cand[cand < 0] = 0
    cw /= cw.sum(1, keepdims=True)
    return cand.astype(np.int16), cw.astype(np.float32)


def eye_bones(rest):
    names = [b["name"] for b in rest]
    for want in ("head", "nhead", "seg0"):
        hits = [i for i, b in enumerate(rest) if b["base"] == want]
        if hits:
            return hits
    return [0]


def paint(rest, P, own):
    """Clay grey, two dark eyes at the front (+x) of each head bone: Krea2 needs the facing, like the blob dome."""
    rgb = np.full((len(P), 3), GREY, np.float32)
    for bi in eye_bones(rest):
        sel = np.nonzero(own == bi)[0]
        if len(sel) < 50:
            continue
        q = P[sel]
        lo, hi = q.min(0), q.max(0)
        c, r = (lo + hi) / 2, (hi - lo) / 2
        rad = 0.17 * min(r[1], r[2])
        for side in (-1.0, 1.0):
            target = c + np.array([0.9 * r[0], -0.22 * r[1], side * 0.38 * r[2]])
            front = q[:, 0] > c[0]
            if not front.any():
                continue
            k = np.argmin(np.where(front, ((q - target) ** 2).sum(1), np.inf))
            spot = ((q - q[k]) ** 2).sum(1) < rad * rad
            rgb[sel[spot]] = EYE
    return rgb


def face_forward(spec_raw: dict) -> dict:
    """Serpent guides grow their chain towards +x from the thick end (the head): mirror them in x so the head leads,
    like every other body plan (x forward = the S camera sees the face)."""
    if spec_raw.get("locomotion") != "serpent":
        return spec_raw
    sp = json.loads(json.dumps(spec_raw))
    flip = lambda v: [-float(v[0])] + [float(x) for x in v[1:]]     # noqa: E731
    for b in sp.get("bones", []):
        for key in ("at", "offset", "dir"):
            if key in b:
                b[key] = flip(b[key])
        if "dir" not in b:
            b["dir"] = [0.0, 1.0, 0.0]
        for pr in b.get("prims", []):
            if "off" in pr:
                pr["off"] = flip(pr["off"])
    return sp


def build(spec_raw: dict, density: int = 700, seed: int = 7):
    sp, log = SP.repair_structure(face_forward(spec_raw))          # finalize() minus the JSON-schema check (no jsonschema in this venv)
    try:
        sp = SP.repair_geometry(sp, log)
    except Exception as e:                           # noqa: BLE001 - best effort, as in spec.finalize
        log.append("geometry repair failed: %s" % e)
    errs = log
    rest = core.expand(sp)
    ones = [p for b in rest for p in core.make_prims(b, 1.0, (0, 0, 0))]
    lo = np.min([p.bbox[0] for p in ones], 0)
    hi = np.max([p.bbox[1] for p in ones], 0)
    extent = float((hi - lo).max())
    h = extent / density
    rng = np.random.default_rng(seed)
    P, N, own = sample_surface(rest, h, rng)
    idx, w = skin_weights(rest, P, own, sigma=0.05 * extent)
    rgb = paint(rest, P, own)
    return sp, rest, dict(P=P.astype(np.float32), N=N.astype(np.float32), idx=idx, w=w, rgb=rgb,
                          spec=np.array(json.dumps(sp))), dict(points=int(len(P)), h=h, extent=extent,
                                                               repairs=[str(e) for e in errs])


# ------------------------------------------------------------------ posing (clay_color.py --rig)
class Rig:
    def __init__(self, npz_path: Path):
        z = np.load(npz_path)
        self.sp = json.loads(str(z["spec"]))
        self.rest = core.expand(self.sp)
        self.P = z["P"].astype(np.float64)
        self.N = z["N"].astype(np.float64)
        self.idx = z["idx"].astype(np.int64)
        self.w = z["w"].astype(np.float64)
        self.rgb = z["rgb"]
        self.locomotion = self.sp.get("locomotion") or "biped"
        self.S0 = np.array([b["start"] for b in self.rest])
        dom = self.idx[:, 0]
        gc = set(self.sp.get("ground_contact") or [])
        gbones = [i for i, b in enumerate(self.rest) if b["base"] in gc or b["name"] in gc]
        self.ground_sel = np.nonzero(np.isin(dom, gbones))[0] if gbones else np.zeros(0, np.int64)
        self.rest_ground = float(np.percentile(self.P[self.ground_sel, 1], 99.5)) if len(self.ground_sel) else None

    def posed(self, clip, f, sub=None):
        """-> (P, N) posed for frame f of the clip (None = rest). sub: an index array (framing on a subset)."""
        ang, root = angles(clip, f)
        S, R = pose(self.rest, ang, root)
        P0 = self.P if sub is None else self.P[sub]
        N0 = self.N if sub is None else self.N[sub]
        idx = self.idx if sub is None else self.idx[sub]
        w = self.w if sub is None else self.w[sub]
        P = np.zeros_like(P0)
        N = np.zeros_like(N0)
        for k in range(idx.shape[1]):
            b = idx[:, k]
            local = P0 - self.S0[b]
            P += w[:, k, None] * (S[b] + np.einsum("nij,nj->ni", R[b], local))
            N += w[:, k, None] * np.einsum("nij,nj->ni", R[b], N0)
        N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-12)
        if clip is not None and clip.get("plant", True) and self.rest_ground is not None and sub is None:
            P[:, 1] += self.rest_ground - float(np.percentile(P[self.ground_sel, 1], 99.5))
        return P, N

    def framing(self, half_extent):
        """(shift, ext) shared by the rest pose and every clip of the locomotion (see LOCOMOTION_CLIPS)."""
        sub = np.arange(0, len(self.P), max(1, len(self.P) // 40000))
        clouds = [self.P[sub]]
        for name in LOCOMOTION_CLIPS.get(self.locomotion, ()):
            p = clip_path(self.locomotion, name)
            if not p.is_file():
                continue
            clip = load_clip(self.locomotion, str(p), 16)
            for f in range(16):
                P, _ = self.posed(clip, f)
                clouds.append(P[sub])
        allp = np.concatenate(clouds)
        lo, hi = allp.min(0), allp.max(0)
        shift = (lo + hi) / 2.0
        return shift, half_extent(allp - shift, margin=FRAMING_MARGIN)


def clay_setup(npz_path, clip_arg, nfr, half_extent, vertex_normals=None):
    """For clay_color.py: -> posed_samples(f or None), shift, ext, clip info, rgb, rig."""
    rig = Rig(Path(npz_path))
    clip = load_clip(rig.locomotion, clip_arg, nfr)
    shift, ext = rig.framing(half_extent)

    def posed_samples(f):
        P, N = rig.posed(None if f is None else clip, 0 if f is None else f)
        return P - shift, N

    return posed_samples, shift, ext, {"frames": nfr if clip is not None else 1}, rig.rgb, rig


def main(argv):
    spec_p, out = Path(argv[1]), Path(argv[2])
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    sp, rest, arrays, info = build(json.loads(spec_p.read_text(encoding="utf-8")))
    np.savez_compressed(out / "rig.npz", **arrays)
    info.update(spec=sp.get("name"), locomotion=sp.get("locomotion"), bones=[b["name"] for b in rest],
                seconds=round(time.time() - t0, 1))
    (out / "rig.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    print("[rig] %s: %d points, %d bones, %.0fs -> %s" % (sp.get("name"), info["points"], len(rest), time.time() - t0, out),
          flush=True)


if __name__ == "__main__":
    main(sys.argv)
