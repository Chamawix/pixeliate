"""The gallery checker accepts the shipped entries and refuses the usual mistakes."""
import copy
import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import community_workflows as cw  # noqa: E402

SEED = ROOT / "community-workflows" / "animation" / "pixeliate-wan22-14b-lightning"


@pytest.fixture
def entry(tmp_path):
    folder = tmp_path / "animation" / "my-test-flow"
    shutil.copytree(SEED, folder)
    return folder


def _edit(folder, fn):
    path = folder / "workflow.pxwf.json"
    pkg = json.loads(path.read_text(encoding="utf-8"))
    fn(pkg)
    path.write_text(json.dumps(pkg), encoding="utf-8")


def test_shipped_entries_are_valid():
    records, bad = cw.run_check(strict=True)
    assert bad == 0 and records


def test_the_index_is_up_to_date():
    records, _ = cw.run_check(strict=True)
    on_disk = json.loads((cw.GALLERY / "index.json").read_text(encoding="utf-8"))["entries"]
    assert on_disk == records, "run: python tools/community_workflows.py index"


def test_valid_copy_passes(entry):
    rec, errors, _ = cw.check_entry(entry)
    assert not errors and rec["id"] == "animation/my-test-flow"


@pytest.mark.parametrize("mutate,needle", [
    (lambda p: p["pixeliate"].update(archetype="image"), "archetype"),
    (lambda p: p["pixeliate"].update(licence="Proprietary"), "licence"),
    (lambda p: p["pixeliate"].pop("minutes"), "minutes"),
    (lambda p: p["pixeliate"]["models"][0].update(licence="à vérifier"), "licence unknown"),
    (lambda p: p["pixeliate"]["models"][0].update(url=""), "https url"),
    (lambda p: p["workflow"]["8"]["inputs"].update(text="sk-" + "a" * 30), "key or a token"),
    (lambda p: p["workflow"]["8"]["inputs"].update(text="C:\\Users\\bob\\x"), "personal path"),
    (lambda p: p["workflow"].update({"99": {"class_type": "KlingTextToVideoNode", "inputs": {}}}), "cloud"),
])
def test_mistakes_are_refused(entry, mutate, needle):
    _edit(entry, mutate)
    rec, errors, _ = cw.check_entry(entry)
    assert rec is None and any(needle in e for e in errors), errors


def test_missing_role_is_named(entry):
    def drop_output(p):
        p["workflow"] = {k: n for k, n in p["workflow"].items() if n.get("_meta", {}).get("title") != "px:out"}
    _edit(entry, drop_output)
    rec, errors, _ = cw.check_entry(entry)
    assert rec is None and any("px:" in e or "output" in e for e in errors), errors


def test_a_title_found_only_by_heuristic_is_a_warning(entry):
    def untitle(p):
        for n in p["workflow"].values():
            if n.get("_meta", {}).get("title") == "px:out":
                n["_meta"]["title"] = "Save"
    _edit(entry, untitle)
    rec, errors, warnings = cw.check_entry(entry)
    assert rec is not None and any("heuristique" in w for w in warnings), (errors, warnings)


def test_wrong_folder_is_refused(tmp_path):
    folder = tmp_path / "nonsense" / "x-flow"
    shutil.copytree(SEED, folder)
    rec, errors, _ = cw.check_entry(folder)
    assert rec is None and errors


def test_the_blob_creature_entry_has_no_warning():
    """Per-clip outputs (px:out:<clip>:<DIR>) and a body built inside the graph are the standard, not a problem."""
    rec, errors, warnings = cw.check_entry(ROOT / "community-workflows" / "creature" / "pixeliate-blob-creature")
    assert rec and not errors, errors
    assert not [w for w in warnings if w.startswith("graph:")], warnings


def test_several_untitled_outputs_still_warn():
    sys.path.insert(0, str(ROOT / "src-tauri" / "jobs"))
    import engines
    wf = {"1": {"class_type": "CheckpointLoaderSimple", "inputs": {}},
          "2": {"class_type": "SaveImage", "inputs": {}},
          "3": {"class_type": "SaveImage", "inputs": {}}}
    _, warnings = engines.detect_roles(wf, None, "image")
    assert any(w.startswith("plusieurs noeuds de sortie") for w in warnings)
    assert any(w.startswith("pas de noeud LoadImage") for w in warnings)
