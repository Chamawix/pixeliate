"""Les noeuds Pixeliate pour ComfyUI.

PxPreview  montre une image intermediaire dans le chat de Pixeliate.
PxAsk      pose une question au chat et attend la reponse.

Chaine 3D en noeuds, lot A (blob) : PxBlobBody (Corps), PxBlobGeometry (Geometrie),
PxSplitMirror (Decouper / miroir) et PxText (texte partage). Lot B : PxBlobFit (Recaler) et
PxBlobWarp (Deformer, un clip idle ou hop). Les noeuds blob passent par la passerelle px3d_bridge.py
(src-tauri/jobs) ; PxSplitMirror est du numpy pur.

Le pack parle avec Pixeliate par le websocket de ComfyUI :
  - envoi   "pixeliate.preview"  {node, label, images}
  - envoi   "pixeliate.ask"      {ask_id, node, mode, question, options, default, timeout_s, images}
  - envoi   "pixeliate.ask_timeout" {ask_id, answer}
  - reponse POST /pixeliate/answer {ask_id, answer}
  - etat    GET  /pixeliate/ping   {pack, version}

Sans Pixeliate (workflow lance depuis la page de ComfyUI), PxAsk repond
tout de suite avec sa valeur par defaut : le graph ne fait jamais de pause.
"""
from __future__ import annotations

import os
import sys
import threading
import uuid

import numpy as np
from PIL import Image

try:                                      # ComfyUI
    import folder_paths
except Exception:                         # pragma: no cover - hors ComfyUI
    folder_paths = None

try:                                      # ComfyUI
    from aiohttp import web
    from server import PromptServer
except Exception:                         # pragma: no cover - hors ComfyUI
    web = None
    PromptServer = None


PACK_NAME = "comfyui-pixeliate"
PACK_VERSION = 1
MODES = ["confirm", "choose", "text", "option"]
REDO = "pixeliate:redo"

# Les questions en attente : ask_id -> {"event": Event, "answer": str|None}
_PENDING = {}
_PENDING_LOCK = threading.Lock()
_ROUTES_ADDED = False


# ---------------------------------------------------------------- utilitaires
def _server():
    return PromptServer.instance if PromptServer is not None else None


def _send(event, payload):
    """Pousse un evenement vers Pixeliate (par le websocket de ComfyUI)."""
    srv = _server()
    if srv is None:
        return False
    try:
        srv.send_sync(event, payload)
        return True
    except Exception:                     # noqa: BLE001 - le pack ne doit jamais casser le graph
        return False


def _first(value, default=None):
    """INPUT_IS_LIST : les entrees arrivent dans des listes d'un element."""
    if isinstance(value, (list, tuple)):
        return value[0] if value else default
    return value if value is not None else default


def _image_list(images):
    """L'entree IMAGE (tensor [B,H,W,C], liste de tensors ou une image) -> liste d'images."""
    if images is None:
        return []
    if hasattr(images, "shape") and getattr(images, "ndim", 0) == 4:
        return [images[i] for i in range(int(images.shape[0]))]
    if isinstance(images, (list, tuple)):
        out = []
        for item in images:
            out.extend(_image_list(item))
        return out
    return [images]


def _to_pil(image):
    """IMAGE (torch ou numpy) -> PIL.Image."""
    if hasattr(image, "detach"):
        array = image.detach().cpu().numpy()
    elif hasattr(image, "numpy") and not isinstance(image, np.ndarray):
        array = image.numpy()
    else:
        array = np.asarray(image)
    array = np.clip(np.asarray(array, dtype=np.float32) * 255.0, 0, 255).astype(np.uint8)
    if array.ndim == 2:
        array = array[:, :, None]
    if array.shape[2] == 1:
        array = np.repeat(array, 3, axis=2)
    if array.shape[2] > 3:
        array = array[:, :, :3]
    return Image.fromarray(array)


def _save_temp(images, prefix):
    """Ecrit les images dans le dossier temp de ComfyUI (comme PreviewImage)."""
    entries = []
    if folder_paths is None:
        return entries
    temp_dir = folder_paths.get_temp_directory()
    try:
        os.makedirs(temp_dir, exist_ok=True)
    except OSError:
        return entries
    for i, image in enumerate(_image_list(images)):
        try:
            name = "%s_%s_%03d.png" % (prefix, uuid.uuid4().hex[:10], i)
            _to_pil(image).save(os.path.join(temp_dir, name), compress_level=1)
        except Exception:                 # noqa: BLE001
            continue
        entries.append({"filename": name, "subfolder": "", "type": "temp"})
    return entries


def _select(images, indices):
    """Garde certaines images du lot (tensor [B,H,W,C] ou liste)."""
    if images is None or not indices:
        return images
    if hasattr(images, "index_select") and getattr(images, "ndim", 0) == 4:
        import torch
        idx = torch.tensor(list(indices), dtype=torch.long, device=images.device)
        return images.index_select(0, idx)
    if isinstance(images, (list, tuple)):
        return [images[i] for i in indices if 0 <= i < len(images)]
    return images


def _options_list(text):
    """La liste des options : une chaine separee par des virgules."""
    if not text:
        return []
    if isinstance(text, (list, tuple)):
        return [str(t).strip() for t in text if str(t).strip()]
    return [part.strip() for part in str(text).split(",") if part.strip()]


# ---------------------------------------------------------------- reponses
def _redo_requested(answer):
    return str(answer or "").strip().lower() in ("redo", "refaire", "recommencer", "again")


def _chosen_indices(answer, count):
    """'2' ou '1,3' -> les indices choisis dans le lot."""
    out = []
    for part in str(answer or "").replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            value = int(part)
        except ValueError:
            continue
        if 0 <= value < count and value not in out:
            out.append(value)
    return out


def _option_index(answer, options):
    """L'option choisie : par son texte, ou par sa position (1-based comme les boutons)."""
    text = str(answer or "").strip()
    if not text:
        return -1, ""
    for i, option in enumerate(options):
        if option.strip().lower() == text.lower():
            return i, option
    if text.isdigit():
        value = int(text)
        if 1 <= value <= len(options):
            return value - 1, options[value - 1]
        if 0 <= value < len(options):
            return value, options[value]
    return -1, text


# ---------------------------------------------------------------- PxPreview
class PxPreview:
    """Montre une image intermediaire dans le chat de Pixeliate."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "images": ("IMAGE",),
                "label": ("STRING", {"default": "", "multiline": False}),
            },
            "hidden": {
                "prompt": "PROMPT",
                "extra_pnginfo": "EXTRA_PNGINFO",
                "unique_id": "UNIQUE_ID",
            },
        }

    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("images",)
    FUNCTION = "preview"
    OUTPUT_NODE = True
    CATEGORY = "Pixeliate"
    DESCRIPTION = "Montre l'image dans le chat de Pixeliate (apercu intermediaire)."

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        """Toujours rejouer : un apercu ne se reutilise pas d'un run a l'autre."""
        return float("NaN")

    def preview(self, images, label="", prompt=None, extra_pnginfo=None, unique_id=None):
        label = _first(label, "") or ""
        unique_id = _first(unique_id, None)
        entries = _save_temp(images, "px_preview")
        _send("pixeliate.preview", {"node": unique_id, "label": label, "images": entries})
        return {"ui": {"images": entries}, "result": (images,)}


# ---------------------------------------------------------------- PxAsk
class PxAsk:
    """Pose une question au chat de Pixeliate et attend la reponse."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "mode": (MODES, {"default": "confirm"}),
                "question": ("STRING", {"default": "", "multiline": True}),
                "options": ("STRING", {"default": "", "multiline": False}),
                "default": ("STRING", {"default": "", "multiline": False}),
                "timeout_s": ("INT", {"default": 0, "min": 0, "max": 86400, "step": 1}),
            },
            "optional": {
                "images": ("IMAGE",),
            },
            "hidden": {
                "prompt": "PROMPT",
                "extra_pnginfo": "EXTRA_PNGINFO",
                "unique_id": "UNIQUE_ID",
            },
        }

    RETURN_TYPES = ("IMAGE", "STRING", "INT")
    RETURN_NAMES = ("images", "answer", "index")
    FUNCTION = "ask"
    OUTPUT_NODE = True
    CATEGORY = "Pixeliate"
    DESCRIPTION = "Pose une question dans le chat de Pixeliate et attend la reponse."

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        """Toujours rejouer : une question posee une fois n'est pas une reponse reutilisable."""
        return float("NaN")

    def ask(self, mode="confirm", question="", options="", default="", timeout_s=0,
            images=None, prompt=None, extra_pnginfo=None, unique_id=None):
        mode = str(_first(mode, "confirm") or "confirm")
        question = _first(question, "") or ""
        options_text = _first(options, "") or ""
        default = _first(default, "") or ""
        timeout_s = int(_first(timeout_s, 0) or 0)
        unique_id = _first(unique_id, None)
        option_list = _options_list(options_text)

        pixeliate = None
        extra = _first(extra_pnginfo, None)
        if isinstance(extra, dict):
            candidate = extra.get("pixeliate")
            if isinstance(candidate, dict):
                pixeliate = candidate

        if pixeliate is None:
            # Lance depuis la page de ComfyUI : on repond tout de suite, le graph ne fait pas de pause.
            return self._answer(mode, default, option_list, images, default)

        night = bool(pixeliate.get("night"))
        wait_for = timeout_s
        if night:
            wait_for = 5 if wait_for <= 0 else min(wait_for, 5)

        ask_id = uuid.uuid4().hex
        entry = {"event": threading.Event(), "answer": None}
        with _PENDING_LOCK:
            _PENDING[ask_id] = entry
        try:
            entries = _save_temp(images, "px_ask")
            _send("pixeliate.ask", {
                "ask_id": ask_id,
                "node": unique_id,
                "mode": mode,
                "question": question,
                "options": option_list,
                "default": default,
                "timeout_s": timeout_s,
                "images": entries,
            })
            got = entry["event"].wait(wait_for if wait_for > 0 else None)
            if got:
                answer = entry["answer"]
            else:
                answer = default
                _send("pixeliate.ask_timeout", {"ask_id": ask_id, "answer": default})
        finally:
            with _PENDING_LOCK:
                _PENDING.pop(ask_id, None)

        if _redo_requested(answer):
            raise RuntimeError("%s : l'utilisateur demande une autre image" % REDO)
        return self._answer(mode, answer, option_list, images, default)

    def _answer(self, mode, answer, options, images, default=""):
        """Applique la reponse : -> (images, answer, index)."""
        text = "" if answer is None else str(answer)
        if mode == "choose":
            batch = _image_list(images)
            indices = _chosen_indices(text, len(batch))
            if not indices:
                indices = _chosen_indices(default, len(batch))
            if not indices:
                indices = [0] if batch else []
            out_images = _select(images, indices)
            index = indices[0] if indices else -1
            return (out_images, text, index)
        if mode == "option":
            index, label = _option_index(text, options)
            return (images, label, index)
        # confirm et text : les images passent, la reponse est le texte
        return (images, text, -1)


# ---------------------------------------------------------------- routes
def _answer_route_data(ask_id, answer):
    with _PENDING_LOCK:
        entry = _PENDING.get(ask_id)
    if entry is None:
        return False
    entry["answer"] = answer
    entry["event"].set()
    return True


def register_routes():
    """Branche POST /pixeliate/answer et GET /pixeliate/ping sur le serveur."""
    global _ROUTES_ADDED
    srv = _server()
    if srv is None or web is None:
        return False
    if _ROUTES_ADDED:
        return True
    routes = srv.routes

    @routes.post("/pixeliate/answer")
    async def pixeliate_answer(request):
        try:
            data = await request.json()
        except Exception:                 # noqa: BLE001
            data = {}
        ask_id = str((data or {}).get("ask_id") or "")
        answer = (data or {}).get("answer")
        if answer is None:
            answer = ""
        if not _answer_route_data(ask_id, answer):
            return web.json_response({"ok": False, "error": "ask_id inconnu : %s" % ask_id},
                                     status=404)
        return web.json_response({"ok": True, "ask_id": ask_id})

    @routes.get("/pixeliate/ping")
    async def pixeliate_ping(request):
        return web.json_response({"pack": PACK_NAME, "version": PACK_VERSION})

    _ROUTES_ADDED = True
    return True


register_routes()


# ---------------------------------------------------------------- chaine 3D en noeuds (lot A, blob)
# Les noeuds Corps, Geometrie et Decouper passent par la passerelle px3d_bridge.py (src-tauri/jobs) :
# elle lance les scripts existants dans l'interpreteur du projet. Pas de GPU ici (numpy et scripts blob).
PX3D_DIRS8 = ("S", "SE", "E", "NE", "N", "NW", "W", "SW")
PX3D_LAYOUTS = ["sheet5", "blob7"]
PX3D_CLIPS = ["idle", "hop"]                  # lot B : les deux clips animes du blob
_PX3D = None
_PX3D_ERROR = None
def _jobs_dir():
    """Le dossier jobs/ de l'app : _paths.json (ecrit par l'app) d'abord, sinon les dispositions connues
    (checkout: ../src-tauri/jobs ; installation: <app>/jobs)."""
    here = os.path.dirname(os.path.realpath(__file__))
    try:
        import json
        with open(os.path.join(here, "_paths.json"), encoding="utf-8") as f:
            jobs = (json.load(f) or {}).get("jobs")
        if jobs and os.path.isdir(jobs):
            return os.path.normpath(jobs)
    except (OSError, ValueError):
        pass
    for cand in (os.path.join(here, "..", "src-tauri", "jobs"), os.path.join(here, "..", "jobs")):
        if os.path.isdir(cand):
            return os.path.normpath(cand)
    return os.path.normpath(os.path.join(here, "..", "src-tauri", "jobs"))


_JOBS_DIR = _jobs_dir()
if _JOBS_DIR not in sys.path:
    sys.path.append(_JOBS_DIR)
try:
    import px3d_bridge as _PX3D
except Exception as _exc:                 # noqa: BLE001 - le pack reste charge (PxPreview, PxAsk)
    _PX3D_ERROR = "passerelle px3d_bridge introuvable (%s) : %s" % (_JOBS_DIR, _exc)


def _px3d_or_raise(node):
    if _PX3D is None:
        raise RuntimeError("%s : %s" % (node, _PX3D_ERROR))
    return _PX3D


def _batch_u8(images):
    """IMAGE ComfyUI (tensor [B,H,W,C] float 0..1, ou numpy) -> numpy uint8 [B,H,W,C]."""
    if hasattr(images, "detach"):
        array = images.detach().cpu().numpy()
    else:
        array = np.asarray(images)
    if array.ndim == 3:
        array = array[None]
    if array.dtype != np.uint8:
        array = np.clip(np.rint(array.astype(np.float32) * 255.0), 0, 255).astype(np.uint8)
    return array


def _to_image_tensor(array_u8):
    """numpy uint8 [B,H,W,C] -> tensor float32 [B,H,W,C] 0..1 (un octet donne le meme octet en retour)."""
    import torch
    return torch.from_numpy(np.ascontiguousarray(array_u8).astype(np.float32) / 255.0)


def _stack(frames):
    return np.stack(frames, axis=0) if frames else np.zeros((0, 1, 1, 3), np.uint8)


class PxBlobBody:
    """Pixeliate · Corps (blob) : dome generique + rendus gris de la pose de repos, un par vue Krea2."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "optional": {
                "guide": ("IMAGE",),
            },
        }

    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("key",)
    FUNCTION = "body"
    OUTPUT_NODE = False
    CATEGORY = "Pixeliate"
    DESCRIPTION = ("Corps blob : dome generique et rendus gris de la pose de repos, un par vue "
                   "(S, SE, SW, W, N, NE, NW) pour Krea2. Passerelle vers les scripts blob, dans l'interpreteur "
                   "du projet. N'utilise PAS le GPU (numpy, CPU). La peinture reste dans les noeuds Krea2.")

    def body(self, guide=None):
        px3d = _px3d_or_raise("Pixeliate · Corps (blob)")
        inputs = {"guide": _batch_u8(guide)} if guide is not None else {}
        _run, frames = px3d.run_node("Pixeliate · Corps (blob)", "blob_corps", inputs,
                                     steps=px3d.blob_body_steps)
        return (_to_image_tensor(_stack(frames)),)


class PxBlobGeometry:
    """Pixeliate · Geometrie blob : flux idle et hop (correspondances 3D), une fois ; l'image passe."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "key": ("IMAGE",),
            },
        }

    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("key",)
    FUNCTION = "geometry"
    OUTPUT_NODE = False
    CATEGORY = "Pixeliate"
    DESCRIPTION = ("Geometrie blob : calcule une fois les flux idle et hop (CPU, environ 6 min par clip, "
                   "puis le cache sert). Les images passent sans changement. N'utilise PAS le GPU.")

    def geometry(self, key):
        px3d = _px3d_or_raise("Pixeliate · Géométrie blob")
        px3d.run_node("Pixeliate · Géométrie blob", "blob_geometrie", {"key": _batch_u8(key)},
                      steps=px3d.blob_flow_steps, need_out=False)
        return (key,)


class PxSplitMirror:
    """Pixeliate · Decouper / miroir : un lot ou une feuille -> 8 directions (S, SE, E, NE, N, NW, W, SW)."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "images": ("IMAGE",),
                "layout": (PX3D_LAYOUTS, {"default": "sheet5"}),
            },
        }

    RETURN_TYPES = ("IMAGE",) * 8
    RETURN_NAMES = PX3D_DIRS8
    FUNCTION = "split"
    OUTPUT_NODE = False
    CATEGORY = "Pixeliate"
    DESCRIPTION = ("Decoupe / miroir (sans script, numpy seul) : sheet5 = feuille de 5 cases S, SE, E, NE, N "
                   "(W, SW, NW en miroir) ; blob7 = 7 vues S, SE, SW, W, N, NE, NW (E en miroir de W). "
                   "Pixel pres. N'utilise PAS le GPU.")

    def split(self, images, layout="sheet5"):
        px3d = _px3d_or_raise("Pixeliate · Découper / miroir")
        layout = str(_first(layout, "sheet5") or "sheet5")
        out = px3d.split_mirror(_batch_u8(images), layout)
        return tuple(_to_image_tensor(out[d]) for d in PX3D_DIRS8)


class PxBlobFit:
    """Pixeliate · Recaler (lot B) : 7 peintures Krea2 recalées sur la silhouette 3D (krea_fit), 8 vues RGBA."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "images": ("IMAGE",),
            },
        }

    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("fitted",)
    FUNCTION = "fit"
    OUTPUT_NODE = False
    CATEGORY = "Pixeliate"
    DESCRIPTION = ("Recaler (CPU) : les 7 peintures (S, SE, SW, W, N, NE, NW) posées sur la silhouette 3D ; "
                   "E = miroir de W. Sortie : un lot de 8 images RGBA 512 px, ordre S, SE, E, NE, N, NW, W, SW. "
                   "N'utilise PAS le GPU.")

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        """Toujours rejouer : les fichiers du job (krea_fit) sont écrits à chaque run."""
        return float("NaN")

    def fit(self, images):
        px3d = _px3d_or_raise("Pixeliate · Recaler")
        _run, frames = px3d.run_node("Pixeliate · Recaler", "blob_recale", {"krea": _batch_u8(images)},
                                     steps=px3d.blob_fit_steps, alpha=True)
        if len(frames) != len(PX3D_DIRS8):
            raise RuntimeError("Pixeliate · Recaler : 8 vues attendues, reçu %d" % len(frames))
        return (_to_image_tensor(_stack(frames)),)


class PxBlobWarp:
    """Pixeliate · Déformer (lot B) : 8 vues recalées -> un clip (idle ou hop) : 8 directions x 16 images, 128 px."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "fitted": ("IMAGE",),
                "clip": (PX3D_CLIPS, {"default": "idle"}),
            },
        }

    RETURN_TYPES = ("IMAGE",) * 8
    RETURN_NAMES = PX3D_DIRS8
    FUNCTION = "warp"
    OUTPUT_NODE = False
    CATEGORY = "Pixeliate"
    DESCRIPTION = ("Déformer (CPU) : suit la peinture sur les 16 images du clip (correspondances 3D), puis "
                   "sprites 128 px à UNE palette pour le clip. Sortie : 8 lots de 16 images, S, SE, E, NE, N, NW, W, SW. "
                   "N'utilise PAS le GPU. Le cache flow_<clip> doit exister (nœud Géométrie blob).")

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        """Toujours rejouer : les sprites du clip sont écrits dans le dossier du job à chaque run."""
        return float("NaN")

    def warp(self, fitted, clip="idle"):
        px3d = _px3d_or_raise("Pixeliate · Déformer")
        clip = str(_first(clip, "idle") or "idle")
        if clip not in PX3D_CLIPS:
            raise RuntimeError("Pixeliate · Déformer : clip inconnu : %s" % clip)

        def steps(run, py, node):
            px3d.blob_warp_steps(run, py, node, clip)

        _run, frames = px3d.run_node("Pixeliate · Déformer", "blob_deforme", {"fit": _batch_u8(fitted)},
                                     steps=steps, alpha=True)
        per_dir = px3d.FRAMES
        if len(frames) != len(PX3D_DIRS8) * per_dir:
            raise RuntimeError("Pixeliate · Déformer : %d images attendues, reçu %d"
                               % (len(PX3D_DIRS8) * per_dir, len(frames)))
        return tuple(_to_image_tensor(_stack(frames[i * per_dir:(i + 1) * per_dir]))
                     for i in range(len(PX3D_DIRS8)))


# ---------------------------------------------------------------- workflow creature generique (forme, 2026-12-02)
# Les quatre noeuds prennent une forme (shape = un dossier de assets/guides avec spec.json) : le corps, la
# geometrie, le recalage et la deformation sont les memes que le blob, sur le squelette de la forme (CPU).
RIG_SHAPE_DEFAULT = "quadruped_stocky_small"
PX3D_RIG_CLIPS = ["idle", "move"]              # move = le clip de deplacement de la locomotion de la forme


def _shape_text(shape):
    """Le nom de la forme (un noeud PxText lie donne une liste ou une chaine) ; vide -> la passerelle dit quoi faire."""
    return str(_first(shape, "") or "").strip()


class PxRigBody:
    """Pixeliate · Corps (forme) : le squelette de la forme, ses rendus gris de repos, un par vue Krea2."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "shape": ("STRING", {"default": RIG_SHAPE_DEFAULT, "multiline": False}),
            },
            "optional": {
                "guide": ("IMAGE",),
            },
        }

    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("key",)
    FUNCTION = "body"
    OUTPUT_NODE = False
    CATEGORY = "Pixeliate"
    DESCRIPTION = ("Corps (forme) : le squelette de la forme (assets/guides/<forme>/spec.json) rendu au repos, "
                   "un rendu gris par vue (S, SE, SW, W, N, NE, NW) pour Krea2. CPU, sans GPU ; l'entree guide n'est "
                   "pas utilisee.")

    def body(self, shape=RIG_SHAPE_DEFAULT, guide=None):
        px3d = _px3d_or_raise("Pixeliate · Corps (forme)")
        name = _shape_text(shape)
        inputs = {"guide": _batch_u8(guide)} if guide is not None else {}
        _run, frames = px3d.run_node("Pixeliate · Corps (forme)", "rig_corps", inputs,
                                     steps=lambda run, py, node: px3d.rig_body_steps(run, py, node, name))
        return (_to_image_tensor(_stack(frames)),)


class PxRigGeometry:
    """Pixeliate · Geometrie (forme) : les flux idle et move de la forme (correspondances 3D), une fois ; l'image passe."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "key": ("IMAGE",),
                "shape": ("STRING", {"default": RIG_SHAPE_DEFAULT, "multiline": False}),
            },
        }

    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("key",)
    FUNCTION = "geometry"
    OUTPUT_NODE = False
    CATEGORY = "Pixeliate"
    DESCRIPTION = ("Geometrie (forme) : calcule une fois les flux idle et move de la forme (CPU, quelques minutes "
                   "par clip, puis le cache sert). Les images passent sans changement. N'utilise PAS le GPU.")

    def geometry(self, key, shape=RIG_SHAPE_DEFAULT):
        px3d = _px3d_or_raise("Pixeliate · Géométrie (forme)")
        name = _shape_text(shape)
        px3d.run_node("Pixeliate · Géométrie (forme)", "rig_geometrie", {"key": _batch_u8(key)},
                      steps=lambda run, py, node: px3d.rig_flow_steps(run, py, node, name), need_out=False)
        return (key,)


class PxRigFit:
    """Pixeliate · Recaler (forme) : 7 peintures Krea2 recalees sur la silhouette de la forme, 8 vues RGBA."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "images": ("IMAGE",),
                "shape": ("STRING", {"default": RIG_SHAPE_DEFAULT, "multiline": False}),
            },
        }

    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("fitted",)
    FUNCTION = "fit"
    OUTPUT_NODE = False
    CATEGORY = "Pixeliate"
    DESCRIPTION = ("Recaler (forme, CPU) : les 7 peintures posées sur la silhouette de la forme ; E = miroir de W. "
                   "Sortie : 8 images RGBA 512 px, ordre S, SE, E, NE, N, NW, W, SW. N'utilise PAS le GPU.")

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        """Toujours rejouer : les fichiers du job (krea_fit) sont écrits à chaque run."""
        return float("NaN")

    def fit(self, images, shape=RIG_SHAPE_DEFAULT):
        px3d = _px3d_or_raise("Pixeliate · Recaler (forme)")
        name = _shape_text(shape)
        _run, frames = px3d.run_node("Pixeliate · Recaler (forme)", "rig_recale", {"krea": _batch_u8(images)},
                                     steps=lambda run, py, node: px3d.rig_fit_steps(run, py, node, name),
                                     alpha=True)
        if len(frames) != len(PX3D_DIRS8):
            raise RuntimeError("Pixeliate · Recaler (forme) : 8 vues attendues, reçu %d" % len(frames))
        return (_to_image_tensor(_stack(frames)),)


class PxRigWarp:
    """Pixeliate · Déformer (forme) : 8 vues recalees -> un clip (idle ou move) : 8 directions x 16 images, 128 px."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "fitted": ("IMAGE",),
                "shape": ("STRING", {"default": RIG_SHAPE_DEFAULT, "multiline": False}),
                "clip": (PX3D_RIG_CLIPS, {"default": "idle"}),
            },
        }

    RETURN_TYPES = ("IMAGE",) * 8
    RETURN_NAMES = PX3D_DIRS8
    FUNCTION = "warp"
    OUTPUT_NODE = False
    CATEGORY = "Pixeliate"
    DESCRIPTION = ("Déformer (forme, CPU) : suit la peinture sur les 16 images du clip (idle, ou le clip de "
                   "déplacement de la forme), puis sprites 128 px à UNE palette pour le clip. Sortie : 8 lots de 16 "
                   "images, S, SE, E, NE, N, NW, W, SW. N'utilise PAS le GPU. Le cache de la forme doit exister "
                   "(nœud Géométrie (forme)).")

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        """Toujours rejouer : les sprites du clip sont écrits dans le dossier du job à chaque run."""
        return float("NaN")

    def warp(self, fitted, shape=RIG_SHAPE_DEFAULT, clip="idle"):
        px3d = _px3d_or_raise("Pixeliate · Déformer (forme)")
        name = _shape_text(shape)
        clip = str(_first(clip, "idle") or "idle")
        if clip not in PX3D_RIG_CLIPS:
            raise RuntimeError("Pixeliate · Déformer (forme) : clip inconnu : %s" % clip)

        def steps(run, py, node):
            px3d.rig_warp_steps(run, py, node, name, clip)

        _run, frames = px3d.run_node("Pixeliate · Déformer (forme)", "rig_deforme", {"fit": _batch_u8(fitted)},
                                     steps=steps, alpha=True)
        per_dir = px3d.FRAMES
        if len(frames) != len(PX3D_DIRS8) * per_dir:
            raise RuntimeError("Pixeliate · Déformer (forme) : %d images attendues, reçu %d"
                               % (len(PX3D_DIRS8) * per_dir, len(frames)))
        return tuple(_to_image_tensor(_stack(frames[i * per_dir:(i + 1) * per_dir]))
                     for i in range(len(PX3D_DIRS8)))


class PxText:
    """Pixeliate · Texte (partage) : un texte que plusieurs noeuds reprennent (prompt des 7 vues Krea2)."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "text": ("STRING", {"default": "", "multiline": True}),
            },
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("text",)
    FUNCTION = "text_out"
    CATEGORY = "Pixeliate"
    DESCRIPTION = "Un texte partagé : relié à plusieurs entrées de texte (un seul endroit à modifier)."

    def text_out(self, text=""):
        return (_first(text, "") or "",)


class PxSeed:
    """Pixeliate · Graine (partagee) : une graine que plusieurs echantillonneurs reprennent (les 7 vues Krea2)."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "seed": ("INT", {"default": 2024, "min": 0, "max": 0xFFFFFFFFFFFFFFFF}),
            },
        }

    RETURN_TYPES = ("INT",)
    RETURN_NAMES = ("seed",)
    FUNCTION = "seed_out"
    CATEGORY = "Pixeliate"
    DESCRIPTION = "Une graine partagee : reliee a plusieurs echantillonneurs (un seul endroit a modifier)."

    def seed_out(self, seed=2024):
        try:
            return (int(_first(seed, 2024)),)
        except (TypeError, ValueError):
            return (2024,)


class PxKeyBackground:
    """Pixeliate · Fond (retouche) : la couleur du coin haut-gauche devient transparente.

    Les noeuds du coeur de ComfyUI ne savent pas lire la couleur d'un coin : ce noeud le fait, en numpy,
    sans modele ni GPU. tolerance = l'ecart maximal (0-255, le plus grand canal) reste opaque.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "image": ("IMAGE",),
                "tolerance": ("INT", {"default": 16, "min": 0, "max": 128, "step": 1}),
            },
        }

    RETURN_TYPES = ("IMAGE", "MASK")
    RETURN_NAMES = ("image", "mask")
    FUNCTION = "key"
    CATEGORY = "Pixeliate"
    DESCRIPTION = ("Retire le fond : la couleur du coin haut-gauche devient transparente (tolerance = ecart "
                   "permis). Sortie : image RGBA et masque (1 = fond). Numpy seulement, pas de modele.")

    def key(self, image, tolerance=16):
        import torch
        arr = _batch_u8(image)
        if arr.shape[-1] == 1:
            arr = np.repeat(arr, 3, axis=-1)
        rgb = arr[..., :3].astype(np.int16)
        corner = rgb[:, :1, :1, :]                       # la couleur du coin de chaque image du lot
        diff = np.abs(rgb - corner).max(axis=3)          # [B,H,W] : ecart au coin
        keep = diff > int(_first(tolerance, 16))         # True = premier plan (opaque)
        alpha = np.where(keep, 255, 0).astype(np.uint8)
        if arr.shape[-1] == 4:                           # une transparence deja la reste transparente
            alpha = np.minimum(alpha, arr[..., 3])
        out = np.concatenate([arr[..., :3], alpha[..., None]], axis=3)
        mask = torch.from_numpy((~keep).astype(np.float32))
        return (_to_image_tensor(out), mask)


NODE_CLASS_MAPPINGS = {
    "PxPreview": PxPreview,
    "PxAsk": PxAsk,
    "PxBlobBody": PxBlobBody,
    "PxBlobGeometry": PxBlobGeometry,
    "PxSplitMirror": PxSplitMirror,
    "PxBlobFit": PxBlobFit,
    "PxBlobWarp": PxBlobWarp,
    "PxRigBody": PxRigBody,
    "PxRigGeometry": PxRigGeometry,
    "PxRigFit": PxRigFit,
    "PxRigWarp": PxRigWarp,
    "PxText": PxText,
    "PxSeed": PxSeed,
    "PxKeyBackground": PxKeyBackground,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "PxPreview": "Pixeliate · Preview",
    "PxAsk": "Pixeliate · Ask",
    "PxBlobBody": "Pixeliate · Corps (blob)",
    "PxBlobGeometry": "Pixeliate · Géométrie blob",
    "PxSplitMirror": "Pixeliate · Découper / miroir",
    "PxBlobFit": "Pixeliate · Recaler",
    "PxBlobWarp": "Pixeliate · Déformer",
    "PxRigBody": "Pixeliate · Corps (forme)",
    "PxRigGeometry": "Pixeliate · Géométrie (forme)",
    "PxRigFit": "Pixeliate · Recaler (forme)",
    "PxRigWarp": "Pixeliate · Déformer (forme)",
    "PxText": "Pixeliate · Texte (partagé)",
    "PxSeed": "Pixeliate · Graine (partagée)",
    "PxKeyBackground": "Pixeliate · Fond (retouche)",
}
