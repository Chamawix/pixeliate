"""Shared helpers for the Idol-splat skinning prototype (CPU only, numpy + Pillow).

Puts the paths, the mannequin spec loading and the world conventions in one place so that
register.py / skin.py / animate.py agree.

Mannequin world (core.py conventions), in 512-px world units:
    x = forward (the character faces +x), y = DOWN, z = near side (+z).
    The canvas is 512 px, the ground line is at y = 468, the body's x centre at x = 260.
"""
from __future__ import annotations

import json
import sys
import types
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent          # package: every module sits in this folder
ROOT = HERE
PROBE = HERE                                    # package: everything is in this folder
MANNEQUIN = HERE
OUT = HERE / "_out"                             # only for the old standalone scripts; env vars override
import os as _os   # planner 2026-11-23: inputs overridable by env (IDOL_SKIN_OUT, IDOL_PLY, IDOL_FIT, IDOL_SPEC, IDOL_CLIP); defaults = the archer run
SKIN = Path(_os.environ.get("IDOL_SKIN_OUT", OUT / "skin"))
PLY = Path(_os.environ.get("IDOL_PLY", OUT / "SE_staged_131072g_50s.ply"))
FIT = Path(_os.environ.get("IDOL_FIT", OUT / "aligned_fine" / "SE_al_fit.json"))
SPEC = Path(_os.environ.get("IDOL_SPEC", MANNEQUIN / "specs" / "human_normal.json"))
CLIP = Path(_os.environ.get("IDOL_CLIP", MANNEQUIN / "clips" / "walk.json"))

sys.path.insert(0, str(HERE))          # package: every module sits next to this one


def _stub_jsonschema():
    """spec.finalize() validates against a JSON schema; jsonschema is not installed in that venv.
    The schema check is a no-op here (the spec file is ours), the repair still runs."""
    if "jsonschema" in sys.modules:
        return
    try:
        import jsonschema  # noqa: F401
    except ImportError:
        m = types.ModuleType("jsonschema")

        class _V:
            def __init__(self, schema):
                pass

            def iter_errors(self, inst):
                return iter(())

        m.Draft202012Validator = _V
        sys.modules["jsonschema"] = m


_stub_jsonschema()

import core  # noqa: E402
import pose  # noqa: E402
import spec as SP  # noqa: E402
import clip as CL  # noqa: E402
import render_views as R  # noqa: E402
import align_view as AV  # noqa: E402
import render_aligned as RA  # noqa: E402


def load_spec(path=SPEC):
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    sp, log, errs = SP.finalize(raw)
    return sp, log, errs


def mannequin():
    """-> (spec, rest bones in spec units, scale px/u, translation px, canvas centre x, ground line y)"""
    sp, _, _ = load_spec()
    rest = core.expand(sp)
    s, T, ox = pose.fit(sp, rest)
    gc = set(sp.get("ground_contact") or ["foot"])
    ground = max((b["end"][1] for b in rest if b["base"] in gc or b["name"] in gc), default=None)
    return sp, rest, float(s), np.array(T, float), float(ox), ground


def bone_px(rest, s, T):
    """-> dict bone name -> (start_px, end_px) in the 512-px mannequin canvas."""
    out = {}
    for b in rest:
        out[b["name"]] = (np.asarray(b["start"], float) * s + T, np.asarray(b["end"], float) * s + T)
    return out


def prim_bbox_px(rest, s, T):
    """-> (lo, hi) of every primitive of the rest pose, in 512-px canvas units (the visual body)."""
    ones = [p for b in rest for p in core.make_prims(b, s, T)]
    lo = np.min([p.bbox[0] for p in ones], 0)
    hi = np.max([p.bbox[1] for p in ones], 0)
    return lo, hi


def camera_basis(az_deg):
    """mannequin camera for a view azimuth (S 0, SE 45, E 90, NE 135, N 180).
    -> (d toward the camera, screen right, screen up) with the SAME handedness as core.render:
       screen right = (sin a, 0, -cos a), screen up = world up = -y (y is down), depth along d."""
    a = np.radians(az_deg)
    d = np.array([np.cos(a), 0.0, np.sin(a)])
    right = np.array([np.sin(a), 0.0, -np.cos(a)])
    up = np.array([0.0, -1.0, 0.0])
    return d, right, up


def render_view(splat, az_deg, size=160, half_extent=240.0, floor=0.25):
    """render the splat with the mannequin camera convention (render_aligned.render_b)."""
    d, right, up = camera_basis(az_deg)
    img, alpha, _ = RA.render_b(splat, d, right, up, size, half_extent, False, floor)
    return img, alpha


def project(p, az_deg, size, half_extent):
    """world point (3D, mannequin units) -> pixel (x, y) of the rendered view."""
    d, right, up = camera_basis(az_deg)
    s = size / (2.0 * half_extent)
    return (float(p @ right) * s + size / 2.0, size / 2.0 - float(p @ up) * s)
