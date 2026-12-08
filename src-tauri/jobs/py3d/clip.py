"""mannequin.clip : animation clips as JSON keyframes (the format the future skeleton / animation editor reads and writes).

Clip JSON (clips/<name>.json):
{
  "name": "walk", "frames": 16, "loop": true, "fps": 11, "plant": true,
  "mirror_phase": 0.5,            # optional, loop clips: "far_<bone>" = the "<bone>" curve shifted by this fraction of the cycle,
                                  #   unless far_<bone> has its own keys
  "keys": [ {"t": 0.0, "interp": "smooth", "bones": {"thigh": 28, "shin": -15, ...}, "root": [0, 0, 0]}, ... ]
}
  t       : position in the cycle, 0 <= t < 1 (loop) or 0..1 (one-shot)
  interp  : interpolation from this key to the next: "smooth" (Catmull-Rom, periodic when loop), "linear", "hold"
  bones   : local joint angle in degrees about the lateral axis (sign convention of pose.py: + = forward swing, knee flexion < 0)
  root    : optional root offset in spec units (x forward, y DOWN, z near side); with "plant" the feet are put back on the ground anyway

    angles_at(clip, f) -> {bone instance name: deg}, root offset     (f = frame index)
    from_function(fn, n_keys, name) -> clip dict sampled from a python curve (used to turn the old walk curves into a preset)
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
CLIPS = HERE / "clips"


def load(name_or_path):
    p = Path(name_or_path)
    if not p.suffix:
        p = CLIPS / (str(name_or_path) + ".json")
    return json.loads(p.read_text(encoding="utf-8"))


def _channels(clip):
    """-> {channel: [(t, value, interp)]}; channels are bone names and root0 / root1 / root2."""
    ch = {}
    for k in sorted(clip["keys"], key=lambda k: k["t"]):
        it = k.get("interp", "smooth")
        for b, v in (k.get("bones") or {}).items():
            ch.setdefault(b, []).append((float(k["t"]), float(v), it))
        for i, v in enumerate(k.get("root") or []):
            ch.setdefault("root%d" % i, []).append((float(k["t"]), float(v), it))
    return ch


def _eval(keys, t, loop):
    if len(keys) == 1:
        return keys[0][1]
    ts = [k[0] for k in keys]
    n = len(keys)
    if loop:
        t = t % 1.0
        i = max(j for j in range(n) if ts[j] <= t) if t >= ts[0] else n - 1
        j = (i + 1) % n
        t0, t1 = ts[i], ts[j] + (1.0 if j <= i else 0.0)
        tt = t + (1.0 if t < t0 else 0.0)
    else:
        if t <= ts[0]:
            return keys[0][1]
        if t >= ts[-1]:
            return keys[-1][1]
        i = max(j for j in range(n) if ts[j] <= t)
        j = i + 1
        t0, t1, tt = ts[i], ts[j], t
    u = (tt - t0) / max(t1 - t0, 1e-9)
    v0, v1, it = keys[i][1], keys[j][1], keys[i][2]
    if it == "hold":
        return v0
    if it == "linear":
        return v0 + (v1 - v0) * u
    vm = keys[(i - 1) % n][1] if (loop or i > 0) else v0                  # Catmull-Rom
    vp = keys[(j + 1) % n][1] if (loop or j + 1 < n) else v1
    u2, u3 = u * u, u * u * u
    return 0.5 * (2 * v0 + (-vm + v1) * u + (2 * vm - 5 * v0 + 4 * v1 - vp) * u2 + (-vm + 3 * v0 - 3 * v1 + vp) * u3)


def angles_at(clip, f):
    n = int(clip["frames"])
    loop = bool(clip.get("loop", True))
    t = f / n if loop else f / max(n - 1, 1)
    ch = _channels(clip)
    out = {}
    for b, keys in ch.items():
        if b.startswith("root"):
            continue
        out[b] = _eval(keys, t, loop)
    ph = clip.get("mirror_phase")
    if ph is not None and loop:
        for b, keys in ch.items():
            if b.startswith("root") or b.startswith("far_") or ("far_" + b) in ch:
                continue
            out["far_" + b] = _eval(keys, t + float(ph), loop)
    root = [(_eval(ch["root%d" % i], t, loop) if ("root%d" % i) in ch else 0.0) for i in range(3)]
    return out, root


def from_function(fn, n_keys, name, frames=16, near=("thigh", "shin", "upper_arm", "forearm"), extra=("torso",), **meta):
    keys = []
    for k in range(n_keys):
        t = k / n_keys
        A = fn(t)
        keys.append(dict(t=round(t, 4), interp="smooth", bones={b: round(A[b], 2) for b in list(near) + list(extra) if b in A}))
    return dict(name=name, frames=frames, loop=True, fps=11, plant=True, mirror_phase=0.5, keys=keys, **meta)


if __name__ == "__main__":
    import pose
    CLIPS.mkdir(exist_ok=True)
    walk = from_function(pose.walk_angles, 8, "walk", note="sampled from pose.walk_angles (classic walk curves), 8 keys, Catmull-Rom")
    (CLIPS / "walk.json").write_text(json.dumps(walk, indent=1), encoding="utf-8")
    # check: the clip reproduces the curves
    err = 0.0
    for f in range(16):
        a, _ = angles_at(walk, f)
        ref = pose.walk_angles(f / 16)
        err = max(err, max(abs(a[b] - ref[b]) for b in ref))
    print("walk.json written, max deviation vs the python curves: %.2f deg" % err)
    idle = dict(name="idle", frames=16, loop=True, fps=8, plant=True, keys=[
        dict(t=0.0, interp="smooth", bones={"torso": -1.0, "upper_arm": 2.0, "far_upper_arm": 2.0, "forearm": 8.0, "far_forearm": 8.0, "shin": -2.0, "far_shin": -2.0, "thigh": 1.0, "far_thigh": 1.0}),
        dict(t=0.5, interp="smooth", bones={"torso": -3.0, "upper_arm": -1.0, "far_upper_arm": -1.0, "forearm": 12.0, "far_forearm": 12.0, "shin": -7.0, "far_shin": -7.0, "thigh": 3.5, "far_thigh": 3.5}),
    ], note="breathing: slight knee bend and torso lean, both sides together (no mirror_phase)")
    (CLIPS / "idle.json").write_text(json.dumps(idle, indent=1), encoding="utf-8")
    print("idle.json written")
