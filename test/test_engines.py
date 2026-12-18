"""engines.py : le registre des moteurs de dessin (GPU-free, aucun ComfyUI ne demarre).

Deux variables d'environnement suffisent :
  PIXELIATE_COMFY_MODELS = faux dossier de modeles (des fichiers vides suffisent)
  PIXELIATE_USER_DIR     = dossier utilisateur (les moteurs importes et flows.json y sont ecrits)

Les jobs passent par run_job.py, comme dans test_gen_jobs.py.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]          # pixeliate/
RUN = ROOT / "src-tauri" / "jobs" / "run_job.py"
JOBS_DIR = ROOT / "src-tauri" / "jobs"
if str(JOBS_DIR) not in sys.path:
    sys.path.insert(0, str(JOBS_DIR))

import engines  # noqa: E402
import px_paths  # noqa: E402

PY = sys.executable

# Un workflow ComfyUI au format API, comme ceux qu'on importe :
# LoadImage -> VAEEncode -> KSampler(+CLIPTextEncode A/B) -> VAEDecode -> SaveImage
WORKFLOW = {
    "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "PixelartSpritesheet_V.1.ckpt"}},
    "2": {"class_type": "LoadImage", "inputs": {"image": "guide.png", "upload": "image"}},
    "3": {"class_type": "VAEEncode", "inputs": {"pixels": ["2", 0], "vae": ["1", 2]}},
    "4": {"class_type": "CLIPTextEncode", "inputs": {"text": "positive", "clip": ["1", 1]}},
    "5": {"class_type": "CLIPTextEncode", "inputs": {"text": "negative", "clip": ["1", 1]}},
    "6": {"class_type": "KSampler", "inputs": {"model": ["1", 0], "positive": ["4", 0], "negative": ["5", 0],
                                               "latent_image": ["3", 0], "seed": 1234, "steps": 20, "cfg": 7.0,
                                               "sampler_name": "euler", "scheduler": "normal", "denoise": 0.75}},
    "7": {"class_type": "VAEDecode", "inputs": {"samples": ["6", 0], "vae": ["1", 2]}},
    "8": {"class_type": "SaveImage", "inputs": {"images": ["7", 0], "filename_prefix": "test"}},
}

KREA2_Q2_FILES = ["unet/krea2_turbo-Q2_K.gguf",
                   "text_encoders/qwen3vl_4b_fp8_scaled.safetensors",
                   "vae/qwen_image_vae.safetensors",
                   "loras/krea2_identity_edit_v1_2.safetensors"]


def run(job, params, tmp_path, env=None, fake=True):
    p = tmp_path / "params.json"
    p.write_text(json.dumps(params), encoding="utf-8")
    e = dict(os.environ, PYTHONIOENCODING="utf-8")
    if fake:
        e["PIXELIATE_FAKE_GPU_JOBS"] = "1"
    if env:
        e.update(env)
    out = subprocess.run([PY, str(RUN), job, str(p)], capture_output=True, text=True,
                         encoding="utf-8", env=e, timeout=300)
    lines = [json.loads(l) for l in out.stdout.splitlines() if l.strip().startswith("{")]
    res = [l for l in lines if l.get("type") == "result"]
    assert res, out.stdout + out.stderr
    return res[-1], lines


def fake_models(tmp_path, files=()):
    """Un faux dossier de modeles ComfyUI : les fichiers lists sont crees (vides)."""
    d = tmp_path / "models"
    for rel in files:
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"fake")
    return d


def env_for(tmp_path, models_files=()):
    models = fake_models(tmp_path, models_files)
    user = tmp_path / "user"
    user.mkdir(parents=True, exist_ok=True)
    return {"PIXELIATE_COMFY_MODELS": str(models), "PIXELIATE_USER_DIR": str(user)}


# ---------------------------------------------------------------- engines_list
def test_engines_list_statuts(tmp_path):
    env = env_for(tmp_path, KREA2_Q2_FILES + ["checkpoints/PixelartSpritesheet_V.1.ckpt"])
    r, _ = run("engines_list", {}, tmp_path, env=env)
    assert r["status"] == "ok", r
    by_id = {e["id"]: e for e in r["engines"]}
    assert {"krea2_q2", "krea2_q3", "sd15_pixel", "sdxl_pixel"} <= set(by_id), sorted(by_id)
    # les modeles presents -> installe, les absents -> manquant + la liste des fichiers
    assert by_id["krea2_q2"]["status"] == "installed", by_id["krea2_q2"]
    assert by_id["krea2_q2"]["missing"] == []
    assert by_id["krea2_q3"]["status"] == "missing"
    assert "unet/Krea-2-Turbo-Q3_K_M.gguf" in by_id["krea2_q3"]["missing"]
    assert by_id["sd15_pixel"]["status"] == "installed"
    assert by_id["sdxl_pixel"]["status"] == "missing"
    assert "checkpoints/sd_xl_base_1.0.safetensors" in by_id["sdxl_pixel"]["missing"]
    # la forme de l'objet
    e = by_id["krea2_q2"]
    assert e["slot"] == "image" and e["source"] == "builtin"
    assert set(e["label"]) == {"en", "fr", "es"} and set(e["notes"]) == {"en", "fr", "es"}
    assert e["vram_gb"] > 0 and e["minutes"] > 0
    assert by_id["sd15_pixel"]["slot"] == "image"
    # un moteur d'animation est liste aussi (le modele d'animation fourni)
    assert by_id["wan22_i2v_14b"]["slot"] == "animation", by_id["wan22_i2v_14b"]
    assert r["wired_flows"] == ["image", "animate"], r
    # standard v2 : l'archetype (image / views / animation / creature) et les parametres (liste)
    assert by_id["krea2_q2"]["archetype"] == "image", by_id["krea2_q2"]
    assert by_id["wan22_i2v_14b"]["archetype"] == "animation", by_id["wan22_i2v_14b"]
    assert by_id["krea2_q2"]["params"] == [], by_id["krea2_q2"]


def test_workflow_asks_reconnait_le_noeud_pxask_par_sa_classe_ou_son_titre():
    assert engines.workflow_asks(WORKFLOW) is False
    assert engines.workflow_asks(None) is False
    assert engines.workflow_asks({"1": {"class_type": "PxAsk", "inputs": {}}}) is True
    assert engines.workflow_asks({"1": {"class_type": "PreviewImage", "inputs": {},
                                        "_meta": {"title": "Pixeliate · Ask"}}}) is True
    assert engines.workflow_asks({"1": {"class_type": "PreviewImage", "inputs": {},
                                        "_meta": {"title": "px:ask:shape"}}}) is True
    # a title that does not name the node is not a question
    assert engines.workflow_asks({"1": {"class_type": "SaveImage", "inputs": {},
                                        "_meta": {"title": "px:out"}}}) is False


def test_engines_list_dit_si_le_workflow_pose_des_questions(tmp_path):
    env = env_for(tmp_path)
    wdir = Path(env["PIXELIATE_USER_DIR"]) / "workflows"
    wdir.mkdir(parents=True, exist_ok=True)
    by_class = json.loads(json.dumps(WORKFLOW))
    by_class["9"] = {"class_type": "PxAsk", "inputs": {"mode": "confirm", "question": "Is it right?",
                                                       "images": ["7", 0]}, "_meta": {"title": "Question"}}
    by_title = json.loads(json.dumps(WORKFLOW))
    by_title["9"] = {"class_type": "PreviewImage", "inputs": {"images": ["7", 0]},
                     "_meta": {"title": "Pixeliate · Ask"}}
    (wdir / "ask_class.json").write_text(json.dumps(by_class), encoding="utf-8")
    (wdir / "ask_title.json").write_text(json.dumps(by_title), encoding="utf-8")
    (wdir / "no_ask.json").write_text(json.dumps(WORKFLOW), encoding="utf-8")
    r, _ = run("engines_list", {}, tmp_path, env=env)
    assert r["status"] == "ok", r
    by_id = {e["id"]: e for e in r["engines"]}
    assert by_id["ask_class"]["asks"] is True, by_id["ask_class"]
    assert by_id["ask_title"]["asks"] is True, by_id["ask_title"]
    assert by_id["no_ask"]["asks"] is False, by_id["no_ask"]
    # every engine says it, with a real boolean (the UI shows the line from this field only)
    assert all(isinstance(e["asks"], bool) for e in r["engines"]), [e["id"] for e in r["engines"]]
    assert by_id["krea2_q2"]["asks"] is False


# ---------------------------------------------------------------- import d'un workflow
def test_import_workflow_detection(tmp_path):
    env = env_for(tmp_path, KREA2_Q2_FILES + ["checkpoints/PixelartSpritesheet_V.1.ckpt"])
    r, _ = run("engine_import_workflow", {"json_text": json.dumps(WORKFLOW), "label": "Mon flux"},
               tmp_path, env=env)
    assert r["status"] == "ok", r
    assert r["roles"] == {"prompt": "4", "negative": "5", "seed": "6", "output": "8",
                          "guide": "2", "image": None, "last": None, "size": None, "frames": None, "mask": None}, r["roles"]
    assert r["missing_roles"] == [], r
    assert r["slot_guess"] == "image", r
    engine = r["engine"]
    assert engine["source"] == "user" and engine["slot"] == "image"
    assert engine["id"].startswith("user_"), engine["id"]
    assert engine["label"]["fr"] == "Mon flux"
    assert isinstance(r["warnings"], list)
    # les classes des noeuds detectes (pour l'affichage « noeud 12 (LoadImage) »)
    classes = engines.detected_classes(WORKFLOW, r["roles"])
    assert classes["guide"] == "LoadImage", classes
    assert classes["prompt"] == "CLIPTextEncode"
    assert classes["output"] == "SaveImage"
    assert classes["seed"] == "KSampler"
    # le moteur apparait dans la liste, avec l'etat de ses modeles
    lst, _ = run("engines_list", {}, tmp_path, env=env)
    ids = [e["id"] for e in lst["engines"]]
    assert engine["id"] in ids, ids
    imported = next(e for e in lst["engines"] if e["id"] == engine["id"])
    assert imported["source"] == "user"
    assert imported["status"] == "installed", imported      # le checkpoint est dans le faux dossier
    # et il est ecrit dans le dossier utilisateur
    saved = json.loads((tmp_path / "user" / "engines" / ("%s.json" % engine["id"])).read_text(encoding="utf-8"))
    assert saved["id"] == engine["id"] and saved["slot"] == "image"
    assert saved["workflow"]["8"]["class_type"] == "SaveImage"
    assert saved["roles"]["prompt"] == "4"


def test_import_package_keeps_custom_nodes_and_download_links(tmp_path):
    """Un paquet v2 garde ses custom_nodes et le lien direct de ses modeles (installation assistee)."""
    sha = "a" * 64
    pkg = {
        "pixeliate": {
            "standard": 2, "archetype": "image", "name": {"en": "P"}, "author": "t",
            "models": [{"file": "a.gguf", "folder": "unet", "licence": "Apache-2.0",
                        "url": "https://huggingface.co/o/r",
                        "download": "https://huggingface.co/o/r/resolve/main/a.gguf", "sha256": sha}],
            "custom_nodes": [{"name": "ComfyUI-GGUF", "url": "https://github.com/city96/ComfyUI-GGUF"}],
        },
        "workflow": WORKFLOW,
    }
    env = env_for(tmp_path, ["unet/a.gguf"])
    r, _ = run("engine_import_workflow", {"json_text": json.dumps(pkg), "label": "P"}, tmp_path, env=env)
    assert r["status"] == "ok", r
    e = r["engine"]
    assert e["models"][0]["download"].endswith("/a.gguf") and e["models"][0]["sha256"] == sha, e["models"]
    assert [n["name"] for n in e["custom_nodes"]] == ["ComfyUI-GGUF"], e["custom_nodes"]
    saved = json.loads((tmp_path / "user" / "engines" / ("%s.json" % e["id"])).read_text(encoding="utf-8"))
    assert saved["custom_nodes"][0]["name"] == "ComfyUI-GGUF"
    assert saved["models"][0]["download"].endswith("/a.gguf")


def test_import_workflow_sans_sortie(tmp_path):
    env = env_for(tmp_path)
    broken = json.loads(json.dumps(WORKFLOW))
    del broken["8"]
    r, _ = run("engine_import_workflow", {"json_text": json.dumps(broken), "label": "Cassee"},
               tmp_path, env=env)
    assert r["status"] == "error", r
    assert "sortie" in r["message"], r["message"]
    assert not (tmp_path / "user" / "engines").exists()


def test_import_workflow_sans_texte_positif(tmp_path):
    env = env_for(tmp_path)
    broken = json.loads(json.dumps(WORKFLOW))
    broken["4"]["inputs"]["text"] = ""
    del broken["4"]["inputs"]["text"]          # plus de noeud de texte
    r, _ = run("engine_import_workflow", {"json_text": json.dumps(broken), "label": "Sans texte"},
               tmp_path, env=env)
    assert r["status"] == "error", r
    assert "texte" in r["message"], r["message"]


def test_import_workflow_dry_run_n_enregistre_rien(tmp_path):
    env = env_for(tmp_path)
    r, _ = run("engine_import_workflow", {"json_text": json.dumps(WORKFLOW), "label": "Essai",
                                          "dry_run": True}, tmp_path, env=env)
    assert r["status"] == "ok", r
    assert r["engine"]["id"].startswith("user_")
    assert r["roles"]["prompt"] == "4"
    assert not (tmp_path / "user" / "engines").exists(), "dry_run a ecrit un fichier"
    # le moteur n'apparait pas dans la liste
    lst, _ = run("engines_list", {}, tmp_path, env=env)
    assert all(e["source"] == "builtin" for e in lst["engines"]), lst["engines"]


# ---------------------------------------------------------------- retrait
def test_engine_remove(tmp_path):
    env = env_for(tmp_path, KREA2_Q2_FILES)
    imp, _ = run("engine_import_workflow", {"json_text": json.dumps(WORKFLOW), "label": "A retirer"},
                 tmp_path, env=env)
    engine_id = imp["engine"]["id"]
    r, _ = run("engine_remove", {"id": engine_id}, tmp_path, env=env)
    assert r["status"] == "ok" and r["removed"] is True, r
    assert not (tmp_path / "user" / "engines" / ("%s.json" % engine_id)).exists()
    # un moteur fourni ne se retire pas
    bad, _ = run("engine_remove", {"id": "krea2_q2"}, tmp_path, env=env)
    assert bad["status"] == "error", bad
    # un id inconnu non plus
    bad2, _ = run("engine_remove", {"id": "user_rien"}, tmp_path, env=env)
    assert bad2["status"] == "error", bad2
    # un id qui sort du dossier utilisateur est refuse
    bad3, _ = run("engine_remove", {"id": "../../evil"}, tmp_path, env=env)
    assert bad3["status"] == "error", bad3


# ---------------------------------------------------------------- flux
def test_flows_round_trip(tmp_path):
    env = env_for(tmp_path, KREA2_Q2_FILES)
    g, _ = run("flows_get", {}, tmp_path, env=env)
    assert g["status"] == "ok", g
    assert g["flows"]["monster"]["draw"] == "krea2_q2"
    assert g["flows"]["character"]["draw"] == "krea2_q2"
    assert g["flows"]["image"]["draw"] == "krea2_q2"
    s, _ = run("flows_save", {"flows": {"image": {"draw": "sd15_pixel"}}}, tmp_path, env=env)
    assert s["status"] == "ok", s
    g2, _ = run("flows_get", {}, tmp_path, env=env)
    assert g2["flows"]["image"]["draw"] == "sd15_pixel", g2
    assert g2["flows"]["monster"]["draw"] == "krea2_q2", "les defauts doivent rester"
    assert (tmp_path / "user" / "flows.json").is_file()
    # un moteur inconnu est refuse
    bad, _ = run("flows_save", {"flows": {"image": {"draw": "moteur_qui_nexiste_pas"}}},
                 tmp_path, env=env)
    assert bad["status"] == "error", bad
    assert "moteur_qui_nexiste_pas" in bad["message"], bad["message"]
    g3, _ = run("flows_get", {}, tmp_path, env=env)
    assert g3["flows"]["image"]["draw"] == "sd15_pixel", "le flux refuse n'a pas ete ecrit"


# ---------------------------------------------------------------- image_from_text
def test_image_from_text_avec_un_moteur_importe(tmp_path):
    env = env_for(tmp_path, KREA2_Q2_FILES + ["checkpoints/PixelartSpritesheet_V.1.ckpt"])
    imp, _ = run("engine_import_workflow", {"json_text": json.dumps(WORKFLOW), "label": "Mon flux"},
                 tmp_path, env=env)
    engine_id = imp["engine"]["id"]
    r, lines = run("image_from_text", {"description": "un chevalier", "body": "humanoid",
                                       "engine": engine_id}, tmp_path, env=env)
    assert r["status"] == "ok", r
    assert r["engine"] == engine_id, r
    assert r["engine_label"], r
    assert r["clips"][0]["clip"] == "image"
    # le workflow a bien ete patche (texte + graine) et ecrit pour verification
    out = px_paths.resolve_rel(r["out_dir"])
    patched = json.loads((out / "workflow_patched.json").read_text(encoding="utf-8"))
    assert patched["4"]["inputs"]["text"], patched["4"]
    assert patched["6"]["inputs"]["seed"] == 2024, patched["6"]
    assert patched["5"]["inputs"]["text"] == "negative", "le texte negatif ne doit pas bouger"


def test_image_from_text_suit_le_flux(tmp_path):
    env = env_for(tmp_path, KREA2_Q2_FILES + ["checkpoints/PixelartSpritesheet_V.1.ckpt"])
    run("flows_save", {"flows": {"image": {"draw": "sd15_pixel"}}}, tmp_path, env=env)
    r, _ = run("image_from_text", {"description": "un chevalier", "body": "humanoid"}, tmp_path, env=env)
    assert r["status"] == "ok", r
    assert r["engine"] == "sd15_pixel", r


def test_image_from_text_moteur_inconnu(tmp_path):
    env = env_for(tmp_path)
    r, _ = run("image_from_text", {"description": "un chevalier", "body": "humanoid",
                                   "engine": "moteur_qui_nexiste_pas"}, tmp_path, env=env)
    assert r["status"] == "error", r
    assert "moteur_qui_nexiste_pas" in r["message"], r["message"]


def test_image_from_text_moteur_krea_par_defaut(tmp_path):
    env = env_for(tmp_path, KREA2_Q2_FILES)
    r, _ = run("image_from_text", {"description": "un chevalier", "body": "humanoid"}, tmp_path, env=env)
    assert r["status"] == "ok", r
    assert r["engine"] == "krea2_q2", r
    assert r["engine_label"]


# ---------------------------------------------------------------- le patch
def test_patch_workflow():
    wf = json.loads(json.dumps(WORKFLOW))
    detected, _ = engines.detect_workflow(wf)
    out = engines.patch_workflow(wf, detected, text="un chevalier en pixel art", seed=777,
                                  image_name="guide_poignee.png")
    assert out["4"]["inputs"]["text"] == "un chevalier en pixel art", out["4"]
    assert out["5"]["inputs"]["text"] == "negative", "le texte negatif ne doit pas etre touche"
    assert out["6"]["inputs"]["seed"] == 777, out["6"]
    assert out["2"]["inputs"]["image"] == "guide_poignee.png", out["2"]
    # sans image, le noeud d'image ne bouge pas
    wf2 = json.loads(json.dumps(WORKFLOW))
    det2, _ = engines.detect_workflow(wf2)
    engines.patch_workflow(wf2, det2, text="x", seed=1)
    assert wf2["2"]["inputs"]["image"] == "guide.png", wf2["2"]


def test_patch_workflow_graine_noise_seed():
    wf = json.loads(json.dumps(WORKFLOW))
    del wf["6"]["inputs"]["seed"]
    wf["6"]["inputs"]["noise_seed"] = 0
    detected, _ = engines.detect_workflow(wf)
    assert detected["seed_node"] == "6"
    engines.patch_workflow(wf, detected, seed=42)
    assert wf["6"]["inputs"]["noise_seed"] == 42, wf["6"]


# ---------------------------------------------------------------- les workflows fournis
def test_workflows_founis_sont_valides():
    builtin = {e["id"]: e for e in engines.builtin_engines()}
    for name, engine_id in (("sd15_pixel.json", "sd15_pixel"), ("sdxl_pixel.json", "sdxl_pixel")):
        wf = json.loads((JOBS_DIR / "workflows" / name).read_text(encoding="utf-8"))
        detected, _ = engines.detect_workflow(wf)
        assert detected["text_node"], name
        assert detected["negative_node"], name
        assert detected["seed_node"], name
        assert detected["image_node"], name
        assert detected["output_node"], name
        # les modeles charges par le workflow sont bien ceux du moteur
        engine = builtin[engine_id]
        files = {"%s/%s" % (m["folder"], m["file"]) for m in engine["models"]}
        refs = engines.workflow_model_refs(wf)
        assert refs, name
        for rel in refs:
            assert rel in files, (name, rel, files)


def main():
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_") and callable(value)]
    failures = 0
    for test in tests:
        name = test.__name__
        try:
            test()
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print("[FAIL] %s : %s: %s" % (name, type(exc).__name__, exc))
        else:
            print("[OK]   %s" % name)
    print("%d test(s), %d echec(s)" % (len(tests), failures))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())


# ---------------------------------------------------------------- px:last (boucle première/dernière image)
def _loop_workflow():
    wf = {
        "1": {"class_type": "CLIPTextEncode", "inputs": {"text": "x"}, "_meta": {"title": "px:prompt"}},
        "2": {"class_type": "LoadImage", "inputs": {"image": "start.png"}, "_meta": {"title": "px:image"}},
        "3": {"class_type": "LoadImage", "inputs": {"image": "end.png"}, "_meta": {"title": "px:last"}},
        "4": {"class_type": "KSampler", "inputs": {"positive": ["1", 0], "start_image": ["2", 0], "end_image": ["3", 0],
                                                   "seed": 0}},
        "5": {"class_type": "SaveImage", "inputs": {"images": ["4", 0]}, "_meta": {"title": "px:out"}},
    }
    return wf


def test_px_last_prend_l_image_de_depart_quand_aucune_image_de_fin_n_est_donnee(monkeypatch):
    """Un graphe première/dernière image sans image de fin : le clip boucle (départ = fin)."""
    from PIL import Image
    seen = {}

    def fake_run(wf, timeout=0, **kw):
        seen["wf"] = wf
        return {}

    monkeypatch.setattr(engines, "run_workflow", fake_run)
    monkeypatch.setattr(engines, "_upload_image", lambda im: "uploadee.png")
    wf = _loop_workflow()
    engine = {"id": "boucle", "workflow": wf, "archetype": "animation", "roles": engines.detect_roles(wf, archetype="animation")[0]}
    engines.run_engine_graph(engine, start_image=Image.new("RGBA", (8, 8)), words="x")
    sent = seen["wf"]
    assert sent["2"]["inputs"]["image"] == "uploadee.png"
    assert sent["3"]["inputs"]["image"] == "uploadee.png", "px:last doit recevoir la même image (boucle)"


def test_px_last_garde_une_image_de_fin_explicite(monkeypatch):
    from PIL import Image
    seen = {}
    monkeypatch.setattr(engines, "run_workflow", lambda wf, timeout=0, **kw: seen.setdefault("wf", wf) and {})
    calls = iter(["depart.png", "fin.png"])
    monkeypatch.setattr(engines, "_upload_image", lambda im: next(calls))
    wf = _loop_workflow()
    engine = {"id": "boucle", "workflow": wf, "archetype": "animation", "roles": engines.detect_roles(wf, archetype="animation")[0]}
    engines.run_engine_graph(engine, start_image=Image.new("RGBA", (8, 8)), last_image=Image.new("RGBA", (8, 8)), words="x")
    sent = seen["wf"]
    assert sent["2"]["inputs"]["image"] == "depart.png" and sent["3"]["inputs"]["image"] == "fin.png"


def test_px_last_absent_ne_change_rien(monkeypatch):
    from PIL import Image
    seen = {}
    monkeypatch.setattr(engines, "run_workflow", lambda wf, timeout=0, **kw: seen.setdefault("wf", wf) and {})
    monkeypatch.setattr(engines, "_upload_image", lambda im: "uploadee.png")
    wf = _loop_workflow()
    del wf["3"]
    engine = {"id": "simple", "workflow": wf, "archetype": "animation", "roles": engines.detect_roles(wf, archetype="animation")[0]}
    engines.run_engine_graph(engine, start_image=Image.new("RGBA", (8, 8)), words="x")
    assert seen["wf"]["2"]["inputs"]["image"] == "uploadee.png"


def test_le_workflow_flf2v_importe_est_valide():
    """Le premier/dernier image importé de GameAssetStudio (MIT) : rôles complets, src vidéo remplacée par des images."""
    folder = ROOT / "community-workflows" / "animation" / "gas-wan22-14b-flf2v"
    pkg = json.loads((folder / "workflow.pxwf.json").read_text(encoding="utf-8"))
    roles, warnings = engines.detect_roles(pkg["workflow"], archetype="animation")
    assert roles["prompt"] and roles["image"] and roles["last"] and roles["frames"] and roles["output"], roles
    # the Wan node also carries width/height, so the size heuristic asks for a px:size (harmless: animation jobs do not set a size)
    assert [w for w in warnings if "px:" in w] == [w for w in warnings if "« size »" in w or "size" in w]
    out = pkg["workflow"][roles["output"]]
    assert out["class_type"] == "SaveImage", "sortie en images : le runner n'a pas besoin de PyAV"
    assert pkg["pixeliate"]["licence"] == "MIT" and "JaySpiffy" in pkg["pixeliate"]["author"]
