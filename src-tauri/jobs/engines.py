"""Registre des moteurs de Pixeliate (2026-11-27, standard v2 : archetypes).

Un moteur = un workflow ComfyUI range dans un ARCHETYPE (docs/pixeliate-workflow-standard.md, section 1) :

  "image"      dessine une image (prompt, guide facultatif)          sortie px:out
  "views"      dessine les 8 directions                              sorties px:out:views:<DIR>
  "animation"  anime une image de depart (une batch de frames)       sortie px:out:anim:S
  "creature"   des clips, chacun dans ses directions                 sorties px:out:<clip>:<DIR>
  "retouch"    une image retouchee (inpainting, agrandissement, fond) sortie px:out ; le
               paquet dit son outil : "tool" = inpaint | upscale | remove_background (2026-11-30)

Le slot de v1 (image | animation) est encore lu et ecrit ; views -> slot image,
creature -> slot animation, pour l'affichage seulement.

Les noeuds sont reperes par leur titre « px:prompt », « px:image », « px:out »… Le
premier qui trouve gagne ; sinon on retombe sur les heuristics d'aujourd'hui
(le texte branche sur « positive », le dernier SaveImage…) et on le dit.

Les chemins (2026-11-30, autonome) : le dossier de ComfyUI vient de comfy_locate.comfy_paths()
(PIXELIATE_COMFY_ROOT, le dossier enregistre dans settings.json, ou la detection automatique).
  PIXELIATE_COMFY_MODELS  (tests) dossier des modeles, a la place de celui de ComfyUI
  PIXELIATE_USER_DIR      dossier utilisateur (defaut %APPDATA%/Pixeliate)
                           ou vivent engines/<id>.json, workflows/*.json et flows.json
"""
from __future__ import annotations

import copy
import io
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKFLOW_DIR = HERE / "workflows"

if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import comfy_live  # noqa: E402
import comfy_locate  # noqa: E402
import krea_support  # noqa: E402
import px_paths  # noqa: E402

DEFAULT_ENGINE = "krea2_q2"
DEFAULT_ANIMATE = "wan22_i2v_14b"
DEFAULT_FLOWS = {
    "monster": {"draw": DEFAULT_ENGINE},
    "character": {"draw": DEFAULT_ENGINE},
    "image": {"draw": DEFAULT_ENGINE},
    "animate": {"animate": DEFAULT_ANIMATE},
    # le moteur choisi par archetype (None : aucun moteur fourni pour cet archetype)
    "archetypes": {"image": DEFAULT_ENGINE, "views": None, "animation": DEFAULT_ANIMATE, "creature": None,
                   "retouch": None},
    # la retouche : un moteur par outil (pas par archetype : un archetype, trois outils)
    "retouch": {"inpaint": "retouch_inpaint_sd15", "upscale": "retouch_upscale_nearest",
                "remove_background": "retouch_remove_bg"},
}
# Les flux branches sur un vrai moteur aujourd'hui (les autres sont des etapes de texte).
WIRED_FLOWS = ["image", "animate"]

SLOTS = ("image", "animation")
# Les archetypes du standard v2 et leur slot de v1 (affichage seulement : jamais pour lancer un moteur).
ARCHETYPES = ("image", "views", "animation", "creature", "retouch")
ARCHETYPE_SLOT = {"image": "image", "views": "image", "animation": "animation", "creature": "animation",
                  "retouch": "image"}
ARCHETYPE_OF_SLOT = {"image": "image", "animation": "animation"}
# Les 8 directions du standard (les W, SW, NW se miroitent depuis E, SE, NE pour views et creature).
DIRS8 = ("S", "SE", "E", "NE", "N", "NW", "W", "SW")
# Le clip d'une sortie « px:out » sans nom de clip : l'image fixe ou le clip d'animation.
DEFAULT_CLIP = {"image": "image", "views": "image", "animation": "anim", "creature": "image", "retouch": "retouch"}
# La retouche (archetype retouch) : un outil par bouton de l'editeur. Chaque outil a son moteur par defaut,
# choisi dans Mes creations (flows.json, cle « retouch »). Le moteur par defaut de chaque outil est un
# paquet fourni (workflows/retouch_*.pxwf.json).
RETOUCH_TOOLS = ("inpaint", "upscale", "remove_background")
DEFAULT_RETOUCH = {"inpaint": "retouch_inpaint_sd15", "upscale": "retouch_upscale_nearest",
                   "remove_background": "retouch_remove_bg"}
# Une sortie : px:out, px:output (v1), px:out:<clip>, px:out:<clip>:<DIR>.
OUT_TITLE_RE = re.compile(r"px:out:([a-z0-9_-]+)(?::([a-z]{1,2}))?")

# Les parametres du paquet (standard v2, section 4) : type, champ ecrit dans le noeud px:param:<id>.
PARAM_TYPES = ("int", "float", "choice", "text", "bool")
PARAM_DEFAULT_INPUT = {"int": "value", "float": "value", "bool": "value", "choice": "text", "text": "text"}
PARAM_ID_RE = re.compile(r"[a-z][a-z0-9_]{0,39}")

# Les titres px: du standard (docs/pixeliate-workflow-standard.md).
ROLE_TITLES = {
    "prompt": "px:prompt",
    "negative": "px:negative",
    "seed": "px:seed",
    "size": "px:size",
    "guide": "px:guide",
    "image": "px:image",
    "last": "px:last",           # image de fin (boucle) : la même que px:image quand l'utilisateur n'en donne pas
    "frames": "px:frames",
    "mask": "px:mask",           # retouche : le blanc = la zone a changer (optionnel pour upscale / fond)
    "output": "px:out",          # v1 « px:output » est lu aussi (detect_roles)
}
# Le nom humain de chaque role (pour les messages d'erreur).
ROLE_LABELS = {
    "prompt": "texte positif",
    "negative": "texte négatif",
    "seed": "graine",
    "size": "taille",
    "guide": "guide du corps",
    "image": "image de départ",
    "last": "image de fin (boucle)",
    "frames": "nombre de frames",
    "mask": "masque (zone à changer)",
    "output": "sortie",
}
# Ce qu'il faut pour que le moteur serve (le reste est facultatif).
REQUIRED_ROLES = {
    "image": ("prompt", "output"),
    "views": ("prompt", "output"),
    "creature": ("prompt", "output"),
    "animation": ("prompt", "image", "output"),
    "retouch": ("image", "output"),
}

# Les noeuds ComfyUI qu'on sait lire.
OUTPUT_CLASSES = ("SaveImage", "PreviewImage", "SaveAnimatedWEBP", "SaveAnimatedPNG",
                   "SaveAnimatedPPNG", "SaveVideo", "VHS_VideoCombine", "CreateVideo")
VIDEO_SAVER_CLASSES = ("SaveAnimatedWEBP", "SaveAnimatedPNG", "SaveAnimatedPPNG",
                       "SaveVideo", "VHS_VideoCombine", "CreateVideo")
SAMPLER_CLASSES = ("KSampler", "KSamplerAdvanced", "KSampler (Efficient)", "SamplerCustom", "SamplerCustomAdvanced")
IMAGE_CLASSES = ("LoadImage", "LoadImageMask")
# Les entrees qui portent le nombre de frames d'une animation.
FRAME_INPUT_KEYS = ("length", "frames", "num_frames", "video_length")
# Champs de chargement de modele : nom du fichier -> dossier(s) ou ComfyUI le cherche.
MODEL_FIELDS = {
    "ckpt_name": ("checkpoints",),
    "unet_name": ("unet", "diffusion_models"),
    "clip_name": ("text_encoders", "clip"),
    "vae_name": ("vae",),
    "lora_name": ("loras",),
    "controlnet_name": ("controlnet",),
    "style_model_name": ("style_models",),
}
CONDITIONING_KEYS = ("conditioning", "conditioning_1", "conditioning_2", "conditioning_to",
                     "positive", "prompt", "text", "negative")

USER_NOTES = {
    "en": "Your own ComfyUI workflow: the body guide is sent to the image node, the description to the text node.",
    "fr": "Ton propre workflow ComfyUI : le guide du corps part sur le noeud d'image, la description sur le noeud de texte.",
    "es": "Tu propio workflow de ComfyUI: la guia del cuerpo va al nodo de imagen y la descripcion al nodo de texto.",
}

# Les deux workflows « nus » fournis avec l'app (pas de paquet, pas de titres px:).
BARE_BUILTIN = [
    {
        "id": "sd15_pixel", "file": "sd15_pixel.json", "slot": "image",
        "label": {"en": "SD1.5 Pixel (quick draft)", "fr": "SD1.5 Pixel (brouillon rapide)", "es": "SD1.5 Pixel (borrador rápido)"},
        "notes": {"en": "Quick rough draft (measured: 47 s on a GTX 1660). Small figure, chunky pixels, few details: good to try an idea, not a final sprite.",
                  "fr": "Brouillon rapide et grossier (mesuré : 47 s sur une GTX 1660). Petite figure, gros pixels, peu de détails : bien pour tester une idée, pas pour un sprite final.",
                  "es": "Borrador rápido y tosco (medido: 47 s en una GTX 1660). Figura pequeña, píxeles gruesos, pocos detalles: bueno para probar una idea, no para un sprite final."},
        "vram_gb": 3.0, "minutes": 1, "licence": "à vérifier",
    },
    {
        "id": "sdxl_pixel", "file": "sdxl_pixel.json", "slot": "image",
        "label": {"en": "SDXL Pixel (clean, detailed)", "fr": "SDXL Pixel (propre, détaillé)", "es": "SDXL Pixel (limpio, detallado)"},
        "notes": {"en": "SDXL + pixel-art LoRA at 1024 px: clean, detailed pixel art (measured: 4 min 52 s on a GTX 1660, loading included). Follows the body less strictly than Krea2.",
                  "fr": "SDXL + LoRA art pixel en 1024 px : pixel art propre et détaillé (mesuré : 4 min 52 s sur une GTX 1660, chargement compris). Suit le corps moins strictement que Krea2.",
                  "es": "SDXL + LoRA de pixel art a 1024 px: pixel art limpio y detallado (medido: 4 min 52 s en una GTX 1660, carga incluida). Sigue el cuerpo con menos rigor que Krea2."},
        "vram_gb": 6.0, "minutes": 5, "licence": "à vérifier",
    },
]

# Le paquet d'animation fourni : son id n'est pas le nom du fichier.
BUILTIN_EXTRA_PACKAGES = {"templates/px_animation_template.pxwf.json": "wan22_i2v_14b"}

UI_FORMAT_MESSAGE = ("Ce fichier est un workflow enregistré, pas un export API : "
                      "dans ComfyUI, Workflow › Export (API).")


class EngineError(RuntimeError):
    """Erreur metier : le message (en francais) va dans le resultat du job."""


# ---------------------------------------------------------------- chemins
def comfy_models_dir() -> Path | None:
    """Le dossier des modeles de ComfyUI, ou None si ComfyUI n'est pas trouve (les modeles sont alors manquants)."""
    env = (os.environ.get("PIXELIATE_COMFY_MODELS") or "").strip()
    if env:
        return Path(env)
    found = comfy_locate.comfy_paths()
    return Path(found["models"]) if found else None


def comfy_custom_nodes_dir() -> Path | None:
    """Le dossier custom_nodes de ComfyUI, ou None (les noeuds tiers sont alors manquants)."""
    env = (os.environ.get("PIXELIATE_COMFY_CUSTOM_NODES") or "").strip()
    if env:
        return Path(env)
    found = comfy_locate.comfy_paths()
    return Path(found["custom_nodes"]) if found and found.get("custom_nodes") else None


def _node_present(name: str) -> bool:
    """Le dossier d'un custom_node existe-t-il ? La comparaison ignore la casse et le prefixe « ComfyUI- »."""
    root = comfy_custom_nodes_dir()
    if root is None or not root.is_dir():
        return False
    wanted = re.sub(r"^comfyui[-_ ]*", "", str(name or "").strip().lower())
    if not wanted:
        return False
    for child in root.iterdir():
        if not child.is_dir():
            continue
        stem = re.sub(r"^comfyui[-_ ]*", "", child.name.lower())
        if stem == wanted:
            return True
    return False


def user_dir() -> Path:
    return px_paths.user_dir()


def engines_dir() -> Path:
    return user_dir() / "engines"


def user_workflows_dir() -> Path:
    return user_dir() / "workflows"


def flows_path() -> Path:
    return user_dir() / "flows.json"


# ---------------------------------------------------------------- forme publique
# Le noeud qui pose des questions (standard v2 §3) : sa classe PxAsk, ou un titre qui le nomme
# (« px:ask », « Pixeliate · Ask », « PxAsk »).
ASK_CLASS = "PxAsk"
_ASK_TITLE = re.compile(r"pxask|px:ask|pixeliate\W*ask", re.IGNORECASE)


def workflow_asks(workflow) -> bool:
    """True when the workflow (API format) contains a PxAsk node, by its class or its title."""
    if not isinstance(workflow, dict):
        return False
    for node in workflow.values():
        if not isinstance(node, dict):
            continue
        if str(node.get("class_type") or "") == ASK_CLASS:
            return True
        meta = node.get("_meta") if isinstance(node.get("_meta"), dict) else {}
        title = str(meta.get("title") or "")
        if title and _ASK_TITLE.search(title):
            return True
    return False


def public_engine(engine: dict) -> dict:
    """L'objet que le frontend voit : un moteur = un workflow dans un slot."""
    return {
        "id": engine.get("id"),
        "archetype": engine.get("archetype") or "image",
        "slot": engine.get("slot") or "image",
        "params": engine.get("params") or [],
        "label": engine.get("label") or {},
        "notes": engine.get("notes") or {},
        "source": engine.get("source", "builtin"),
        "status": engine.get("status", "installed"),
        "missing": engine.get("missing") or [],
        "models": engine.get("models") or [],
        # les noeuds ComfyUI tiers du paquet, et ceux qui manquent (installation assistee, 2026-12-09)
        "custom_nodes": engine.get("custom_nodes") or [],
        "missing_nodes": engine.get("missing_nodes") or [],
        "vram_gb": engine.get("vram_gb"),
        "minutes": engine.get("minutes"),
        "cloud": engine.get("cloud"),
        "roles": engine.get("roles") or {},
        # the retouch tool this engine fills (inpaint | upscale | remove_background), None otherwise
        "tool": engine.get("tool"),
        # the workflow asks the user questions (PxAsk): the answer is known from the graph itself
        "asks": workflow_asks(engine.get("workflow")),
    }


def label_of(engine: dict, lang: str = "fr") -> str:
    """Le libelle dans une langue (le backend parle francais : 'fr' par defaut)."""
    labels = engine.get("label") or {}
    if isinstance(labels, str):
        return labels
    return labels.get(lang) or labels.get("en") or str(engine.get("id") or "")


# ---------------------------------------------------------------- petits outils
def _label_dict(label) -> dict:
    if isinstance(label, dict):
        out = {k: str(v) for k, v in label.items() if k in ("en", "fr", "es") and str(v).strip()}
        if out:
            return out
    text = str(label or "").strip() or "Workflow"
    return {"en": text, "fr": text, "es": text}


def _notes_dict(notes) -> dict:
    out = _label_dict(notes)
    if not notes:
        return dict(USER_NOTES)
    return out


def _minutes_of(minutes):
    """minutes = un nombre sur « cette carte », ou un dict {carte: minutes}."""
    if isinstance(minutes, dict):
        for key in ("gtx1660_6gb", "gtx1660", "default"):
            if key in minutes:
                try:
                    return float(minutes[key]) if float(minutes[key]) != int(minutes[key]) else int(minutes[key])
                except (TypeError, ValueError):
                    return None
        return None
    if isinstance(minutes, (int, float)):
        return minutes
    return None


def _models_from_meta(models) -> list[dict]:
    out = []
    for m in models or []:
        if not isinstance(m, dict):
            continue
        file = str(m.get("file") or "").strip()
        if not file:
            continue
        entry = {"file": file, "folder": str(m.get("folder") or "").strip(),
                 "licence": str(m.get("licence") or m.get("license") or "à vérifier")}
        if m.get("url"):
            entry["url"] = str(m["url"])
        # installation assistee (standard v2, 2026-12-09) : un lien direct et son empreinte, facultatifs
        if m.get("download"):
            entry["download"] = str(m["download"])
        if m.get("sha256"):
            entry["sha256"] = str(m["sha256"]).lower()
        if isinstance(m.get("size_gb"), (int, float)) and not isinstance(m.get("size_gb"), bool):
            entry["size_gb"] = float(m["size_gb"])
        out.append(entry)
    return out


# Les custom_nodes d'un paquet (standard v2) : une chaine (nom connu) ou {"name", "url"}.
CUSTOM_NODE_HOMES = {
    "comfyui-pixeliate": "https://github.com/Chamawix/pixeliate/tree/main/comfyui-pixeliate",
    "ComfyUI-GGUF": "https://github.com/city96/ComfyUI-GGUF",
    "comfyui-krea2edit": "https://github.com/lbouaraba/comfyui-krea2edit",
}


def _custom_nodes_from_meta(nodes) -> list[dict]:
    """-> [{"name", "url"}] (sans doublon, ordre du paquet). Une chaine prend son depot connu."""
    out, seen = [], set()
    for item in nodes or []:
        if isinstance(item, str):
            name, url = item.strip(), ""
        elif isinstance(item, dict):
            name = str(item.get("name") or "").strip()
            url = str(item.get("url") or "").strip()
        else:
            continue
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        out.append({"name": name, "url": url or CUSTOM_NODE_HOMES.get(name, "")})
    return out


def _models_from_refs(refs, licence="à vérifier") -> list[dict]:
    out, seen = [], set()
    for rel in refs or []:
        if rel in seen:
            continue
        seen.add(rel)
        folder, _, file = rel.rpartition("/")
        out.append({"file": file, "folder": folder, "licence": licence})
    return out


# ---------------------------------------------------------------- etat des modeles
def _model_exists(rel: str) -> bool:
    root = comfy_models_dir()
    return root is not None and (root / rel).is_file()


def _locate_model(name: str, folders: tuple) -> str | None:
    """Le chemin relatif du fichier de modele dans le dossier ComfyUI, ou None."""
    root = comfy_models_dir()
    if root is None:
        return None
    for folder in folders:
        if (root / folder / name).is_file():
            return "%s/%s" % (folder, name)
    # le fichier est ailleurs : on cherche (le nom suffit, il est unique)
    for folder in folders:
        base = root / folder
        if not base.is_dir():
            continue
        for found in base.rglob(name):
            if found.is_file():
                return found.relative_to(root).as_posix()
    return None


def _model_present(model: dict) -> bool:
    """Le modele du moteur est-il la dans le dossier ComfyUI ?"""
    name = str((model or {}).get("file") or "").strip()
    if not name:
        return False
    root = comfy_models_dir()
    if root is None:
        return False
    folder = str((model or {}).get("folder") or "").strip()
    folders = [folder] if folder else []
    for names in MODEL_FIELDS.values():
        for f in names:
            if f not in folders:
                folders.append(f)
    for f in folders:
        if (root / f / name).is_file():
            return True
    for f in folders:                       # le fichier peut etre dans un sous-dossier
        base = root / f
        if not base.is_dir():
            continue
        for found in base.rglob(name):
            if found.is_file():
                return True
    return False


def workflow_model_refs(wf: dict) -> list[str]:
    """Les fichiers de modele demandes par un workflow : ["checkpoints/model.ckpt", ...].

    On regarde le nom du fichier et le dossier ou ComfyUI le cherche, sans toucher au disque.
    """
    refs = []
    for node in (wf or {}).values():
        if not isinstance(node, dict):
            continue
        inputs = node.get("inputs")
        if not isinstance(inputs, dict):
            continue
        for field, folders in MODEL_FIELDS.items():
            value = inputs.get(field)
            if not isinstance(value, str) or not value.strip():
                continue
            refs.append("%s/%s" % (folders[0], value.strip()))
    return refs


def workflow_models(wf: dict) -> tuple[list[str], list[str]]:
    """-> (fichiers de modele trouves, fichiers manquants) d'un workflow."""
    found, missing = [], []
    for node in (wf or {}).values():
        if not isinstance(node, dict):
            continue
        inputs = node.get("inputs")
        if not isinstance(inputs, dict):
            continue
        for field, folders in MODEL_FIELDS.items():
            value = inputs.get(field)
            if not isinstance(value, str) or not value.strip():
                continue
            rel = _locate_model(value.strip(), folders)
            if rel is None:
                missing.append("%s/%s" % (folders[0], value.strip()))
            else:
                found.append(rel)
    return found, missing


# ---------------------------------------------------------------- lecture d'un workflow
def _class_of(node: dict) -> str:
    return str((node or {}).get("class_type") or "")


def _inputs(node: dict) -> dict:
    ins = (node or {}).get("inputs")
    return ins if isinstance(ins, dict) else {}


def _link(value) -> str | None:
    """-> l'id du noeud source si la valeur est un lien ComfyUI [node_id, slot]."""
    if isinstance(value, (list, tuple)) and value and isinstance(value[0], str):
        return value[0]
    return None


def _text_holder(node: dict) -> bool:
    """Un noeud qui porte du texte : CLIPTextEncode ('text') ou Krea2EditGroundedEncode ('prompt')."""
    ins = _inputs(node)
    return isinstance(ins.get("text"), str) or isinstance(ins.get("prompt"), str)


def _text_source(nodes: dict, node_id: str | None, depth: int = 0, avoid: str = "") -> str | None:
    """Remonte la chaine de conditioncing jusqu'au noeud qui porte le texte."""
    if not node_id or depth > 8:
        return None
    node = nodes.get(str(node_id))
    if not node:
        return None
    if _text_holder(node):
        return str(node_id)
    ins = _inputs(node)
    for key in CONDITIONING_KEYS:
        if key == avoid:
            continue
        src = _link(ins.get(key))
        if src:
            found = _text_source(nodes, src, depth + 1, avoid)
            if found:
                return found
    for value_key, value in ins.items():
        if value_key == avoid:
            continue
        if isinstance(value, (list, tuple)) and value and isinstance(value[0], (str, int)) and str(value[0]) != str(node_id):
            src = str(value[0])
            target = nodes.get(src)
            if target and _text_holder(target):
                return src
    return None


def detect_workflow(wf: dict) -> tuple[dict, list[str]]:
    """-> (noeuds detectes, avertissements) d'un workflow ComfyUI au format API.

    detected = {image_node, text_node, negative_node, seed_node, output_node}
    """
    if not isinstance(wf, dict) or not wf:
        raise EngineError("workflow vide : le JSON doit etre un objet {numero de noeud: {class_type, inputs}}")
    nodes = {str(k): v for k, v in wf.items() if isinstance(v, dict)}
    detected = {"image_node": None, "text_node": None, "negative_node": None,
                "seed_node": None, "output_node": None}
    warnings = []

    # sortie
    outs = [nid for nid, node in nodes.items()
            if _class_of(node) in OUTPUT_CLASSES or _class_of(node).endswith("SaveImage")
            or _class_of(node).endswith("PreviewImage")]
    if outs:
        detected["output_node"] = outs[-1]
        if len(outs) > 1:
            warnings.append("plusieurs noeuds de sortie (%s) : le dernier (%s) est utilise"
                            % (", ".join(outs), outs[-1]))

    # echantillonneur
    samplers = [nid for nid, node in nodes.items()
                if _class_of(node) in SAMPLER_CLASSES
                or ("positive" in _inputs(node) and "negative" in _inputs(node))]
    sampler = None
    for nid in samplers:
        if "seed" in _inputs(nodes[nid]) or "noise_seed" in _inputs(nodes[nid]):
            sampler = nid
            break
    if sampler is None and samplers:
        sampler = samplers[0]
    if len(samplers) > 1:
        warnings.append("plusieurs echantillonneurs (%s) : le noeud %s est utilise"
                        % (", ".join(samplers), sampler))

    # texte positif / negatif
    if sampler:
        detected["text_node"] = _text_source(nodes, _link(_inputs(nodes[sampler]).get("positive")),
                                             avoid="negative")
        detected["negative_node"] = _text_source(nodes, _link(_inputs(nodes[sampler]).get("negative")),
                                                 avoid="positive")
        if "seed" in _inputs(nodes[sampler]) or "noise_seed" in _inputs(nodes[sampler]):
            detected["seed_node"] = sampler
    if detected["seed_node"] is None:
        seeds = [nid for nid, node in nodes.items()
                 if "seed" in _inputs(node) or "noise_seed" in _inputs(node)]
        if seeds:
            detected["seed_node"] = seeds[0]
    if detected["negative_node"] is None:
        warnings.append("texte negatif non detecte : le workflow gardera son propre texte negatif")

    # image d'entree
    images = [nid for nid, node in nodes.items() if _class_of(node) in IMAGE_CLASSES]
    if images:
        detected["image_node"] = images[0]
        if len(images) > 1:
            warnings.append("plusieurs noeuds d'image (%s) : le premier (%s) est utilise"
                            % (", ".join(images), images[0]))
    else:
        warnings.append("pas de noeud LoadImage : ce workflow fait du texte vers image, le guide du corps ne sera pas utilise")

    if detected["seed_node"] is None:
        warnings.append("pas de graine (seed) dans ce workflow : le rendu sera different a chaque execution")

    return detected, warnings


def detected_classes(wf: dict, detected: dict) -> dict:
    """Le class_type de chaque noeud detecte, pour l'affichage (« noeud 12 (LoadImage) »)."""
    out = {}
    for key, nid in (detected or {}).items():
        node = (wf or {}).get(str(nid))
        out[key] = _class_of(node) if isinstance(node, dict) else None
    return out


# ---------------------------------------------------------------- roles (titres px:)
def _title_of(node: dict) -> str:
    meta = (node or {}).get("_meta")
    if not isinstance(meta, dict):
        return ""
    return str(meta.get("title") or "").replace(" ", "").strip().lower()


def _node_by_title(nodes: dict, title: str):
    for nid, node in nodes.items():
        if _title_of(node) == title:
            return nid
    return None


def _node_with_inputs(nodes: dict, keys: tuple, both: bool = False):
    for nid, node in nodes.items():
        ins = _inputs(node)
        found = [k for k in keys if k in ins]
        if not found:
            continue
        if both and len(found) < len(keys):
            continue
        return nid
    return None


def detect_roles(wf: dict, slot: str | None = None, archetype: str | None = None) -> tuple[dict, list[str]]:
    """-> (roles, avertissements). Un titre px: gagne ; sinon les heuristics d'aujourd'hui.

    roles = {prompt, negative, seed, size, guide, image, frames, output -> id de noeud ou None}
    L'image d'entree est « image » pour l'animation, « guide » pour les autres archetypes.
    """
    if not isinstance(wf, dict) or not wf:
        raise EngineError("workflow vide : le JSON doit etre un objet {numero de noeud: {class_type, inputs}}")
    nodes = {str(k): v for k, v in wf.items() if isinstance(v, dict)}
    roles = {role: None for role in ROLE_TITLES}
    warnings = []
    kind = archetype if archetype in ARCHETYPES else ("animation" if slot == "animation" else "image")

    # 1. les titres px: du standard (px:out, puis le titre v1 px:output)
    for role, title in ROLE_TITLES.items():
        nid = _node_by_title(nodes, title)
        if nid is None and role == "output":
            nid = _node_by_title(nodes, "px:output")
        if nid is not None:
            roles[role] = nid
    if roles["output"] is None:                         # sorties par clip : px:out:idle:S, px:out:views:E...
        outs = [nid for nid, node in nodes.items() if _title_of(node).startswith("px:out")]
        if outs:
            roles["output"] = outs[0]

    # 2. sinon, les heuristics d'aujourd'hui (on le dit)
    detected, hwarnings = detect_workflow(wf)
    heuristics = {
        "prompt": detected.get("text_node"),
        "negative": detected.get("negative_node"),
        "seed": detected.get("seed_node"),
        "output": detected.get("output_node"),
        "size": _node_with_inputs(nodes, ("width", "height"), both=True) if kind != "retouch" else None,
        "frames": _node_with_inputs(nodes, FRAME_INPUT_KEYS),
    }
    heuristics["image" if kind in ("animation", "retouch") else "guide"] = detected.get("image_node")
    for role, nid in heuristics.items():
        if roles.get(role) is None and nid:
            roles[role] = nid
            warnings.append("« %s » (%s) trouvé par heuristique : ajoute le titre %s pour être sûr"
                            % (role, ROLE_LABELS[role], ROLE_TITLES[role]))

    clip_outputs = sum(1 for node in nodes.values() if OUT_TITLE_RE.match(_title_of(node)))
    builds_own_body = any(_class_of(node).startswith("Px") and _class_of(node).endswith("Body")
                          for node in nodes.values())
    for w in hwarnings:
        if w.startswith("plusieurs noeuds de sortie") and clip_outputs >= 2:
            continue                                    # px:out:<clip>:<DIR> : une sortie par clip et direction, c'est le standard
        if w.startswith("pas de noeud LoadImage") and builds_own_body:
            continue                                    # le workflow fabrique son corps (PxBlobBody...) : pas d'image d'entree
        if kind == "retouch" and (w.startswith("texte negatif") or w.startswith("pas de graine")):
            continue                                    # un upscale n'a ni texte negatif ni graine
        if kind == "retouch" and w.startswith("plusieurs noeuds d'image") and roles["image"]:
            continue                                    # le masque est un LoadImageMask : c'est voulu
        if w.startswith("plusieurs noeuds d'image") and roles.get("last"):
            continue                                    # px:last : la deuxieme image est l'image de fin (boucle)
        if w.startswith("texte negatif") and roles["negative"]:
            continue
        if w.startswith("pas de graine") and roles["seed"]:
            continue
        if w.startswith("pas de noeud LoadImage") and (roles["guide"] or roles["image"]):
            continue
        warnings.append(w)
    return roles, warnings


def missing_roles(roles: dict, slot: str | None = None, archetype: str | None = None) -> list[str]:
    """Les roles obligatoires de l'archetype (ou du slot de v1) qui n'ont pas ete trouves."""
    key = archetype if archetype in REQUIRED_ROLES else ("animation" if slot == "animation" else "image")
    required = REQUIRED_ROLES[key]
    return [role for role in required if not (roles or {}).get(role)]


def roles_text(missing: list[str]) -> str:
    return ", ".join("%s (%s)" % (role, ROLE_LABELS.get(role, role)) for role in missing)


def guess_slot(wf: dict) -> str:
    """Le slot d'un fichier API nu : animation si ca sent la video, sinon image."""
    nodes = {str(k): v for k, v in (wf or {}).items() if isinstance(v, dict)}
    for role in ("image", "frames"):
        if _node_by_title(nodes, ROLE_TITLES[role]):
            return "animation"
    for nid, node in nodes.items():
        if _class_of(node) in VIDEO_SAVER_CLASSES:
            return "animation"
    for nid, node in nodes.items():
        ins = _inputs(node)
        if any(k in ins for k in FRAME_INPUT_KEYS):
            return "animation"
    return "image"


def parse_out_title(title) -> tuple[str, str] | None:
    """Le titre d'une sortie -> (clip, DIR), ou None si ce n'est pas une sortie px:out.

    px:out, px:output (v1)            -> ("default", "S")   (le clip vient de l'archetype)
    px:out:<clip>:<DIR>               -> (clip, DIR)        ex. px:out:idle:E, px:out:views:NE
    px:out:<clip>                     -> (clip, "S")
    Le titre est compare sans espaces et en minuscules, comme les autres titres px:.
    """
    t = str(title or "").replace(" ", "").strip().lower()
    if t in ("px:out", "px:output"):
        return "default", "S"
    m = OUT_TITLE_RE.fullmatch(t)
    if not m:
        return None
    direction = (m.group(2) or "s").upper()
    if direction not in DIRS8:
        return None
    return m.group(1), direction


def guess_retouch_tool(wf: dict) -> str:
    """L'outil d'un fichier de retouche nu : le fond (noeud PxKeyBackground), l'agrandissement (ImageScaleBy),
    sinon l'inpainting (le masque px:mask)."""
    classes = {_class_of(node) for node in (wf or {}).values() if isinstance(node, dict)}
    if "PxKeyBackground" in classes:
        return "remove_background"
    if "KSampler" in classes or "KSamplerAdvanced" in classes:
        return "inpaint"
    if "ImageScaleBy" in classes or "ImageScale" in classes:
        return "upscale"
    return "inpaint"


def guess_archetype(wf: dict) -> str:
    """L'archetype d'un fichier API nu (sans paquet) : un noeud px:mask -> retouch ; sorties par clip -> views
    ou creature, sinon animation (video, frames, px:image) ou image."""
    nodes = {str(k): v for k, v in (wf or {}).items() if isinstance(v, dict)}
    if any(_title_of(node) == ROLE_TITLES["mask"] for node in nodes.values()):
        return "retouch"
    clips = []
    for node in nodes.values():
        parsed = parse_out_title(_title_of(node))
        if parsed and parsed[0] != "default":
            clips.append(parsed[0])
    if "views" in clips:
        return "views"
    if any(clip not in ("anim", "image") for clip in clips):
        return "creature"
    if "anim" in clips or guess_slot(wf) == "animation":
        return "animation"
    return "image"


def resolve_archetype(archetype=None, slot=None, wf=None) -> str:
    """L'archetype d'un moteur : celui qu'on donne, sinon le slot de v1, sinon celui qu'on devine."""
    if archetype in ARCHETYPES:
        return archetype
    if slot in ARCHETYPE_OF_SLOT:
        return ARCHETYPE_OF_SLOT[slot]
    return guess_archetype(wf or {})


def _family_of(wf: dict) -> str:
    """« krea » (phrase longue, Krea2EditGroundedEncode) ou « sd » (mots-cles)."""
    for node in (wf or {}).values():
        if isinstance(node, dict) and "Krea2" in _class_of(node):
            return "krea"
    return "sd"


# ---------------------------------------------------------------- params du paquet (standard v2, section 4)
def _fmt_bound(value) -> str:
    return "%g" % value


def coerce_param(spec: dict, value):
    """La valeur d'un parametre, du bon type et dans ses bornes. Erreur en francais sinon."""
    name = (spec.get("label") or {}).get("fr") or spec.get("id")
    ptype = spec.get("type")
    if ptype == "bool":
        if isinstance(value, bool):
            return value
        text = str(value).strip().lower()
        if text in ("true", "oui", "1"):
            return True
        if text in ("false", "non", "0"):
            return False
        raise EngineError("« %s » doit être oui ou non (reçu : %s)" % (name, value))
    if ptype == "text":
        if not isinstance(value, str):
            raise EngineError("« %s » doit être un texte (reçu : %s)" % (name, value))
        return value
    if ptype == "choice":
        options = spec.get("options") or []
        text = str(value)
        if text not in options:
            raise EngineError("« %s » doit être une de ces valeurs : %s (reçu : %s)"
                              % (name, ", ".join(options), value))
        return text
    # int / float
    if isinstance(value, bool):
        raise EngineError("« %s » doit être un nombre (reçu : %s)" % (name, value))
    try:
        number = float(value.strip().replace(",", ".")) if isinstance(value, str) else float(value)
    except (TypeError, ValueError):
        raise EngineError("« %s » doit être un nombre (reçu : %s)" % (name, value))
    if ptype == "int":
        if not number.is_integer():
            raise EngineError("« %s » doit être un nombre entier (reçu : %s)" % (name, value))
        number = int(number)
    lo, hi = spec.get("min"), spec.get("max")
    if (lo is not None and number < lo) or (hi is not None and number > hi):
        if lo is not None and hi is not None:
            bounds = "entre %s et %s" % (_fmt_bound(lo), _fmt_bound(hi))
        elif lo is not None:
            bounds = "d'au moins %s" % _fmt_bound(lo)
        else:
            bounds = "d'au plus %s" % _fmt_bound(hi)
        raise EngineError("« %s » doit être %s (reçu : %s)" % (name, bounds, value))
    return number


def _param_spec(item) -> dict:
    """Un parametre du paquet, verifie. EngineError (en francais) si quelque chose cloche."""
    if not isinstance(item, dict):
        raise EngineError("il faut un objet {id, type, default, ...}")
    pid = str(item.get("id") or "").strip()
    if not PARAM_ID_RE.fullmatch(pid):
        raise EngineError("identifiant « %s » invalide (lettres minuscules, chiffres, _)" % pid)
    ptype = item.get("type")
    if ptype not in PARAM_TYPES:
        raise EngineError("« %s » : type inconnu (%s)" % (pid, ", ".join(PARAM_TYPES)))
    spec = {"id": pid, "label": _label_dict(item.get("label") or pid), "type": ptype,
            "input": str(item.get("input") or PARAM_DEFAULT_INPUT[ptype])}
    if ptype in ("int", "float"):
        cast = int if ptype == "int" else float
        for key in ("min", "max"):
            if item.get(key) is not None:
                try:
                    spec[key] = cast(item[key])
                except (TypeError, ValueError):
                    raise EngineError("« %s » : « %s » doit être un nombre" % (pid, key))
        if spec.get("min") is not None and spec.get("max") is not None and spec["min"] > spec["max"]:
            raise EngineError("« %s » : min (%s) est plus grand que max (%s)" % (pid, spec["min"], spec["max"]))
    if ptype == "choice":
        options = item.get("options")
        if not isinstance(options, list) or not options:
            raise EngineError("« %s » : il faut une liste « options » non vide" % pid)
        spec["options"] = [str(o) for o in options]
    if "default" not in item:
        raise EngineError("« %s » : il manque « default »" % pid)
    spec["default"] = coerce_param(spec, item["default"])
    return spec


def normalize_params(raw) -> tuple[list[dict], list[str]]:
    """Les parametres d'un paquet, nettoyes -> (liste, avertissements). Un parametre invalide est mis de cote."""
    if raw is None:
        return [], []
    if not isinstance(raw, list):
        return [], ["« params » doit être une liste : ignoré"]
    specs, warnings, seen = [], [], set()
    for item in raw:
        try:
            spec = _param_spec(item)
        except EngineError as exc:
            warnings.append("paramètre ignoré : %s" % exc)
            continue
        if spec["id"] in seen:
            warnings.append("paramètre « %s » en double : ignoré" % spec["id"])
            continue
        seen.add(spec["id"])
        specs.append(spec)
    return specs, warnings


def _param_node_warnings(wf: dict, specs: list[dict]) -> list[str]:
    nodes = {str(k): v for k, v in (wf or {}).items() if isinstance(v, dict)}
    return ["paramètre « %s » : aucun noeud titré px:param:%s, il ne fera rien"
            % (spec["id"], spec["id"]) for spec in specs
            if _node_by_title(nodes, "px:param:%s" % spec["id"]) is None]


def check_param_values(engine: dict, given=None) -> dict:
    """Les valeurs des parametres du moteur : celles donnees, sinon le defaut. Erreur en francais sinon."""
    specs = engine.get("params") or []
    known = {spec["id"]: spec for spec in specs}
    given = dict(given or {})
    unknown = [str(k) for k in given if k not in known]
    if unknown:
        raise EngineError("paramètre inconnu : %s (paramètres de ce moteur : %s)"
                          % (", ".join(sorted(unknown)), ", ".join(known) or "aucun"))
    values = {}
    for spec in specs:
        raw = given.get(spec["id"])
        values[spec["id"]] = coerce_param(spec, spec["default"] if raw is None else raw)
    return values


def apply_param_values(wf: dict, engine: dict, values: dict) -> list[str]:
    """Ecrit chaque valeur dans l'input du noeud titre px:param:<id>. -> ids sans noeud (rien a ecrire)."""
    nodes = {str(k): v for k, v in (wf or {}).items() if isinstance(v, dict)}
    missing = []
    for spec in engine.get("params") or []:
        if spec["id"] not in (values or {}):
            continue
        nid = _node_by_title(nodes, "px:param:%s" % spec["id"])
        if nid is None:
            missing.append(spec["id"])
            continue
        node = nodes[nid]
        if not isinstance(node.get("inputs"), dict):
            node["inputs"] = {}
        node["inputs"][spec["input"]] = values[spec["id"]]
    return missing


# ---------------------------------------------------------------- patch du graph
def _set_text(wf: dict, node_id, text: str) -> None:
    node = (wf or {}).get(str(node_id))
    if not isinstance(node, dict):
        return
    ins = node.get("inputs")
    if not isinstance(ins, dict):
        ins = {}
        node["inputs"] = ins
    if isinstance(ins.get("text"), str):
        ins["text"] = text
    elif isinstance(ins.get("prompt"), str):
        ins["prompt"] = text
    elif "text" not in ins and "prompt" not in ins:
        ins["text"] = text


def _set_image(wf: dict, node_id, name: str) -> None:
    node = (wf or {}).get(str(node_id))
    if not isinstance(node, dict):
        return
    ins = node.get("inputs")
    if not isinstance(ins, dict):
        ins = {}
        node["inputs"] = ins
    ins["image"] = name


def patch_roles(wf: dict, roles: dict, text: str | None = None, negative: str | None = None,
                seed: int | None = None, image_name: str | None = None,
                start_name: str | None = None, size=None, frames: int | None = None,
                mask_name: str | None = None, last_name: str | None = None) -> dict:
    """Ecrit dans le graph : le texte, le texte negatif, la graine, la taille, les frames.

    Le graph est modifie sur place et renvoye (l'appelant en fait une copie avant).
    Chaque role absent est simplement ignore.
    """
    roles = roles or {}
    if text is not None:
        _set_text(wf, roles.get("prompt"), text)
    if negative is not None:
        _set_text(wf, roles.get("negative"), negative)
    if seed is not None:
        node = (wf or {}).get(str(roles.get("seed")))
        if isinstance(node, dict):
            ins = node.get("inputs")
            if not isinstance(ins, dict):
                ins = {}
                node["inputs"] = ins
            if "seed" in ins:
                ins["seed"] = int(seed)
            elif "noise_seed" in ins:
                ins["noise_seed"] = int(seed)
            else:
                ins["seed"] = int(seed)
    if image_name:
        _set_image(wf, roles.get("guide"), image_name)
    if start_name:
        _set_image(wf, roles.get("image"), start_name)
    if last_name:                    # px:last : la dernière image d'un graphe première/dernière (boucle)
        _set_image(wf, roles.get("last"), last_name)
    if mask_name:
        _set_image(wf, roles.get("mask"), mask_name)
    if size:
        node = (wf or {}).get(str(roles.get("size")))
        if isinstance(node, dict):
            ins = node.get("inputs")
            if not isinstance(ins, dict):
                ins = {}
                node["inputs"] = ins
            width, height = int(size[0]), int(size[1])
            if "width" in ins:
                ins["width"] = width
            if "height" in ins:
                ins["height"] = height
    if frames is not None:
        node = (wf or {}).get(str(roles.get("frames")))
        if isinstance(node, dict):
            ins = node.get("inputs")
            if not isinstance(ins, dict):
                ins = {}
                node["inputs"] = ins
            for key in FRAME_INPUT_KEYS:
                if key in ins:
                    ins[key] = int(frames)
                    break
    return wf


def patch_workflow(wf: dict, detected: dict, text: str | None = None, seed: int | None = None,
                   image_name: str | None = None) -> dict:
    """Ancienne entree : on traduit les noeuds detectes en roles puis on patche."""
    det = detected or {}
    roles = {"prompt": det.get("text_node"), "negative": det.get("negative_node"),
             "seed": det.get("seed_node"), "output": det.get("output_node"),
             "guide": det.get("image_node"), "image": det.get("image_node"),
             "size": None, "frames": None}
    return patch_roles(wf, roles, text=text, seed=seed, image_name=image_name)


def parse_workflow(json_text: str) -> dict:
    """Le JSON doit etre un workflow ComfyUI au format API : {node_id: {class_type, inputs}}."""
    if not isinstance(json_text, str) or not json_text.strip():
        raise EngineError("parametre 'json_text' manquant")
    try:
        data = json.loads(json_text)
    except ValueError as exc:
        raise EngineError("JSON invalide : %s" % exc)
    if isinstance(data, dict) and set(data.keys()) == {"prompt"} and isinstance(data["prompt"], dict):
        data = data["prompt"]
    if not isinstance(data, dict) or not data:
        raise EngineError("ce JSON n'est pas un workflow ComfyUI au format API "
                          "(attendu : un objet {numero de noeud: {class_type, inputs}})")
    for nid, node in data.items():
        if not isinstance(node, dict) or not node.get("class_type"):
            raise EngineError("noeud %r : il manque 'class_type' (workflow au format API ?)" % nid)
    return data


# ---------------------------------------------------------------- construction des moteurs
def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _refresh_status(engine: dict) -> dict:
    """L'etat du moteur : installe / manquant (fichiers ou custom_nodes) / en ligne (cloud)."""
    missing = [m for m in engine.get("models") or []
               if isinstance(m, dict) and not _model_present(m)]
    engine["missing"] = ["%s/%s" % (m.get("folder") or "", m.get("file") or "") for m in missing]
    # les custom_nodes manquants sont exposes a part : ils ne changent pas `status` (le contrat
    # des tests et de l'interface : « missing » parle des fichiers de modeles). L'interface les
    # affiche et propose « Preparer » des qu'il en manque un.
    missing_nodes = [n for n in engine.get("custom_nodes") or []
                     if isinstance(n, dict) and not _node_present(n.get("name") or "")]
    engine["missing_nodes"] = missing_nodes
    if missing:
        engine["status"] = "missing"
    elif engine.get("cloud"):
        engine["status"] = "online"
    else:
        engine["status"] = "installed"
    return engine


def _build_engine(eid: str, workflow: dict, source: str, slot: str | None = None,
                  label=None, notes=None, models=None, vram_gb=None, minutes=None,
                  cloud=None, archetype: str | None = None, params=None, tool: str | None = None,
                  pixelized: bool = False, custom_nodes=None) -> dict:
    archetype = resolve_archetype(archetype, slot, workflow)
    roles, warnings = detect_roles(workflow, archetype=archetype)
    specs, param_warnings = normalize_params(params)
    warnings = warnings + param_warnings + _param_node_warnings(workflow, specs)
    engine = {
        "id": eid,
        "archetype": archetype,
        "slot": ARCHETYPE_SLOT[archetype],
        "tool": (tool if tool in RETOUCH_TOOLS else guess_retouch_tool(workflow)) if archetype == "retouch" else None,
        "label": _label_dict(label) if label else {},
        "notes": _notes_dict(notes),
        "source": source,
        "workflow": workflow,
        "roles": roles,
        "params": specs,
        "models": models or [],
        "custom_nodes": _custom_nodes_from_meta(custom_nodes),
        "vram_gb": vram_gb,
        "minutes": minutes,
        "cloud": cloud if isinstance(cloud, dict) else None,
        "family": _family_of(workflow),
        # sorties deja en pixels (128 px, une palette par clip) : run_archetype ne les remet pas en pixels
        "pixelized": bool(pixelized),
        "warnings": warnings,
    }
    return _refresh_status(engine)


def load_builtin_workflow(name: str) -> dict:
    path = WORKFLOW_DIR / name
    if not path.is_file():
        raise EngineError("workflow manquant : %s" % name)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise EngineError("workflow invalide (%s) : %s" % (name, exc))


def _builtin_packages() -> list[tuple[str, Path]]:
    """Les paquets fournis : chaque *.pxwf.json du dossier workflows + le modele d'animation."""
    out = []
    for path in sorted(WORKFLOW_DIR.glob("*.pxwf.json")):
        out.append((path.name.split(".")[0], path))
    for rel, eid in BUILTIN_EXTRA_PACKAGES.items():
        out.append((eid, WORKFLOW_DIR / rel))
    return out


def builtin_engines() -> list[dict]:
    """Les moteurs fournis avec l'application : les paquets + les deux workflows nus."""
    out = []
    for eid, path in _builtin_packages():
        data = _read_json(path)
        if not isinstance(data, dict):
            continue
        meta = data.get("pixeliate") if isinstance(data.get("pixeliate"), dict) else {}
        wf = data.get("workflow") if isinstance(data.get("workflow"), dict) else {}
        if not wf:
            continue
        out.append(_build_engine(
            eid, wf, "builtin",
            slot=meta.get("slot") if meta.get("slot") in SLOTS else None,
            archetype=meta.get("archetype") if meta.get("archetype") in ARCHETYPES else None,
            params=meta.get("params"),
            label=meta.get("name"), notes=meta.get("notes"),
            models=_models_from_meta(meta.get("models")),
            custom_nodes=meta.get("custom_nodes"),
            vram_gb=meta.get("vram_gb"), minutes=_minutes_of(meta.get("minutes")),
            cloud=meta.get("cloud"), tool=meta.get("tool"), pixelized=meta.get("pixelized") is True))
    for defn in BARE_BUILTIN:
        wf = load_builtin_workflow(defn["file"])
        out.append(_build_engine(
            defn["id"], wf, "builtin", slot=defn["slot"], label=defn["label"], notes=defn["notes"],
            models=_models_from_refs(workflow_model_refs(wf), defn.get("licence", "à vérifier")),
            vram_gb=defn.get("vram_gb"), minutes=defn.get("minutes")))
    return out


def user_engines() -> list[dict]:
    """Les moteurs de l'utilisateur : les imports (dossier engines/) + les workflows deposes."""
    out = []
    taken = {e["id"] for e in builtin_engines()}

    for path in sorted(engines_dir().glob("*.json")):
        data = _read_json(path)
        if not isinstance(data, dict):
            continue
        eid = str(data.get("id") or path.stem)
        wf = data.get("workflow") if isinstance(data.get("workflow"), dict) else {}
        if not wf:
            continue
        out.append(_build_engine(
            eid, wf, "user",
            slot=data.get("slot") if data.get("slot") in SLOTS else None,
            archetype=data.get("archetype") if data.get("archetype") in ARCHETYPES else None,
            params=data.get("params"),
            label=data.get("label"), notes=data.get("notes"),
            models=data.get("models") or _models_from_refs(workflow_model_refs(wf)),
            custom_nodes=data.get("custom_nodes"),
            vram_gb=data.get("vram_gb"), minutes=data.get("minutes"), cloud=data.get("cloud"),
            tool=data.get("tool"), pixelized=data.get("pixelized") is True))
        taken.add(eid)

    for path in sorted(user_workflows_dir().glob("*.json")):
        data = _read_json(path)
        if not isinstance(data, dict):
            continue
        meta, wf, is_package = _split_package(data)
        if not wf:
            continue
        eid = safe_id(path.stem)
        base, counter = eid, 2
        while eid in taken:
            eid = "%s-%d" % (base, counter)
            counter += 1
        taken.add(eid)
        out.append(_build_engine(
            eid, wf, "user",
            slot=(meta.get("slot") if is_package and meta.get("slot") in SLOTS else None),
            archetype=(meta.get("archetype") if is_package and meta.get("archetype") in ARCHETYPES else None),
            params=(meta.get("params") if is_package else None),
            label=(meta.get("name") if is_package else None) or path.stem,
            notes=(meta.get("notes") if is_package else None),
            models=(_models_from_meta(meta.get("models")) if is_package
                    else _models_from_refs(workflow_model_refs(wf))),
            custom_nodes=(meta.get("custom_nodes") if is_package else None),
            vram_gb=(meta.get("vram_gb") if is_package else None),
            minutes=(_minutes_of(meta.get("minutes")) if is_package else None),
            cloud=(meta.get("cloud") if is_package else None),
            tool=(meta.get("tool") if is_package else None),
            pixelized=(is_package and meta.get("pixelized") is True)))
    return out


def all_engines() -> list[dict]:
    """Tous les moteurs : fournis d'abord, puis ceux de l'utilisateur."""
    return builtin_engines() + user_engines()


def list_engines() -> list[dict]:
    """Tous les moteurs (fournis d'abord, puis importes), avec leur etat d'installation."""
    return [public_engine(engine) for engine in all_engines()]


def get_engine(engine_id: str) -> dict:
    """Le moteur interne (avec son workflow et ses roles). Erreur si l'id est inconnu."""
    eid = str(engine_id or "").strip()
    if not eid:
        raise EngineError("moteur manquant")
    for engine in all_engines():
        if engine.get("id") == eid:
            return engine
    raise EngineError("moteur inconnu : %s" % eid)


def known_engine_ids() -> set:
    return {e["id"] for e in all_engines()}


# ---------------------------------------------------------------- import / retrait
def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return text or "workflow"


def safe_id(text: str) -> str:
    """Un id d'engine lisible : on garde les lettres, chiffres, point, tiret et souligne."""
    text = re.sub(r"[^A-Za-z0-9._-]+", "-", str(text or "")).strip("-.")
    return text or "workflow"


def _is_ui_workflow(data) -> bool:
    """Le format « Save » de ComfyUI (nodes + links) : refuse."""
    if not isinstance(data, dict):
        return False
    return isinstance(data.get("nodes"), list) or isinstance(data.get("links"), list)


def _split_package(data) -> tuple[dict, dict, bool]:
    """-> (meta, workflow, est_un_paquet)."""
    if isinstance(data.get("pixeliate"), dict) and isinstance(data.get("workflow"), dict):
        return data["pixeliate"], data["workflow"], True
    if isinstance(data.get("prompt"), dict):
        data = data["prompt"]
    wf = {str(k): v for k, v in data.items() if isinstance(v, dict)}
    for nid, node in wf.items():
        if not node.get("class_type"):
            raise EngineError("noeud %r : il manque 'class_type' (workflow au format API ?)" % nid)
    return {}, wf, False


def import_workflow(json_text: str, label=None, slot=None, dry_run: bool = False, archetype=None):
    """-> (moteur, slot devine, roles, roles manquants, avertissements).

    Accepte un paquet Pixeliate ou un export API de ComfyUI. L'archetype : celui du paquet, sinon celui
    qu'on demande (archetype, ou slot de v1), sinon celui qu'on devine dans le fichier.
    """
    if not isinstance(json_text, str) or not json_text.strip():
        raise EngineError("parametre 'json_text' manquant")
    try:
        data = json.loads(json_text)
    except ValueError as exc:
        raise EngineError("JSON invalide : %s" % exc)
    if _is_ui_workflow(data):
        raise EngineError(UI_FORMAT_MESSAGE)

    meta, wf, is_package = _split_package(data)
    if not wf:
        raise EngineError("ce JSON n'est pas un workflow ComfyUI au format API "
                          "(attendu : un objet {numero de noeud: {class_type, inputs}})")

    pkg_arch = meta.get("archetype") if is_package else None
    if pkg_arch is not None and pkg_arch not in ARCHETYPES:
        raise EngineError("archétype inconnu dans le paquet : %s (%s)" % (pkg_arch, ", ".join(ARCHETYPES)))
    declared = pkg_arch or (ARCHETYPE_OF_SLOT.get(meta.get("slot")) if is_package else None)
    asked = archetype if archetype in ARCHETYPES else ARCHETYPE_OF_SLOT.get(slot)
    warnings = []
    if declared and asked and declared != asked:
        warnings.append("le paquet annonce l'archétype « %s » : il est gardé" % declared)
    final = declared or asked or guess_archetype(wf)

    roles, _role_warnings = detect_roles(wf, archetype=final)
    missing = missing_roles(roles, archetype=final)
    if missing:
        raise EngineError("rôles manquants pour un moteur « %s » : %s" % (final, roles_text(missing)))
    tool = None
    if final == "retouch":
        tool = (meta.get("tool") if is_package else None) or guess_retouch_tool(wf)
        if tool not in RETOUCH_TOOLS:
            raise EngineError("outil de retouche inconnu : %s (%s)" % (tool, ", ".join(RETOUCH_TOOLS)))

    labels = _label_dict(label or (meta.get("name") if is_package else None))
    base = "user_" + slugify(labels.get("fr") or labels.get("en") or "workflow")
    engine_id = base
    taken = {e["id"] for e in all_engines()}
    counter = 2
    while engine_id in taken:
        engine_id = "%s-%d" % (base, counter)
        counter += 1

    engine = _build_engine(
        engine_id, wf, "user", archetype=final, label=labels,
        notes=(meta.get("notes") if is_package else None),
        models=(_models_from_meta(meta.get("models")) if is_package
                else _models_from_refs(workflow_model_refs(wf))),
        custom_nodes=(meta.get("custom_nodes") if is_package else None),
        vram_gb=(meta.get("vram_gb") if is_package else None),
        minutes=(_minutes_of(meta.get("minutes")) if is_package else None),
        cloud=(meta.get("cloud") if is_package else None),
        params=(meta.get("params") if is_package else None),
        tool=tool, pixelized=(is_package and meta.get("pixelized") is True))
    warnings.extend(engine.get("warnings") or [])       # roles + parametres (meme archetype)

    if not dry_run:
        directory = engines_dir()
        directory.mkdir(parents=True, exist_ok=True)
        saved = {k: engine[k] for k in ("id", "archetype", "slot", "label", "notes", "models", "custom_nodes",
                                        "vram_gb", "minutes", "cloud", "workflow", "roles", "params", "tool",
                                        "pixelized")}
        saved["created"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        (directory / ("%s.json" % engine_id)).write_text(
            json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")
    # une retouche n'a pas de slot de v1 qui compte : son slot est « image » (un px:image ne veut pas dire video)
    slot_out = ARCHETYPE_SLOT["retouch"] if final == "retouch" else guess_slot(wf)
    return engine, slot_out, roles, missing, warnings


def remove_engine(engine_id: str) -> bool:
    """Retire un moteur importe par l'utilisateur (les moteurs fournis ne se retirent pas)."""
    eid = str(engine_id or "").strip()
    if not eid:
        raise EngineError("parametre 'id' manquant")
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", eid) or ".." in eid:
        raise EngineError("id de moteur invalide : %s" % eid)
    if any(engine.get("id") == eid for engine in builtin_engines()):
        raise EngineError("on ne retire pas un moteur fourni avec l'application (%s)" % eid)
    path = engines_dir() / ("%s.json" % eid)
    if not path.is_file():
        raise EngineError("moteur inconnu : %s" % eid)
    path.unlink()
    # un flux qui pointait sur ce moteur retombe sur le moteur par defaut
    flows = load_flows()
    changed = False
    for key, cfg in flows.items():
        if not isinstance(cfg, dict):
            continue
        if cfg.get("draw") == eid:
            cfg["draw"] = DEFAULT_ENGINE
            changed = True
        if cfg.get("animate") == eid:
            cfg["animate"] = DEFAULT_ANIMATE
            changed = True
    archetypes = flows.get("archetypes") if isinstance(flows.get("archetypes"), dict) else {}
    for name, value in list(archetypes.items()):
        if value == eid:
            archetypes[name] = DEFAULT_FLOWS["archetypes"].get(name)
            changed = True
    retouch = flows.get("retouch") if isinstance(flows.get("retouch"), dict) else {}
    for tool, value in list(retouch.items()):
        if value == eid:
            retouch[tool] = DEFAULT_RETOUCH.get(tool)
            changed = True
    if changed:
        _write_flows(flows)
    return True


# ---------------------------------------------------------------- flux (choix par etape)
def load_flows() -> dict:
    """Les choix de moteur par flux : les defauts, merge avec <user dir>/flows.json."""
    flows = copy.deepcopy(DEFAULT_FLOWS)
    path = flows_path()
    if path.is_file():
        data = _read_json(path)
        if isinstance(data, dict):
            for key, cfg in data.items():
                if not isinstance(cfg, dict):
                    continue
                current = flows.setdefault(key, {})
                for name, value in cfg.items():
                    if name in ("draw", "animate") and not value:
                        continue
                    current[name] = value
    return flows


def _write_flows(flows: dict) -> None:
    path = flows_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(flows, ensure_ascii=False, indent=1), encoding="utf-8")


_KIND_FR = {"image": "d'image", "views": "de vues (8 directions)",
            "animation": "d'animation", "creature": "de créature animée", "retouch": "de retouche"}
_TOOL_FR = {"inpaint": "remplir une zone (inpainting)", "upscale": "agrandir",
            "remove_background": "retirer le fond"}


def _known_engine(known: dict, eid: str) -> dict:
    engine = known.get(eid)
    if engine is None:
        raise EngineError("moteur inconnu : %s" % eid)
    return engine


def _clean_archetypes(raw, known: dict) -> dict:
    """Le choix de moteur par archetype : chaque moteur doit etre de cet archetype (null = aucun)."""
    if not isinstance(raw, dict):
        raise EngineError("'archetypes' doit être un objet : {image: id, views: id, animation: id, creature: id}")
    clean = {}
    for name, value in raw.items():
        if name not in ARCHETYPES:
            raise EngineError("archétype inconnu : %s (%s)" % (name, ", ".join(ARCHETYPES)))
        if value is None or not str(value).strip() or name == "retouch":
            clean[name] = None                          # la retouche se choisit par outil (cle « retouch »)
            continue
        eid = str(value).strip()
        engine = _known_engine(known, eid)
        if engine.get("archetype") != name:
            raise EngineError("moteur « %s » : c'est un moteur %s, il ne peut pas servir l'archétype %s"
                              % (eid, _KIND_FR.get(engine.get("archetype"), "inconnu"), name))
        clean[name] = eid
    return clean


def save_flows(flows) -> dict:
    """Enregistre les choix de moteur par flux (l'archetype du moteur doit correspondre)."""
    if not isinstance(flows, dict):
        raise EngineError("'flows' doit etre un objet : {monster: {draw: id}, ...}")
    known = {e["id"]: e for e in all_engines()}
    clean = {}
    for key, cfg in flows.items():
        if key in ("archetypes", "retouch"):
            continue                                   # traites plus bas
        if not isinstance(cfg, dict):
            raise EngineError("flux « %s » : il faut un objet" % key)
        cfg = dict(cfg)
        draw = cfg.get("draw")
        if draw is not None and str(draw).strip():
            draw = str(draw).strip()
            engine = _known_engine(known, draw)
            if engine.get("archetype") != "image":
                raise EngineError("moteur « %s » : c'est un moteur %s, il ne peut pas dessiner une image"
                                  % (draw, _KIND_FR.get(engine.get("archetype"), "inconnu")))
            cfg["draw"] = draw
        animate = cfg.get("animate")
        if animate is not None and str(animate).strip():
            animate = str(animate).strip()
            engine = _known_engine(known, animate)
            if engine.get("archetype") != "animation":
                raise EngineError("moteur « %s » : c'est un moteur %s, il ne peut pas animer un calque"
                                  % (animate, _KIND_FR.get(engine.get("archetype"), "inconnu")))
            cfg["animate"] = animate
        clean[str(key)] = cfg
    if "archetypes" in flows:
        clean["archetypes"] = _clean_archetypes(flows["archetypes"], known)
    if "retouch" in flows:
        clean["retouch"] = _clean_retouch(flows["retouch"], known)
    _write_flows(clean)
    return clean


def _clean_retouch(raw, known: dict) -> dict:
    """Le moteur de chaque outil de retouche : un moteur de retouche, pour cet outil (null = le defaut)."""
    if not isinstance(raw, dict):
        raise EngineError("'retouch' doit être un objet : {inpaint: id, upscale: id, remove_background: id}")
    clean = dict(DEFAULT_RETOUCH)
    for tool, value in raw.items():
        if tool not in RETOUCH_TOOLS:
            raise EngineError("outil de retouche inconnu : %s (%s)" % (tool, ", ".join(RETOUCH_TOOLS)))
        if value is None or not str(value).strip():
            clean[tool] = DEFAULT_RETOUCH[tool]
            continue
        eid = str(value).strip()
        engine = _known_engine(known, eid)
        if engine.get("archetype") != "retouch" or engine.get("tool") != tool:
            raise EngineError("moteur « %s » : il ne peut pas servir à « %s » (%s)"
                              % (eid, tool, _TOOL_FR[tool]))
        clean[tool] = eid
    return clean


def flow_engine(flow: str = "image") -> str:
    """Le moteur choisi pour un flux (par defaut : krea2_q2 / wan22_i2v_14b)."""
    cfg = load_flows().get(flow) or {}
    key = "animate" if str(flow) == "animate" else "draw"
    value = str(cfg.get(key) or "").strip()
    if value and value in known_engine_ids():
        return value
    return DEFAULT_ANIMATE if key == "animate" else DEFAULT_ENGINE


def archetype_engine(archetype: str) -> str | None:
    """Le moteur choisi pour un archetype (None : aucun moteur fourni pour lui : views, creature)."""
    if archetype not in ARCHETYPES:
        raise EngineError("archétype inconnu : %s" % archetype)
    value = str((load_flows().get("archetypes") or {}).get(archetype) or "").strip()
    known = {e["id"]: e for e in all_engines()}
    if value and value in known and known[value].get("archetype") == archetype:
        return value
    return DEFAULT_FLOWS["archetypes"].get(archetype)


def retouch_engine(tool: str) -> str:
    """Le moteur de retouche de cet outil (inpaint | upscale | remove_background) : le choix, sinon le defaut."""
    if tool not in RETOUCH_TOOLS:
        raise EngineError("outil de retouche inconnu : %s (%s)" % (tool, ", ".join(RETOUCH_TOOLS)))
    value = str((load_flows().get("retouch") or {}).get(tool) or "").strip()
    known = {e["id"]: e for e in all_engines()}
    if value and value in known and known[value].get("archetype") == "retouch" and known[value].get("tool") == tool:
        return value
    return DEFAULT_RETOUCH[tool]


# ---------------------------------------------------------------- runner generique
def _comfy_error_text(body: str) -> str:
    """ComfyUI's 400 body -> 'node 9 (VAEDecode): Required input is missing: vae' lines (max 4)."""
    try:
        data = json.loads(body)
    except ValueError:
        return body[:400]
    lines = []
    err = data.get("error") or {}
    if err.get("message"):
        lines.append(str(err["message"]))
    for nid, ne in (data.get("node_errors") or {}).items():
        for e in (ne.get("errors") or [])[:2]:
            lines.append("nœud %s (%s) : %s %s" % (nid, ne.get("class_type", "?"), e.get("message", ""),
                                                 e.get("details", "")))
    return " | ".join(lines[:4]) or body[:400]


def _post_json(path: str, payload: dict) -> dict:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(comfy_live.comfy_url() + path, data=data,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def _get_json(path: str) -> dict:
    with urllib.request.urlopen(comfy_live.comfy_url() + path, timeout=60) as r:
        return json.load(r)


def _fetch_raw(entry: dict) -> bytes:
    """Les octets d'une image de sortie (l'URL du runner live)."""
    entry = dict(entry or {})
    entry.setdefault("type", "output")
    return comfy_live.fetch_raw(entry)


def _fetch_image(entry: dict):
    from PIL import Image
    return Image.open(io.BytesIO(_fetch_raw(entry))).convert("RGBA")


def _frames_from_bytes(raw: bytes) -> list:
    """Les frames d'un GIF / WEBP / APNG (PIL)."""
    from PIL import Image, ImageSequence
    im = Image.open(io.BytesIO(raw))
    frames = []
    try:
        for frame in ImageSequence.Iterator(im):
            frames.append(frame.convert("RGBA"))
    except (EOFError, OSError):
        frames = []
    if not frames:
        frames = [im.convert("RGBA")]
    return frames


def _frames_from_video(raw: bytes) -> list:
    """Les frames d'une video MP4 (PyAV)."""
    try:
        import av
    except ImportError:
        raise EngineError("sortie vidéo MP4 : ajoute un nœud SaveImage titré px:output")
    frames = []
    with av.open(io.BytesIO(raw)) as container:
        for frame in container.decode(video=0):
            frames.append(frame.to_image().convert("RGBA"))
    return frames


def _node_frames(node_out: dict) -> list:
    """Les images / frames d'UN noeud de sortie (batch, GIF ou video)."""
    images = []
    for entry in node_out.get("images") or []:
        images.append(_fetch_image(entry))
    for entry in node_out.get("gifs") or []:
        images.extend(_frames_from_bytes(_fetch_raw(entry)))
    for entry in node_out.get("videos") or []:
        images.extend(_frames_from_video(_fetch_raw(entry)))
    return images


def collect_outputs(outputs: dict) -> list:
    """Les images / frames produits par le workflow (batch, GIF ou video)."""
    images = []
    for node_out in (outputs or {}).values():
        if isinstance(node_out, dict):
            images.extend(_node_frames(node_out))
    return images


def collect_clips(wf: dict, outputs: dict, default_clip: str = "image") -> dict:
    """Les sorties titrees px:out par clip et par direction -> {clip: {DIR: [images]}}.

    px:out (ou px:output)        -> default_clip, direction S
    px:out:<clip>:<DIR>          -> ce clip, cette direction
    Les noeuds sans titre px:out (apercus PxPreview, sorties annexes) ne comptent pas. Si le graph n'a
    aucun titre px:out, on prend toutes les sorties comme avant (default_clip, S).
    """
    nodes = {str(k): v for k, v in (wf or {}).items() if isinstance(v, dict)}
    targets = {}
    for nid, node in nodes.items():
        parsed = parse_out_title(_title_of(node))
        if parsed:
            targets[nid] = parsed
    if not targets:
        images = collect_outputs(outputs)
        return {default_clip: {"S": images}} if images else {}
    clips = {}
    for nid, node_out in (outputs or {}).items():
        target = targets.get(str(nid))
        if target is None or not isinstance(node_out, dict):
            continue
        clip, direction = target
        if clip == "default":
            clip = default_clip
        frames = _node_frames(node_out)
        if frames:
            clips.setdefault(clip, {}).setdefault(direction, []).extend(frames)
    return clips


def run_workflow(wf: dict, timeout: float = 2400.0, job=None, night: bool = False) -> dict:
    """Envoie le graph a ComfyUI et l'ecoute en direct : -> les sorties de l'historique.

    Le runner en direct (comfy_live) ecoute le websocket : apercus intermediaires
    (partial) et questions du graph (ask) remontent au job.
    """
    try:
        return comfy_live.run_live(wf, job=job, night=night, timeout=timeout)
    except comfy_live.ComfyLiveError as exc:
        raise EngineError(str(exc)) from exc


def _upload_image(image, name: str | None = None) -> str:
    """Envoie une image a ComfyUI (l'URL du runner live)."""
    return krea_support.upload_image(image, name, comfy_live.comfy_url())


def run_engine_graph(engine: dict, guide=None, start_image=None, words: str | None = None,
                     negative: str | None = None, seed: int | None = None, size=None,
                     frames: int | None = None, params: dict | None = None, timeout: float = 2400.0,
                     job=None, night: bool = False, mask=None, last_image=None) -> tuple[dict, dict]:
    """Prepare le graph du moteur, l'envoie, l'ecoute -> (graph envoye, sorties par noeud).

    guide       : l'image du guide du corps (image, views, creature)
    start_image : l'image de depart de l'animation (animation), ou la picture a retoucher (retouch)
    mask        : le masque de la retouche (retouch, px:mask : le blanc = la zone a changer)
    params      : les valeurs des parametres (check_param_values) -> ecrites dans les noeuds px:param:<id>
    job         : le job qui recoit les apercus (partial) et les questions (ask)
    night       : run de nuit (les questions sans reponse prennent leur defaut)
    """
    wf = copy.deepcopy(engine.get("workflow") or {})
    if not wf:
        raise EngineError("le moteur %s n'a pas de workflow" % engine.get("id"))
    roles = engine.get("roles")
    if not isinstance(roles, dict) or not roles.get("output"):
        roles, _ = detect_roles(wf, engine.get("slot"), archetype=engine.get("archetype"))
    if guide is not None:
        image = guide
        if not hasattr(image, "convert"):
            from PIL import Image
            image = Image.open(image)
        patch_roles(wf, roles, image_name=_upload_image(image))
    if start_image is not None:
        image = start_image
        if not hasattr(image, "convert"):
            from PIL import Image
            image = Image.open(image)
        start_name = _upload_image(image)
        patch_roles(wf, roles, start_name=start_name)
        # px:last (première/dernière image) sans image de fin fournie : la même que la première, donc une boucle
        if roles.get("last") and last_image is None:
            last_image = start_name
    if last_image is not None:
        if isinstance(last_image, str):          # deja un nom envoye (la boucle : start_name)
            patch_roles(wf, roles, last_name=last_image)
        else:
            image = last_image
            if not hasattr(image, "convert"):
                from PIL import Image
                image = Image.open(image)
            patch_roles(wf, roles, last_name=_upload_image(image))
    if mask is not None:
        if not hasattr(mask, "convert"):
            from PIL import Image
            mask = Image.open(mask)
        patch_roles(wf, roles, mask_name=_upload_image(mask))
    patch_roles(wf, roles, text=words, negative=negative, seed=seed, size=size, frames=frames)
    if params:
        missing = apply_param_values(wf, engine, params)
        if missing and job is not None and hasattr(job, "log"):
            job.log("paramètre(s) sans noeud px:param (ignorés) : %s" % ", ".join(missing))
    if job is None:
        outputs = run_workflow(wf, timeout=timeout)
    else:
        outputs = run_workflow(wf, timeout=timeout, job=job, night=night)
    return wf, outputs


def run_engine(engine: dict, guide=None, start_image=None, words: str | None = None,
               negative: str | None = None, seed: int | None = None, size=None,
               frames: int | None = None, timeout: float = 2400.0,
               job=None, night: bool = False, params: dict | None = None) -> list:
    """LE runner (images a plat) : on prepare le graph du moteur, on l'envoie, on recupere les images.

    Voir run_engine_graph pour les arguments ; retourne la liste plate des images de toutes les sorties.
    """
    _wf, outputs = run_engine_graph(engine, guide=guide, start_image=start_image, words=words,
                                    negative=negative, seed=seed, size=size, frames=frames,
                                    params=params, timeout=timeout, job=job, night=night)
    images = collect_outputs(outputs)
    if not images:
        raise EngineError("le workflow n'a produit aucune image")
    return images
