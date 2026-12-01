"""Assets des creatures : guide (ombre), liste des sorties, lecture des sprites.

Reperes (autonome, 2026-11-30) :
  guide     : assets/guides/<corps>/guide_S_grey_512.png (fourni avec l'app), sinon l'arbre de recherche
              experiments/pixel_readability/out/mannequins/<corps>/ s'il est la
  sprites   : <dossier>/<V>/sprite_XX.png avec V dans S SE E NE N NW W SW
  jobs      : px_paths.jobs_out_dir()/<job>/<clip>/sprites (sorties des jobs)
  connues   : les sorties de l'arbre de recherche (seulement s'il est la)
"""
from __future__ import annotations

import base64
import json
import re
import struct
from pathlib import Path

import px_paths

DIRECTIONS = ("S", "SE", "E", "NE", "N", "NW", "W", "SW")

# Especes -> corps. Le reste suit la regle "dossier du nom du base".
SPECIAL_BODY = {
    "rat": "rat_base",
    "chenille": "caterpillar_base",
    "ver": "caterpillar_base",
    "humain": "human_normal",
}
BODY_LABEL = {
    "blob_base": "bouboule generique",
    "rat_base": "rat generique",
    "caterpillar_base": "chenille generique",
    "human_normal": "humain normal",
    "human_chibi": "humain chibi",
}
BLOB_STATUS = "Corps : bouboule generique (animable : idle + bonds)"

# Sorties connues (seules celles qui existent sur disque sont listees).
KNOWN_OUTPUTS = (
    {
        "name": "archer chibi",
        "root": "experiments/pixel_readability/out/idol_probe/clay_color_chibi",
        "clips": (("walk", "final_walk/sprites"), ("idle", "final_idle_v3/sprites")),
    },
    {
        "name": "archer normal",
        "root": "experiments/pixel_readability/out/idol_probe/clay_color_archer",
        "clips": (("walk", "final_walk/sprites"), ("idle", "final_idle_v3/sprites")),
    },
    {
        "name": "blob acide",
        "root": "experiments/pixel_readability/out/idol_probe/blob_acid",
        "clips": (("idle", "final_v2/idle/sprites"), ("hop", "final_v2/hop/sprites"),
                  ("idle", "final_idle/sprites"), ("hop", "final_hop/sprites")),
    },
)


def rel(path):
    """Chemin relatif a pixeliate/ ou a l'arbre de recherche (pour l'affichage et les params de l'app)."""
    return px_paths.rel(path)


def resolve_path(path):
    """Chemin absolu : absolu tel quel, sinon relatif a pixeliate/, a l'arbre de recherche ou au cwd."""
    return px_paths.resolve_rel(path)


def guide_candidates(body: str) -> list[Path]:
    """Ou chercher le guide d'un corps : d'abord les guides fournis avec l'app, puis l'arbre de recherche."""
    out = [px_paths.guides_dir() / body / "guide_S_grey_512.png"]
    research = px_paths.research_dir()
    if research is not None:
        out.append(research / "experiments" / "pixel_readability" / "out" / "mannequins"
                   / body / "guide_S_grey_512.png")
    return out


def png_size(data):
    """(largeur, hauteur) lues dans l'en-tete IHDR d'un PNG."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("fichier PNG invalide")
    return struct.unpack(">II", data[16:24])


def _frame_key(path):
    m = re.search(r"(\d+)", path.stem)
    return (int(m.group(1)) if m else 0, path.name)


def is_sprites_dir(path):
    path = Path(path)
    return path.is_dir() and any((path / d).is_dir() for d in DIRECTIONS)


# ---------------------------------------------------------------- guide
def resolve_body(species, info):
    """(corps, chaine animable) pour une espece du catalogue."""
    klass = (info or {}).get("class")
    base = (info or {}).get("base")
    if species == "slime" or (klass == "blob" and base in ("slime", "blob_base")):
        return "blob_base", "blob"
    if species in SPECIAL_BODY:
        return SPECIAL_BODY[species], None
    if base:
        return base, None
    return None, None


def guide_for(species, info):
    """Guide (ombre) d'une espece : {body, runnable_chain, status_text, png_b64}."""
    body, chain = resolve_body(species, info)
    klass = (info or {}).get("class") or "inconnue"
    png = None
    if body:
        for candidate in guide_candidates(body):
            if candidate.is_file():
                png = candidate
                break
    if png is None:
        return {"body": None, "runnable_chain": None,
                "status_text": "corps pas encore construit (classe %s)" % klass,
                "png_b64": None}
    if chain == "blob":
        status = BLOB_STATUS
    else:
        status = "Corps : %s (classe %s)" % (BODY_LABEL.get(body, body), klass)
    return {"body": body, "runnable_chain": chain, "status_text": status,
            "png_b64": base64.b64encode(png.read_bytes()).decode("ascii")}


# ---------------------------------------------------------------- list_outputs
def _clip_info(clip, sprites_dir):
    dirs = [d for d in DIRECTIONS if (sprites_dir / d).is_dir()]
    counts = []
    width = height = 0
    for d in dirs:
        files = sorted((sprites_dir / d).glob("sprite_*.png"), key=_frame_key)
        if not files:
            continue
        counts.append(len(files))
        if not width:
            width, height = png_size(files[0].read_bytes())
    return {"clip": clip, "path": rel(sprites_dir), "dirs": dirs,
            "frames": min(counts) if counts else 0, "width": width, "height": height}


def _known_outputs():
    """Les sorties de l'arbre de recherche (rien sans lui : l'app autonome n'en a pas)."""
    outputs = []
    research = px_paths.research_dir()
    if research is None:
        return outputs
    for group in KNOWN_OUTPUTS:
        root = research / group["root"]
        clips = []
        seen = set()
        for clip, relative in group["clips"]:
            if clip in seen:
                continue
            sprites_dir = root / relative
            if not is_sprites_dir(sprites_dir):
                continue
            seen.add(clip)
            clips.append(_clip_info(clip, sprites_dir))
        if clips:
            outputs.append({"name": group["name"], "path": group["root"], "clips": clips})
    return outputs


def _job_label(job_dir):
    """'blob feu (job 20261125_223338)' when blob_pipeline.json names the element, else the folder name."""
    try:
        meta = json.loads((job_dir / "blob_pipeline.json").read_text(encoding="utf-8"))
        stamp = job_dir.name.split("_", 2)[-1] if job_dir.name.count("_") >= 2 else job_dir.name
        return "blob %s (job %s)" % (meta.get("element", "?"), stamp)
    except (OSError, ValueError):
        return job_dir.name


def _job_outputs():
    """Sorties produites par les jobs blob_monster (dossier pixeliate_jobs).

    Les dossiers prefixes par '_' sont des caches internes (ex. _blob_cache) : ignores.
    """
    outputs = []
    jobs_out = px_paths.jobs_out_dir()
    if not jobs_out.is_dir():
        return outputs
    for job_dir in sorted(p for p in jobs_out.iterdir() if p.is_dir() and not p.name.startswith("_")):
        clips = []
        for clip_dir in sorted(p for p in job_dir.iterdir() if p.is_dir()):
            sprites_dir = clip_dir / "sprites"
            if is_sprites_dir(sprites_dir):
                info = _clip_info(clip_dir.name, sprites_dir)
            elif is_sprites_dir(clip_dir):
                info = _clip_info(clip_dir.name, clip_dir)
            else:
                continue
            if info["frames"] > 0:      # krea_key / krea_fit hold f_00.png paintings, not sprite_XX.png frames
                clips.append(info)
        clips.sort(key=lambda c: (c["clip"] != "idle", c["clip"]))
        if clips:
            outputs.append({"name": _job_label(job_dir), "path": rel(job_dir), "clips": clips})
    return outputs


def list_outputs():
    return _known_outputs() + _job_outputs()


# ---------------------------------------------------------------- load_sprites
def find_sprites_dir(path, clip_name=None):
    """Dossier de sprites pour un chemin donne.

    Accepte le dossier de sprites lui-meme, le dossier du clip (final_walk), ou
    le dossier parent (clay_color_chibi) auquel on ajoute le nom du clip.
    """
    base = resolve_path(path)
    if is_sprites_dir(base):
        return base
    children = sorted(p for p in base.iterdir() if p.is_dir()) if base.is_dir() else []
    if clip_name:
        for candidate in (base / clip_name / "sprites", base / clip_name):
            if is_sprites_dir(candidate):
                return candidate
        for child in children:
            if clip_name.lower() in child.name.lower():
                for candidate in (child / "sprites", child):
                    if is_sprites_dir(candidate):
                        return candidate
    for child in children:
        # A "sprites" subfolder wins over the other children: a clip folder
        # (final_idle) also holds "renders", which has direction subfolders
        # but no sprite_XX.png -> it is not a sprite sheet.
        if child.name.lower() == "sprites" and is_sprites_dir(child):
            return child
    for child in children:
        for candidate in (child, child / "sprites"):
            if is_sprites_dir(candidate):
                return candidate
    return None


def load_sprites(path, clip_name=None):
    sprites_dir = find_sprites_dir(path, clip_name)
    if sprites_dir is None:
        raise FileNotFoundError("dossier de sprites introuvable : %s" % rel(resolve_path(path)))
    directions = []
    width = height = 0
    for d in DIRECTIONS:
        dir_path = sprites_dir / d
        if not dir_path.is_dir():
            continue
        frames = []
        for png_path in sorted(dir_path.glob("sprite_*.png"), key=_frame_key):
            data = png_path.read_bytes()
            if not width:
                width, height = png_size(data)
            frames.append(base64.b64encode(data).decode("ascii"))
        if frames:
            directions.append({"dir": d, "frames": frames})
    if not directions:
        raise FileNotFoundError("aucune direction exploitable dans %s" % rel(sprites_dir))
    return {"width": width, "height": height, "directions": directions,
            "path": rel(sprites_dir), "clip_name": clip_name or sprites_dir.parent.name}
