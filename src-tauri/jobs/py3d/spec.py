"""mannequin.spec : JSON schema validation + automatic repair of a creature spec (the output of a small LLM is never trusted as is).

    spec, log, errors = finalize(raw_dict)      # repair (clamp lengths / radii, connectivity, single root, unique names, ground contact) then validate
    errors == []  <=> the spec satisfies schema/creature_spec.schema.json
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
SCHEMA = json.loads((HERE / "schema" / "creature_spec.schema.json").read_text(encoding="utf-8"))
LOCO = ("biped", "quadruped", "serpent", "swimmer", "flyer", "hopper", "blob", "multiped")
GROUNDED = ("biped", "quadruped", "hopper", "blob", "serpent", "multiped")
PRIM_KEYS = {"capsule": {"t", "t0", "t1", "r", "r0", "r1", "kz", "off"}, "ellipsoid": {"t", "c", "off", "r", "align", "rot"},
             "box": {"t", "c", "off", "h", "round", "align", "rot"}, "pillow": {"t", "poly", "z", "hz", "round", "hz_profile"}}


def _num(x, lo, hi, default=0.0):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return default
    if x != x:
        return default
    return min(max(x, lo), hi)


def _vec(x, lo=-12.0, hi=12.0, default=0.0):
    if not isinstance(x, (list, tuple)):
        return [default] * 3
    x = list(x)[:3] + [default] * (3 - len(x))
    return [round(_num(v, lo, hi, default), 4) for v in x]


def _name(s, fallback):
    s = re.sub(r"[^a-z0-9_]", "_", str(s or "").lower().strip())[:32]
    return s or fallback


def repair_structure(raw):
    """-> (spec, log). Never raises on a dict."""
    log = []
    sp = copy.deepcopy(raw) if isinstance(raw, dict) else {}

    def note(m):
        log.append(m)
    sp["name"] = _name(sp.get("name"), "creature")[:40]
    if sp.get("locomotion") not in LOCO:
        note("locomotion %r not in %s -> blob" % (sp.get("locomotion"), LOCO))
        sp["locomotion"] = "blob"
    h = _num(sp.get("height_px128"), 16, 120, 64)
    if h != sp.get("height_px128"):
        note("height_px128 %r -> %s" % (sp.get("height_px128"), h))
    sp["height_px128"] = h
    sp["max_width_px128"] = _num(sp.get("max_width_px128", 120), 24, 126, 120)
    sp["facing"] = "E"
    if sp.get("anchor") not in ("bbox", "origin"):
        sp["anchor"] = "bbox"
    o = sp.get("origin_px128")
    sp["origin_px128"] = [_num(o[0], 8, 120, 64), _num(o[1], 40, 126, 117)] if isinstance(o, list) and len(o) == 2 else [64, 117]
    sp.pop("theme", None) if not isinstance(sp.get("theme"), dict) else None
    if isinstance(sp.get("theme"), dict):
        sp["theme"] = {_name(k, "r"): [int(_num(c, 0, 255, 128)) for c in (list(v) + [128, 128, 128])[:3]] for k, v in sp["theme"].items() if isinstance(v, (list, tuple))}
    bones = [b for b in (sp.get("bones") or []) if isinstance(b, dict)][:48]
    if not bones:
        note("no bones: added one sphere bone 'body'")
        bones = [dict(name="body", prims=[dict(t="ellipsoid", r=[0.6, 0.6, 0.6])])]
    # names unique
    seen = {}
    for i, b in enumerate(bones):
        n = _name(b.get("name"), "bone%d" % i)
        if n in seen:
            seen[n] += 1
            n2 = "%s_%d" % (n[:28], seen[n])
            note("duplicate bone name %s -> %s" % (n, n2))
            n = n2
        seen.setdefault(n, 0)
        b["name"] = n
    names = {b["name"] for b in bones}
    # parent graph: unknown parent -> None, cycles broken, single root
    par = {b["name"]: (_name(b.get("parent"), "") if _name(b.get("parent"), "") in names and _name(b.get("parent"), "") != b["name"] else None) for b in bones}
    for b in bones:
        n, p, hops = b["name"], par[b["name"]], 0
        chain = {n}
        while p:
            if p in chain:
                note("cycle at %s -> parent removed" % n)
                par[n] = None
                break
            chain.add(p)
            p = par[p]
    roots = [b for b in bones if par[b["name"]] is None]
    if not roots:
        bones[0]["_force_root"] = True
        par[bones[0]["name"]] = None
        roots = [bones[0]]
    root = roots[0]
    for b in roots[1:]:
        note("extra root %s attached to root %s" % (b["name"], root["name"]))
        par[b["name"]] = root["name"]
        b["offset"] = b.get("offset", b.get("at", [0, 0, 0]))
        b.pop("at", None)
    for b in bones:
        b.pop("_force_root", None)
        if par[b["name"]]:
            b["parent"] = par[b["name"]]
            b.pop("at", None)
        else:
            b.pop("parent", None)
            b["at"] = _vec(b.get("at", b.get("offset")))
            b.pop("offset", None)
        b["len"] = round(_num(b.get("len"), 0, 8, 0.5), 4)
        d = _vec(b.get("dir", [0, 1, 0]), -1e3, 1e3, 0.0)
        if sum(x * x for x in d) < 1e-6:
            note("%s: zero dir -> [0,1,0]" % b["name"])
            d = [0, 1, 0]
        b["dir"] = d
        if b.get("offset") is not None:
            off = _vec(b["offset"])
            nn = float(np.linalg.norm(off))
            if nn > 2.0:                                              # connectivity: a child starts at most 2 u from its parent joint
                note("%s: offset %.2f u clamped to 2 u (connectivity)" % (b["name"], nn))
                off = [round(v * 2.0 / nn, 4) for v in off]
            b["offset"] = off
        if b.get("region") is not None:
            b["region"] = _name(b["region"], b["name"])
        m = b.get("mirror")
        if isinstance(m, dict):
            b["mirror"] = {k: round(_num(m.get(k), -3, 3), 4) for k in ("dx", "dy") if k in m}
        elif m:
            b["mirror"] = True
        else:
            b.pop("mirror", None)
        for k in ("rank", "far_rank"):
            if k in b:
                b[k] = _num(b[k], -1000, 1000, 0)
        lim = b.get("limits")
        if isinstance(lim, dict) and isinstance(lim.get("rot"), list) and len(lim["rot"]) == 2:
            a, c = sorted([_num(lim["rot"][0], -180, 180), _num(lim["rot"][1], -180, 180)])
            b["limits"] = {"rot": [a, c]}
        else:
            b.pop("limits", None)
        prims = []
        for p in (b.get("prims") or [])[:8]:
            if not isinstance(p, dict) or p.get("t") not in PRIM_KEYS:
                note("%s: dropped unknown primitive %r" % (b["name"], (p or {}).get("t") if isinstance(p, dict) else p))
                continue
            t = p["t"]
            q = {k: v for k, v in p.items() if k in PRIM_KEYS[t]}
            for k in ("off", "rot"):
                if k in q:
                    q[k] = _vec(q[k], -12, 12) if k == "off" else _vec(q[k], -360, 360)
            if t == "capsule":
                for k in ("r", "r0", "r1"):
                    if k in q:
                        q[k] = round(_num(q[k], 0.01, 3, 0.2), 4)
                if not any(k in q for k in ("r", "r0")):
                    q["r"] = 0.15
                for k in ("t0", "t1"):
                    if k in q:
                        q[k] = round(_num(q[k], -2, 3, 0 if k == "t0" else 1), 3)
                if "kz" in q:
                    q["kz"] = round(_num(q["kz"], 0.15, 3, 1), 3)
            elif t in ("ellipsoid", "box"):
                k = "r" if t == "ellipsoid" else "h"
                q[k] = [max(0.01, v) for v in _vec(q.get(k, [0.2, 0.2, 0.2]), 0.01, 4, 0.2)]
                if "c" in q:
                    q["c"] = round(_num(q["c"], -2, 3, 0.5), 3)
                if t == "box":
                    q["round"] = round(_num(q.get("round", 0.03), 0, 1, 0.03), 4)
            else:
                poly = [[round(_num(a_, -12, 12), 4), round(_num(b_, -12, 12), 4)] for a_, b_ in [(v + [0, 0])[:2] for v in q.get("poly", []) if isinstance(v, (list, tuple))]]
                if len(poly) < 3:
                    note("%s: pillow with <3 points dropped" % b["name"])
                    continue
                q["poly"] = poly[:16]
                q["hz"] = round(_num(q.get("hz", 0.3), 0.01, 3, 0.3), 4)
                q["round"] = round(_num(q.get("round", 0.2), 0.01, 3, 0.2), 4)
                if "z" in q:
                    q["z"] = round(_num(q["z"], -6, 6), 4)
            prims.append(q)
        if not prims:
            note("%s: no valid primitive -> default capsule along the bone" % b["name"])
            prims = [dict(t="capsule", r=0.12)]
        b["prims"] = prims
    sp["bones"] = bones
    gc = sp.get("ground_contact")
    sp["ground_contact"] = [g for g in gc if g in names] if isinstance(gc, list) else []
    return sp, log


def repair_geometry(sp, log):
    """ground contact (needs 3D positions): if the creature walks and no valid contact bone is given, take the lowest leaf bones"""
    from core import expand, make_prims
    if sp["ground_contact"] or sp["locomotion"] not in GROUNDED or sp.get("floating") is True:
        return sp
    bones = expand(sp)
    bot = {}
    for b in bones:
        ps = make_prims(b, 1.0, (0, 0, 0))
        if ps:
            bot[b["base"]] = max(bot.get(b["base"], -1e9), max(p.bbox[1][1] for p in ps))
    children = {b.get("parent") for b in sp["bones"]}
    leaves = {n: v for n, v in bot.items() if n not in children}
    pool = leaves or bot
    low = max(pool.values())
    pick = [n for n, v in pool.items() if v >= low - 0.25]
    sp["ground_contact"] = pick
    log.append("ground_contact empty -> %s (lowest leaf bones)" % pick)
    return sp


def validate(sp):
    from jsonschema import Draft202012Validator
    return ["%s: %s" % ("/".join(str(x) for x in e.absolute_path), e.message[:160]) for e in Draft202012Validator(SCHEMA).iter_errors(sp)]


def finalize(raw):
    sp, log = repair_structure(raw)
    try:
        sp = repair_geometry(sp, log)
    except Exception as e:                       # geometry repair is best effort
        log.append("geometry repair failed: %s" % e)
    return sp, log, validate(sp)
