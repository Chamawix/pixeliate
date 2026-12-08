"""Passerelle Pixeliate <-> ComfyUI pour la chaine 3D en noeuds.

Lot A : Corps blob, Geometrie blob, Decouper / miroir.   Lot B : Recaler (krea_fit), Deformer (krea_warp +
hybrid_sprites) : les sorties animees idle et hop, 8 directions x 16 images, 128 px RGBA.
Lot C (2026-12-02) : le workflow creature generique. Corps (forme), Geometrie (forme), Recaler (forme) et
Deformer (forme) prennent une forme de guides/<forme>/spec.json (rig_clay.py) : clip idle et clip de deplacement.
Le dossier du job en cours (set_job_dir, ecrit par run_archetype) recoit krea_fit/ et <clip>/sprites/ :
propagate_master les relit.


Le Python embarque de ComfyUI n'a pas les modules du projet (idol, scipy, plyfile...). Une passerelle :
  1. range ses images d'entree dans un dossier temporaire :  pixeliate_jobs/_px3d/<run_id>/in/<nom>_NN.png
  2. lance le script EXISTANT dans l'interpreteur du projet (comme l'app le fait aujourd'hui)
  3. relit ses sorties :  <run_id>/out/*.png (triees par nom) comme des images ComfyUI.
Le journal de chaque run est dans <run_id>/run.log.

Contrat :
  run_node(node, kind, inputs, steps=None, need_out=True) -> (Run, [images uint8 HWC])
      inputs : {nom: lot d'images}      steps(run, py, node) : appelle call() pour chaque etape
  call(run, node, label, cmd, cwd, env_extra)  : lance une etape ; code != 0 -> GatewayError (francais)
  interpreter()    : PIXELIATE_PX3D_PY, sinon IDOL_PY, sinon le Python de l'environnement Idol de blob_pipeline.
                     (build312 n'a pas plyfile : clay_color.py et blob_dome.py ne tournent pas dedans.)
  PIXELIATE_PX3D_STUB=<script.py> : REMPLACE les etapes par ce script (il recoit <in> <out>). Tests seulement.

Pas de GPU ici : numpy, PIL et les scripts blob (CPU). La peinture reste dans les noeuds Krea2.
Les constantes (CACHE, KREA_VIEWS, DIRS8, MIRROR) sont celles de blob_pipeline.py et gen_jobs.py ; les tests
verifient qu'elles sont identiques.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import uuid
from pathlib import Path

import numpy as np
from PIL import Image

import px_paths

HERE = Path(__file__).resolve().parent


PACK_PATHS = "_paths.json"            # ecrit par l'app a cote du pack : jobs, root, python (ComfyUI peut etre lance a la main)


def _pack_paths() -> dict:
    """Le fichier de chemins du pack (comfyui-pixeliate/_paths.json), s'il existe."""
    for cand in (HERE.parent / "comfyui-pixeliate" / PACK_PATHS, HERE / PACK_PATHS):
        try:
            return json.loads(cand.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
    return {}


def _tripo_dir() -> Path:
    """Les scripts de la chaine 3D : py3d/, livre avec l'app (copie de l'arbre de recherche, meme licence)."""
    return HERE / "py3d"


def _cache_dir() -> Path:
    """= blob_pipeline.CACHE : le cache des chaines blob, dans les sorties des jobs."""
    return px_paths.jobs_out_dir() / "_blob_cache"

PY_ENV = "PIXELIATE_PX3D_PY"
STUB_ENV = "PIXELIATE_PX3D_STUB"
STEP_TIMEOUT = 3600.0                                 # une etape CPU (animation, ~6 min) ; 1 h au plus

# = blob_pipeline.KREA_VIEWS : les 7 vues peintes par Krea2, dans cet ordre
KREA_VIEWS = ("S", "SE", "SW", "W", "N", "NE", "NW")
# = gen_jobs.VIEW_DIRS : la feuille de personnage, 5 cases de gauche a droite
SHEET_DIRS = ("S", "SE", "E", "NE", "N")
# = engines.DIRS8 : l'ordre des 8 directions en sortie
DIRS8 = ("S", "SE", "E", "NE", "N", "NW", "W", "SW")
# = gen_jobs.MIRROR : W, SW, NW se miroitent depuis E, SE, NE (feuille de personnage)
MIRROR = {"SW": "SE", "W": "E", "NW": "NE"}
LAYOUTS = ("sheet5", "blob7")
# lot B : les clips animes (= blob_pipeline : clip idle et hop, 16 images), le sprite (= mn_v2.SPRITE_SIZE)
CLIPS = ("idle", "hop")
FRAMES = 16
SPRITE_PX = 128
# lot C : le clip de deplacement de chaque locomotion (clips de charpipe/mannequin/clips/<locomotion>_<clip>.json)
MOVE_CLIP = {"quadruped": "walk", "multiped": "walk", "serpent": "slither", "flyer": "fly",
             "swimmer": "swim", "hopper": "hop", "biped": "walk", "blob": "hop"}
RIG_SLOTS = ("idle", "move")                           # les deux sorties du workflow creature generique
KREA_FIT = "krea_fit"                                  # les peintures recalees (propagate_master les relit)
JOB_TICKET = "_job_ticket.json"                        # le dossier du job en cours, ecrit par run_archetype

# krea_strips.py : cadrage et gris du rendu avant Krea (copie des constantes, voir krea_input)
KREA_SIDE = 512
KREA_CELL_H = 352
KREA_MARGIN = 8


class GatewayError(RuntimeError):
    """Erreur lisible (en francais) : le message part jusque dans le chat de Pixeliate."""


# ---------------------------------------------------------------- interpreteur et dossiers
def interpreter() -> Path:
    """Le Python des etapes CPU : PIXELIATE_PX3D_PY, le reglage idol_python, le Python du pack (_paths.json),
    puis le runtime livre avec l'app. Tous doivent avoir numpy, PIL et scipy."""
    raw = (os.environ.get(PY_ENV) or "").strip()
    cands = [Path(raw)] if raw else []
    idol = px_paths.idol_python()
    if idol is not None:
        cands.append(idol)
    pack_py = _pack_paths().get("python")
    if pack_py:
        cands.append(Path(pack_py))
    root = px_paths.pixeliate_root()
    cands.append(root / "runtime" / ("python.exe" if os.name == "nt" else "bin/python3"))
    for py in cands:
        if py.is_file():
            return py
    raise GatewayError("interpréteur du projet introuvable : %s (variable %s, réglage idol_python, pack, runtime)"
                       % (", ".join(str(c) for c in cands), PY_ENV))


def stub_script():
    raw = (os.environ.get(STUB_ENV) or "").strip()
    return Path(raw) if raw else None


def runs_root() -> Path:
    return px_paths.jobs_out_dir() / "_px3d"


def tail(path: Path, chars: int = 1500) -> str:
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "(journal absent)"
    return text[-chars:] if len(text) > chars else text


class Run:
    """Un run de passerelle : <root>/<kind>_<stamp>_<hex>/{in, out, run.log}."""

    def __init__(self, kind: str, root: Path):
        stamp = time.strftime("%Y%m%d_%H%M%S")
        self.kind = kind
        self.id = "%s_%s_%s" % (kind, stamp, uuid.uuid4().hex[:6])
        self.dir = Path(root) / self.id
        self.in_dir = self.dir / "in"
        self.out_dir = self.dir / "out"
        self.log = self.dir / "run.log"
        self.in_dir.mkdir(parents=True)
        self.out_dir.mkdir(parents=True)
        self.log.write_text("", encoding="utf-8")


# ---------------------------------------------------------------- images
def as_uint8(image) -> np.ndarray:
    """Image ou lot (numpy) -> uint8. Un float est pris entre 0 et 1 (IMAGE de ComfyUI)."""
    arr = np.asarray(image)
    if arr.dtype != np.uint8:
        arr = np.clip(np.rint(arr.astype(np.float32) * 255.0), 0, 255).astype(np.uint8)
    return arr


def frames_of(batch) -> list:
    """Un lot [B,H,W,C] (ou une image [H,W,C]) -> liste d'images uint8."""
    arr = as_uint8(batch)
    if arr.ndim == 3:
        return [arr]
    return [arr[i] for i in range(arr.shape[0])]


def save_png(path: Path, image) -> Path:
    arr = as_uint8(image)
    if arr.ndim == 3 and arr.shape[2] == 1:
        arr = arr[..., 0]
    if arr.ndim == 3 and arr.shape[2] == 3:
        Image.fromarray(arr, "RGB").save(path)
    elif arr.ndim == 3 and arr.shape[2] == 4:
        Image.fromarray(arr, "RGBA").save(path)
    else:
        Image.fromarray(arr).save(path)
    return path


def write_inputs(run: Run, name: str, images) -> list:
    paths = []
    for i, frame in enumerate(frames_of(images)):
        paths.append(save_png(run.in_dir / ("%s_%02d.png" % (name, i)), frame))
    return paths


def read_outputs(run: Run, node: str, need_out: bool = True, alpha: bool = False) -> list:
    files = sorted(run.out_dir.glob("*.png"))
    if not files:
        if not need_out:
            return []
        raise GatewayError("%s : la passerelle n'a rendu aucune image (journal : %s)" % (node, run.log))
    mode = "RGBA" if alpha else "RGB"                # lot B : la transparence est la silhouette (krea_warp)
    images = [np.asarray(Image.open(f).convert(mode)) for f in files]
    shapes = {im.shape for im in images}
    if len(shapes) != 1:
        raise GatewayError("%s : les images rendues n'ont pas toutes la même taille : %s"
                           % (node, sorted(shapes)))
    return images


# ---------------------------------------------------------------- etapes
def call(run: Run, node: str, label: str, cmd, cwd, env_extra=None) -> None:
    """Lance une etape ; le journal est dans run.log. Code de sortie != 0 -> GatewayError."""
    cmd = [str(c) for c in cmd]
    env = dict(os.environ, PYTHONIOENCODING="utf-8", **(env_extra or {}))
    with open(run.log, "a", encoding="utf-8") as log:
        log.write("== %s\n$ %s\n" % (label, " ".join(cmd)))
        log.flush()
        try:
            proc = subprocess.run(cmd, cwd=str(cwd), env=env, stdout=log, stderr=subprocess.STDOUT,
                                  timeout=STEP_TIMEOUT,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            raise GatewayError("%s : l'étape « %s » a dépassé %d min (journal : %s)"
                               % (node, label, int(STEP_TIMEOUT // 60), run.log))
        except OSError as exc:
            raise GatewayError("%s : impossible de lancer l'étape « %s » (%s)" % (node, label, exc))
    if proc.returncode:
        raise GatewayError("%s : l'étape « %s » a échoué (code %d). Fin du journal :\n%s"
                           % (node, label, proc.returncode, tail(run.log)))


def run_node(node: str, kind: str, inputs=None, steps=None, need_out: bool = True, alpha: bool = False):
    """Un noeud passerelle complet : entrees -> dossier -> etapes -> sorties.

    PIXELIATE_PX3D_STUB, s'il est defini, remplace les etapes par ce script (il lit in/ et ecrit out/).
    alpha=True : les sorties sont lues en RGBA (lot B).
    """
    run = Run(kind, runs_root())
    for name, images in (inputs or {}).items():
        write_inputs(run, name, images)
    py = interpreter()
    stub = stub_script()
    if stub is not None:
        if not stub.is_file():
            raise GatewayError("%s : script de test introuvable : %s" % (node, stub))
        call(run, node, "script de test (%s)" % stub.name, [py, stub, run.in_dir, run.out_dir], cwd=run.dir)
    elif steps is None:
        raise GatewayError("%s : aucune étape à lancer" % node)
    else:
        steps(run, py, node)
    return run, read_outputs(run, node, need_out=need_out, alpha=alpha)


# ---------------------------------------------------------------- Pixeliate · Corps (blob)
def krea_input(render_path) -> np.ndarray:
    """Le rendu gris d'une vue -> l'entree de Krea2 (512 px, fond blanc).

    Copie des etapes de krea_strips.main() (cadrage du rendu avec une marge de 8 px, figure ramenee a
    352 px de haut, gris 70 + 0.72 x luminance, blanc hors silhouette). Krea2 recoit une image carree
    512 px au lieu d'une bande : la figure garde la meme taille. krea_fit ne depend pas du cadre.
    """
    im = np.asarray(Image.open(render_path).convert("RGBA"))
    alpha = im[..., 3] > 127
    ys, xs = np.nonzero(alpha)
    if not len(ys):
        raise GatewayError("rendu vide : %s" % render_path)
    y0, y1 = max(int(ys.min()) - KREA_MARGIN, 0), min(int(ys.max()) + KREA_MARGIN + 1, im.shape[0])
    x0, x1 = max(int(xs.min()) - KREA_MARGIN, 0), min(int(xs.max()) + KREA_MARGIN + 1, im.shape[1])
    scale = min(KREA_CELL_H / float(y1 - y0), (KREA_SIDE - 16) / float(x1 - x0))
    cw = max(1, int(round((x1 - x0) * scale)))
    ch = max(1, int(round((y1 - y0) * scale)))
    rgb = im[y0:y1, x0:x1, :3].astype(np.float32)
    lum = rgb @ np.array([0.299, 0.587, 0.114], np.float32)
    grey = np.repeat((70.0 + 0.72 * lum)[..., None], 3, 2)
    grey = np.where(im[y0:y1, x0:x1, 3:] > 127, grey, 255).astype(np.uint8)
    cell = Image.fromarray(grey, "RGB").resize((cw, ch), Image.LANCZOS)
    canvas = Image.new("RGB", (KREA_SIDE, KREA_SIDE), (255, 255, 255))
    canvas.paste(cell, ((KREA_SIDE - cw) // 2, (KREA_SIDE - ch) // 2))
    return np.asarray(canvas)


def _dome(run: Run, py: Path, node: str) -> Path:
    tripo, cache = _tripo_dir(), _cache_dir()
    dome = cache / "dome"
    if not (dome / "painted.npz").is_file():
        call(run, node, "dôme du guide bouboule", [py, tripo / "blob_dome.py", dome], cwd=tripo)
    return dome


def blob_body_steps(run: Run, py: Path, node: str) -> None:
    """Corps blob = dome + rendus gris de la pose de repos (blob_pipeline.geometry_cache, 1re moitie).

    Les sorties : 7 images Krea2 (ordre KREA_VIEWS), 00_S.png ... 06_NW.png. L'entree « guide »
    n'est pas utilisee par la chaine blob (le dome est generique) : elle est copiee dans in/ seulement.
    """
    dome = _dome(run, py, node)
    tripo = _tripo_dir()
    key = _cache_dir() / "key_rest"
    if not (key / "renders" / "S" / "f_00.png").is_file():
        call(run, node, "rendus de la pose de repos (8 vues)",
             [py, tripo / "clay_color.py", dome / "painted.npz", dome / "registration.json", key,
              "--blob", "idle", "--eight", "--frames", "1", "--save-renders"], cwd=tripo)
    for i, view in enumerate(KREA_VIEWS):
        render = key / "renders" / view / "f_00.png"
        if not render.is_file():
            raise GatewayError("%s : rendu absent pour la vue %s (%s)" % (node, view, render))
        save_png(run.out_dir / ("%02d_%s.png" % (i, view)), krea_input(render))


# ---------------------------------------------------------------- Pixeliate · Geometrie blob
def blob_flow_steps(run: Run, py: Path, node: str) -> None:
    """Flux idle et hop (blob_pipeline.geometry_cache, 2e moitie) : une fois, puis le cache sert."""
    dome = _dome(run, py, node)
    tripo, cache = _tripo_dir(), _cache_dir()
    for clip in ("idle", "hop"):
        fd = cache / ("flow_" + clip)
        if not (fd / "flow" / "SW" / "f_15.npy").is_file():
            call(run, node, "animation %s (correspondances 3D, CPU, ~6 min)" % clip,
                 [py, tripo / "clay_color.py", dome / "painted.npz", dome / "registration.json", fd,
                  "--blob", clip, "--eight", "--frames", "16", "--flow-maps", "--flow-key", "0",
                  "--save-renders"], cwd=tripo, env_extra={"OMP_NUM_THREADS": "6"})


# ---------------------------------------------------------------- Pixeliate · Decouper / miroir (en Python, pas de script)
def split_mirror(frames: np.ndarray, layout: str = "sheet5") -> dict:
    """Un lot uint8 [B,H,W,C] -> {DIR: lot uint8} pour DIRS8, pixel pres.

    sheet5 : une feuille de personnage, 5 cases de gauche a droite = S, SE, E, NE, N (gen_jobs.character_views).
             W = miroir horizontal de E, SW = miroir de SE, NW = miroir de NE.
    blob7  : 7 vues peintes de la chaine blob, dans l'ordre KREA_VIEWS (S, SE, SW, W, N, NE, NW).
             E = miroir horizontal de W (krea_fit --mirror E:W). Le lot doit contenir exactement 7 images.
    """
    arr = as_uint8(frames)
    if arr.ndim == 3:
        arr = arr[None]
    if layout == "sheet5":
        width = arr.shape[2]
        if width % len(SHEET_DIRS):
            raise GatewayError("feuille de %d px de large : pas divisible en 5 cases" % width)
        cell = width // len(SHEET_DIRS)
        out = {d: arr[:, :, i * cell:(i + 1) * cell] for i, d in enumerate(SHEET_DIRS)}
        for target, source in MIRROR.items():
            out[target] = out[source][:, :, ::-1]
    elif layout == "blob7":
        if arr.shape[0] != len(KREA_VIEWS):
            raise GatewayError("il faut 7 vues peintes dans le lot (reçu %d)" % arr.shape[0])
        view = {v: arr[i:i + 1] for i, v in enumerate(KREA_VIEWS)}
        out = {"S": view["S"], "SE": view["SE"], "SW": view["SW"], "W": view["W"],
               "N": view["N"], "NE": view["NE"], "NW": view["NW"], "E": view["W"][:, :, ::-1]}
    else:
        raise GatewayError("disposition inconnue : %s (%s)" % (layout, ", ".join(LAYOUTS)))
    return {d: np.ascontiguousarray(out[d]) for d in DIRS8}


# ---------------------------------------------------------------- dossier du job (lot B)
def job_ticket_path() -> Path:
    return runs_root() / JOB_TICKET


def set_job_dir(job_dir) -> None:
    """run_archetype, avant le graph : le dossier du job. Recaler et Deformer y ecrivent krea_fit/ et <clip>/sprites/.

    Le ticket est dans le dossier des runs (le meme pour l'app et pour ComfyUI). Un seul job a la fois.
    """
    path = job_ticket_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"job_dir": str(Path(job_dir).resolve())}, ensure_ascii=False), encoding="utf-8")


def clear_job_dir() -> None:
    """run_archetype, apres le graph : le ticket s'en va (un noeud qui tourne ensuite n'ecrit nulle part)."""
    try:
        job_ticket_path().unlink()
    except FileNotFoundError:
        pass


def current_job_dir():
    """Le dossier du job en cours, ou None : sans ticket, les noeuds gardent leurs sorties dans leur run."""
    try:
        data = json.loads(job_ticket_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    raw = data.get("job_dir") if isinstance(data, dict) else None
    if not raw or not Path(raw).is_dir():
        return None
    return Path(raw)


def _durable_root(run: Run) -> Path:
    return current_job_dir() or run.dir


# ---------------------------------------------------------------- Pixeliate · Recaler (lot B, CPU)
def _painted_key(run: Run, node: str, renders: Path, body_label: str) -> Path:
    """Les 7 peintures (in/krea_NN.png, ordre KREA_VIEWS) -> run/krea_key/<V>/f_00.png, l'entree de krea_fit."""
    paintings = sorted(run.in_dir.glob("krea_*.png"))
    if len(paintings) != len(KREA_VIEWS):
        raise GatewayError("%s : il faut %d vues peintes, reçu %d" % (node, len(KREA_VIEWS), len(paintings)))
    absent = [d for d in DIRS8 if not (renders / d / "f_00.png").is_file()]
    if absent:
        raise GatewayError("%s : rendus de la pose de repos absents (%s) : lance d'abord le nœud %s"
                           % (node, ", ".join(absent), body_label))
    key = run.dir / "krea_key"
    for i, view in enumerate(KREA_VIEWS):
        (key / view).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(run.in_dir / ("krea_%02d.png" % i), key / view / "f_00.png")
    return key


def _fitted_out(run: Run, node: str, fit: Path) -> None:
    """krea_fit/<DIR>/f_00.png -> out/NN_<DIR>.png, dans l'ordre DIRS8."""
    for i, d in enumerate(DIRS8):
        src = fit / d / "f_00.png"
        if not src.is_file():
            raise GatewayError("%s : image recalée absente pour la direction %s (%s)" % (node, d, src))
        shutil.copyfile(src, run.out_dir / ("%02d_%s.png" % (i, d)))


def _fit_run(run: Run, py: Path, node: str, renders: Path, body_label: str) -> None:
    """Recaler (krea_fit.py) pour un corps : les peintures sur les rendus de repos de ce corps (blob ou forme)."""
    key = _painted_key(run, node, renders, body_label)
    fit = _durable_root(run) / KREA_FIT
    tripo = _tripo_dir()
    call(run, node, "recalage des peintures sur la silhouette (krea_fit)",
         [py, tripo / "krea_fit.py", key, renders, fit, "--mirror", "E:W"], cwd=tripo)
    _fitted_out(run, node, fit)


def blob_fit_steps(run: Run, py: Path, node: str) -> None:
    """Recaler = krea_fit.py (blob_pipeline, etape 3) : 7 peintures Krea2 -> krea_fit/<V>/f_00.png, E = miroir de W.

    Entree : in/krea_NN.png (ordre KREA_VIEWS). krea_fit/ va dans le dossier du job (sinon dans le run).
    Sorties : out/NN_<DIR>.png, RGBA 512 px, ordre DIRS8 (read_outputs lit la transparence).
    """
    _fit_run(run, py, node, _cache_dir() / "key_rest" / "renders", "Corps (blob)")


# ---------------------------------------------------------------- Pixeliate · Deformer (lot B, CPU)
def blob_warp_steps(run: Run, py: Path, node: str, clip: str) -> None:
    """Deformer = krea_warp.py puis hybrid_sprites.py (blob_pipeline, etape 4 et 5) pour un clip (idle ou hop).

    Entree : in/fit_NN.png (8 vues recalees, ordre DIRS8). Flux et rendus : le cache (flow_<clip>, cree par
    Geometrie blob). Sorties : out/NN_<DIR>_FF.png (NN direction, FF image), 128 px RGBA, dans cet ordre.
    <dossier du job>/<clip>/sprites/<DIR>/sprite_FF.png : le layout que propagate_master relit.
    """
    if clip not in CLIPS:
        raise GatewayError("%s : clip inconnu : %s (%s)" % (node, clip, ", ".join(CLIPS)))
    _check_fitted(run, node)
    cache = _cache_dir() / ("flow_" + clip)
    last = FRAMES - 1
    if not ((cache / "flow" / "SW" / ("f_%02d.npy" % last)).is_file()
            and (cache / "renders" / "SW" / ("f_%02d.png" % last)).is_file()):
        raise GatewayError("%s : le flux « %s » est absent du cache : lance d'abord le nœud Géométrie blob"
                           % (node, clip))
    kf = _stage_fitted(run)
    tripo = _tripo_dir()
    clip_dir = _durable_root(run) / clip
    call(run, node, "déformation %s (krea_warp, %d images x 8 directions)" % (clip, FRAMES),
         [py, tripo / "krea_warp.py", cache / "flow", kf, cache / "renders", clip_dir / "warp",
          "--key", "0", "--views", ",".join(DIRS8), "--no-shift", "--key-alpha"], cwd=tripo)
    call(run, node, "sprites 128 px, une palette (hybrid_sprites, %s)" % clip,
         [py, tripo / "hybrid_sprites.py", cache / "renders", clip_dir / "warp", clip_dir,
          "--krea", ",".join(DIRS8), "--no-align", "--name", clip, "--gate", "99"], cwd=tripo)
    _sprites_out(run, node, clip_dir)


def _check_fitted(run: Run, node: str) -> None:
    """Les 8 vues recalees (in/fit_NN.png) : il en faut exactement une par direction."""
    fitted = sorted(run.in_dir.glob("fit_*.png"))
    if len(fitted) != len(DIRS8):
        raise GatewayError("%s : il faut %d vues recalées, reçu %d" % (node, len(DIRS8), len(fitted)))


def _stage_fitted(run: Run) -> Path:
    """in/fit_NN.png -> run/krea_fit/<DIR>/f_00.png : l'entree de krea_warp (ordre DIRS8). Renvoie le dossier."""
    kf = run.dir / KREA_FIT
    for i, d in enumerate(DIRS8):
        (kf / d).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(run.in_dir / ("fit_%02d.png" % i), kf / d / "f_00.png")
    return kf


def _sprites_out(run: Run, node: str, clip_dir: Path) -> None:
    """<clip_dir>/sprites/<DIR>/sprite_FF.png -> out/NN_<DIR>_FF.png (NN direction, FF image), dans cet ordre."""
    for di, d in enumerate(DIRS8):
        for f in range(FRAMES):
            src = clip_dir / "sprites" / d / ("sprite_%02d.png" % f)
            if not src.is_file():
                raise GatewayError("%s : sprite absent (%s, image %d) : voir le journal %s"
                                   % (node, d, f, run.log))
            shutil.copyfile(src, run.out_dir / ("%02d_%s_%02d.png" % (di, d, f)))


# ---------------------------------------------------------------- lot C : workflow creature generique (forme)
# Une forme = un dossier de assets/guides/<forme>/ avec spec.json (squelette). rig_clay.py en fait un nuage de
# points skinne (rig.npz) ; clay_color.py le rend au repos (7 vues pour Krea2) puis en deux clips : idle, et le
# clip de deplacement de la locomotion de la forme (MOVE_CLIP). Recaler et Deformer reprennent les scripts du lot B.
# Cache : <cache>/rig/<forme>/{rig.npz, key_rest/, flow_idle/, flow_move/}. Sorties : <job>/<idle|move>/.
def rig_shapes() -> list:
    """Les formes : les dossiers de guides/ qui ont un spec.json, dans l'ordre alphabetique."""
    root = px_paths.guides_dir()
    if not root.is_dir():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir() and (p / "spec.json").is_file())


def _check_shape(shape, node: str = "") -> str:
    """Le nom de la forme, s'il existe (rig_shapes). Sinon GatewayError en francais."""
    name = str(shape or "").strip()
    if name not in rig_shapes():
        where = "%s : " % node if node else ""
        raise GatewayError("%sforme de corps inconnue : « %s » (les formes sont les dossiers de assets/guides "
                           "qui ont un spec.json)" % (where, name))
    return name


def shape_spec(shape) -> dict:
    """Le spec.json de la forme (son squelette et sa locomotion)."""
    name = _check_shape(shape)
    path = px_paths.guides_dir() / name / "spec.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise GatewayError("forme « %s » : spec.json illisible (%s)" % (name, exc))
    if not isinstance(data, dict):
        raise GatewayError("forme « %s » : spec.json n'est pas un objet" % name)
    return data


def locomotion(shape) -> str:
    """La locomotion de la forme (quadruped, serpent, flyer...), une cle de MOVE_CLIP."""
    loco = shape_spec(shape).get("locomotion")
    if loco not in MOVE_CLIP:
        raise GatewayError("forme « %s » : locomotion inconnue (%s)" % (shape, loco))
    return loco


def rig_clip(shape, slot: str) -> str:
    """Le clip de l'emplacement : idle -> idle ; move -> le clip de deplacement de la locomotion."""
    if slot not in RIG_SLOTS:
        raise GatewayError("emplacement de clip inconnu : %s (%s)" % (slot, ", ".join(RIG_SLOTS)))
    return "idle" if slot == "idle" else MOVE_CLIP[locomotion(shape)]


def _rig_dir(shape) -> Path:
    return _cache_dir() / "rig" / str(shape)


def _ensure_rig(run: Run, py: Path, node: str, shape: str) -> Path:
    """rig.npz de la forme (rig_clay.py, une fois). -> le dossier du rig."""
    rig = _rig_dir(shape)
    if not (rig / "rig.npz").is_file():
        rig.mkdir(parents=True, exist_ok=True)
        tripo = _tripo_dir()
        call(run, node, "squelette de la forme %s (rig_clay, CPU, ~1 min)" % shape,
             [py, tripo / "rig_clay.py", px_paths.guides_dir() / shape / "spec.json", rig], cwd=tripo)
    return rig


def _ensure_rest(run: Run, py: Path, node: str, shape: str, rig: Path) -> Path:
    """Les rendus gris de la pose de repos (8 vues, une image) : key_rest/renders/<DIR>/f_00.png."""
    key = rig / "key_rest"
    if not (key / "renders" / "S" / "f_00.png").is_file():
        tripo = _tripo_dir()
        call(run, node, "rendus de la pose de repos de la forme %s (8 vues)" % shape,
             [py, tripo / "clay_color.py", rig / "rig.npz", "-", key, "--rig", "rest", "--eight", "--frames", "1",
              "--save-renders"], cwd=tripo)
    return key


def rig_body_steps(run: Run, py: Path, node: str, shape: str) -> None:
    """Corps (forme) : rig.npz, rendus de repos, puis les 7 entrees Krea2 (ordre KREA_VIEWS), comme le corps blob."""
    shape = _check_shape(shape, node)
    rig = _ensure_rig(run, py, node, shape)
    key = _ensure_rest(run, py, node, shape, rig)
    for i, view in enumerate(KREA_VIEWS):
        render = key / "renders" / view / "f_00.png"
        if not render.is_file():
            raise GatewayError("%s : rendu absent pour la vue %s (%s)" % (node, view, render))
        save_png(run.out_dir / ("%02d_%s.png" % (i, view)), krea_input(render))


def rig_flow_steps(run: Run, py: Path, node: str, shape: str) -> None:
    """Geometrie (forme) : les flux des deux clips (idle, move), une fois ; un clip deja calcule est garde."""
    shape = _check_shape(shape, node)
    rig = _ensure_rig(run, py, node, shape)
    tripo = _tripo_dir()
    for slot in RIG_SLOTS:
        fd = rig / ("flow_" + slot)
        if not (fd / "flow" / "SW" / ("f_%02d.npy" % (FRAMES - 1))).is_file():
            call(run, node, "animation %s de la forme %s (correspondances 3D, CPU, ~6 min)" % (slot, shape),
                 [py, tripo / "clay_color.py", rig / "rig.npz", "-", fd, "--rig", rig_clip(shape, slot),
                  "--eight", "--frames", str(FRAMES), "--flow-maps", "--save-renders"],
                 cwd=tripo, env_extra={"OMP_NUM_THREADS": "6"})


def rig_fit_steps(run: Run, py: Path, node: str, shape: str) -> None:
    """Recaler (forme) = krea_fit.py sur les rendus de repos de la forme (comme le blob, autres rendus)."""
    shape = _check_shape(shape, node)
    _fit_run(run, py, node, _rig_dir(shape) / "key_rest" / "renders", "Corps (forme)")


def rig_warp_steps(run: Run, py: Path, node: str, shape: str, slot: str) -> None:
    """Deformer (forme) = krea_warp.py puis hybrid_sprites.py pour un clip (idle ou move) de la forme.

    Entree : in/fit_NN.png (8 vues recalees). Flux et rendus : le cache rig/<forme>/flow_<slot> (Geometrie forme).
    --key-renders : les rendus de la pose de repos (la peinture a ete faite sur cette pose).
    Sorties : out/NN_<DIR>_FF.png, 128 px RGBA ; <job>/<slot>/sprites/<DIR>/ est le layout que propagate_master relit.
    """
    shape = _check_shape(shape, node)
    if slot not in RIG_SLOTS:
        raise GatewayError("%s : clip inconnu : %s (%s)" % (node, slot, ", ".join(RIG_SLOTS)))
    _check_fitted(run, node)
    rig = _rig_dir(shape)
    flow = rig / ("flow_" + slot)
    last = FRAMES - 1
    if not ((flow / "flow" / "SW" / ("f_%02d.npy" % last)).is_file()
            and (flow / "renders" / "SW" / ("f_%02d.png" % last)).is_file()):
        raise GatewayError("%s : le flux « %s » de la forme %s est absent du cache : lance d'abord le nœud "
                           "Géométrie (forme)" % (node, slot, shape))
    key_renders = rig / "key_rest" / "renders"
    if not (key_renders / "S" / "f_00.png").is_file():
        raise GatewayError("%s : rendus de la pose de repos absents pour la forme %s : lance d'abord le nœud "
                           "Corps (forme)" % (node, shape))
    kf = _stage_fitted(run)
    tripo = _tripo_dir()
    clip_dir = _durable_root(run) / slot
    call(run, node, "déformation %s de la forme %s (krea_warp, %d images x 8 directions)" % (slot, shape, FRAMES),
         [py, tripo / "krea_warp.py", flow / "flow", kf, flow / "renders", clip_dir / "warp",
          "--key", "0", "--views", ",".join(DIRS8), "--no-shift", "--key-alpha", "--key-renders", key_renders],
         cwd=tripo)
    call(run, node, "sprites 128 px, une palette (hybrid_sprites, %s)" % slot,
         [py, tripo / "hybrid_sprites.py", flow / "renders", clip_dir / "warp", clip_dir,
          "--krea", ",".join(DIRS8), "--no-align", "--name", slot, "--gate", "99"], cwd=tripo)
    _sprites_out(run, node, clip_dir)
