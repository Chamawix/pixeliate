"""py3d/ (the 3D creature chain shipped with the app): self-contained, no research tree, no personal path.

The chain used to live in the author's research tree and run in a separate Python; since 2026-12-08 the modules are
copied into src-tauri/jobs/py3d and run with the app's runtime (numpy, PIL, scipy).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]          # pixeliate/
PY3D = ROOT / "src-tauri" / "jobs" / "py3d"
if str(PY3D) not in sys.path:
    sys.path.insert(0, str(PY3D))
pytest.importorskip("scipy")                        # the app runtime ships it; a bare dev python may not

import rig_clay  # noqa: E402


def test_the_chain_is_in_the_app_and_not_in_the_research_tree():
    assert (PY3D / "rig_clay.py").is_file() and (PY3D / "clay_color.py").is_file()
    assert (PY3D / "clips").is_dir() and (PY3D / "schema" / "creature_spec.schema.json").is_file()
    assert rig_clay.__file__.startswith(str(PY3D)), "le module doit venir du paquet, pas de l'arbre de recherche"


def test_no_personal_path_in_the_packaged_modules():
    import re
    for p in PY3D.glob("*.py"):
        text = p.read_text(encoding="utf-8")
        assert not re.search(r"[A-Za-z]:[\\/]{1,2}Users[\\/]", text), p.name
        assert not re.search(r"[A-Za-z]:[\\/]{1,2}(PixelAI|Pixeliate|hf_cache)", text), p.name


def test_every_locomotion_has_its_clips():
    for locomotion, (idle, move) in rig_clay.LOCOMOTION_CLIPS.items():
        for name in (idle, move):
            assert rig_clay.clip_path(locomotion, name).is_file(), (locomotion, name)


def test_a_small_rig_builds_end_to_end_from_the_package(tmp_path):
    spec = json.loads((ROOT / "assets" / "guides" / "blob_base_wide_small" / "spec.json").read_text(encoding="utf-8"))
    sp, rest, arrays, info = rig_clay.build(spec, density=60)
    assert info["points"] > 1000 and len(rest) >= 1
    assert arrays["idx"].shape == arrays["P"].shape and arrays["w"].sum(axis=1).min() > 0.99
    (PY3D / "rig_clay.py").read_text(encoding="utf-8")         # the entry point is the packaged script
    assert sp["locomotion"] in rig_clay.LOCOMOTION_CLIPS
