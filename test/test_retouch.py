"""Archetype « retouch » (2026-11-30) : l'inpainting, l'agrandissement et le retrait du fond des boutons IA.

  - sans ComfyUI : detection (paquet, fichier nu avec un titre px:mask), roles obligatoires, outil d'un
    paquet, moteur par outil (flows, refus d'un moteur d'un autre outil), mode factice pour chaque outil ;
  - sur un ComfyUI CPU de test (port 8189, fixture « comfy » de test_nodepack.py, aucun modele) :
    le paquet d'agrandissement (LoadImage -> ImageScaleBy nearest-exact -> SaveImage) donne un x2 pixel pour
    pixel, et le retrait du fond (PxKeyBackground du pack) rend transparent le coin. L'inpainting SD1.5 n'est
    PAS execute ici : il faut son checkpoint (GPU) ; on verifie seulement comment le masque est branche.
    Si ce ComfyUI ne demarre pas, ces tests-la sont ignores (pas d'echec).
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
import px_paths  # noqa: E402

# le ComfyUI de test (fixture « comfy ») : importee pour sa seule fixture, pas ses tests
from test_nodepack import comfy  # noqa: E402,F401

PY = sys.executable


# ---------------------------------------------------------------- outillage
@pytest.fixture
def dirs(tmp_path, monkeypatch):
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


def run_job(job, params, dirs, extra_env=None, fake=False):
    p = dirs["tmp"] / ("params_%s.json" % job)
    p.write_text(json.dumps(params), encoding="utf-8")
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    env.pop("PIXELIATE_FAKE_GPU_JOBS", None)
    env.update({"PIXELIATE_USER_DIR": str(dirs["user"]), "PIXELIATE_COMFY_MODELS": str(dirs["models"]),
                "PIXELIATE_JOBS_DIR": str(dirs["jobs"])})
    if fake:
        env["PIXELIATE_FAKE_GPU_JOBS"] = "1"
    if extra_env:
        env.update(extra_env)
    out = subprocess.run([PY, str(RUN), job, str(p)], capture_output=True, text=True,
                         encoding="utf-8", env=env, timeout=900)
    lines = [json.loads(line) for line in out.stdout.splitlines() if line.strip().startswith("{")]
    results = [line for line in lines if line.get("type") == "result"]
    assert results, out.stdout + out.stderr
    return results[-1], lines


def b64_of(img) -> str:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def picture_with_background() -> Image.Image:
    """16x16 : fond blanc opaque, un carre rouge 6x6 au centre (le coin est blanc)."""
    img = Image.new("RGBA", (16, 16), (255, 255, 255, 255))
    for x in range(5, 11):
        for y in range(5, 11):
            img.putpixel((x, y), (200, 30, 30, 255))
    return img


def mask_square(size, box) -> Image.Image:
    """Masque : blanc dans la boite (x0, y0, x1, y1), noir ailleurs."""
    m = Image.new("RGBA", size, (0, 0, 0, 255))
    for x in range(box[0], box[2]):
        for y in range(box[1], box[3]):
            m.putpixel((x, y), (255, 255, 255, 255))
    return m


# ---------------------------------------------------------------- 1. detection et roles
def test_les_trois_paquets_sont_des_retouches_avec_leur_outil():
    by_id = {e["id"]: e for e in engines.builtin_engines()}
    assert by_id["retouch_inpaint_sd15"]["archetype"] == "retouch"
    assert by_id["retouch_inpaint_sd15"]["tool"] == "inpaint"
    assert by_id["retouch_upscale_nearest"]["tool"] == "upscale"
    assert by_id["retouch_remove_bg"]["tool"] == "remove_background"
    for eid in ("retouch_inpaint_sd15", "retouch_upscale_nearest", "retouch_remove_bg"):
        assert by_id[eid]["roles"]["output"], by_id[eid]["roles"]
        assert by_id[eid]["roles"]["image"], by_id[eid]["roles"]
    assert by_id["retouch_inpaint_sd15"]["roles"]["mask"], "l'inpainting doit avoir son px:mask"
    assert by_id["retouch_upscale_nearest"]["roles"]["mask"] is None


def test_un_fichier_nu_avec_px_mask_devient_une_retouche():
    wf = {
        "1": {"class_type": "LoadImage", "inputs": {"image": "a.png"}, "_meta": {"title": "px:image"}},
        "2": {"class_type": "LoadImageMask", "inputs": {"image": "m.png", "channel": "red"},
              "_meta": {"title": "px:mask"}},
        "3": {"class_type": "SaveImage", "inputs": {"images": ["1", 0]}, "_meta": {"title": "px:out"}},
    }
    assert engines.guess_archetype(wf) == "retouch"
    assert engines.resolve_archetype(None, None, wf) == "retouch"


def test_un_fichier_nu_sans_masque_nest_pas_une_retouche(dirs):
    wf = {"1": {"class_type": "LoadImage", "inputs": {"image": "a.png"}, "_meta": {"title": "px:image"}},
          "2": {"class_type": "SaveImage", "inputs": {"images": ["1", 0]}, "_meta": {"title": "px:out"}}}
    assert engines.guess_archetype(wf) != "retouch"


def test_import_d_un_nu_avec_px_mask_devine_l_outil(dirs):
    """Pas de « tool » dans le fichier : un agrandissement (ImageScaleBy) est deviné upscale."""
    wf = {
        "1": {"class_type": "LoadImage", "inputs": {"image": "a.png"}, "_meta": {"title": "px:image"}},
        "2": {"class_type": "LoadImageMask", "inputs": {"image": "m.png", "channel": "red"},
              "_meta": {"title": "px:mask"}},
        "3": {"class_type": "ImageScaleBy", "inputs": {"image": ["1", 0], "scale_by": 2}},
        "4": {"class_type": "SaveImage", "inputs": {"images": ["3", 0]}, "_meta": {"title": "px:out"}},
    }
    text = json.dumps(wf)
    engine, slot, roles, missing, warnings = engines.import_workflow(text, "Mon agrandissement")
    assert engine["archetype"] == "retouch", engine["archetype"]
    assert engine["tool"] == "upscale", engine["tool"]
    assert missing == [], missing
    assert slot == "image", slot


def test_roles_obligatoires_de_la_retouche():
    assert engines.REQUIRED_ROLES["retouch"] == ("image", "output")
    assert engines.missing_roles({"image": None, "output": "3"}, archetype="retouch") == ["image"]
    assert engines.missing_roles({"image": "1", "output": None}, archetype="retouch") == ["output"]
    assert engines.missing_roles({"image": "1", "output": "3", "mask": None}, archetype="retouch") == []


def test_un_outil_inconnu_dans_le_paquet_est_refuse(dirs):
    pkg = {"pixeliate": {"standard": 2, "archetype": "retouch", "tool": "teleport", "name": {"en": "x"}},
           "workflow": {"1": {"class_type": "LoadImage", "inputs": {"image": "a.png"}, "_meta": {"title": "px:image"}},
                        "2": {"class_type": "SaveImage", "inputs": {"images": ["1", 0]}, "_meta": {"title": "px:out"}}}}
    with pytest.raises(engines.EngineError) as exc:
        engines.import_workflow(json.dumps(pkg), "Teleport")
    assert "teleport" in str(exc.value), str(exc.value)


def test_le_parametre_factor_de_lagrandissement_est_borne():
    eng = engines.get_engine("retouch_upscale_nearest")
    assert engines.check_param_values(eng, {"factor": 8})["factor"] == 8
    with pytest.raises(engines.EngineError):
        engines.check_param_values(eng, {"factor": 9})
    with pytest.raises(engines.EngineError):
        engines.check_param_values(eng, {"factor": 1})
    assert engines.check_param_values(eng, {})["factor"] == 2


# ---------------------------------------------------------------- 2. moteur par outil (flows)
def test_le_moteur_de_chaque_outil_par_defaut_et_choisi(dirs):
    assert engines.retouch_engine("inpaint") == "retouch_inpaint_sd15"
    assert engines.retouch_engine("upscale") == "retouch_upscale_nearest"
    assert engines.retouch_engine("remove_background") == "retouch_remove_bg"
    flows = engines.save_flows({"archetypes": {"image": "krea2_q2", "views": None, "animation": "wan22_i2v_14b",
                                               "creature": None},
                                "retouch": {"upscale": "retouch_upscale_nearest", "inpaint": None,
                                            "remove_background": "retouch_remove_bg"}})
    assert flows["retouch"]["inpaint"] == "retouch_inpaint_sd15", flows["retouch"]
    assert engines.load_flows()["retouch"]["remove_background"] == "retouch_remove_bg"


def test_un_moteur_d_un_autre_outil_est_refuse_et_rien_nest_ecrit(dirs):
    engines.save_flows({"retouch": {"upscale": "retouch_upscale_nearest"}})
    before = engines.load_flows()
    with pytest.raises(engines.EngineError) as exc:
        engines.save_flows({"retouch": {"upscale": "retouch_remove_bg"}})
    assert "retouch_remove_bg" in str(exc.value), str(exc.value)
    with pytest.raises(engines.EngineError):
        engines.save_flows({"retouch": {"upscale": "krea2_q2"}})          # une image, pas une retouche
    with pytest.raises(engines.EngineError):
        engines.save_flows({"retouch": {"zoom": "retouch_upscale_nearest"}})
    assert engines.load_flows() == before, "un choix refuse ne doit rien ecrire"


def test_supprimer_un_moteur_remet_le_defaut_de_son_outil(dirs):
    anim_text = json.dumps({
        "pixeliate": {"standard": 2, "archetype": "retouch", "tool": "upscale", "name": {"en": "mine"}},
        "workflow": {"1": {"class_type": "LoadImage", "inputs": {"image": "a.png"}, "_meta": {"title": "px:image"}},
                     "2": {"class_type": "ImageScaleBy", "inputs": {"image": ["1", 0], "scale_by": 2},
                           "_meta": {"title": "px:param:factor"}},
                     "3": {"class_type": "SaveImage", "inputs": {"images": ["2", 0]}, "_meta": {"title": "px:out"}}}})
    mine, _, _, _, _ = engines.import_workflow(anim_text, "Mon agrandissement")
    engines.save_flows({"retouch": {"upscale": mine["id"]}})
    assert engines.retouch_engine("upscale") == mine["id"]
    engines.remove_engine(mine["id"])
    assert engines.retouch_engine("upscale") == "retouch_upscale_nearest"


def test_flows_get_expose_la_retouche_et_les_archetypes(dirs):
    r, _ = run_job("flows_get", {}, dirs)
    assert r["status"] == "ok", r
    assert r["archetypes"] == ["image", "views", "animation", "creature", "retouch"], r["archetypes"]
    assert r["flows"]["retouch"]["upscale"] == "retouch_upscale_nearest", r["flows"]


def test_engines_list_donne_l_outil_de_chaque_moteur(dirs):
    r, _ = run_job("engines_list", {}, dirs)
    assert r["status"] == "ok", r
    tools = {e["id"]: e.get("tool") for e in r["engines"]}
    assert tools["retouch_remove_bg"] == "remove_background", tools
    assert tools["krea2_q2"] is None, tools


# ---------------------------------------------------------------- 3. run_archetype : mode factice, un outil par essai
def test_factice_inpainting_repeint_la_zone_seulement(dirs):
    pic = picture_with_background()
    mask = mask_square(pic.size, (2, 2, 6, 6))
    r, lines = run_job("run_archetype", {"engine": "retouch_inpaint_sd15", "png_b64": b64_of(pic),
                                         "mask_b64": b64_of(mask), "description": "une tache"},
                       dirs, fake=True)
    assert r["status"] == "ok", r.get("message") or r
    assert r["archetype"] == "retouch" and r["tool"] == "inpaint", r
    assert r["clips"][0]["clip"] == "retouch" and r["clips"][0]["dirs"] == ["S"], r["clips"]
    assert r["width"] == 16 and r["height"] == 16, r
    out = Image.open(io.BytesIO(base64.b64decode(r["png_b64"]))).convert("RGBA")
    assert out.getpixel((3, 3))[:3] == (200, 40, 40), out.getpixel((3, 3))      # dans le masque
    assert out.getpixel((12, 12))[:3] == (255, 255, 255), out.getpixel((12, 12))  # hors du masque : intact
    assert px_paths.resolve_rel(r["out_dir"]).joinpath("retouch", "sprites", "S", "sprite_00.png").is_file()


def test_inpainting_sans_masque_est_refuse(dirs):
    r, _ = run_job("run_archetype", {"engine": "retouch_inpaint_sd15", "png_b64": b64_of(picture_with_background())},
                   dirs, fake=True)
    assert r["status"] == "error" and "masque" in r["message"], r


def test_inpainting_avec_un_masque_vide_est_refuse(dirs):
    pic = picture_with_background()
    empty = Image.new("RGBA", pic.size, (0, 0, 0, 255))
    r, _ = run_job("run_archetype", {"engine": "retouch_inpaint_sd15", "png_b64": b64_of(pic),
                                     "mask_b64": b64_of(empty)}, dirs, fake=True)
    assert r["status"] == "error" and "vide" in r["message"], r


def test_factice_agrandissement_x3_garde_la_transparence(dirs):
    pic = Image.new("RGBA", (8, 6), (30, 120, 60, 255))
    pic.putpixel((0, 0), (0, 0, 0, 0))                    # un coin transparent
    r, _ = run_job("run_archetype", {"engine": "retouch_upscale_nearest", "png_b64": b64_of(pic),
                                     "params": {"factor": 3}}, dirs, fake=True)
    assert r["status"] == "ok", r.get("message") or r
    assert (r["width"], r["height"]) == (24, 18), r
    out = Image.open(io.BytesIO(base64.b64decode(r["png_b64"]))).convert("RGBA")
    assert out.getpixel((1, 1))[3] == 0, "le coin transparent reste transparent (x3, pixel pour pixel)"
    assert out.getpixel((5, 5))[:3] == (30, 120, 60), out.getpixel((5, 5))


def test_factice_retrait_du_fond_rend_le_coin_transparent(dirs):
    r, _ = run_job("run_archetype", {"engine": "retouch_remove_bg", "png_b64": b64_of(picture_with_background())},
                   dirs, fake=True)
    assert r["status"] == "ok", r.get("message") or r
    assert (r["width"], r["height"]) == (16, 16), r
    out = Image.open(io.BytesIO(base64.b64decode(r["png_b64"]))).convert("RGBA")
    assert out.getpixel((0, 0))[3] == 0, "le fond blanc (le coin) devient transparent"
    assert out.getpixel((7, 7))[3] == 255, "le carre rouge reste opaque"


def test_une_retouche_sans_image_est_refusee(dirs):
    r, _ = run_job("run_archetype", {"engine": "retouch_upscale_nearest"}, dirs, fake=True)
    assert r["status"] == "error" and "png_b64" in r["message"], r


def test_un_moteur_sans_outil_ne_sert_pas_de_retouche(dirs):
    r, _ = run_job("run_archetype", {"engine": "krea2_q2", "png_b64": b64_of(picture_with_background())},
                   dirs, fake=True)
    assert r["status"] == "error", r


# ---------------------------------------------------------------- 4. le graphe : le masque est branche
def test_le_masque_va_dans_le_noeud_px_mask(dirs):
    eng = engines.get_engine("retouch_inpaint_sd15")
    wf = json.loads(json.dumps(eng["workflow"]))
    engines.patch_roles(wf, eng["roles"], mask_name="masque_test.png", start_name="image_test.png")
    assert wf["3"]["inputs"]["image"] == "masque_test.png", wf["3"]
    assert wf["2"]["inputs"]["image"] == "image_test.png", wf["2"]


# ---------------------------------------------------------------- 5. sur un ComfyUI CPU (port 8189)
def _comfy_env(comfy):
    return {"PIXELIATE_COMFY_URL": comfy["url"]}


def test_agrandissement_x2_pixel_pour_pixel_sur_comfyui_cpu(comfy, dirs):
    """Le paquet d'agrandissement, reel : LoadImage -> ImageScaleBy nearest-exact -> SaveImage (CPU, sans modele)."""
    pic = Image.new("RGBA", (16, 12), (255, 255, 255, 255))
    palette = [(200, 30, 30, 255), (30, 90, 200, 255), (20, 20, 20, 255)]
    for x in range(16):
        for y in range(12):
            pic.putpixel((x, y), palette[(x // 3 + y // 2) % 3])
    pic.putpixel((0, 0), (0, 0, 0, 0))                    # un pixel transparent : la transparence suit le x2
    r, _ = run_job("run_archetype", {"engine": "retouch_upscale_nearest", "png_b64": b64_of(pic),
                                     "params": {"factor": 2}}, dirs, extra_env=_comfy_env(comfy))
    assert r["status"] == "ok", r.get("message") or r
    assert (r["width"], r["height"]) == (32, 24), r
    out = Image.open(io.BytesIO(base64.b64decode(r["png_b64"]))).convert("RGBA")
    for x in range(32):
        for y in range(24):
            src = pic.getpixel((x // 2, y // 2))
            got = out.getpixel((x, y))
            assert got[3] == src[3], (x, y, got, src)
            if src[3]:
                assert got[:3] == src[:3], (x, y, got, src)


def test_retrait_du_fond_sur_comfyui_cpu_avec_le_pack(comfy, dirs):
    """Le paquet du fond : LoadImage -> PxKeyBackground (pack comfyui-pixeliate) -> SaveImage, sur CPU."""
    r, _ = run_job("run_archetype", {"engine": "retouch_remove_bg", "png_b64": b64_of(picture_with_background())},
                   dirs, extra_env=_comfy_env(comfy))
    assert r["status"] == "ok", r.get("message") or r
    assert (r["width"], r["height"]) == (16, 16), r
    out = Image.open(io.BytesIO(base64.b64decode(r["png_b64"]))).convert("RGBA")
    assert out.getpixel((0, 0))[3] == 0, "le coin blanc est retire"
    assert out.getpixel((7, 7))[:3] == (200, 30, 30) and out.getpixel((7, 7))[3] == 255, out.getpixel((7, 7))


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
