"""Ou est ComfyUI (2026-11-30, Linux/macOS 2026-12-01). Un seul resolveur : comfy_paths().

Ordre :
  1. PIXELIATE_COMFY_ROOT : le dossier qui contient ComfyUI/ et python_embeded/ (layout portable).
     Si la variable est donnee, elle est la seule source (valide ou non).
  2. le dossier enregistre par l'utilisateur : <user dir>/settings.json, cle « comfy_root ».
  3. la detection automatique :
       Windows : ~/ComfyUI, ~/ComfyUI_windows_portable, C:/ D:/ E:/ ComfyUI*, et les dossiers ComfyUI* a cote de pixeliate/.
       Linux / macOS : ~/ComfyUI, ~/comfy/ComfyUI, ~/Documents/ComfyUI (l'app ComfyUI Desktop), /opt/ComfyUI,
                       et les dossiers ComfyUI* a cote de pixeliate/.
  4. rien : None (Pixeliate reste utilisable avec les moteurs qui ne demandent pas ComfyUI).

Le python de ComfyUI, selon le systeme (le premier qui existe) :
  Windows : <root>/python_embeded/python.exe (layout portable).
  Linux / macOS : <root>/venv/bin/python, <root>/.venv/bin/python (a cote de ComfyUI/),
                  ou ComfyUI/venv/bin/python, ComfyUI/.venv/bin/python (git clone avec son venv).

comfy_paths() -> {root, python, main_py, models, custom_nodes} (chaines) ou None.
  python est None si aucun python de ComfyUI n'est la (ComfyUI ne pourra pas etre lance d'ici).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import px_paths

ENV = "PIXELIATE_COMFY_ROOT"
SETTING = "comfy_root"
FOLDER_PREFIX = "ComfyUI"


def is_windows() -> bool:
    """Le systeme de la machine (les tests le remplacent pour simuler Linux ou macOS)."""
    return os.name == "nt"


def settings_path() -> Path:
    return px_paths.user_dir() / "settings.json"


def read_settings() -> dict:
    """Les reglages de l'utilisateur (un fichier absent ou casse = vide : jamais une erreur)."""
    try:
        data = json.loads(settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_settings(data: dict) -> None:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def python_candidates(base: Path, comfy: Path) -> list:
    """Les interpreteurs possibles de ComfyUI, dans l'ordre (le premier qui existe gagne)."""
    if is_windows():
        return [base / "python_embeded" / "python.exe"]
    return [base / "venv" / "bin" / "python", base / ".venv" / "bin" / "python",
            comfy / "venv" / "bin" / "python", comfy / ".venv" / "bin" / "python"]


def layout(root) -> dict | None:
    """Le layout a partir du dossier qui contient ComfyUI/ ; None si ce n'en est pas un."""
    root = Path(root)
    comfy = root / "ComfyUI"
    if not (comfy / "main.py").is_file():
        return None
    py = next((cand for cand in python_candidates(root, comfy) if cand.is_file()), None)
    return {
        "root": str(root),
        "python": str(py) if py is not None else None,
        "main_py": str(comfy / "main.py"),
        "models": str(comfy / "models"),
        "custom_nodes": str(comfy / "custom_nodes"),
    }


def _as_root(folder) -> dict | None:
    """Accepte le dossier qui contient ComfyUI/ (portable, Desktop) OU le dossier ComfyUI lui-meme (git clone)."""
    folder = Path(os.path.expandvars(os.path.expanduser(str(folder))))
    found = layout(folder)
    if found is None and folder.name == FOLDER_PREFIX and (folder / "main.py").is_file():
        found = layout(folder.parent)
    return found


def auto_candidates() -> list[Path]:
    """Les dossiers ou chercher ComfyUI (sans verifier : c'est _as_root qui decide)."""
    cands: list[Path] = []
    home = Path.home()
    if is_windows():
        cands += [home / FOLDER_PREFIX, home / (FOLDER_PREFIX + "_windows_portable")]
        for letter in ("C", "D", "E"):
            drive = Path(letter + ":/")
            try:
                cands += sorted(drive.glob(FOLDER_PREFIX + "*"))
                cands.append(drive / (FOLDER_PREFIX + "_windows_portable"))
            except OSError:
                continue
    else:
        cands += [home / FOLDER_PREFIX, home / "comfy" / FOLDER_PREFIX,
                  home / "Documents" / FOLDER_PREFIX, Path("/opt") / FOLDER_PREFIX]
    try:
        here = px_paths.pixeliate_root().parent
        cands += sorted(here.glob(FOLDER_PREFIX + "*"))
    except OSError:
        pass
    return cands


def comfy_paths(search=None) -> dict | None:
    """Le ComfyUI a utiliser, ou None. `search` remplace la detection automatique (les tests s'en servent)."""
    env = (os.environ.get(ENV) or "").strip()
    if env:
        return _as_root(env)                       # l'env gagne : pas de repli
    saved = read_settings().get(SETTING)
    if isinstance(saved, str) and saved.strip():
        found = _as_root(saved.strip())
        if found is not None:
            return found
    for cand in (search() if search is not None else auto_candidates()):
        found = _as_root(cand)
        if found is not None:
            return found
    return None


def set_root(path) -> tuple[dict | None, str]:
    """Valide un dossier, l'enregistre dans settings.json -> (chemins, erreur en francais ou '')."""
    text = str(path or "").strip()
    if not text:
        return None, "Indique le dossier de ComfyUI (celui qui contient ComfyUI/main.py)."
    found = _as_root(text)
    if found is None:
        return None, ("Ce dossier n'est pas un dossier ComfyUI : il faut celui qui contient "
                      "ComfyUI/main.py (ou le dossier ComfyUI lui-même).")
    data = read_settings()
    data[SETTING] = found["root"]
    _write_settings(data)
    return found, ""
