"""Les slots Pixeliate (2026-11-27) : un moteur = un workflow dans un slot.

GPU-free : aucun ComfyUI ne demarre (PIXELIATE_FAKE_GPU_JOBS=1 remplace l'etape GPU
par un resultat deja calcule ; tout le reste - remise en pixels, clip, partials -
tourne pour de vrai).

Deux variables d'environnement suffisent :
  PIXELIATE_COMFY_MODELS = faux dossier de modeles (des fichiers vides suffisent)
  PIXELIATE_USER_DIR     = dossier utilisateur (moteurs importes, workflows, flows.json)
"""
from __future__ import annotations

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
WORKFLOWS = JOBS_DIR / "workflows"
if str(JOBS_DIR) not in sys.path:
    sys.path.insert(0, str(JOBS_DIR))

import engines  # noqa: E402
import px_paths  # noqa: E402

PY = sys.executable

KREA2_Q2_FILES = ["unet/krea2_turbo-Q2_K.gguf",
                   "text_encoders/qwen3vl_4b_fp8_scaled.safetensors",
                   "vae/qwen_image_vae.safetensors",
                   "loras/krea2_identity_edit_v1_2.safetensors"]

# Un workflow ou le titre px: et l'heuristique ne designent PAS le meme noeud.
TITLED_WORKFLOW = {
    "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "PixelartSpritesheet_V.1.ckpt"}},
    "2": {"class_type": "LoadImage", "inputs": {"image": "guide.png"}},
    "3": {"class_type": "CLIPTextEncode", "inputs": {"text": "heuristique", "clip": ["1", 1]}},
    "4": {"class_type": "CLIPTextEncode", "inputs": {"text": "titre", "clip": ["1", 1]},
          "_meta": {"title": "px:prompt"}},
    "5": {"class_type": "CLIPTextEncode", "inputs": {"text": "negatif", "clip": ["1", 1]}},
    "6": {"class_type": "KSampler", "inputs": {"model": ["1", 0], "positive": ["3", 0], "negative": ["5", 0],
                                               "latent_image": ["1", 0], "seed": 7, "steps": 20, "cfg": 7.0,
                                               "sampler_name": "euler", "scheduler": "normal", "denoise": 0.75}},
    "7": {"class_type": "VAEDecode", "inputs": {"samples": ["6", 0], "vae": ["1", 2]}},
    "8": {"class_type": "SaveImage", "inputs": {"images": ["7", 0], "filename_prefix": "titled"}},
    "9": {"class_type": "PreviewImage", "inputs": {"images": ["7", 0]},
          "_meta": {"title": "px:output"}},
}

# Un fichier API nu d'animation (Wan).
WAN_WORKFLOW = {
    "1": {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": "Wan2.2-I2V-A14B-HighNoise-Q4_K_M.gguf"}},
    "2": {"class_type": "CLIPTextEncode", "inputs": {"text": "walks", "clip": ["1", 0]},
          "_meta": {"title": "px:prompt"}},
    "3": {"class_type": "LoadImage", "inputs": {"image": "start.png"}},
    "4": {"class_type": "WanImageToVideo", "inputs": {"width": 512, "height": 704, "length": 49,
                                                      "positive": ["2", 0]}},
    "5": {"class_type": "SaveImage", "inputs": {"images": ["4", 0]}},
}

# Un fichier API nu qui sort une video (pas de titre px:).
VIDEO_WORKFLOW = {
    "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "PixelartSpritesheet_V.1.ckpt"}},
    "2": {"class_type": "CLIPTextEncode", "inputs": {"text": "walks", "clip": ["1", 1]}},
    "3": {"class_type": "SaveAnimatedWEBP", "inputs": {"images": ["2", 0], "filename_prefix": "clip"}},
}

# Le format « Save » de ComfyUI (nodes + links) : refuse.
UI_WORKFLOW = {"last_node_id": 9, "nodes": [{"id": 1, "type": "KSampler"}], "links": []}


# ---------------------------------------------------------------- outillage
def run(job, params, tmp_path, env=None, fake=True):
    p = tmp_path / "params.json"
    p.write_text(json.dumps(params), encoding="utf-8")
    e = dict(os.environ, PYTHONIOENCODING="utf-8")
    if fake:
        e["PIXELIATE_FAKE_GPU_JOBS"] = "1"
    if env:
        e.update(env)
    out = subprocess.run([PY, str(RUN), job, str(p)], capture_output=True, text=True,
                         encoding="utf-8", env=e, timeout=600)
    lines = [json.loads(l) for l in out.stdout.splitlines() if l.strip().startswith("{")]
    res = [l for l in lines if l.get("type") == "result"]
    assert res, out.stdout + out.stderr
    return res[-1], lines


def fake_models(tmp_path, files=()):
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


def png_b64(img):
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def partials(lines):
    return [l for l in lines if l.get("type") == "partial"]


def clip_frames(out_dir, clip, direction="S"):
    d = px_paths.resolve_rel(out_dir) / clip / "sprites" / direction
    return sorted(d.glob("sprite_*.png"))


# ---------------------------------------------------------------- les roles
def test_les_titres_gagnent_sur_les_heuristiques():
    roles, warnings = engines.detect_roles(TITLED_WORKFLOW, "image")
    assert roles["prompt"] == "4", roles          # le titre, pas le noeud branche sur « positive »
    assert roles["output"] == "9", roles          # le titre, pas le dernier SaveImage
    assert roles["seed"] == "6", roles
    assert roles["guide"] == "2", roles
    assert any("heuristique" in w for w in warnings), warnings


def test_les_titres_donnent_tous_les_roles_du_paquet_krea():
    pkg = json.loads((WORKFLOWS / "krea2_q2.pxwf.json").read_text(encoding="utf-8"))
    roles, warnings = engines.detect_roles(pkg["workflow"], "image")
    assert roles == {"prompt": "84", "negative": "85", "seed": "53", "size": "82",
                     "guide": "72", "image": None, "last": None, "frames": None, "mask": None, "output": "29"}, roles
    assert not warnings, warnings


def test_roles_manquants_d_un_slot():
    # sans LoadImage, un workflow d'animation n'a pas d'image de depart
    wf = json.loads(json.dumps(TITLED_WORKFLOW))
    del wf["2"]
    roles, _ = engines.detect_roles(wf, "animation")
    missing = engines.missing_roles(roles, "animation")
    assert "image" in missing, missing
    assert "prompt" not in missing, missing
    # avec un LoadImage (meme sans titre px:image), l'heuristique le trouve
    roles2, _ = engines.detect_roles(TITLED_WORKFLOW, "animation")
    assert "image" not in engines.missing_roles(roles2, "animation"), roles2


# ---------------------------------------------------------------- le slot devine
def test_slot_devine_fichier_image_nu():
    assert engines.guess_slot(json.loads((WORKFLOWS / "sd15_pixel.json").read_text(encoding="utf-8"))) == "image"


def test_slot_devine_fichier_wan_nu():
    assert engines.guess_slot(WAN_WORKFLOW) == "animation"


def test_slot_devine_sauveur_video():
    assert engines.guess_slot(VIDEO_WORKFLOW) == "animation"


def test_slot_devine_titre_px_image():
    wf = json.loads(json.dumps(WAN_WORKFLOW))
    wf["3"]["_meta"] = {"title": "px:image"}
    assert engines.guess_slot(wf) == "animation"


# ---------------------------------------------------------------- l'import
def test_import_refuse_le_format_save_de_comfyui(tmp_path):
    env = env_for(tmp_path)
    r, _ = run("engine_import_workflow", {"json_text": json.dumps(UI_WORKFLOW), "label": "UI"},
               tmp_path, env=env)
    assert r["status"] == "error", r
    assert r["message"] == ("Ce fichier est un workflow enregistré, pas un export API : "
                             "dans ComfyUI, Workflow › Export (API)."), r["message"]


def test_import_d_un_paquet_garde_nom_notes_modeles(tmp_path):
    env = env_for(tmp_path, KREA2_Q2_FILES)
    pkg = (WORKFLOWS / "krea2_q2.pxwf.json").read_text(encoding="utf-8")
    meta = json.loads(pkg)["pixeliate"]
    # sans label : le paquet garde son nom, ses notes et ses modeles
    r, _ = run("engine_import_workflow", {"json_text": pkg}, tmp_path, env=env)
    assert r["status"] == "ok", r
    engine = r["engine"]
    assert engine["label"] == meta["name"], engine["label"]
    assert engine["notes"] == meta["notes"], engine["notes"]
    assert engine["models"] == meta["models"], engine["models"]
    assert engine["slot"] == "image", engine
    assert engine["roles"]["prompt"] == "84", engine["roles"]
    assert r["slot_guess"] == "image", r
    assert r["missing_roles"] == [], r
    # un label donne par l'utilisateur passe devant le nom du paquet
    r2, _ = run("engine_import_workflow", {"json_text": pkg, "label": "Mon Krea"}, tmp_path, env=env)
    assert r2["status"] == "ok", r2
    assert r2["engine"]["label"]["fr"] == "Mon Krea", r2["engine"]["label"]
    assert r2["engine"]["notes"] == meta["notes"], r2["engine"]["notes"]


def test_import_d_un_fichier_nu_devine_le_slot(tmp_path):
    env = env_for(tmp_path)
    r, _ = run("engine_import_workflow", {"json_text": json.dumps(WAN_WORKFLOW), "label": "Wan"},
               tmp_path, env=env)
    assert r["status"] == "ok", r
    assert r["slot_guess"] == "animation", r
    assert r["engine"]["slot"] == "animation", r["engine"]
    assert r["engine"]["id"].startswith("user_"), r["engine"]


def test_import_erreure_si_un_role_obligatoire_manque(tmp_path):
    env = env_for(tmp_path)
    broken = json.loads(json.dumps(TITLED_WORKFLOW))
    del broken["9"]
    del broken["8"]
    r, _ = run("engine_import_workflow", {"json_text": json.dumps(broken), "label": "Cassee"},
               tmp_path, env=env)
    assert r["status"] == "error", r
    assert "sortie" in r["message"], r["message"]


# ---------------------------------------------------------------- krea2_q2 == build_workflow
def _strip_meta(wf):
    return {k: {kk: vv for kk, vv in v.items() if kk != "_meta"} for k, v in wf.items()}


@pytest.mark.research
def test_le_paquet_krea2_q2_donne_le_meme_graph_que_build_workflow():
    """Le graph patche doit etre exactement celui de krea.build_workflow (hors _meta).

    krea.build_workflow vit dans l'arbre de recherche (pixelrig/) : ce test est saute sans lui.
    """
    sys.path.insert(0, str(px_paths.research_dir()))
    from pixelrig.style import krea
    pkg = json.loads((WORKFLOWS / "krea2_q2.pxwf.json").read_text(encoding="utf-8"))
    wf = json.loads(json.dumps(pkg["workflow"]))
    roles, _ = engines.detect_roles(wf, "image")
    engines.patch_roles(wf, roles, text="un chevalier en pixel art", seed=1234,
                        image_name="guide_test.png", size=(512, 512))
    attendu = krea.build_workflow("guide_test.png", "un chevalier en pixel art",
                                   width=512, height=512, seed=1234, steps=6, ref_boost=1)
    assert _strip_meta(wf) == _strip_meta(attendu), [
        (k, wf.get(k), attendu.get(k)) for k in set(wf) | set(attendu)
        if _strip_meta({k: wf.get(k, {})}) != _strip_meta({k: attendu.get(k, {})})]


@pytest.mark.research
def test_le_job_factice_ecrit_le_meme_graph(tmp_path):
    """Le fichier workflow_patched.json du job factice = le graph de build_workflow."""
    sys.path.insert(0, str(px_paths.research_dir()))
    sys.path.insert(0, str(JOBS_DIR))
    import gen_jobs
    from pixelrig.style import krea
    env = env_for(tmp_path, KREA2_Q2_FILES)
    r, _ = run("image_from_text", {"description": "un chevalier", "body": "humanoid",
                                   "seed": 2024, "engine": "krea2_q2"}, tmp_path, env=env)
    assert r["status"] == "ok", r
    out = px_paths.resolve_rel(r["out_dir"])
    patched = json.loads((out / "workflow_patched.json").read_text(encoding="utf-8"))
    name = patched["72"]["inputs"]["image"]
    words = gen_jobs.build_words("un chevalier", True, "")
    attendu = krea.build_workflow(name, words, width=512, height=512, seed=2024, steps=6, ref_boost=1)
    assert _strip_meta(patched) == _strip_meta(attendu), [
        (k, patched.get(k), attendu.get(k)) for k in set(patched) | set(attendu)
        if _strip_meta({k: patched.get(k, {})}) != _strip_meta({k: attendu.get(k, {})})]


# ---------------------------------------------------------------- les partials
def test_variantes_emettent_un_partial_par_image(tmp_path):
    env = env_for(tmp_path, KREA2_Q2_FILES)
    r, lines = run("image_from_text", {"description": "un chevalier", "body": "humanoid",
                                       "seed": 2024, "variants": 3}, tmp_path, env=env)
    assert r["status"] == "ok", r
    parts = partials(lines)
    assert len(parts) == 3, parts
    assert [p["index"] for p in parts] == [0, 1, 2], parts
    assert all(p["total"] == 3 for p in parts), parts
    assert all(p["label"] for p in parts), parts
    for p in parts:
        im = Image.open(io.BytesIO(base64.b64decode(p["png_b64"])))
        assert im.size == (128, 128) and im.mode == "RGBA", im
    # le clip « image » a une frame par variante
    frames = clip_frames(r["out_dir"], "image")
    assert len(frames) == 3, frames


def test_une_variante_par_defaut(tmp_path):
    env = env_for(tmp_path, KREA2_Q2_FILES)
    r, lines = run("image_from_text", {"description": "un chevalier", "body": "humanoid"},
                   tmp_path, env=env)
    assert r["status"] == "ok", r
    assert len(partials(lines)) == 1, partials(lines)
    assert len(clip_frames(r["out_dir"], "image")) == 1


def test_animate_layer_factice_emet_des_partials_et_un_clip(tmp_path):
    env = env_for(tmp_path)
    layer = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    for y in range(10, 60):
        for x in range(20, 44):
            layer.putpixel((x, y), (200, 40, 40, 255))
    r, lines = run("animate_layer", {"png_b64": png_b64(layer), "prompt": "il marche sur place",
                                     "frames": 16, "seed": 2024}, tmp_path, env=env)
    assert r["status"] == "ok", r
    assert r["engine"] == "wan22_i2v_14b", r
    assert r["engine_label"], r
    parts = partials(lines)
    assert parts, "aucun partial"
    assert all(p["total"] == r["frames"] for p in parts), parts
    assert [p["index"] for p in parts] == list(range(0, r["frames"], 4)), parts
    for p in parts:
        im = Image.open(io.BytesIO(base64.b64decode(p["png_b64"])))
        assert im.size == (128, 128) and im.mode == "RGBA", im
    # le clip « anim » a autant de frames que le resultat annonce
    frames = clip_frames(r["out_dir"], "anim")
    assert len(frames) == r["frames"], (len(frames), r["frames"])
    assert r["clips"][0]["clip"] == "anim", r["clips"]
    # une seule palette pour tout le clip (au plus 32 couleurs, les memes partout)
    couleurs = []
    for f in frames:
        im = Image.open(f).convert("RGBA")
        couleurs.append({c[:3] for c in im.getdata() if c[3] > 0})
    assert len(set().union(*couleurs)) <= 32, len(set().union(*couleurs))
    for c in couleurs[1:]:
        assert c <= couleurs[0], "la palette change d'une frame a l'autre"


def test_animate_layer_refuse_un_moteur_image(tmp_path):
    env = env_for(tmp_path)
    layer = Image.new("RGBA", (32, 32), (10, 10, 10, 255))
    r, _ = run("animate_layer", {"png_b64": png_b64(layer), "prompt": "x", "engine": "sd15_pixel"},
               tmp_path, env=env)
    assert r["status"] == "error", r
    assert "animer" in r["message"], r["message"]


# ---------------------------------------------------------------- la sortie du moteur
def test_collect_outputs_lit_les_frames_d_un_gif(monkeypatch):
    buf = io.BytesIO()
    frames = [Image.new("RGB", (8, 8), (i * 40, 0, 0)) for i in range(3)]
    frames[0].save(buf, "GIF", save_all=True, append_images=frames[1:])
    raw = buf.getvalue()
    monkeypatch.setattr(engines, "_fetch_raw", lambda entry: raw)
    outputs = {"9": {"gifs": [{"filename": "clip.gif", "subfolder": "", "type": "output",
                               "format": "gif"}]}}
    images = engines.collect_outputs(outputs)
    assert len(images) == 3, len(images)


def test_collect_outputs_dit_quoi_faire_d_une_video_mp4(monkeypatch):
    monkeypatch.setattr(engines, "_fetch_raw", lambda entry: b"pas une video")
    monkeypatch.setitem(sys.modules, "av", None)      # import av -> ImportError
    outputs = {"9": {"videos": [{"filename": "clip.mp4", "subfolder": "", "type": "output",
                                 "format": "mp4"}]}}
    try:
        engines.collect_outputs(outputs)
    except engines.EngineError as exc:
        assert "sortie vidéo MP4" in str(exc), str(exc)
    else:
        raise AssertionError("aucune erreur pour une sortie MP4")


# ---------------------------------------------------------------- les flux
def test_les_flux_refusent_un_moteur_du_mauvais_slot(tmp_path):
    env = env_for(tmp_path, KREA2_Q2_FILES)
    # un moteur d'image dans le flux « animate »
    r, _ = run("flows_save", {"flows": {"animate": {"animate": "sd15_pixel"}}}, tmp_path, env=env)
    assert r["status"] == "error", r
    assert "sd15_pixel" in r["message"], r["message"]
    # un moteur d'animation dans le flux « image »
    r2, _ = run("flows_save", {"flows": {"image": {"draw": "wan22_i2v_14b"}}}, tmp_path, env=env)
    assert r2["status"] == "error", r2
    assert "wan22_i2v_14b" in r2["message"], r2["message"]
    # rien n'a ete ecrit
    g, _ = run("flows_get", {}, tmp_path, env=env)
    assert g["flows"]["animate"]["animate"] == "wan22_i2v_14b", g["flows"]
    assert g["flows"]["image"]["draw"] == "krea2_q2", g["flows"]


def test_les_flux_acceptent_le_bon_slot(tmp_path):
    env = env_for(tmp_path, KREA2_Q2_FILES)
    r, _ = run("flows_save", {"flows": {"image": {"draw": "sd15_pixel"},
                                        "animate": {"animate": "wan22_i2v_14b"}}}, tmp_path, env=env)
    assert r["status"] == "ok", r
    g, _ = run("flows_get", {}, tmp_path, env=env)
    assert g["flows"]["image"]["draw"] == "sd15_pixel", g["flows"]
    assert g["flows"]["animate"]["animate"] == "wan22_i2v_14b", g["flows"]


# ---------------------------------------------------------------- le runner generique
def test_le_runner_envoie_le_guide_le_start_image_et_les_frames(monkeypatch, tmp_path):
    """Un seul runner pour tout : on patche le graph puis on l'envoie (ComfyUI est simule)."""
    monkeypatch.setenv("PIXELIATE_COMFY_MODELS", str(tmp_path / "models"))
    monkeypatch.setenv("PIXELIATE_USER_DIR", str(tmp_path / "user"))
    captured = {}
    uploads = []

    def fake_upload(img, name=None):
        uploads.append(name or "uploaded.png")
        return "uploaded_%d.png" % len(uploads)

    def fake_run(wf, timeout=2400.0):
        captured["wf"] = wf
        return {}

    monkeypatch.setattr(engines, "_upload_image", fake_upload)
    monkeypatch.setattr(engines, "run_workflow", fake_run)
    monkeypatch.setattr(engines, "collect_outputs",
                        lambda outputs: [Image.new("RGB", (8, 8), (255, 255, 255))])

    # slot image : le guide part sur le noeud px:guide
    engine = engines.get_engine("krea2_q2")
    engines.run_engine(engine, guide=Image.new("RGB", (512, 512), (255, 255, 255)),
                       words="un chevalier", seed=99, size=(512, 512))
    wf = captured["wf"]
    assert wf["72"]["inputs"]["image"].startswith("uploaded_"), wf["72"]
    assert wf["84"]["inputs"]["prompt"] == "un chevalier", wf["84"]
    assert wf["53"]["inputs"]["seed"] == 99, wf["53"]
    assert wf["82"]["inputs"]["width"] == 512 and wf["82"]["inputs"]["height"] == 512, wf["82"]
    assert wf["85"]["inputs"]["prompt"] == "", "le texte negatif ne bouge pas"

    # slot animation : l'image de depart part sur le noeud px:image, les frames aussi
    engine = engines.get_engine("wan22_i2v_14b")
    engines.run_engine(engine, start_image=Image.new("RGB", (512, 704), (255, 255, 255)),
                       words="il marche", seed=7, frames=17)
    wf = captured["wf"]
    assert wf["11"]["inputs"]["image"].startswith("uploaded_"), wf["11"]
    assert wf["8"]["inputs"]["text"] == "il marche", wf["8"]
    assert wf["13"]["inputs"]["noise_seed"] == 7, wf["13"]
    assert wf["12"]["inputs"]["length"] == 17, wf["12"]


# ---------------------------------------------------------------- la liste des moteurs
def test_engines_list_expose_les_slots_et_les_flux_branches(tmp_path):
    env = env_for(tmp_path, KREA2_Q2_FILES)
    r, _ = run("engines_list", {}, tmp_path, env=env)
    assert r["status"] == "ok", r
    assert r["wired_flows"] == ["image", "animate"], r
    by_id = {e["id"]: e for e in r["engines"]}
    assert by_id["krea2_q2"]["slot"] == "image", by_id["krea2_q2"]
    assert by_id["wan22_i2v_14b"]["slot"] == "animation", by_id["wan22_i2v_14b"]
    assert by_id["sd15_pixel"]["slot"] == "image", by_id["sd15_pixel"]
    assert by_id["sdxl_pixel"]["slot"] == "image", by_id["sdxl_pixel"]
    assert "px_image_template" not in by_id, sorted(by_id)
    # la forme de l'objet
    e = by_id["krea2_q2"]
    assert set(e) == {"id", "archetype", "slot", "params", "label", "notes", "source", "status", "missing",
                       "models", "custom_nodes", "missing_nodes", "vram_gb", "minutes", "cloud", "roles",
                       "asks", "tool"}, sorted(e)
    assert e["archetype"] == "image" and e["params"] == [], e
    assert by_id["wan22_i2v_14b"]["archetype"] == "animation", by_id["wan22_i2v_14b"]
    assert r["archetypes"] == ["image", "views", "animation", "creature", "retouch"], r
    assert set(e["label"]) == {"en", "fr", "es"} and set(e["notes"]) == {"en", "fr", "es"}
    assert e["status"] == "installed" and e["missing"] == []
    assert e["minutes"] == 5 and e["vram_gb"] > 0 and e["cloud"] is None
    assert set(e["roles"]) == {"prompt", "negative", "seed", "size", "guide", "image", "last", "frames", "mask", "output"}
    for model in e["models"]:
        assert set(model) <= {"file", "folder", "licence", "url", "download", "sha256", "size_gb"}, model
        assert model["file"] and model["licence"]
    assert [n["name"] for n in e["custom_nodes"]] == ["ComfyUI-GGUF", "comfyui-krea2edit"], e["custom_nodes"]


def test_les_moteurs_deposes_dans_le_dossier_workflows_sont_vus(tmp_path):
    env = env_for(tmp_path)
    wdir = Path(env["PIXELIATE_USER_DIR"]) / "workflows"
    wdir.mkdir(parents=True, exist_ok=True)
    (wdir / "mon_wan.json").write_text(json.dumps(WAN_WORKFLOW), encoding="utf-8")
    r, _ = run("engines_list", {}, tmp_path, env=env)
    ids = [e["id"] for e in r["engines"]]
    assert "mon_wan" in ids, ids
    engine = next(e for e in r["engines"] if e["id"] == "mon_wan")
    assert engine["slot"] == "animation", engine
    assert engine["source"] == "user", engine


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
