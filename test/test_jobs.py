"""Tests des jobs Pixeliate (spec d'integration v1, 2026-11-25).

Lancement :
    .pixial/build312/Scripts/python.exe pixeliate/test/test_jobs.py
    .pixial/build312/Scripts/python.exe -m pytest pixeliate/test/test_jobs.py -q

Aucun GPU : le seul test qui touche le llama-server l'arrete s'il l'a
lui-meme demarre (on ne tue jamais un serveur que nous n'avons pas lance).
"""
from __future__ import annotations

import base64
import json
import os
import struct
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

import pytest

ROOT =Path(__file__).resolve().parents[1]          # pixeliate/
PYTHON = Path(sys.executable)                       # l'interpreteur qui lance cette suite (autonome)
RUN_JOB = ROOT / "src-tauri" / "jobs" / "run_job.py"
# les sorties de l'arbre de recherche (idol_probe) : test « research » (saute sans l'arbre)
SPRITES_CHIBI = "experiments/pixel_readability/out/idol_probe/clay_color_chibi/final_walk/sprites"

TMP = Path(tempfile.gettempdir()) / "pixeliate_test_jobs"
TMP.mkdir(exist_ok=True)


def run_job(job, params, job_id="job-test", env=None):
    """Lance run_job.py et renvoie (code de sortie, lignes JSON)."""
    params_file = TMP / ("%s.json" % job)
    params_file.write_text(json.dumps(params, ensure_ascii=False), encoding="utf-8")
    child_env = dict(os.environ)
    if env:
        child_env.update(env)
    proc = subprocess.run([str(PYTHON), "-u", str(RUN_JOB), job, str(params_file), "--job-id", job_id],
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          cwd=str(ROOT), env=child_env)
    lines = []
    for raw in proc.stdout.splitlines():
        raw = raw.strip()
        if not raw:
            continue
        try:
            lines.append(json.loads(raw))
        except ValueError:
            raise AssertionError("ligne non JSON : %r" % raw[:200])
    return proc.returncode, lines


def result_of(lines):
    for line in lines:
        if line.get("type") == "result":
            return line
    raise AssertionError("aucune ligne result : %r" % (lines[:3],))


def png_size(data):
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "pas un PNG"
    return struct.unpack(">II", data[16:24])


def server_alive():
    try:
        with urllib.request.urlopen("http://127.0.0.1:8192/health", timeout=2) as f:
            return f.status == 200
    except Exception:
        return False


# ---------------------------------------------------------------- interpret
def test_interpret_rules_blob_acide():
    code, lines = run_job("interpret", {"text": "un blob acide", "engine": "rules"})
    assert code == 0, lines
    res = result_of(lines)
    assert res["status"] == "ok", res
    assert res["kind"] == "monstre", res
    assert res["species"] == "slime", res
    assert res["element"] == "acide", res
    assert res["engine"] == "rules", res
    assert res["species_info"]["class"] == "blob", res
    assert res["ms"] >= 0, res


def test_interpret_gemma_ft_blob_acide():
    sys.path.insert(0, str(ROOT / "src-tauri" / "jobs"))
    import interp_server
    missing = interp_server.missing_models()
    if missing:                                     # le modele Gemma n'est pas la : on ne le telecharge pas
        pytest.skip("modèle gemma-ft absent : %s" % ", ".join(missing))
    started = not server_alive()
    try:
        code, lines = run_job("interpret", {"text": "un blob acide", "engine": "gemma-ft"})
        assert code == 0, lines
        res = result_of(lines)
        assert res["status"] == "ok", res
        assert res["engine"] == "gemma-ft", res
        assert (res["kind"], res["species"], res["element"]) == ("monstre", "slime", "acide"), res
    finally:
        if started:
            stop_code, stop_lines = run_job("interp_stop", {})
            assert stop_code == 0, stop_lines
            assert result_of(stop_lines)["status"] == "ok", stop_lines


# ---------------------------------------------------------------- guide
def test_guide_slime():
    code, lines = run_job("guide", {"species": "slime"})
    assert code == 0, lines
    res = result_of(lines)
    assert res["status"] == "ok", res
    assert res["runnable_chain"] == "blob", res
    assert res["body"] == "blob_base", res
    assert res["guide_png_b64"], "guide manquant"
    data = base64.b64decode(res["guide_png_b64"])
    assert png_size(data) == (512, 512), png_size(data)
    assert "bouboule" in res["status_text"], res


def test_guide_araignee_sans_corps():
    code, lines = run_job("guide", {"species": "araignee"})
    assert code == 0, lines
    res = result_of(lines)
    assert res["status"] == "ok", res
    assert not res["guide_png_b64"], res
    assert res["runnable_chain"] is None, res
    assert res["body"] is None, res
    assert "corps pas encore construit" in res["status_text"], res
    assert "quadruped" in res["status_text"], res


# ---------------------------------------------------------------- list_outputs
@pytest.mark.research
def test_list_outputs_trouve_les_arcs():
    code, lines = run_job("list_outputs", {})
    assert code == 0, lines
    res = result_of(lines)
    assert res["status"] == "ok", res
    outputs = res["outputs"]
    names = [o["name"] for o in outputs]
    assert "archer chibi" in names, names
    assert "archer normal" in names, names
    chibi = next(o for o in outputs if o["name"] == "archer chibi")
    clips = {c["clip"]: c for c in chibi["clips"]}
    assert "walk" in clips and "idle" in clips, clips
    assert clips["walk"]["frames"] == 16, clips["walk"]
    assert clips["walk"]["dirs"] == ["S", "SE", "E", "NE", "N", "NW", "W", "SW"], clips["walk"]
    assert "clay_color_chibi" in chibi["path"], chibi["path"]


# ---------------------------------------------------------------- load_sprites
@pytest.mark.research
def test_load_sprites_chibi_walk():
    code, lines = run_job("load_sprites", {"path": SPRITES_CHIBI, "clip_name": "walk"})
    assert code == 0, lines
    res = result_of(lines)
    assert res["status"] == "ok", res
    assert (res["width"], res["height"]) == (128, 128), res
    directions = res["directions"]
    assert [d["dir"] for d in directions] == ["S", "SE", "E", "NE", "N", "NW", "W", "SW"], directions
    for direction in directions:
        assert len(direction["frames"]) == 16, direction["dir"]
        for b64 in direction["frames"]:
            assert png_size(base64.b64decode(b64)) == (128, 128)


@pytest.mark.research
def test_load_sprites_depuis_le_dossier_parent():
    """path = dossier parent + clip_name : le bon clip doit etre choisi."""
    parent = "experiments/pixel_readability/out/idol_probe/clay_color_chibi"
    code, lines = run_job("load_sprites", {"path": parent, "clip_name": "walk"})
    assert code == 0, lines
    res = result_of(lines)
    assert res["status"] == "ok", res
    assert res["path"].endswith("final_walk/sprites"), res["path"]
    assert len(res["directions"]) == 8, res["directions"]
    assert (res["width"], res["height"]) == (128, 128), res


# ---------------------------------------------------------------- blob_monster
def test_blob_monster_script_manquant():
    """La chaine GPU n'est jamais lancee ici : on pointe vers un script absent."""
    missing = TMP / "blob_pipeline_qui_nexiste_pas.py"
    code, lines = run_job("blob_monster", {"element": "acide"},
                          env={"PIXELIATE_BLOB_PIPELINE": str(missing)})
    assert code == 1, lines
    res = result_of(lines)
    assert res["status"] == "error", res
    assert res["message"] == "blob_pipeline.py introuvable", res


STUB_PIPELINE = """
import json, sys
argv = sys.argv
element = argv[argv.index("--element") + 1]
out = argv[argv.index("--out") + 1]
print(json.dumps({"type": "progress", "stage": "krea", "pct": 42.0, "message": "Krea2 : vue SE (3/7)"}), flush=True)
print(json.dumps({"type": "progress", "stage": "sprites", "pct": 90.0, "message": "sprites 128 px"}), flush=True)
print("ligne libre du sous-processus", flush=True)
print(json.dumps({"type": "result", "status": "ok", "out_dir": out,
                  "clips": [{"clip": "idle", "path": out + "/idle/sprites"},
                            {"clip": "hop", "path": out + "/hop/sprites"}]}), flush=True)
"""


def test_blob_monster_relais():
    """Le relais rejoue les lignes du sous-processus en ajoutant job_id (script factice, aucun GPU)."""
    stub = TMP / "stub_blob_pipeline.py"
    stub.write_text(STUB_PIPELINE, encoding="utf-8")
    code, lines = run_job("blob_monster", {"element": "acide", "description": "test"},
                           env={"PIXELIATE_BLOB_PIPELINE": str(stub)})
    assert code == 0, lines
    assert all(line.get("job_id") == "job-test" for line in lines), lines
    progress = [l for l in lines if l.get("type") == "progress"]
    assert any(l.get("stage") == "krea" and l.get("pct") == 42.0 for l in progress), progress
    logs = [l for l in lines if l.get("type") == "log"]
    assert any("ligne libre" in l.get("message", "") for l in logs), logs
    res = result_of(lines)
    assert res["status"] == "ok", res
    assert [c["clip"] for c in res["clips"]] == ["idle", "hop"], res
    assert res["out_dir"].endswith("blob_acide_%s" % res["out_dir"].split("blob_acide_")[-1]), res


def test_blob_monster_sans_arbre_de_recherche_dit_pourquoi():
    """Autonome : sans l'arbre de recherche, la chaine blob renvoie le message francais (pas de crash)."""
    code, lines = run_job("blob_monster", {"element": "acide"},
                          env={"PIXELIATE_RESEARCH_DIR": r"C:\nonexistent_pixeliate_research_tree",
                               "PIXELIATE_BLOB_PIPELINE": ""})
    assert code == 1, lines
    res = result_of(lines)
    assert res["message"] == "Cette chaîne intégrée a besoin de l'arbre de recherche Pixeliate " \
                             "(variable PIXELIATE_RESEARCH_DIR). Utilise un workflow ComfyUI de la galerie " \
                             "ou de Mes créations.", res


# ---------------------------------------------------------------- erreur
def test_regles_de_repli():
    """La copie locale du code de regles de bench.py donne la meme reponse."""
    sys.path.insert(0, str(ROOT / "src-tauri" / "jobs"))
    import interp_rules
    assert interp_rules.fallback_rules("un blob acide") == {"kind": "monstre", "species": "slime",
                                                            "element": "acide"}
    assert interp_rules.rules("un blob acide") == {"kind": "monstre", "species": "slime",
                                                   "element": "acide"}


def test_job_inconnu():
    code, lines = run_job("job_qui_nexiste_pas", {})
    assert code == 1, lines
    res = result_of(lines)
    assert res["status"] == "error", res
    assert "job inconnu" in res["message"], res
    assert res["job_id"] == "job-test", res


def main():
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_") and callable(value)]
    failures = 0
    for test in tests:
        name = test.__name__
        try:
            test()
        except Exception as exc:
            failures += 1
            print("[FAIL] %s : %s: %s" % (name, type(exc).__name__, exc))
        else:
            print("[OK]   %s" % name)
    print("%d test(s), %d echec(s)" % (len(tests), failures))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
