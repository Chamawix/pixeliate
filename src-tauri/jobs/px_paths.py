"""Ou sont les choses de Pixeliate (autonome, 2026-11-30). Stdlib seulement.

  pixeliate_root()   le dossier pixeliate/ (trouve depuis __file__, ou PIXELIATE_ROOT) : tout ce que l'app livre
                     (assets/, jobs/, workflows/, comfyui-pixeliate/, community-workflows/...).
  research_dir()     l'arbre de recherche (experiments/, pixelrig/...) : OPTIONNEL.
                     PIXELIATE_RESEARCH_DIR si elle est donnee (un chemin qui n'existe pas = pas d'arbre),
                     sinon le dossier parent de pixeliate/ s'il contient experiments/pixel_readability.
                     None quand il n'y en a pas.
  user_dir()         PIXELIATE_USER_DIR, sinon %APPDATA%/Pixeliate (moteurs importes, flows.json, settings.json).
  jobs_out_dir()     ou vont les sorties des jobs : PIXELIATE_JOBS_DIR, sinon l'arbre de recherche (comme avant),
                     sinon user_dir()/jobs.
  rel() / resolve_rel()  les chemins affiches et relus : relatifs a pixeliate/ ou a l'arbre de recherche,
                     absolus sinon. Jamais de parents[N].
"""
from __future__ import annotations

import os
from pathlib import Path

HERE = Path(__file__).resolve().parent          # pixeliate/src-tauri/jobs

# Le message de la chaine integree sans arbre de recherche (en francais, mot pour mot).
CHAIN_NEEDS_RESEARCH = ("Cette chaîne intégrée a besoin de l'arbre de recherche Pixeliate "
                        "(variable PIXELIATE_RESEARCH_DIR). Utilise un workflow ComfyUI de la galerie "
                        "ou de Mes créations.")


class ResearchMissing(RuntimeError):
    """Une chaine integree a besoin de l'arbre de recherche : le message (francais) va dans le resultat du job."""


def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def pixeliate_root() -> Path:
    env = _env("PIXELIATE_ROOT")
    return Path(env) if env else HERE.parents[1]


def research_dir() -> Path | None:
    env = _env("PIXELIATE_RESEARCH_DIR")
    cand = Path(env) if env else pixeliate_root().parent
    return cand if (cand / "experiments" / "pixel_readability").is_dir() else None


def need_research() -> Path:
    """L'arbre de recherche, ou ResearchMissing (message francais) s'il n'est pas la."""
    base = research_dir()
    if base is None:
        raise ResearchMissing(CHAIN_NEEDS_RESEARCH)
    return base


def user_dir() -> Path:
    env = _env("PIXELIATE_USER_DIR")
    if env:
        return Path(env)
    appdata = _env("APPDATA")
    if appdata:
        return Path(appdata) / "Pixeliate"
    # Linux and macOS: the same folder as the app (lib.rs app_data_root), never inside the install folder
    import sys
    try:
        home = Path.home()
    except (RuntimeError, KeyError):
        return HERE / "_user"
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "Pixeliate"
    if not sys.platform.startswith("win"):
        xdg = _env("XDG_DATA_HOME")
        return (Path(xdg) if xdg else home / ".local" / "share") / "Pixeliate"
    return HERE / "_user"


def setting(key: str):
    """A value from <user dir>/settings.json (None when the file or the key is missing)."""
    import json
    try:
        data = json.loads((user_dir() / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data.get(key) if isinstance(data, dict) else None


def idol_python() -> Path | None:
    """The Python of the research tree's Idol environment (3D chains only): IDOL_PY, else settings.json
    key idol_python, else None."""
    raw = _env("IDOL_PY") or str(setting("idol_python") or "").strip()
    return Path(raw) if raw else None


def need_idol_python() -> Path:
    py = idol_python()
    if py is None or not py.is_file():
        raise ResearchMissing("Python de l'environnement Idol introuvable : donne son chemin dans la variable "
                              "IDOL_PY ou dans le reglage idol_python de settings.json.")
    return py


def jobs_out_dir() -> Path:
    env = _env("PIXELIATE_JOBS_DIR")
    if env:
        return Path(env)
    base = research_dir()
    if base is not None:
        return base / "experiments" / "pixel_readability" / "out" / "pixeliate_jobs"
    return user_dir() / "jobs"


def guides_dir() -> Path:
    """Les guides du corps fournis avec l'app (assets/guides/<corps>/guide_S_*.png)."""
    return pixeliate_root() / "assets" / "guides"


def _bases() -> list[Path]:
    out = [pixeliate_root()]
    base = research_dir()
    if base is not None:
        out.append(base)
    return out


def rel(path) -> str:
    """Le chemin affiche : relatif a pixeliate/ ou a l'arbre de recherche, sinon absolu (posix)."""
    p = Path(path).resolve()
    for base in _bases():
        try:
            return p.relative_to(base.resolve()).as_posix()
        except ValueError:
            continue
    return p.as_posix()


def resolve_rel(path) -> Path:
    """Le chemin relu : absolu tel quel, sinon relatif a pixeliate/, a l'arbre de recherche ou au cwd."""
    p = Path(path)
    if p.is_absolute():
        return p
    roots = _bases()
    for base in roots + [Path.cwd()]:
        if (base / p).exists():
            return base / p
    return roots[0] / p
