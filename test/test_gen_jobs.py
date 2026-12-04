"""gen_jobs.py (Créer tab jobs), GPU-free: PIXELIATE_FAKE_GPU_JOBS=1 replaces only the GPU painting steps.

Chaque test ecrit dans son dossier temporaire (PIXELIATE_JOBS_DIR / PIXELIATE_USER_DIR) : rien dans le depot.
"""
import base64
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]          # pixeliate/
RUN = ROOT / "src-tauri" / "jobs" / "run_job.py"
JOBS_DIR = ROOT / "src-tauri" / "jobs"
if str(JOBS_DIR) not in sys.path:
    sys.path.insert(0, str(JOBS_DIR))
import px_paths  # noqa: E402

PY = sys.executable
NO_RESEARCH = r"C:\nonexistent_pixeliate_research_tree"   # un chemin qui n'existe pas : pas d'arbre de recherche


def run(job, params, tmp_path, fake=True, env_extra=None):
    p = tmp_path / "params.json"
    p.write_text(json.dumps(params), encoding="utf-8")
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    env["PIXELIATE_JOBS_DIR"] = str(tmp_path / "jobs")
    env["PIXELIATE_USER_DIR"] = str(tmp_path / "user")
    if fake:
        env["PIXELIATE_FAKE_GPU_JOBS"] = "1"
    if env_extra:
        env.update(env_extra)
    out = subprocess.run([PY, str(RUN), job, str(p)], capture_output=True, text=True, encoding="utf-8", env=env, timeout=300)
    lines = [json.loads(l) for l in out.stdout.splitlines() if l.strip().startswith("{")]
    res = [l for l in lines if l.get("type") == "result"]
    assert res, out.stdout + out.stderr
    return res[-1], lines


def sprite(path):
    return Image.open(px_paths.resolve_rel(path) / "S" / "sprite_00.png")


def test_hardware_probe(tmp_path):
    r, _ = run("hardware_probe", {}, tmp_path, fake=False)
    assert r["status"] == "ok"
    assert r["tier"] in ("high", "full", "light", "none")
    assert r["ram_gb"] > 0 and "disk_free_gb" in r and r["reasons"]


def test_image_from_text_fake(tmp_path):
    r, lines = run("image_from_text", {"description": "un chevalier", "body": "humanoid"}, tmp_path)
    assert r["status"] == "ok", r
    assert r["clips"][0]["clip"] == "image"
    im = sprite(r["clips"][0]["path"])
    assert im.size == (128, 128) and im.mode == "RGBA"
    colours = {c for c in im.getdata() if c[3] > 0}
    assert 4 < len(colours) <= 32
    assert any(l.get("type") == "progress" for l in lines)


def test_image_from_text_unknown_body_uses_a_neutral_guide(tmp_path):
    r, lines = run("image_from_text", {"description": "une epee", "body": "dragon_inexistant"}, tmp_path)
    assert r["status"] == "ok", r
    assert "guide neutre" in r["note"]
    assert any("guide neutre" in l.get("message", "") for l in lines if l.get("type") == "log")


def test_image_from_text_sans_arbre_de_recherche(tmp_path):
    """Autonome : Image seule marche sans l'arbre de recherche (guide fourni, sortie factice)."""
    r, _ = run("image_from_text", {"description": "un chevalier", "body": "humanoid"}, tmp_path,
               env_extra={"PIXELIATE_RESEARCH_DIR": NO_RESEARCH})
    assert r["status"] == "ok", r
    assert r["clips"][0]["clip"] == "image"


@pytest.mark.research
def test_character_views_two_phases_fake(tmp_path):
    g, _ = run("character_views", {"phase": "guide", "description": "un chevalier"}, tmp_path)
    assert g["status"] == "ok", g
    assert Image.open(io.BytesIO(base64.b64decode(g["guide_png_b64"]))).width > 0
    p, _ = run("character_views", {"phase": "paint", "job_dir": g["job_dir"]}, tmp_path)
    assert p["status"] == "ok", p
    root = px_paths.resolve_rel(p["clips"][0]["path"])
    assert sorted(d.name for d in root.iterdir()) == sorted(["S", "SE", "E", "NE", "N", "NW", "W", "SW"])
    e = Image.open(root / "E" / "sprite_00.png")
    w = Image.open(root / "W" / "sprite_00.png")
    assert list(w.getdata()) == list(e.transpose(Image.FLIP_LEFT_RIGHT).getdata())


@pytest.mark.research
def test_propagate_rejects_non_blob(tmp_path):
    g, _ = run("image_from_text", {"description": "un chevalier", "body": "humanoid"}, tmp_path)
    buf = io.BytesIO()
    Image.new("RGBA", (128, 128)).save(buf, "PNG")
    r, _ = run("propagate_master", {"job_dir": g["out_dir"], "direction": "S",
                                    "edited_png_b64": base64.b64encode(buf.getvalue()).decode()}, tmp_path)
    assert r["status"] == "error" and "krea_fit" in r["message"]   # "chaîne de monstre" since the rig too


@pytest.mark.parametrize("job,params", [
    ("character_views", {"phase": "guide", "description": "un chevalier"}),
    ("propagate_master", {"job_dir": "x", "direction": "S", "edited_png_b64": ""}),
])
def test_chaine_integree_sans_arbre_dit_pourquoi_en_francais(job, params, tmp_path):
    """Sans l'arbre de recherche, une chaine integree ne plante pas : elle dit quoi faire, en francais."""
    r, _ = run(job, params, tmp_path, env_extra={"PIXELIATE_RESEARCH_DIR": NO_RESEARCH})
    assert r["status"] == "error", r
    assert r["message"] == px_paths.CHAIN_NEEDS_RESEARCH, r["message"]
    assert "PIXELIATE_RESEARCH_DIR" in r["message"] and "galerie" in r["message"]


def test_capabilities_autonome(tmp_path):
    """capabilities : pas d'arbre de recherche, pas de ComfyUI (chemin donne inexistant), la galerie compte."""
    r, _ = run("capabilities", {}, tmp_path, fake=False,
               env_extra={"PIXELIATE_RESEARCH_DIR": NO_RESEARCH,
                          "PIXELIATE_COMFY_ROOT": r"C:\nonexistent_pixeliate_comfy"})
    assert r["status"] == "ok", r
    assert r["research"] is False and r["research_dir"] is None
    assert r["comfy"] is None
    assert r["gallery"] >= 1


def test_a_pixelized_creature_engine_gives_128_px_sprites_in_fake_mode(tmp_path):
    """The blob and the rig are pixelized (they send 128 px sprites): the fake painting must be 128 px too,
    otherwise _sprites_as_they_are refuses it (found on the installed 0.1.0 build)."""
    r, _ = run("run_archetype", {"engine": "px_blob_creature", "description": "a small fire slime",
                                 "seed": 1, "body": "blob"}, tmp_path, env_extra={"PIXELIATE_RESEARCH_DIR": NO_RESEARCH})
    assert r["status"] == "ok", r
    im = sprite(r["clips"][0]["path"])
    assert im.size == (128, 128)
