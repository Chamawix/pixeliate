"""Standard v2 (W17) : archetypes, sorties par clip et par direction, parametres du paquet.

  - sans ComfyUI : archetype (paquet, slot de v1, devine), collecteur de sorties sur un dict,
    une palette par clip, miroir W/SW/NW exact, parametres (valeurs, bornes), flows par archetype ;
  - run_archetype de bout en bout sur un ComfyUI CPU de test (port 8189, fixture « comfy » de
    test_nodepack.py : aucun modele, LoadImage / ImageScale / RepeatImageBatch / SaveImage / PxPreview).
    Si ce ComfyUI ne demarre pas, ces tests-la sont ignores (pas d'echec).

Les tests passent par run_job.py (comme les autres) ou appellent engines / gen_jobs directement.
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
JOBS_DIR = ROOT / "src-tauri" / "jobs"
RUN = JOBS_DIR / "run_job.py"
if str(JOBS_DIR) not in sys.path:
    sys.path.insert(0, str(JOBS_DIR))

import engines  # noqa: E402
import gen_jobs  # noqa: E402
import px_paths  # noqa: E402

# le ComfyUI de test (fixture « comfy ») : importee pour sa seule fixture, pas ses tests
from test_nodepack import comfy  # noqa: E402,F401

PY = sys.executable


# ---------------------------------------------------------------- outillage
@pytest.fixture
def dirs(tmp_path, monkeypatch):
    """Dossiers jetables : moteurs / flows, modeles (vides), sorties des jobs."""
    user = tmp_path / "user"
    models = tmp_path / "models"
    jobs = tmp_path / "jobs"
    for d in (user, models, jobs):
        d.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PIXELIATE_USER_DIR", str(user))
    monkeypatch.setenv("PIXELIATE_COMFY_MODELS", str(models))
    monkeypatch.setenv("PIXELIATE_JOBS_DIR", str(jobs))
    monkeypatch.delenv("PIXELIATE_FAKE_GPU_JOBS", raising=False)
    return {"user": user, "models": models, "jobs": jobs, "tmp": tmp_path}


def job_env(dirs, extra=None):
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    env.pop("PIXELIATE_FAKE_GPU_JOBS", None)
    env.update({"PIXELIATE_USER_DIR": str(dirs["user"]), "PIXELIATE_COMFY_MODELS": str(dirs["models"]),
                "PIXELIATE_JOBS_DIR": str(dirs["jobs"])})
    if extra:
        env.update(extra)
    return env


def run_job(job, params, dirs, extra_env=None, fake=False):
    p = dirs["tmp"] / ("params_%s.json" % job)
    p.write_text(json.dumps(params), encoding="utf-8")
    env = job_env(dirs, extra_env)
    if fake:
        env["PIXELIATE_FAKE_GPU_JOBS"] = "1"
    out = subprocess.run([PY, str(RUN), job, str(p)], capture_output=True, text=True,
                         encoding="utf-8", env=env, timeout=900)
    lines = [json.loads(line) for line in out.stdout.splitlines() if line.strip().startswith("{")]
    results = [line for line in lines if line.get("type") == "result"]
    assert results, out.stdout + out.stderr
    return results[-1], lines


def png_bytes(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def png_b64(img) -> str:
    return base64.b64encode(png_bytes(img)).decode("ascii")


def solid(size, colour):
    return Image.new("RGB", size, colour)


# Un graph API de test : un prompt, une sortie (pas de modele)
TEXT = {"class_type": "CLIPTextEncode", "inputs": {"text": "x"}, "_meta": {"title": "px:prompt"}}


def views_wf():
    return {
        "1": dict(TEXT),
        "2": {"class_type": "LoadImage", "inputs": {"image": "g.png"}, "_meta": {"title": "px:guide"}},
        "3": {"class_type": "SaveImage", "inputs": {"images": ["2", 0]}, "_meta": {"title": "px:out:views:S"}},
    }


def anim_wf():
    return {
        "1": dict(TEXT),
        "2": {"class_type": "LoadImage", "inputs": {"image": "start.png"}, "_meta": {"title": "px:image"}},
        "3": {"class_type": "SaveImage", "inputs": {"images": ["2", 0]}, "_meta": {"title": "px:out"}},
    }


def image_wf():
    return {
        "1": dict(TEXT),
        "2": {"class_type": "SaveImage", "inputs": {"images": ["1", 0]}, "_meta": {"title": "px:out"}},
    }


def bare_creature_wf():
    """Un fichier API nu sans paquet : deux directions d'un clip « idle » -> creature."""
    return {
        "1": dict(TEXT),
        "2": {"class_type": "SaveImage", "inputs": {"images": ["1", 0]}, "_meta": {"title": "px:out:idle:S"}},
        "3": {"class_type": "SaveImage", "inputs": {"images": ["1", 0]}, "_meta": {"title": "px:out:idle:E"}},
    }


def package(wf, **meta):
    base = {"standard": 2, "name": {"en": "Test", "fr": "Test", "es": "Test"}}
    base.update(meta)
    return json.dumps({"pixeliate": base, "workflow": wf})


# ---------------------------------------------------------------- 1. archetype : paquet, slot de v1, devine
def test_archetype_du_paquet_gagne(dirs):
    engine, _, _, _, _ = engines.import_workflow(package(views_wf(), archetype="views"), "Vues")
    assert engine["archetype"] == "views", engine["archetype"]
    assert engine["slot"] == "image", engine["slot"]          # views -> slot image (affichage)
    assert engine["roles"]["output"] == "3", engine["roles"]  # px:out:views:S est une sortie
    creature, _, _, _, _ = engines.import_workflow(package(bare_creature_wf(), archetype="creature"), "Bestiole")
    assert creature["archetype"] == "creature" and creature["slot"] == "animation", creature


def test_slot_v1_donne_l_archetype(dirs):
    anim, _, _, _, _ = engines.import_workflow(package(anim_wf(), slot="animation"), "Anim v1")
    assert anim["archetype"] == "animation" and anim["slot"] == "animation", anim
    img, _, _, _, _ = engines.import_workflow(package(image_wf(), slot="image"), "Image v1")
    assert img["archetype"] == "image" and img["slot"] == "image", img


def test_archetype_du_paquet_l_emporte_sur_le_slot_demande(dirs):
    engine, _, _, _, warnings = engines.import_workflow(package(views_wf(), archetype="views"), "Vues",
                                                        slot="animation")
    assert engine["archetype"] == "views", engine["archetype"]
    assert any("archétype" in w for w in warnings), warnings


def test_archetype_inconnu_dans_le_paquet_refuse(dirs):
    with pytest.raises(engines.EngineError) as exc:
        engines.import_workflow(package(image_wf(), archetype="bogus"), "Faux")
    assert "archétype inconnu" in str(exc.value), str(exc.value)


def test_archetype_devine_pour_un_fichier_nu(dirs):
    assert engines.guess_archetype(image_wf()) == "image"
    assert engines.guess_archetype(bare_creature_wf()) == "creature"
    views_bare = {"1": dict(TEXT), "2": {"class_type": "SaveImage", "inputs": {"images": ["1", 0]},
                                         "_meta": {"title": "px:out:views:NE"}}}
    assert engines.guess_archetype(views_bare) == "views"
    wan = json.loads(json.dumps(anim_wf()))
    assert engines.guess_archetype(wan) == "animation"     # px:image : un fichier d'animation
    anim_out = {"1": dict(TEXT), "2": {"class_type": "SaveImage", "inputs": {"images": ["1", 0]},
                                       "_meta": {"title": "px:out:anim:S"}}}
    assert engines.guess_archetype(anim_out) == "animation"
    # les fichiers bruts de v1 gardent leur slot : image, et animation (video)
    video = {"1": {"class_type": "SaveAnimatedWEBP", "inputs": {"images": ["1", 0]}}}
    assert engines.guess_archetype(video) == "animation"


def test_sorties_titrees_ou_v1_et_titres_invalides():
    assert engines.parse_out_title("px:out") == ("default", "S")
    assert engines.parse_out_title("px:output") == ("default", "S")
    assert engines.parse_out_title("px:out:idle:S") == ("idle", "S")
    assert engines.parse_out_title("PX:OUT:Walk:e") == ("walk", "E")
    assert engines.parse_out_title("px:out:views:NE") == ("views", "NE")
    assert engines.parse_out_title("px:out:idle") == ("idle", "S")
    assert engines.parse_out_title("px:out:idle:XX") is None
    assert engines.parse_out_title("px:preview:idle") is None
    assert engines.parse_out_title("") is None


# ---------------------------------------------------------------- 2. collecteur sur un historique factice
def _png_with_colour(colour):
    return png_bytes(solid((8, 8), colour))


def test_le_collecteur_range_par_clip_et_direction(monkeypatch):
    """Un historique factice (pas de ComfyUI) : idle:S, idle:E, walk:S ; l'apercu et le noeud sans titre sont ignores."""
    raw = {"a.png": _png_with_colour((255, 0, 0)), "b.png": _png_with_colour((0, 255, 0)),
           "c.png": _png_with_colour((0, 0, 255)), "d.png": _png_with_colour((9, 9, 9)),
           "p.png": _png_with_colour((1, 1, 1)), "x.png": _png_with_colour((7, 7, 7))}
    monkeypatch.setattr(engines, "_fetch_raw", lambda entry: raw[entry["filename"]])
    wf = {
        "5": {"class_type": "SaveImage", "_meta": {"title": "px:out:idle:S"}, "inputs": {}},
        "6": {"class_type": "SaveImage", "_meta": {"title": "px:out:idle:E"}, "inputs": {}},
        "7": {"class_type": "SaveImage", "_meta": {"title": "px:out:walk:S"}, "inputs": {}},
        "8": {"class_type": "PxPreview", "_meta": {"title": "px:preview:idle"}, "inputs": {}},
        "9": {"class_type": "SaveImage", "inputs": {}},
    }

    def entries(*names):
        return {"images": [{"filename": n, "subfolder": "", "type": "output"} for n in names]}

    outputs = {"5": entries("a.png"), "6": entries("b.png"), "7": entries("c.png", "d.png"),
               "8": entries("p.png"), "9": entries("x.png")}
    clips = engines.collect_clips(wf, outputs, default_clip="anim")
    assert sorted(clips) == ["idle", "walk"], clips
    assert sorted(clips["idle"]) == ["E", "S"], clips["idle"]
    assert len(clips["idle"]["S"]) == 1 and len(clips["idle"]["E"]) == 1, clips["idle"]
    assert len(clips["walk"]["S"]) == 2, clips["walk"]
    assert clips["idle"]["S"][0].getpixel((0, 0))[:3] == (255, 0, 0)
    assert clips["idle"]["E"][0].getpixel((0, 0))[:3] == (0, 255, 0)
    assert clips["walk"]["S"][1].getpixel((0, 0))[:3] == (9, 9, 9)


def test_px_out_sans_clip_prend_le_clip_de_larchetype(monkeypatch):
    raw = {"a.png": _png_with_colour((255, 0, 0))}
    monkeypatch.setattr(engines, "_fetch_raw", lambda entry: raw[entry["filename"]])
    wf = {"5": {"class_type": "SaveImage", "_meta": {"title": "px:out"}, "inputs": {}}}
    outputs = {"5": {"images": [{"filename": "a.png", "subfolder": "", "type": "output"}]}}
    clips = engines.collect_clips(wf, outputs, default_clip="anim")
    assert list(clips) == ["anim"] and list(clips["anim"]) == ["S"], clips


def test_sans_aucun_titre_px_out_toutes_les_sorties_comptent(monkeypatch):
    raw = {"a.png": _png_with_colour((255, 0, 0))}
    monkeypatch.setattr(engines, "_fetch_raw", lambda entry: raw[entry["filename"]])
    wf = {"5": {"class_type": "SaveImage", "inputs": {}}}
    outputs = {"5": {"images": [{"filename": "a.png", "subfolder": "", "type": "output"}]}}
    clips = engines.collect_clips(wf, outputs, default_clip="image")
    assert list(clips) == ["image"] and len(clips["image"]["S"]) == 1, clips


# ---------------------------------------------------------------- 3. une palette par clip, miroir exact
def _two_dirs_disjoint_colours():
    """S : rouge et vert ; E : bleu et jaune (couleurs disjointes), figure pleine : aucun blanc."""
    s = []
    e = []
    for i in range(2):
        img = solid((64, 64), (200, 30, 30))
        img.paste((30, 200, 30), (32, 0, 64, 64))
        s.append(img)
        img = solid((64, 64), (30, 30, 200))
        img.paste((200, 200, 30), (32, 0, 64, 64))
        e.append(img)
    return s, e


def test_un_clip_une_palette_pour_toutes_ses_directions():
    s, e = _two_dirs_disjoint_colours()
    sprites = gen_jobs.pixelize_clip({"S": s, "E": e}, colours=2)
    assert sorted(sprites) == ["E", "S"], sprites
    couleurs = set()
    for d in ("S", "E"):
        for spr in sprites[d]:
            couleurs |= {c[:3] for c in spr.getdata() if c[3] > 0}
    # une palette partagee de 2 couleurs : les deux directions n'en utilisent pas 4 au total
    assert len(couleurs) <= 2, couleurs


def test_le_miroir_de_w_est_exact_et_couvre_sw_nw():
    s, e = _two_dirs_disjoint_colours()
    sprites = gen_jobs.pixelize_clip({"S": s, "E": e, "SE": s, "NE": e}, colours=4)
    full = gen_jobs.mirror_missing(sprites)
    assert {"W", "SW", "NW"} <= set(full), sorted(full)
    for i in range(2):
        assert full["W"][i].tobytes() == full["E"][i].transpose(Image.FLIP_LEFT_RIGHT).tobytes()
        assert full["SW"][i].tobytes() == full["SE"][i].transpose(Image.FLIP_LEFT_RIGHT).tobytes()
        assert full["NW"][i].tobytes() == full["NE"][i].transpose(Image.FLIP_LEFT_RIGHT).tobytes()
    assert gen_jobs.final_dirs({"S": s, "E": e}, True) == ["S", "E", "W"]
    assert gen_jobs.final_dirs({"S": s, "E": e}, False) == ["S", "E"]


# ---------------------------------------------------------------- 4. parametres du paquet
def params_wf():
    return {
        "1": dict(TEXT),
        "2": {"class_type": "PrimitiveInt", "inputs": {"value": 1}, "_meta": {"title": "px:param:colours"}},
        "3": {"class_type": "StringLiteral", "inputs": {"text": "x"}, "_meta": {"title": "px:param:style"}},
        "4": {"class_type": "SaveImage", "inputs": {"images": ["1", 0]}, "_meta": {"title": "px:out"}},
    }


PARAMS = [
    {"id": "colours", "label": {"en": "Colours", "fr": "Couleurs", "es": "Colores"},
     "type": "int", "min": 4, "max": 64, "default": 32, "input": "value"},
    {"id": "style", "label": {"en": "Style", "fr": "Style", "es": "Estilo"},
     "type": "choice", "options": ["16-bit", "8-bit", "chibi"], "default": "16-bit", "input": "text"},
]


def _import_with_params(dirs, wf=None, params=PARAMS):
    engine, _, _, _, warnings = engines.import_workflow(package(wf or params_wf(), params=params), "Params")
    return engines.get_engine(engine["id"]), warnings


def test_parametres_ecrits_dans_le_bon_noeud(dirs):
    engine, warnings = _import_with_params(dirs)
    assert [p["id"] for p in engine["params"]] == ["colours", "style"], engine["params"]
    assert not [w for w in warnings if "param" in w.lower()], warnings
    values = engines.check_param_values(engine, {"colours": 16, "style": "chibi"})
    assert values == {"colours": 16, "style": "chibi"}, values
    wf = json.loads(json.dumps(engine["workflow"]))
    missing = engines.apply_param_values(wf, engine, values)
    assert missing == [], missing
    assert wf["2"]["inputs"]["value"] == 16, wf["2"]
    assert wf["3"]["inputs"]["text"] == "chibi", wf["3"]
    # sans valeur donnee : le defaut est ecrit (le paquet decide)
    defaults = engines.check_param_values(engine, {})
    assert defaults == {"colours": 32, "style": "16-bit"}, defaults


def test_parametres_hors_bornes_et_mauvais_types_refuses(dirs):
    engine, _ = _import_with_params(dirs)
    with pytest.raises(engines.EngineError) as exc:
        engines.check_param_values(engine, {"colours": 100})
    assert "« Couleurs » doit être entre 4 et 64" in str(exc.value), str(exc.value)
    with pytest.raises(engines.EngineError) as exc:
        engines.check_param_values(engine, {"colours": "beaucoup"})
    assert "nombre" in str(exc.value), str(exc.value)
    with pytest.raises(engines.EngineError) as exc:
        engines.check_param_values(engine, {"colours": 16.5})
    assert "entier" in str(exc.value), str(exc.value)
    with pytest.raises(engines.EngineError) as exc:
        engines.check_param_values(engine, {"style": "neon"})
    assert "16-bit" in str(exc.value), str(exc.value)
    with pytest.raises(engines.EngineError) as exc:
        engines.check_param_values(engine, {"nombre_de_pattes": 4})
    assert "paramètre inconnu" in str(exc.value), str(exc.value)


def test_parametre_mal_fait_mis_de_cote_avec_avertissement(dirs):
    bad = [{"id": "colours", "label": {"fr": "Couleurs"}, "type": "int", "min": 4, "max": 64,
            "default": 999, "input": "value"}]
    engine, warnings = _import_with_params(dirs, params=bad)
    assert engine["params"] == [], engine["params"]
    assert any("paramètre ignoré" in w for w in warnings), warnings


def test_parametre_sans_noeud_signale(dirs):
    wf = params_wf()
    del wf["2"]
    engine, warnings = _import_with_params(dirs, wf=wf)
    assert any("px:param:colours" in w for w in warnings), warnings


def test_run_archetype_refuse_une_valeur_hors_bornes_avant_de_lancer(dirs):
    engine, _ = _import_with_params(dirs)
    r, _ = run_job("run_archetype", {"engine": engine["id"], "description": "un chevalier",
                                     "params": {"colours": 100}}, dirs)
    assert r["status"] == "error", r
    assert "entre 4 et 64" in r["message"], r["message"]


def test_engines_list_expose_archetype_et_parametres(dirs):
    engine, _ = _import_with_params(dirs)
    r, _ = run_job("engines_list", {}, dirs)
    assert r["status"] == "ok", r
    mine = next(e for e in r["engines"] if e["id"] == engine["id"])
    assert mine["archetype"] == "image", mine
    assert [p["id"] for p in mine["params"]] == ["colours", "style"], mine["params"]
    assert r["archetypes"] == ["image", "views", "animation", "creature", "retouch"], r


# ---------------------------------------------------------------- 5. flows par archetype
def test_flows_par_archetype_enregistres_et_refuses(dirs):
    anim, _, _, _, _ = engines.import_workflow(package(anim_wf(), slot="animation"), "Anim")
    engines.save_flows({"archetypes": {"image": "sd15_pixel", "animation": anim["id"], "views": None}})
    flows = engines.load_flows()
    assert flows["archetypes"]["image"] == "sd15_pixel", flows["archetypes"]
    assert flows["archetypes"]["animation"] == anim["id"], flows["archetypes"]
    assert engines.archetype_engine("image") == "sd15_pixel"
    assert engines.archetype_engine("views") is None
    assert engines.archetype_engine("creature") is None

    before = engines.load_flows()
    with pytest.raises(engines.EngineError) as exc:
        engines.save_flows({"archetypes": {"views": "sd15_pixel"}})      # une image pour les vues : non
    assert "archétype views" in str(exc.value), str(exc.value)
    with pytest.raises(engines.EngineError) as exc:
        engines.save_flows({"archetypes": {"image": anim["id"]}})        # une animation pour les images : non
    assert anim["id"] in str(exc.value), str(exc.value)
    with pytest.raises(engines.EngineError):
        engines.save_flows({"archetypes": {"bogus": "sd15_pixel"}})
    assert engines.load_flows() == before, "un flux refuse ne doit rien ecrire"


def test_flows_get_et_save_par_job(dirs):
    r, _ = run_job("flows_save", {"flows": {"archetypes": {"image": "sd15_pixel", "views": None,
                                                           "animation": "wan22_i2v_14b"}}}, dirs)
    assert r["status"] == "ok", r
    g, _ = run_job("flows_get", {}, dirs)
    assert g["status"] == "ok", g
    assert g["flows"]["archetypes"]["image"] == "sd15_pixel", g["flows"]
    assert g["archetypes"] == ["image", "views", "animation", "creature", "retouch"], g
    bad, _ = run_job("flows_save", {"flows": {"archetypes": {"creature": "sd15_pixel"}}}, dirs)
    assert bad["status"] == "error" and "sd15_pixel" in bad["message"], bad


def test_suppression_d_un_moteur_remet_son_archetype_par_defaut(dirs):
    anim, _, _, _, _ = engines.import_workflow(package(anim_wf(), slot="animation"), "A retirer")
    engines.save_flows({"archetypes": {"animation": anim["id"]}})
    assert engines.load_flows()["archetypes"]["animation"] == anim["id"]
    engines.remove_engine(anim["id"])
    assert engines.load_flows()["archetypes"]["animation"] == engines.DEFAULT_ANIMATE


# ---------------------------------------------------------------- 6. run_archetype : mode factice (sans ComfyUI)
def _write_user_engine(dirs, eid, archetype, wf):
    d = dirs["user"] / "engines"
    d.mkdir(parents=True, exist_ok=True)
    (d / ("%s.json" % eid)).write_text(json.dumps({
        "id": eid, "archetype": archetype, "label": {"en": eid, "fr": eid, "es": eid}, "workflow": wf}),
        encoding="utf-8")


def test_run_archetype_factice_creature_partials_et_miroir(dirs):
    _write_user_engine(dirs, "fake_idle", "creature", bare_creature_wf())
    r, lines = run_job("run_archetype", {"engine": "fake_idle", "description": "un slime", "seed": 1},
                       dirs, fake=True)
    assert r["status"] == "ok", r
    assert r["archetype"] == "creature", r
    clip = r["clips"][0]
    assert clip["clip"] == "idle" and clip["dirs"] == ["S", "E", "W"], clip
    assert clip["mirrored"] == ["W"], clip
    assert clip["frames"] == 4, clip
    parts = [l for l in lines if l.get("type") == "partial"]
    assert [p["label"] for p in parts] == ["idle S", "idle E", "idle W"], parts
    assert all(p["total"] == 3 for p in parts), parts
    out = px_paths.resolve_rel(r["out_dir"])
    assert (out / "idle" / "sprites" / "W" / "sprite_00.png").is_file(), out


def test_run_archetype_factice_animation(dirs):
    _write_user_engine(dirs, "fake_anim", "animation", anim_wf())
    png = solid((64, 64), (200, 30, 30))
    r, lines = run_job("run_archetype", {"engine": "fake_anim", "description": "il marche",
                                         "png_b64": png_b64(png), "frames": 4}, dirs, fake=True)
    assert r["status"] == "ok", r
    assert r["archetype"] == "animation", r
    assert r["clips"][0]["clip"] == "anim" and r["clips"][0]["dirs"] == ["S"], r["clips"]
    assert any(l.get("type") == "partial" for l in lines)


def test_run_archetype_sans_description_refuse(dirs):
    _write_user_engine(dirs, "fake_idle2", "creature", bare_creature_wf())
    r, _ = run_job("run_archetype", {"engine": "fake_idle2"}, dirs, fake=True)
    assert r["status"] == "error" and "description" in r["message"], r


def test_image_from_text_refuse_un_moteur_de_vues(dirs):
    """Un moteur views a un slot image (affichage) mais il ne tourne pas dans image_from_text."""
    _write_user_engine(dirs, "fake_views", "views", views_wf())
    r, _ = run_job("image_from_text", {"description": "un chevalier", "engine": "fake_views"}, dirs, fake=True)
    assert r["status"] == "error", r
    assert "run_archetype" in r["message"], r["message"]


def test_run_archetype_moteur_inconnu_refuse(dirs):
    r, _ = run_job("run_archetype", {"engine": "moteur_qui_nexiste_pas", "description": "x"}, dirs, fake=True)
    assert r["status"] == "error" and "moteur_qui_nexiste_pas" in r["message"], r


# ---------------------------------------------------------------- 7. run_archetype de bout en bout (ComfyUI CPU)
def e2e_graph():
    """Sans modele : une image de test -> deux batches de 4 frames (idle:S, idle:E) + un apercu."""
    return {
        "1": {"class_type": "LoadImage", "inputs": {"image": "test.png"}},
        "2": {"class_type": "ImageScale", "inputs": {"image": ["1", 0], "upscale_method": "nearest-exact",
                                                     "width": 64, "height": 64, "crop": "disabled"}},
        "3": {"class_type": "RepeatImageBatch", "inputs": {"image": ["2", 0], "amount": 4}},
        "4": {"class_type": "SaveImage", "inputs": {"images": ["3", 0], "filename_prefix": "idle_s"},
              "_meta": {"title": "px:out:idle:S"}},
        "5": {"class_type": "ImageScale", "inputs": {"image": ["1", 0], "upscale_method": "nearest-exact",
                                                     "width": 48, "height": 48, "crop": "disabled"}},
        "6": {"class_type": "RepeatImageBatch", "inputs": {"image": ["5", 0], "amount": 4}},
        "7": {"class_type": "SaveImage", "inputs": {"images": ["6", 0], "filename_prefix": "idle_e"},
              "_meta": {"title": "px:out:idle:E"}},
        "8": {"class_type": "LoadImage", "inputs": {"image": "test.png"}, "_meta": {"title": "px:guide"}},
        "9": {"class_type": "PrimitiveStringMultiline", "inputs": {"value": "x"}, "_meta": {"title": "px:prompt"}},
        "10": {"class_type": "PxPreview", "inputs": {"images": ["2", 0], "label": "apercu idle"},
               "_meta": {"title": "px:preview:idle"}},
    }


def test_run_archetype_de_bout_en_bout_sur_comfyui_cpu(comfy, dirs):
    _write_user_engine(dirs, "e2e_idle", "creature", e2e_graph())
    r, lines = run_job("run_archetype", {"engine": "e2e_idle", "description": "un slime",
                                         "body": "humanoid", "seed": 7},
                       dirs, extra_env={"PIXELIATE_COMFY_URL": comfy["url"]})
    assert r["status"] == "ok", r.get("message") or r
    assert r["archetype"] == "creature", r
    assert r["engine"] == "e2e_idle", r
    assert len(r["clips"]) == 1, r["clips"]
    clip = r["clips"][0]
    assert clip["clip"] == "idle", clip
    assert clip["dirs"] == ["S", "E", "W"], clip
    assert clip["mirrored"] == ["W"], clip
    assert clip["frames"] == 4, clip

    out = px_paths.resolve_rel(r["out_dir"])
    for d in ("S", "E", "W"):
        frames = sorted((out / "idle" / "sprites" / d).glob("sprite_*.png"))
        assert len(frames) == 4, (d, frames)
        im = Image.open(frames[0])
        assert im.size == (128, 128) and im.mode == "RGBA", im
    # W est le miroir exact de E, frame par frame (sur le disque)
    for i in range(4):
        e_img = Image.open(out / "idle" / "sprites" / "E" / ("sprite_%02d.png" % i)).convert("RGBA")
        w_img = Image.open(out / "idle" / "sprites" / "W" / ("sprite_%02d.png" % i)).convert("RGBA")
        assert w_img.tobytes() == e_img.transpose(Image.FLIP_LEFT_RIGHT).tobytes(), i
    # une palette pour tout le clip : au plus 32 couleurs (defaut) sur S et E ensemble
    couleurs = set()
    for d in ("S", "E"):
        for f in (out / "idle" / "sprites" / d).glob("sprite_*.png"):
            couleurs |= {c[:3] for c in Image.open(f).convert("RGBA").getdata() if c[3] > 0}
    assert len(couleurs) <= 32, len(couleurs)

    parts = [l for l in lines if l.get("type") == "partial"]
    labels = [p["label"] for p in parts]
    assert {"idle S", "idle E", "idle W"} <= set(labels), labels
    # l'apercu live (PxPreview) : libelle = son entree label (le paquet l'envoie) ou son titre px:preview
    assert any(lbl == "apercu idle" or lbl.startswith("px:preview") for lbl in labels), labels
    for p in parts:
        im = Image.open(io.BytesIO(base64.b64decode(p["png_b64"])))
        assert im.size[0] <= 256 and im.size[1] <= 256, im.size
