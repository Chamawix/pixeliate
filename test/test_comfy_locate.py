"""comfy_locate.comfy_paths() : ou est ComfyUI (GPU-free, sans ComfyUI reel : des dossiers temporaires).

Ordre : PIXELIATE_COMFY_ROOT (seule source si elle est donnee) > le dossier enregistre (settings.json)
> la detection > None. Un dossier mal forme donne une erreur en francais (set_root).
"""
import json
import sys
from pathlib import Path

import pytest

import comfy_locate  # noqa: E402  (conftest a mis JOBS_DIR dans sys.path)
import engines  # noqa: E402


def make_comfy(base: Path, name: str, embedded_python: bool = False) -> Path:
    """Un ComfyUI « portable » : <base>/<name>/ComfyUI/main.py (+ python_embeded si demande)."""
    root = base / name
    (root / "ComfyUI" / "models").mkdir(parents=True, exist_ok=True)
    (root / "ComfyUI" / "custom_nodes").mkdir(parents=True, exist_ok=True)
    (root / "ComfyUI" / "main.py").write_text("# fake ComfyUI\n", encoding="utf-8")
    if embedded_python:
        (root / "python_embeded").mkdir(parents=True, exist_ok=True)
        (root / "python_embeded" / "python.exe").write_bytes(b"fake")
    return root


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    """Pas d'env, un dossier utilisateur temporaire (settings.json) : rien du vrai ComfyUI."""
    monkeypatch.delenv("PIXELIATE_COMFY_ROOT", raising=False)
    monkeypatch.delenv("PIXELIATE_COMFY_MODELS", raising=False)
    monkeypatch.setenv("PIXELIATE_USER_DIR", str(tmp_path / "user"))
    return tmp_path


def test_env_gagne_sur_le_dossier_enregistre(isolated, monkeypatch):
    env_root = make_comfy(isolated, "from_env")
    saved_root = make_comfy(isolated, "saved")
    comfy_locate._write_settings({"comfy_root": str(saved_root)})
    monkeypatch.setenv("PIXELIATE_COMFY_ROOT", str(env_root))
    found = comfy_locate.comfy_paths(search=lambda: [])
    assert found is not None
    assert Path(found["root"]) == env_root


def test_env_seule_source_meme_si_elle_est_fausse(isolated, monkeypatch):
    """Une variable donnee ne retombe pas sur le dossier enregistre ni sur la detection."""
    saved_root = make_comfy(isolated, "saved")
    auto_root = make_comfy(isolated, "auto")
    comfy_locate._write_settings({"comfy_root": str(saved_root)})
    monkeypatch.setenv("PIXELIATE_COMFY_ROOT", str(isolated / "nexiste_pas"))
    assert comfy_locate.comfy_paths(search=lambda: [auto_root]) is None


def test_dossier_enregistre_gagne_sur_la_detection(isolated):
    saved_root = make_comfy(isolated, "saved")
    auto_root = make_comfy(isolated, "auto")
    comfy_locate._write_settings({"comfy_root": str(saved_root)})
    found = comfy_locate.comfy_paths(search=lambda: [auto_root])
    assert Path(found["root"]) == saved_root


def test_dossier_enregistre_invalide_retombe_sur_la_detection(isolated):
    auto_root = make_comfy(isolated, "auto")
    comfy_locate._write_settings({"comfy_root": str(isolated / "vieux_dossier_supprime")})
    found = comfy_locate.comfy_paths(search=lambda: [auto_root])
    assert Path(found["root"]) == auto_root


def test_la_detection_saute_les_dossiers_qui_ne_sont_pas_comfyui(isolated, monkeypatch):
    monkeypatch.setattr(comfy_locate, "is_windows", lambda: True)    # the portable layout is Windows-only
    not_comfy = isolated / "ComfyUI_notes"
    not_comfy.mkdir()
    real = make_comfy(isolated, "ComfyUI_windows_portable", embedded_python=True)
    found = comfy_locate.comfy_paths(search=lambda: [not_comfy, real])
    assert Path(found["root"]) == real
    assert found["python"] and found["python"].endswith("python.exe")


def test_rien_trouve_donne_none(isolated):
    assert comfy_locate.comfy_paths(search=lambda: []) is None


def test_layout_des_chemins(isolated):
    root = make_comfy(isolated, "portable")
    found = comfy_locate.layout(root)
    assert found["main_py"] == str(root / "ComfyUI" / "main.py")
    assert found["models"] == str(root / "ComfyUI" / "models")
    assert found["custom_nodes"] == str(root / "ComfyUI" / "custom_nodes")
    assert found["python"] is None                    # pas de python_embeded : None, jamais une erreur
    assert comfy_locate.layout(isolated / "rien") is None


def test_set_root_mauvais_dossier_donne_lerreur_en_francais(isolated):
    found, error = comfy_locate.set_root(str(isolated / "Documents"))
    assert found is None
    assert "ComfyUI/main.py" in error and error.startswith("Ce dossier n'est pas un dossier ComfyUI")
    assert comfy_locate.read_settings().get("comfy_root") is None      # rien d'enregistre


def test_set_root_vide_demande_un_dossier(isolated):
    found, error = comfy_locate.set_root("   ")
    assert found is None and "Indique le dossier" in error


def test_set_root_enregistre_le_dossier_portable(isolated):
    root = make_comfy(isolated, "portable")
    found, error = comfy_locate.set_root(str(root))
    assert error == "" and Path(found["root"]) == root
    assert Path(comfy_locate.read_settings()["comfy_root"]) == root
    # ensuite, sans variable, le resolveur le trouve tout seul (le dossier enregistre)
    assert Path(comfy_locate.comfy_paths(search=lambda: [])["root"]) == root


def test_set_root_accepte_le_dossier_comfyui_lui_meme(isolated):
    root = make_comfy(isolated, "portable")
    found, error = comfy_locate.set_root(str(root / "ComfyUI"))
    assert error == "" and Path(found["root"]) == root


def test_set_root_garde_les_autres_reglages(isolated):
    root = make_comfy(isolated, "portable")
    comfy_locate._write_settings({"other": 42})
    comfy_locate.set_root(str(root))
    data = comfy_locate.read_settings()
    assert data["other"] == 42 and data["comfy_root"] == str(root)


def test_models_de_comfy_viennent_du_resolveur(isolated, monkeypatch):
    root = make_comfy(isolated, "portable")
    monkeypatch.setattr(comfy_locate, "auto_candidates", lambda: [root])
    assert engines.comfy_models_dir() == root / "ComfyUI" / "models"
    # sans ComfyUI : les modeles sont manquants (None), jamais une erreur
    monkeypatch.setattr(comfy_locate, "auto_candidates", lambda: [])
    assert engines.comfy_models_dir() is None
    assert engines._model_present({"file": "x.safetensors", "folder": "loras"}) is False


def test_capabilities_sans_arbre_ni_comfy(isolated, monkeypatch):
    """capabilities (job) : research false, comfy null quand rien n'existe (chemins donnes inexistants)."""
    monkeypatch.setenv("PIXELIATE_RESEARCH_DIR", str(isolated / "pas_de_recherche"))
    monkeypatch.setenv("PIXELIATE_COMFY_ROOT", str(isolated / "pas_de_comfy"))
    import gen_jobs
    import px_paths

    class Job:
        def __init__(self):
            self.out = None

        def result(self, **fields):
            self.out = fields

    job = Job()
    gen_jobs.job_capabilities(job, {})
    assert job.out["research"] is False and job.out["research_dir"] is None
    assert job.out["comfy"] is None
    assert job.out["gallery"] >= 1
    assert px_paths.research_dir() is None


# ---------------------------------------------------------------- Linux et macOS (2026-12-01)
# On simule un systeme Unix : is_windows() est remplace. Rien n'est lance, tout est dans tmp_path.

def make_unix(base: Path, name: str, python_dir: str | None) -> Path:
    """Un ComfyUI Unix : <base>/<name>/ComfyUI/main.py et, si python_dir, <base>/<name>/<python_dir>/bin/python."""
    root = base / name
    (root / "ComfyUI" / "models").mkdir(parents=True, exist_ok=True)
    (root / "ComfyUI" / "custom_nodes").mkdir(parents=True, exist_ok=True)
    (root / "ComfyUI" / "main.py").write_text("# fake ComfyUI\n", encoding="utf-8")
    if python_dir:
        (root / python_dir / "bin").mkdir(parents=True, exist_ok=True)
        (root / python_dir / "bin" / "python").write_bytes(b"fake")
    return root


@pytest.fixture
def unix(isolated, monkeypatch):
    monkeypatch.setattr(comfy_locate, "is_windows", lambda: False)
    return isolated


def test_unix_venv_a_cote_du_dossier_comfyui(unix):
    """Le layout « ComfyUI Desktop » : <base>/.venv/bin/python a cote de ComfyUI/."""
    root = make_unix(unix, "Documents_ComfyUI", ".venv")
    found = comfy_locate.comfy_paths(search=lambda: [root])
    assert Path(found["root"]) == root
    assert Path(found["python"]) == root / ".venv" / "bin" / "python"
    assert found["main_py"] == str(root / "ComfyUI" / "main.py")


def test_unix_venv_sans_point_et_premier_gagne(unix):
    root = make_unix(unix, "both", "venv")
    (root / ".venv" / "bin").mkdir(parents=True)
    (root / ".venv" / "bin" / "python").write_bytes(b"fake")
    assert Path(comfy_locate.layout(root)["python"]) == root / "venv" / "bin" / "python"


def test_unix_git_clone_avec_son_venv(unix):
    """Un git clone : <clone>/main.py et <clone>/venv/bin/python. Le clone s'appelle ComfyUI."""
    clone = unix / "ComfyUI"
    (clone / "venv" / "bin").mkdir(parents=True)
    (clone / "venv" / "bin" / "python").write_bytes(b"fake")
    (clone / "main.py").write_text("# clone\n", encoding="utf-8")
    (clone / "models").mkdir()
    (clone / "custom_nodes").mkdir()
    found = comfy_locate.comfy_paths(search=lambda: [clone])
    assert found is not None
    assert Path(found["root"]) == unix
    assert Path(found["python"]) == clone / "venv" / "bin" / "python"
    assert found["custom_nodes"] == str(clone / "custom_nodes")


def test_unix_venv_un_niveau_au_dessus(unix):
    """Le venv du dossier parent (base/venv) pour un ComfyUI/ range dedans."""
    root = make_unix(unix, "parent_venv", "venv")
    found = comfy_locate.layout(root)
    assert Path(found["python"]) == root / "venv" / "bin" / "python"


def test_unix_sans_python_donne_none_sans_erreur(unix):
    root = make_unix(unix, "nopython", None)
    found = comfy_locate.layout(root)
    assert found is not None and found["python"] is None


def test_unix_candidats_de_detection(unix, monkeypatch):
    home = unix / "home"
    home.mkdir()
    monkeypatch.setattr(comfy_locate.Path, "home", staticmethod(lambda: home))
    cands = comfy_locate.auto_candidates()
    for expected in (home / "ComfyUI", home / "comfy" / "ComfyUI", home / "Documents" / "ComfyUI",
                     Path("/opt") / "ComfyUI"):
        assert expected in cands
    assert Path("C:/") / "ComfyUI_windows_portable" not in cands       # pas de lecteurs Windows sous Unix
    assert Path("D:/") / "ComfyUI_windows_portable" not in cands


def test_unix_enregistre_le_dossier_documents(unix):
    root = make_unix(unix, "Documents", ".venv")   # <unix>/Documents/ComfyUI/ComfyUI/main.py + .venv
    found, error = comfy_locate.set_root(str(root))
    assert error == "" and Path(found["python"]) == root / ".venv" / "bin" / "python"
    assert Path(comfy_locate.comfy_paths(search=lambda: [])["root"]) == root


def test_windows_layout_inchange_et_pas_de_venv(isolated, monkeypatch):
    """Sous Windows seul python_embeded compte, et la detection ne regarde pas /opt."""
    monkeypatch.setattr(comfy_locate, "is_windows", lambda: True)
    root = make_comfy(isolated, "portable")
    assert comfy_locate.python_candidates(root, root / "ComfyUI") == [root / "python_embeded" / "python.exe"]
    (root / "venv" / "bin").mkdir(parents=True)
    (root / "venv" / "bin" / "python").write_bytes(b"fake")
    assert comfy_locate.layout(root)["python"] is None        # le venv Unix n'est pas un python Windows
    monkeypatch.setattr(comfy_locate.Path, "home", staticmethod(lambda: isolated))
    assert Path("/opt") / "ComfyUI" not in comfy_locate.auto_candidates()
