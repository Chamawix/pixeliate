"""Generation jobs for the "Créer" tab (planner, 2026-11-26 night): new subjects from a sentence.

  hardware_probe     {}                                   CPU  -> gpu / ram / cpu / disk + recommended tier
  image_from_text    {description, body, seed, variants}  GPU  -> 1..4 images, 128 px sprites (~5 min each)
  character_views    {phase:"guide", description}         GPU  -> painted front + TripoSG shape + clay guide (~15 min)
                     {phase:"paint", job_dir}             GPU  -> Krea2 clay sheet -> 8 directions (5 painted + 3 mirrored)
  animate_layer      {png_b64, prompt, frames, seed}      GPU  -> a layer animated by a slot "animation" engine
  run_archetype      {engine, description, body?, seed?, frames?, params?, png_b64?, night?}
                                                          GPU  -> any engine (standard v2): sorties par clip et direction,
                                                                   une palette par clip, miroirs W/SW/NW (views, creature) ;
                                                                   un moteur « pixelized » (blob, lot B) garde ses pixels
  run_archetype      {engine, png_b64, mask_b64?, description?, params?, night?}  (archetype retouch, 2026-11-30)
                                                          GPU/CPU -> une image retouchee (inpaint, upscale, remove_background),
                                                                   pas de pixelisation : png_b64 du resultat, taille de l'entree
                                                                   (x factor pour upscale)
  propagate_master   {job_dir, direction, edited_png_b64} GPU-free (CPU warp) -> the blob clips re-made for that direction

Chaque image qui existe part tout de suite en « partial » (un sprite RGBA en base64),
avant la fin du job.

Every job writes under px_paths.jobs_out_dir()/<kind>_<stamp>/ (PIXELIATE_JOBS_DIR, sinon l'arbre de recherche,
sinon %APPDATA%/Pixeliate/jobs) and returns clips in the list_outputs / load_sprites layout:
<out>/<clip>/sprites/<DIR>/sprite_XX.png.
Autonome (2026-11-30) : les chaines integrees (character_views, propagate_master) demandent l'arbre de recherche
et disent pourquoi en francais s'il manque ; ComfyUI se trouve par comfy_locate.comfy_paths().
PIXELIATE_FAKE_GPU_JOBS=1: the GPU steps are replaced by existing results (for tests); the CPU steps still run.
"""
from __future__ import annotations

import base64
import io
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from contextlib import contextmanager
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import engines  # noqa: E402  (le registre des moteurs de dessin)
import comfy_live  # noqa: E402  (le runner ComfyUI en direct : apercus + questions)
import comfy_locate  # noqa: E402  (ou est ComfyUI)
import px_paths  # noqa: E402  (ou sont les choses : app, arbre de recherche, sorties)
import px3d_bridge  # noqa: E402  (la passerelle des noeuds blob : le dossier du job, lot B)
import shape_words  # noqa: E402  (la forme du corps d'apres la demande, workflow creature generique)
FAKE = os.environ.get("PIXELIATE_FAKE_GPU_JOBS") == "1"
SPRITE = 128
FIG_H = 112                      # figure height inside the 128 canvas (style: ~100 px body on 128)
COLOURS = 32
MAX_VARIANTS = 4
DIRS8 = engines.DIRS8


def research_file(*parts):
    """Un fichier de l'arbre de recherche (None s'il n'est pas la). Jamais de parents[N]."""
    base = px_paths.research_dir()
    if base is None:
        return None
    return base.joinpath(*parts)


def venv_python(base) -> Path:
    """Le python d'un venv : Scripts/python.exe (Windows), bin/python (Linux, macOS)."""
    base = Path(base)
    if os.name == "nt":
        return base / "Scripts" / "python.exe"
    return base / "bin" / "python"


def research_python():
    """L'interpreteur du projet de recherche (.pixial), ou ResearchMissing."""
    base = px_paths.need_research()
    return venv_python(base / ".pixial" / "build312")


def research_tripo():
    """Le dossier des scripts TripoSG/idol (arbre de recherche), ou ResearchMissing."""
    return px_paths.need_research() / "experiments" / "idol_probe" / "tripo"
VIEW_DIRS = ("S", "SE", "E", "NE", "N")          # prompt_to_views VIEWS: -90, -45, 0, 45, 90
MIRROR = {"SW": "SE", "W": "E", "NW": "NE"}      # directions miroitees (views, creature)
ARCHETYPE_DIR = {"image": "image", "views": "views", "animation": "anim", "creature": "creature", "retouch": "retouch"}
STYLE = ("A pixel art game character with natural human proportions, about six heads tall, a slim body and long "
         "legs. Keep the exact pose, position and silhouette of each figure. Crisp 16-bit pixel art, flat two-tone "
         "shading, clean solid colour regions, crisp one-pixel dark outlines, no dithering, no noise, no gradients, "
         "plain white background, no text, no labels, no grid lines.")
CREATURE_STYLE = ("A cute pixel art game monster with simple, rounded shapes that read clearly. Keep the exact pose, "
                  "position and silhouette of the figure. Crisp 16-bit pixel art, flat two-tone shading, clean solid "
                  "colour regions, crisp one-pixel dark outlines, no dithering, no noise, no gradients, plain white "
                  "background, no text.")


NEUTRAL_STYLE = ("A single pixel art video game asset, centred, filling most of the image. Crisp 16-bit pixel art, "
                 "flat two-tone shading, clean solid colour regions, crisp one-pixel dark outlines, no dithering, no "
                 "noise, no gradients, plain white background, no text, no shadow on the ground.")


class JobError(Exception):
    pass


def rel(p):
    return px_paths.rel(p)


def b64png(img):
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def new_dir(kind):
    # test runs (PIXELIATE_FAKE_GPU_JOBS) go under _tests/: folders starting with "_" are hidden from the import list
    # PIXELIATE_JOBS_DIR : un autre dossier de sortie (les tests s'en servent pour ne rien ecrire dans le depot)
    base = px_paths.jobs_out_dir()
    root = base / "_tests" if FAKE else base
    stamp = time.strftime("%Y%m%d_%H%M%S")
    d = root / ("%s_%s" % (kind, stamp))
    # two jobs in the same second must not share their folder
    n = 2
    while d.exists():
        d = root / ("%s_%s_%d" % (kind, stamp, n))
        n += 1
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------------------------------------------------------------- ComfyUI session (ours only)
def comfy_up():
    try:
        urllib.request.urlopen(comfy_live.comfy_url() + "/queue", timeout=2)
        return True
    except Exception:  # noqa: BLE001
        return False


COMFY_NOT_FOUND = ("ComfyUI introuvable : indique son dossier (Mes créations). "
                   "Il faut le dossier qui contient ComfyUI/ et python_embeded/.")


def _comfy_start_cmd(found):
    """La commande de demarrage de ComfyUI (host et port viennent de l'URL du runner)."""
    if not found.get("python"):
        raise JobError("python_embeded introuvable dans %s : ComfyUI ne peut pas être lancé d'ici "
                       "(démarre ComfyUI à la main, il sera utilisé)" % found["root"])
    cmd = [str(found["python"]), "-s", "ComfyUI/main.py",
           "--windows-standalone-build", "--disable-auto-launch", "--reserve-vram", "0.5", "--cache-none"]
    parts = urllib.parse.urlsplit(comfy_live.comfy_url())
    if parts.hostname:
        cmd += ["--listen", parts.hostname]
    if parts.port:
        cmd += ["--port", str(parts.port)]
    return cmd


@contextmanager
def comfy_session(job, log_dir):
    """Use a running ComfyUI as is; else start ours (6 GB settings) and stop it at the end (ours only)."""
    started = None
    if not comfy_up():
        # Le pack comfyui-pixeliate (apercus + questions) doit etre dans custom_nodes
        # AVANT que ComfyUI demarre, sinon il ne le chargera pas.
        found = comfy_locate.comfy_paths()
        if found is None:
            raise JobError(COMFY_NOT_FOUND)
        comfy_live.ensure_node_pack(log=job.log)
        # la chaine 3D (py3d) tourne avec le Python de l'app (numpy, PIL, scipy), pas celui de ComfyUI
        os.environ.setdefault("PIXELIATE_PX3D_PY", sys.executable)
        comfy_live.write_pack_paths(python=sys.executable)
        job.progress("Démarrage du moteur de dessin (ComfyUI)", stage="engine")
        log = open(Path(log_dir) / "comfy.log", "a", encoding="utf-8")
        started = subprocess.Popen(_comfy_start_cmd(found),
                                   cwd=found["root"], stdout=log, stderr=log,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                                   # Linux / macOS: its own process group, so _kill_tree stops its children too
                                   start_new_session=(os.name != "nt"))
        for _ in range(120):
            if comfy_up():
                break
            if started.poll() is not None:
                raise JobError("ComfyUI s'est arrêté au démarrage (voir comfy.log)")
            time.sleep(3)
        else:
            raise JobError("ComfyUI ne répond pas sur %s" % comfy_live.comfy_url())
    elif comfy_live.ping() is None:
        # ComfyUI tournait deja : le pack n'est pas charge, les questions prendront leur defaut.
        job.log("le pack comfyui-pixeliate n'est pas chargé : redémarre ComfyUI")
    try:
        yield
    finally:
        if started is not None:
            _kill_tree(started)


def _os_kind() -> str:
    """'windows', 'macos' or 'linux' (the tests replace it to simulate the other systems)."""
    if os.name == "nt":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def _kill_tree(proc) -> None:
    """Stop the ComfyUI we started (and its children). Only that process.

    Windows: taskkill /T /F takes the whole tree. Linux and macOS: the process group, but only when the process
    leads its own group (started with start_new_session=True); otherwise only the process itself. The group of
    Pixeliate is never signalled."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
        return
    _kill_unix(proc)


def _kill_unix(proc) -> None:
    import signal
    try:
        pgid = os.getpgid(proc.pid)
        if pgid == proc.pid:                  # the process is the leader of its own group: ours
            os.killpg(pgid, signal.SIGTERM)
            return
    except (ProcessLookupError, PermissionError, OSError):
        pass
    proc.terminate()


# ---------------------------------------------------------------- pixelize (CPU)
def figure_mask(img):
    """Figure = not near-white, reached from nothing: Krea paints on plain white."""
    a = np.asarray(img.convert("RGB")).astype(np.int32)
    return ~((a[..., 0] > 236) & (a[..., 1] > 236) & (a[..., 2] > 236))


def _components(mask):
    """4-connected components of a boolean mask -> list of (size, [(y, x), ...]). numpy + lists only."""
    h, w = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    out = []
    for y0, x0 in zip(*np.nonzero(mask)):
        if seen[y0, x0]:
            continue
        stack, pts = [(int(y0), int(x0))], []
        seen[y0, x0] = True
        while stack:
            y, x = stack.pop()
            pts.append((y, x))
            for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    stack.append((ny, nx))
        out.append((len(pts), pts))
    return out


STRAY_PX = 4           # a piece this small, apart from the figure, is noise
AREA_BAND = (0.75, 1.30)   # a frame whose figure is outside this band (vs the first frames) has drifted
MIN_KEPT_FRAMES = 8


def clean_video_sprites(sprites):
    """Video models leave stray pixels around the figure and drift away from the start picture.

    1. every piece of the figure smaller than STRAY_PX px is erased;
    2. the clip stops at the first frame whose figure area leaves AREA_BAND of the first frames' median area
       (the background bleeding into the figure shows up as a jump in area), but never below MIN_KEPT_FRAMES.
    -> (sprites, info) with info = {kept, dropped, stray_removed}.
    """
    cleaned, stray_total, areas = [], 0, []
    for spr in sprites:
        arr = np.array(spr.convert("RGBA"))
        alive = arr[..., 3] > 127
        for size, pts in _components(alive):
            if size < STRAY_PX:
                for y, x in pts:
                    arr[y, x, 3] = 0
                stray_total += size
        areas.append(int((arr[..., 3] > 127).sum()))
        cleaned.append(Image.fromarray(arr, "RGBA"))
    ref = float(np.median(areas[:4])) if areas else 0.0
    keep = len(cleaned)
    if ref > 0:
        for i, a in enumerate(areas):
            if not (AREA_BAND[0] * ref <= a <= AREA_BAND[1] * ref):
                keep = i
                break
    keep = max(keep, min(MIN_KEPT_FRAMES, len(cleaned)))
    return cleaned[:keep], {"kept": keep, "dropped": len(cleaned) - keep, "stray_removed": stray_total}


def pixelize(cells, fig_h=FIG_H, colours=COLOURS):
    """Painted cells (RGB, white background) -> RGBA sprites of SPRITE px, one scale and one palette for all."""
    sprites, _scale, _palette = pixelize_batch(cells, fig_h=fig_h, colours=colours)
    return sprites


def pixelize_batch(cells, fig_h=FIG_H, colours=COLOURS, scale=None, palette=None):
    """Comme pixelize, mais on peut reutiliser l'echelle et la palette deja calculees.

    -> (sprites, scale, palette) : une image qui arrive plus tard peut donc
    partager l'echelle et la palette des images deja faites.
    """
    boxes = []
    for c in cells:
        m = figure_mask(c)
        ys, xs = np.nonzero(m)
        if not len(ys):
            raise JobError("image vide : le moteur n'a rien peint")
        boxes.append((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1))
    if scale is None:
        scale = fig_h / max(b[3] - b[1] for b in boxes)
        scale = min(scale, (SPRITE - 4) / max(b[2] - b[0] for b in boxes))
    small = []
    for c, (x0, y0, x1, y1) in zip(cells, boxes):
        crop = c.convert("RGB").crop((x0, y0, x1, y1))
        m = Image.fromarray((figure_mask(crop) * 255).astype(np.uint8), "L")
        w, h = max(1, round((x1 - x0) * scale)), max(1, round((y1 - y0) * scale))
        rgb = crop.resize((w, h), Image.BOX)
        alpha = m.resize((w, h), Image.BOX).point(lambda v: 255 if v >= 128 else 0)
        small.append((rgb, alpha))
    # one palette for every cell (median cut over the opaque pixels of all of them)
    if palette is None:
        strip = Image.new("RGB", (sum(r.width for r, _ in small), max(r.height for r, _ in small)), (255, 255, 255))
        x = 0
        for r, a in small:
            strip.paste(r, (x, 0), a)
            x += r.width
        palette = strip.quantize(colours, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    out = []
    for r, a in small:
        q = r.quantize(palette=palette, dither=Image.Dither.NONE).convert("RGB")
        spr = Image.new("RGBA", (SPRITE, SPRITE), (0, 0, 0, 0))
        ox, oy = (SPRITE - r.width) // 2, SPRITE - 6 - r.height          # feet on a common ground line
        spr.paste(q, (ox, max(0, oy)), a)
        out.append(spr)
    return out, scale, palette


def pixelize_clip(dirs, fig_h=FIG_H, colours=COLOURS):
    """Un clip entier : toutes ses directions et toutes ses frames partagent UNE echelle et UNE palette.

    dirs = {DIR: [images peintes]} -> {DIR: [sprites RGBA]} (memes listes, memes cles, dans l'ordre DIRS8).
    """
    order = [d for d in DIRS8 if dirs.get(d)]
    cells, owners = [], []
    for d in order:
        for img in dirs[d]:
            cells.append(img)
            owners.append(d)
    if not cells:
        return {}
    sprites, _scale, _palette = pixelize_batch(cells, fig_h=fig_h, colours=colours)
    out = {d: [] for d in order}
    for d, spr in zip(owners, sprites):
        out[d].append(spr)
    return out


def mirror_missing(sprites_by_dir):
    """Les directions W, SW, NW absentes sont le miroir pixel pres de E, SE, NE (fait sur les sprites)."""
    out = dict(sprites_by_dir)
    for target, source in MIRROR.items():
        if target not in out and source in out:
            out[target] = [s.transpose(Image.FLIP_LEFT_RIGHT) for s in out[source]]
    return out


def final_dirs(dirs, mirror):
    """Les directions qu'un clip aura une fois les miroirs faits (ordre DIRS8)."""
    names = set(dirs)
    if mirror:
        for target, source in MIRROR.items():
            if target not in names and source in names:
                names.add(target)
    return [d for d in DIRS8 if d in names]


def preview_sprite(img):
    """L'apercu d'un partial : le sprite 128 px de l'image (RGBA)."""
    try:
        return pixelize([img.convert("RGB")])[0]
    except (JobError, ValueError):
        out = img.convert("RGBA").copy()
        out.thumbnail((SPRITE, SPRITE), Image.BOX)
        return out


def write_clip(out_dir, clip, sprites_by_dir):
    """<out>/<clip>/sprites/<DIR>/sprite_XX.png (le layout de load_sprites)."""
    for d, frames in sprites_by_dir.items():
        sd = out_dir / clip / "sprites" / d
        sd.mkdir(parents=True, exist_ok=True)
        for i, im in enumerate(frames):
            im.save(sd / ("sprite_%02d.png" % i))
    names = [d for d in DIRS8 if d in sprites_by_dir]
    return {"clip": clip, "path": rel(out_dir / clip / "sprites"), "dirs": names,
            "frames": max((len(sprites_by_dir[d]) for d in names), default=0)}


# ---------------------------------------------------------------- hardware_probe (CPU)
def _run(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=15).stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


def parse_int(text) -> int:
    """Un entier lu dans la sortie d'une commande (sysctl), 0 si ce n'en est pas un."""
    try:
        return int(str(text).strip())
    except ValueError:
        return 0


def cpu_name_from_cpuinfo(text) -> str:
    """Le nom du processeur dans /proc/cpuinfo (la ligne « model name »), ou ''."""
    for line in (text or "").splitlines():
        key, sep, value = line.partition(":")
        if sep and key.strip().lower() == "model name" and value.strip():
            return value.strip()
    return ""


def gpu_from_nvidia_smi(text):
    """La carte NVIDIA d'une sortie `nvidia-smi --query-gpu=name,memory.total --format=csv,noheader,nounits`."""
    if not text:
        return None
    try:
        name, mem = [s.strip() for s in text.splitlines()[0].split(",")[:2]]
        return {"name": name, "vram_gb": round(float(mem) / 1024, 1), "vendor": "nvidia"}
    except (ValueError, IndexError):
        return None


def _read_text(path) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _cpu_name(kind) -> str:
    if kind == "windows":
        return _run(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor | Select-Object -First 1).Name"]) or platform.processor()
    if kind == "macos":
        return _run(["sysctl", "-n", "machdep.cpu.brand_string"]) or platform.processor()
    return cpu_name_from_cpuinfo(_read_text("/proc/cpuinfo")) or platform.processor()


def _is_apple_silicon() -> bool:
    return _os_kind() == "macos" and platform.machine().lower() in ("arm64", "aarch64")


def _disk_root() -> str:
    """Le disque ou vont les sorties (sa racine). Sans racine : le dossier personnel (jamais « C:\\\\» en dur)."""
    try:
        anchor = Path(px_paths.jobs_out_dir()).anchor
    except Exception:  # noqa: BLE001
        anchor = ""
    return anchor or str(Path.home())


def _ram_bytes():
    """La RAM totale : psutil si l'installation l'a, sinon l'API du systeme (Windows, macOS ou Linux), sans dependance."""
    try:
        import psutil
        return psutil.virtual_memory().total, psutil.cpu_count(logical=False), psutil.cpu_count()
    except ImportError:
        pass
    threads = os.cpu_count() or 1
    kind = _os_kind()
    if kind == "macos":
        return parse_int(_run(["sysctl", "-n", "hw.memsize"])), None, threads
    if kind == "windows":
        import ctypes

        class MemoryStatus(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong),
                        ("total_phys", ctypes.c_ulonglong), ("avail_phys", ctypes.c_ulonglong),
                        ("total_page", ctypes.c_ulonglong), ("avail_page", ctypes.c_ulonglong),
                        ("total_virtual", ctypes.c_ulonglong), ("avail_virtual", ctypes.c_ulonglong),
                        ("avail_extended", ctypes.c_ulonglong)]
        status = MemoryStatus()
        status.length = ctypes.sizeof(MemoryStatus)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
        return int(status.total_phys), None, threads
    try:
        return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE"), None, threads
    except (ValueError, OSError, AttributeError):
        return 0, None, threads


def probe_hardware() -> dict:
    """The machine as Pixeliate sees it: gpu / ram / cpu / disk and the recommended tier (shared by the
    hardware_probe job and the install report)."""
    kind = _os_kind()
    gpu = gpu_from_nvidia_smi(_run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"]))
    ram_total, cores, threads = _ram_bytes()
    ram = round(ram_total / 1024 ** 3)
    cpu_name = _cpu_name(kind)
    if gpu is None and _is_apple_silicon():
        # Apple Silicon: the GPU shares the unified memory, there is no CUDA
        gpu = {"name": cpu_name, "vram_gb": ram, "vendor": "apple"}
    cpu = {"name": cpu_name, "cores": cores or threads, "threads": threads}
    drive = _disk_root()       # le disque ou vont les sorties (sa racine)
    disk = round(shutil.disk_usage(drive).free / 1024 ** 3)
    reasons = []
    vram = gpu["vram_gb"] if gpu else 0
    if gpu and gpu.get("vendor") == "apple":
        tier = "none"
        reasons.append("Apple GPU: ComfyUI runs on MPS, untested with Pixeliate")
    elif gpu and vram >= 15.5 and ram >= 32:
        tier = "high"
        reasons.append("carte de %s Go : vidéo locale possible" % vram)
    elif gpu and vram >= 3.5 and ram >= 16:
        tier = "full"
        reasons.append("Krea2 tient sur %s Go de carte avec %d Go de RAM (~5 min par image mesuré sur 6 Go)" % (vram, ram))
    elif gpu and vram >= 3.5:
        tier = "light"
        reasons.append("moins de 16 Go de RAM : Krea2 ne tient pas, images fixes SD1.5 seulement")
    else:
        tier = "none"
        reasons.append("pas de carte NVIDIA utilisable")
        if ram >= 16:
            reasons.append("Krea2 possible sur le processeur, la nuit (~35 min par image)")
    if disk < 15 and tier in ("full", "high"):
        reasons.append("seulement %d Go libres sur %s : il en faut ~13" % (disk, drive))
    return dict(gpu=gpu, ram_gb=ram, cpu=cpu, disk_free_gb=disk, disk=drive, tier=tier, reasons=reasons,
                measured={"krea_gpu_s_per_image": 278, "krea_cpu_s_per_image": 2055})


def job_hardware_probe(job, params):
    job.result(**probe_hardware())
    return 0


# ---------------------------------------------------------------- image_from_text (GPU)
def neutral_guide(out_path):
    """A blank white canvas for subjects with no mannequin (objects, unknown creatures): any shape in the guide is
    copied by Krea2 (a grey rounded body came back as a grey pebble, 2026-11-27), so the silhouette must be left free."""
    im = Image.new("RGB", (512, 512), (255, 255, 255))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    im.save(out_path)
    return out_path


def mannequin_file(name, filename):
    """Un guide du corps : d'abord ceux fournis avec l'app (assets/guides), puis l'arbre de recherche. None sinon."""
    p = px_paths.guides_dir() / name / filename
    if p.is_file():
        return p
    research = research_file("experiments", "pixel_readability", "out", "mannequins", name, filename)
    if research is not None and research.is_file():
        return research
    return None


def body_guide(body, out_dir):
    """-> (guide path, is_human, note).  'humanoid' = the validated A-pose mannequin; a species id = its body; anything
    else (objects, creatures with no mannequin yet) = a neutral soft body, said in the note."""
    name = {"humanoid": "human_apose", "humain": "human_apose", "personnage": "human_apose"}.get(body or "humanoid", body)
    human = name.startswith("human")
    p = mannequin_file(name, "guide_S_512.png" if human else "guide_S_grey_512.png")
    if p is None:
        try:
            import creature_assets
            import interp_rules
            b, _ = creature_assets.resolve_body(body, interp_rules.species_info(body))
        except Exception:  # noqa: BLE001
            b = None
        # creatures: grey clay in, Krea paints everything
        p = mannequin_file(b or "_none", "guide_S_grey_512.png")
    if p is not None:
        return p, p.parent.name.startswith("human"), ""
    note = "pas encore de corps pour « %s » : guide neutre (la forme sera libre)" % body
    return neutral_guide(out_dir / "guide_neutre_512.png"), False, note


def build_words(desc, human, note):
    """Les mots envoyes au moteur de dessin (le meme texte pour tous les moteurs)."""
    if note:      # no body: free shape, painted from a blank canvas
        return "Draw %s as a pixel art game asset. %s" % (desc, NEUTRAL_STYLE)
    what = "block-coloured" if human else "grey clay"
    return ("Repaint this %s figure as %s, front view facing the viewer. " % (what, desc)) + (STYLE if human else CREATURE_STYLE)


def sd_words(desc, human, note):
    """Prompt for SD-family workflows (SD1.5 / SDXL / imported): short, tag style."""
    kind = "game asset" if note else ("game character, full body, standing" if human else "cute game monster, full body")
    return "pixel art, %s, %s, front view, centered, plain white background, clean outlines, flat colors" % (desc, kind)


def job_image_from_text(job, params):
    desc = (params.get("description") or "").strip()
    if not desc:
        raise JobError("parametre 'description' manquant")
    body = (params.get("body") or "humanoid").strip()
    seed = int(params.get("seed") or 2024)
    variants = max(1, min(MAX_VARIANTS, int(params.get("variants") or 1)))
    engine_id = str(params.get("engine") or "").strip() or engines.flow_engine("image")
    try:
        engine = engines.get_engine(engine_id)
    except engines.EngineError as exc:
        raise JobError(str(exc))
    if engine.get("status") == "missing":
        job.log("moteur %s : modele(s) manquant(s) (%s)" % (engine["id"], ", ".join(engine.get("missing") or [])))
    if engine.get("archetype", "image") != "image":
        raise JobError("le moteur « %s » fait %s, pas une image : lance-le avec run_archetype"
                       % (engine["id"], engine.get("archetype")))
    out = new_dir("image")
    guide_path, human, note = body_guide(body, out)
    if note:
        job.log(note)
    if engine.get("family") != "krea":
        # SD-family checkpoints copy a coloured guide (blocks came back as clothes, 2026-11-27): grey clay, and the
        # short tag-style prompt these models were trained on.
        grey = guide_path.with_name(guide_path.name.replace("guide_S_512", "guide_S_grey_512"))
        if grey.is_file():
            guide_path = grey
    job.progress("Préparation du corps (%s)" % guide_path.parent.name, stage="guide", pct=5)
    words = build_words(desc, human, note) if engine.get("family") == "krea" else sd_words(desc, human, note)
    sprites = []
    scale = palette = None
    for i in range(variants):
        vseed = seed + i
        if FAKE:
            painted = _fake_painted(i)
            _fake_workflow(job, engine, guide_path, words, vseed, out, i)
        else:
            painted = _paint_workflow(job, engine, guide_path, words, vseed, out, i,
                                      night=bool(params.get("night")))
        painted.save(out / ("painted_512_%02d.png" % i))
        if i == 0:
            painted.save(out / "painted_512.png")
        job.progress("Remise en pixels de la variante %d/%d (128 px, 32 couleurs)" % (i + 1, variants),
                     stage="pixel", pct=15 + 70 * (i + 1) // variants)
        batch, scale, palette = pixelize_batch([painted], scale=scale, palette=palette)
        sprites.extend(batch)
        # l'image existe : elle part tout de suite (partial)
        job.partial(index=i, total=variants, label="variante %d" % (i + 1), png_b64=b64png(batch[0]))
    clip = write_clip(out, "image", {"S": sprites})
    (out / "job.json").write_text(json.dumps({"kind": "image", "description": desc, "body": body, "seed": seed,
                                              "guide": rel(guide_path), "note": note, "fake": FAKE,
                                              "engine": engine["id"], "variants": variants},
                                             ensure_ascii=False, indent=1), encoding="utf-8")
    job.result(out_dir=rel(out), clips=[clip], preview_png_b64=b64png(sprites[0]), description=desc, note=note,
               engine=engine["id"], engine_label=engines.label_of(engine),
               engine_label_i18n=engine.get("label") or {}, variants=variants, frames=len(sprites))
    return 0


def _synthetic_painted():
    """Mode factice sans arbre de recherche : une figure peinte (a plat, contour net) sur fond blanc, 512 px."""
    im = Image.new("RGB", (512, 512), (255, 255, 255))
    d = ImageDraw.Draw(im)
    ink, skin, cloth = (30, 30, 40), (232, 190, 150), (70, 110, 180)
    d.ellipse((216, 60, 296, 140), fill=skin, outline=ink, width=6)           # tete
    d.rectangle((196, 150, 316, 300), fill=cloth, outline=ink, width=6)       # buste
    d.rectangle((206, 300, 246, 440), fill=cloth, outline=ink, width=6)       # jambe G
    d.rectangle((266, 300, 306, 440), fill=cloth, outline=ink, width=6)       # jambe D
    return im


def _fake_painted(variant):
    """Mode factice : le tableau deja peint, decale d'un cran par variante (l'archer de l'arbre de recherche,
    ou une figure synthetique si l'arbre n'est pas la)."""
    front = research_file("experiments", "triposg_probe", "out", "archer_normal_a", "front.png")
    if front is not None and front.is_file():
        src = Image.open(front).convert("RGB")
    else:
        src = _synthetic_painted()
    if not variant:
        return src
    out = Image.new("RGB", src.size, (255, 255, 255))
    out.paste(src, ((variant % 4) * 3, 0))
    return out


def _paint_workflow(job, engine, guide_path, words, seed, out, variant=0, night=False):
    """Workflow ComfyUI (fourni ou importe, Krea2 compris) : guide envoye, texte et graine patches."""
    guide = Image.open(guide_path).convert("RGB")
    minutes = engine.get("minutes")
    with comfy_session(job, out):
        job.progress("%s peint ton image%s" % (engines.label_of(engine),
                                                (" (~%d min)" % minutes) if minutes else ""),
                     stage="paint", pct=15)
        try:
            # la taille suit le guide pour Krea2 ; les workflows SD gardent leur resolution native
            size = guide.size if engine.get("family") == "krea" else None
            images = engines.run_engine(engine, guide=guide, words=words, seed=seed,
                                        size=size, timeout=2400.0, job=job,
                                        night=night)
        except engines.EngineError as exc:
            raise JobError(str(exc))
    return images[0].convert("RGB")


def _fake_workflow(job, engine, guide_path, words, seed, out, variant=0):
    """Mode factice : on patche le workflow du moteur pour verifier le code (sans ComfyUI)."""
    try:
        wf = json.loads(json.dumps(engine.get("workflow") or {}))
        roles = engine.get("roles") or engines.detect_roles(wf, engine.get("slot"))[0]
        guide = Image.open(guide_path)
        engines.patch_roles(wf, roles, text=words, seed=seed,
                            image_name=Path(guide_path).name if roles.get("guide") else None,
                            size=guide.size if engine.get("family") == "krea" else None)
        dump = json.dumps(wf, ensure_ascii=False, indent=1)
        (out / ("workflow_patched_%02d.json" % variant)).write_text(dump, encoding="utf-8")
        if variant == 0:
            (out / "workflow_patched.json").write_text(dump, encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        job.log("workflow factice non construit : %s" % exc)


# ---------------------------------------------------------------- character_views (GPU, 2 phases)
def research_tp():
    """Le dossier TripoSG de l'arbre de recherche (chaine integree « Personnage 8 directions »), ou ResearchMissing."""
    return px_paths.need_research() / "experiments" / "triposg_probe"


def job_character_views(job, params):
    phase = (params.get("phase") or "guide").strip()
    TP = research_tp()                   # chaine integree : sans l'arbre de recherche, un message en francais
    if phase == "guide":
        desc = (params.get("description") or "").strip()
        if not desc:
            raise JobError("parametre 'description' manquant")
        out = new_dir("views")
        name = "pix_" + out.name
        tdir = TP / "out" / ("_pix_tests" if FAKE else "") / name
        (out / "job.json").write_text(json.dumps({"kind": "views", "description": desc, "triposg_dir": rel(tdir), "fake": FAKE},
                                                 ensure_ascii=False, indent=1), encoding="utf-8")
        if FAKE:
            src = TP / "out" / "archer_normal_a"
            tdir.mkdir(parents=True, exist_ok=True)
            for f in ("front.png", "guide_clay.png"):
                shutil.copy(src / f, tdir / f)
        else:
            env = dict(os.environ, PTV_STYLE=STYLE, PYTHONIOENCODING="utf-8")
            mannequin = mannequin_file("human_apose", "guide_S_512.png")
            if mannequin is None:
                raise JobError("guide du corps humain introuvable (assets/guides/human_apose)")
            with comfy_session(job, out):
                job.progress("Krea2 peint la face (~5 min)", stage="front", pct=5)
                _step(job, [str(research_python()), "-u", "front_from_mannequin.py", name, desc,
                            str(mannequin), "--pose", "A"], env, out / "run.log")
                job.progress("TripoSG construit la forme 3D (~11 min)", stage="shape", pct=35)
                _step(job, [str(research_python()), "-u", "prompt_to_views.py", name, desc, "--pose", "A", "--until-guide"], env, out / "run.log")
        if not (tdir / "guide_clay.png").is_file():
            raise JobError("le guide d'argile n'a pas été produit (voir run.log)")
        front = Image.open(tdir / "front.png").convert("RGB")
        # la face peinte part tout de suite (partial)
        job.partial(index=0, total=1, label="face", png_b64=b64png(preview_sprite(front)))
        job.result(job_dir=rel(out), front_png_b64=b64png(Image.open(tdir / "front.png")),
                   guide_png_b64=b64png(Image.open(tdir / "guide_clay.png")), description=desc)
        return 0
    if phase != "paint":
        raise JobError("phase inconnue : %s" % phase)
    out = px_paths.resolve_rel(params.get("job_dir") or "")
    meta_p = out / "job.json"
    if not meta_p.is_file():
        raise JobError("job_dir invalide (pas de job.json)")
    meta = json.loads(meta_p.read_text(encoding="utf-8"))
    tdir = px_paths.resolve_rel(meta["triposg_dir"])
    name, desc = tdir.name, meta["description"]
    (tdir / "OWNER_OK.txt").write_text("%s : guide validé dans Pixeliate (onglet Créer)\n" % time.strftime("%Y-%m-%d %H:%M"), encoding="utf-8")
    if FAKE:
        shutil.copy(TP / "out" / "archer_normal_a" / "krea_clay.png", tdir / "krea_clay.png")
    else:
        env = dict(os.environ, PTV_STYLE=STYLE, PYTHONIOENCODING="utf-8")
        with comfy_session(job, out):
            job.progress("Krea2 peint les 5 vues d'un coup (~5 à 15 min, jusqu'à 3 essais)", stage="sheet", pct=10)
            _step(job, [str(research_python()), "-u", "prompt_to_views.py", name, desc, "--pose", "A"], env, out / "run.log")
    sheet = Image.open(tdir / "krea_clay.png").convert("RGB")
    w = sheet.width // 5
    cells = [sheet.crop((i * w, 0, (i + 1) * w, sheet.height)) for i in range(5)]
    job.progress("Remise en pixels des 5 vues + 3 vues miroir", stage="pixel", pct=92)
    painted = pixelize(cells)
    sprites = {}
    for i, (d, spr) in enumerate(zip(VIEW_DIRS, painted)):
        # chaque vue peinte part tout de suite (partial)
        job.partial(index=i, total=len(VIEW_DIRS), label="vue %s" % d, png_b64=b64png(spr))
        sprites[d] = [spr]
    for d, src in MIRROR.items():
        sprites[d] = [sprites[src][0].transpose(Image.FLIP_LEFT_RIGHT)]
    clip = write_clip(out, "vues", {d: sprites[d] for d in DIRS8})
    gates = None
    try:
        gates = json.loads((tdir / "rapport.json").read_text(encoding="utf-8")).get("gates_passed")
    except (OSError, ValueError):
        pass
    job.result(out_dir=rel(out), clips=[clip], gates_passed=gates, mirrored=list(MIRROR),
               preview_png_b64=b64png(sprites["S"][0]))
    return 0


def _step(job, cmd, env, logfile):
    with open(logfile, "a", encoding="utf-8") as lf:
        p = subprocess.Popen(cmd, cwd=str(research_tp()), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, encoding="utf-8", errors="replace")
        for line in p.stdout:
            lf.write(line)
            line = line.strip()
            if line and ("painted" in line or "gates" in line or "shape made" in line or "kept" in line or "guide ready" in line):
                job.log(line)
        p.wait()
    if p.returncode:
        raise JobError("étape échouée (%s, code %d) : voir %s" % (Path(cmd[2]).name, p.returncode, rel(logfile)))


# ---------------------------------------------------------------- animate_layer (GPU)
def _is_wan(engine) -> bool:
    """Wan veut un nombre de frames de la forme 4n+1."""
    for model in engine.get("models") or []:
        if "wan" in str((model or {}).get("file", "")).lower():
            return True
    for node in (engine.get("workflow") or {}).values():
        if isinstance(node, dict) and "wan" in str(node.get("class_type", "")).lower():
            return True
    return False


def _wan_frames(count: int) -> int:
    """Le plus petit 4n+1 qui couvre le nombre de frames demande."""
    count = max(1, int(count))
    return 4 * ((count - 1 + 3) // 4) + 1


def _fake_anim_frames(start, count):
    """Mode factice : les vraies frames Wan 2.2 si elles sont la (arbre de recherche), sinon des copies decalees."""
    # PIXELIATE_WAN_FRAMES (optionnel) : un dossier de frames frame_*.png ; sans lui, des copies decalees
    raw = os.environ.get("PIXELIATE_WAN_FRAMES")
    wan = Path(raw) if raw else None
    files = sorted(wan.glob("frame_*.png")) if wan is not None and wan.is_dir() else []
    if files:
        return [Image.open(files[i % len(files)]).convert("RGB") for i in range(count)]
    out = []
    for i in range(8):
        canvas = Image.new("RGB", start.size, (255, 255, 255))
        canvas.paste(start, ((i % 4) * 2, (i // 4) * 2))
        out.append(canvas)
    return out


def job_animate_layer(job, params):
    """Anime le calque actif : son image part sur le moteur « animation », les frames reviennent en sprites."""
    png_b64 = params.get("png_b64")
    if not isinstance(png_b64, str) or not png_b64.strip():
        raise JobError("parametre 'png_b64' manquant")
    prompt = (params.get("prompt") or "").strip()
    frames = int(params.get("frames") or 16)
    seed = int(params.get("seed") or 2024)
    engine_id = str(params.get("engine") or "").strip() or engines.flow_engine("animate")
    try:
        engine = engines.get_engine(engine_id)
    except engines.EngineError as exc:
        raise JobError(str(exc))
    if engine.get("archetype", "image") != "animation":
        raise JobError("le moteur « %s » ne fait pas d'animation (archétype %s) : il ne peut pas animer un calque"
                       % (engine["id"], engine.get("archetype", "image")))
    if engine.get("status") == "missing":
        job.log("moteur %s : modele(s) manquant(s) (%s)" % (engine["id"], ", ".join(engine.get("missing") or [])))
    try:
        layer = Image.open(io.BytesIO(base64.b64decode(png_b64))).convert("RGBA")
    except Exception as exc:  # noqa: BLE001
        raise JobError("image invalide : %s" % exc)
    if not np.asarray(layer)[..., 3].any():
        raise JobError("le calque est vide : dessine quelque chose avant d'animer")
    # le calque part sur fond blanc (les moteurs de video travaillent sur du RGB)
    start = Image.new("RGB", layer.size, (255, 255, 255))
    start.paste(layer, (0, 0), layer)
    out = new_dir("anim")
    if FAKE:
        job.progress("Frames factices (%s)" % engine["id"], stage="animate", pct=15)
        images = _fake_anim_frames(start, frames)
    else:
        want = _wan_frames(frames) if _is_wan(engine) else frames
        with comfy_session(job, out):
            job.progress("%s anime ton calque" % engines.label_of(engine), stage="animate", pct=15)
            try:
                images = engines.run_engine(engine, start_image=start, words=prompt, seed=seed,
                                            frames=want, timeout=3600.0, job=job,
                                            night=bool(params.get("night")))
            except engines.EngineError as exc:
                raise JobError(str(exc))
    images = [im.convert("RGB") for im in images]
    if not images:
        raise JobError("le moteur d'animation n'a rendu aucune frame")
    job.progress("Remise en pixels de %d frames (128 px, une seule palette)" % len(images), stage="pixel", pct=90)
    sprites = pixelize(images)
    if _is_wan(engine):                                  # a video model: stray pixels, then the drift at the end
        sprites, cleanup = clean_video_sprites(sprites)
        job.log("nettoyage vidéo : %d pixels isolés retirés, %d frame(s) instable(s) coupée(s), %d gardées"
                % (cleanup["stray_removed"], cleanup["dropped"], cleanup["kept"]))
    for i, spr in enumerate(sprites):
        if i % 4 == 0:
            job.partial(index=i, total=len(sprites), label="frame %d" % i, png_b64=b64png(spr))
    clip = write_clip(out, "anim", {"S": sprites})
    (out / "job.json").write_text(json.dumps({"kind": "anim", "prompt": prompt, "seed": seed,
                                              "engine": engine["id"], "frames": len(sprites),
                                              "fake": FAKE}, ensure_ascii=False, indent=1), encoding="utf-8")
    job.result(out_dir=rel(out), clips=[clip], preview_png_b64=b64png(sprites[0]),
               engine=engine["id"], engine_label=engines.label_of(engine),
               engine_label_i18n=engine.get("label") or {}, frames=len(sprites))
    return 0


# ---------------------------------------------------------------- propagate_master (CPU)
def _alpha_offset(sprite_a, key_a128):
    """Shift (dy, dx) that best lays the key's downsampled alpha on the sprite's alpha."""
    best, arg = -1, (0, 0)
    for dy in range(-12, 13):
        for dx in range(-12, 13):
            s = (np.roll(key_a128, (dy, dx), axis=(0, 1)) & sprite_a).sum()
            if s > best:
                best, arg = s, (dy, dx)
    return arg


def job_propagate_master(job, params):
    TRIPO = research_tripo()             # chaine integree : sans l'arbre de recherche, un message en francais
    job_dir = px_paths.resolve_rel(params.get("job_dir") or "")
    d = (params.get("direction") or "").strip()
    if d not in DIRS8:
        raise JobError("direction invalide : %r" % d)
    if not (job_dir / "krea_fit" / d / "f_00.png").is_file():
        raise JobError("ce calque ne vient pas d'une chaîne de monstre (pas d'image maître krea_fit/%s)" % d)
    edited = Image.open(io.BytesIO(base64.b64decode(params.get("edited_png_b64") or ""))).convert("RGBA")
    orig = Image.open(job_dir / "idle" / "sprites" / d / "sprite_00.png").convert("RGBA")
    if edited.size != orig.size:
        raise JobError("la frame retouchée doit faire %dx%d" % orig.size)
    ea, oa = np.asarray(edited).astype(int), np.asarray(orig).astype(int)
    changed = np.abs(ea - oa).sum(axis=2) > 0
    if not changed.any():
        raise JobError("aucune retouche trouvée sur la frame 0 de %s" % d)
    key_p = job_dir / "krea_fit" / d / "f_00.png"
    backup = job_dir / ("_avant_propagation_%s" % time.strftime("%H%M%S"))
    backup.mkdir()
    shutil.copytree(job_dir / "krea_fit", backup / "krea_fit")
    # a rigged shape job (px_creature_rig) keeps its shape in job.json: its flows are in the rig cache, its clips
    # are idle + move, and the painting was made on the REST pose (krea_warp --key-renders)
    try:
        meta = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        meta = {}
    shape = str(((meta.get("params") or {}).get("shape") or "")).strip()
    if shape:
        rig = px3d_bridge._rig_dir(shape)
        flows = {slot: rig / ("flow_" + slot) for slot in px3d_bridge.RIG_SLOTS}
        key_extra = ["--key-renders", str(rig / "key_rest" / "renders")]
    else:
        cache = px_paths.jobs_out_dir() / "_blob_cache"
        flows = {clip: cache / ("flow_" + clip) for clip in ("idle", "hop")}
        key_extra = []
    for clip in flows:
        if (job_dir / clip / "sprites").is_dir():
            shutil.copytree(job_dir / clip / "sprites", backup / clip / "sprites")
    key = Image.open(key_p).convert("RGBA")
    k = np.asarray(key).copy()
    f = key.width // orig.width                                     # 512 / 128 = 4
    key_a128 = np.asarray(key.split()[3].resize(orig.size, Image.BOX)) > 127
    dy, dx = _alpha_offset(oa[..., 3] > 127, key_a128)
    ys, xs = np.nonzero(changed)
    for y, x in zip(ys, xs):
        ky, kx = (y - dy) * f, (x - dx) * f
        if 0 <= ky < key.height and 0 <= kx < key.width:
            k[ky:ky + f, kx:kx + f] = ea[y, x]
    Image.fromarray(k.astype(np.uint8), "RGBA").save(key_p)
    job.log("%d pixels retouchés reportés sur l'image maître %s (décalage %d,%d)" % (len(ys), d, dx, dy))
    views = [p.name for p in (job_dir / "krea_fit").iterdir() if p.is_dir()]
    clips = []
    for i, (clip, fd) in enumerate(flows.items()):
        if not fd.is_dir():
            continue
        job.progress("Clip %s : la retouche suit le mouvement (direction %s)" % (clip, d), stage="warp", pct=20 + 40 * i)
        _idol(job, [str(TRIPO / "krea_warp.py"), str(fd / "flow"), str(job_dir / "krea_fit"), str(fd / "renders"),
                    str(job_dir / clip / "warp"), "--key", "0", "--views", d, "--no-shift", "--key-alpha"] + key_extra,
              job_dir)
        _idol(job, [str(TRIPO / "hybrid_sprites.py"), str(fd / "renders"), str(job_dir / clip / "warp"), str(job_dir / clip),
                    "--krea", ",".join(views), "--no-align", "--name", clip, "--gate", "99"], job_dir)
        clips.append({"clip": clip, "path": rel(job_dir / clip / "sprites")})
    job.result(clips=clips, direction=d, pixels=int(len(ys)), backup=rel(backup))
    return 0


def _idol(job, args, job_dir):
    with open(job_dir / "propagate.log", "a", encoding="utf-8") as lf:
        r = subprocess.run([str(px_paths.need_idol_python())] + args, cwd=str(research_tripo()), stdout=lf, stderr=subprocess.STDOUT)
    if r.returncode:
        raise JobError("étape %s échouée (voir propagate.log)" % Path(args[0]).name)


# ---------------------------------------------------------------- run_archetype (standard v2, GPU)
def _params_dict(raw):
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise JobError("'params' doit être un objet {id: valeur}")
    return raw


def _start_image(png_b64):
    """L'image de depart d'une animation : le calque sur fond blanc (comme animate_layer)."""
    if not isinstance(png_b64, str) or not png_b64.strip():
        raise JobError("parametre 'png_b64' manquant")
    try:
        layer = Image.open(io.BytesIO(base64.b64decode(png_b64))).convert("RGBA")
    except Exception as exc:  # noqa: BLE001
        raise JobError("image invalide : %s" % exc)
    if not np.asarray(layer)[..., 3].any():
        raise JobError("le calque est vide : dessine quelque chose avant d'animer")
    start = Image.new("RGB", layer.size, (255, 255, 255))
    start.paste(layer, (0, 0), layer)
    return start


def _fake_clips(archetype, clip, start, frames):
    """Mode factice : des sorties deja la (le GPU est remplace), une forme par archetype."""
    painted = _fake_painted(0).convert("RGB")
    if archetype == "animation":
        return {clip: {"S": _fake_anim_frames(start, frames)}}
    if archetype == "views":
        return {"views": {d: [painted] for d in VIEW_DIRS}}
    if archetype == "creature":
        # a creature engine is pixelized (the blob and the rig send their own 128 px sprites): the fake must too
        sprite = painted.resize((SPRITE, SPRITE), Image.LANCZOS)
        return {"idle": {d: [sprite] * max(1, frames) for d in ("S", "E")}}
    return {clip: {"S": [painted]}}


def _sprites_as_they_are(dirs):
    """Un clip deja en pixels (moteur « pixelized », lot B : Deformer) : les images partent telles quelles, DIRS8."""
    out = {}
    for d in DIRS8:
        if not dirs.get(d):
            continue
        frames = list(dirs[d])
        for im in frames:
            if im.size != (SPRITE, SPRITE):
                raise JobError("sprite déjà en pixels de %dx%d (attendu %dx%d) : %s"
                               % (im.size[0], im.size[1], SPRITE, SPRITE, d))
        out[d] = frames
    return out


def _write_archetype_clips(job, out, archetype, clips, pixelized=False):
    """Chaque clip : UNE echelle et UNE palette pour toutes ses directions, miroirs (views, creature),
    ecriture sur disque, puis un partial par direction des qu'elle est ecrite.
    pixelized=True : le moteur a deja pixelise son clip (une seule palette) : on ne le refait pas."""
    mirror = archetype in ("views", "creature")
    total = sum(len(final_dirs(dirs, mirror)) for dirs in clips.values())
    results, first, index = [], None, 0
    for clip, dirs in clips.items():
        if pixelized:
            job.progress("Clip %s déjà en pixels (%d direction(s)) : copie sans nouvelle palette" % (clip, len(dirs)),
                         stage="pixel")
            sprites = _sprites_as_they_are(dirs)
        else:
            job.progress("Remise en pixels du clip %s (%d direction(s), une palette)" % (clip, len(dirs)),
                         stage="pixel")
            sprites = pixelize_clip(dirs)
        if not sprites:
            continue
        if mirror:
            sprites = mirror_missing(sprites)
        info = write_clip(out, clip, sprites)
        for d in info["dirs"]:
            if first is None:
                first = sprites[d][0]
            job.partial(index=index, total=total, label="%s %s" % (clip, d), png_b64=b64png(sprites[d][0]))
            index += 1
        info["mirrored"] = [d for d in info["dirs"] if d not in dirs]
        results.append(info)
    return results, first


# ---------------------------------------------------------------- retouche (archetype retouch, 2026-11-30)
RETOUCH_FAKE_FILL = (200, 40, 40)      # mode factice : la zone repeinte (un rouge franc, facile a voir)
RETOUCH_PROMPT = "pixel art, clean pixels, sharp outlines"   # quand l'utilisateur n'ecrit rien


def _png_rgba(raw_b64, what):
    try:
        return Image.open(io.BytesIO(base64.b64decode(raw_b64))).convert("RGBA")
    except Exception as exc:  # noqa: BLE001
        raise JobError("%s invalide : %s" % (what, exc))


def _retouch_inputs(params):
    """png_b64 (la picture, transparence gardee) et mask_b64 (facultatif : blanc = la zone a changer)."""
    if not isinstance(params.get("png_b64"), str) or not params["png_b64"].strip():
        raise JobError("parametre 'png_b64' manquant")
    pic = _png_rgba(params["png_b64"], "image")
    mask = None
    if isinstance(params.get("mask_b64"), str) and params["mask_b64"].strip():
        mask = _png_rgba(params["mask_b64"], "masque").convert("L")
        if mask.size != pic.size:
            raise JobError("le masque (%dx%d) et l'image (%dx%d) n'ont pas la même taille"
                           % (mask.size[0], mask.size[1], pic.size[0], pic.size[1]))
    return pic, mask


def _on_white(pic):
    """Une image RGB sur fond blanc : ce que voit le modele (la transparence n'a pas de sens pour lui)."""
    flat = Image.new("RGB", pic.size, (255, 255, 255))
    flat.paste(pic, (0, 0), pic)
    return flat


def _with_alpha_of(result, pic):
    """Agrandissement : la transparence de l'original, agrandie pareil (nearest : pixel pour pixel)."""
    alpha = pic.getchannel("A")
    if alpha.getextrema()[0] == 255:                      # entierement opaque : rien a faire
        return result.convert("RGBA")
    out = result.convert("RGBA")
    out.putalpha(alpha.resize(out.size, Image.NEAREST))
    return out


def _fake_key(pic):
    """Mode factice du fond : la couleur du coin (sur fond blanc) devient transparente (comme PxKeyBackground)."""
    rgb = np.asarray(_on_white(pic)).astype(np.int16)
    diff = np.abs(rgb - rgb[0, 0]).max(axis=2)
    out = np.asarray(pic).copy()
    out[..., 3] = np.where(diff <= 24, 0, out[..., 3])
    return Image.fromarray(out)


def _fake_retouch(tool, pic, mask, factor):
    """Mode factice : une image de la bonne forme pour chaque outil (le GPU est remplace)."""
    if tool == "inpaint":
        out = _on_white(pic)
        if mask is not None:
            out.paste(Image.new("RGB", pic.size, RETOUCH_FAKE_FILL), (0, 0), mask)
        return out.convert("RGBA")
    if tool == "upscale":
        scaled = _on_white(pic).resize((pic.width * factor, pic.height * factor), Image.NEAREST)
        return _with_alpha_of(scaled, pic)
    return _fake_key(pic)


def _run_retouch(job, params, engine, values, description, seed, night):
    """Un outil de retouche : image + masque -> une image (un calque nouveau cote editeur)."""
    tool = engine.get("tool")
    if tool not in engines.RETOUCH_TOOLS:
        raise JobError("le moteur « %s » n'a pas d'outil de retouche (paquet : « tool »)" % engine["id"])
    pic, mask = _retouch_inputs(params)
    if tool == "inpaint":
        if mask is None:
            raise JobError("masque manquant : peins la zone à remplir avant de lancer l'inpainting")
        if not np.asarray(mask).any():
            raise JobError("le masque est vide : peins la zone à remplir")
    target = (pic.width * int(values.get("factor", 2)), pic.height * int(values.get("factor", 2))) \
        if tool == "upscale" else pic.size
    out = new_dir("retouch")
    if FAKE:
        job.progress("Sorties factices (%s)" % engine["id"], stage="paint", pct=15)
        result = _fake_retouch(tool, pic, mask, int(values.get("factor", 2)))
    else:
        with comfy_session(job, out):
            job.progress("%s travaille (retouche : %s)" % (engines.label_of(engine), tool), stage="paint", pct=15)
            try:
                wf, outputs = engines.run_engine_graph(
                    engine, start_image=_on_white(pic), mask=mask, words=(description or RETOUCH_PROMPT),
                    seed=seed, params=values, timeout=2400.0, job=job, night=night)
                clips = engines.collect_clips(wf, outputs, default_clip="retouch")
            except engines.EngineError as exc:
                raise JobError(str(exc))
        images = (clips.get("retouch") or {}).get("S") or []
        if not images:
            raise JobError("le workflow n'a produit aucune image")
        result = images[0].convert("RGBA")
        if result.size != target:                          # un workflow qui garde une autre taille : pixel pour pixel
            result = result.resize(target, Image.NEAREST)
        if tool == "upscale":
            result = _with_alpha_of(result, pic)
    sprite_dir = out / "retouch" / "sprites" / "S"
    sprite_dir.mkdir(parents=True, exist_ok=True)
    result.save(sprite_dir / "sprite_00.png")
    info = {"clip": "retouch", "path": rel(out / "retouch" / "sprites"), "dirs": ["S"], "frames": 1, "mirrored": []}
    (out / "job.json").write_text(json.dumps({
        "kind": "retouch", "archetype": "retouch", "tool": tool, "engine": engine["id"], "description": description,
        "seed": seed, "params": values, "fake": FAKE, "size": list(result.size)}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    job.result(out_dir=rel(out), archetype="retouch", tool=tool, clips=[info], engine=engine["id"],
               engine_label=engines.label_of(engine), engine_label_i18n=engine.get("label") or {},
               params=values, description=description, png_b64=b64png(result), preview_png_b64=b64png(result),
               width=result.width, height=result.height, fake=FAKE)
    return 0


# What an element looks like on a creature. Krea2 copies the grey clay of the guide unless the colours are spelled out.
ELEMENT_LOOKS = {
    "acide": "translucent toxic green jelly with a few bubbles inside, a bright yellow-green rim light, slow acid drips and a small puddle of acid",
    "feu": "glowing orange-red magma jelly with a molten yellow core, small flames licking its top and embers",
    "eclair": "bright yellow electric jelly crackling with small white-blue sparks and a zigzag highlight",
    "eau": "clear blue water jelly with wave highlights, droplets and small bubbles inside",
    "glace": "pale icy blue frozen jelly with frost patches, small ice crystals on top and a cold white rim light",
    "plante": "leafy green jelly with moss patches, a small sprout with two leaves on its top",
    "roche": "grey-brown stony jelly with pebbles embedded, cracks and a mossy base",
    "air": "pale cyan airy translucent jelly with swirling wind streaks inside",
    "lumiere": "glowing warm golden-white jelly radiating soft light with sparkles",
    "tenebres": "dark purple shadowy jelly with a faint violet glow and wisps of black smoke",
}


def with_element(description, element):
    """The user's words + the spelled-out look of the element (none / unknown: the words as they are)."""
    look = ELEMENT_LOOKS.get(str(element or "").strip().lower())
    if not look:
        return description
    base = (description or "").strip() or "a small cute monster"
    return "%s: %s" % (base, look)


def _fill_shape_from_request(job, engine, given, description):
    """Un moteur qui declare le parametre « shape » (workflow creature generique) : sans forme explicite, la forme
    vient de la demande (shape_words.infer_shape). Sans mot de forme, le defaut du parametre sert. Ecrit dans given."""
    spec = next((s for s in engine.get("params") or [] if s.get("id") == "shape"), None)
    if spec is None or str(given.get("shape") or "").strip():
        return
    inferred = shape_words.infer_shape(description)
    if inferred is None:
        job.log("forme du corps : aucun nom de forme dans la demande, le défaut sert (%s)" % spec.get("default"))
        return
    given["shape"] = inferred
    job.log("forme du corps d'après la demande : %s" % inferred)


def job_run_archetype(job, params):
    """Lance un moteur quel que soit son archetype (standard v2).

    image / views / creature : le guide du corps part sur le moteur (comme image_from_text) ;
    animation : le calque part en image de depart (comme animate_layer).
    Sorties : px:out (image), px:out:views:<DIR>, px:out:<clip>:<DIR> ; un clip = une palette.
    """
    engine_id = str(params.get("engine") or "").strip()
    if not engine_id:
        raise JobError("parametre 'engine' manquant")
    try:
        engine = engines.get_engine(engine_id)
    except engines.EngineError as exc:
        raise JobError(str(exc))
    archetype = engine.get("archetype") or "image"
    if engine.get("status") == "missing":
        job.log("moteur %s : modele(s) manquant(s) (%s)" % (engine["id"], ", ".join(engine.get("missing") or [])))
    given = dict(_params_dict(params.get("params")))
    description = (params.get("description") or params.get("prompt") or "").strip()
    _fill_shape_from_request(job, engine, given, description)
    try:
        values = engines.check_param_values(engine, given)
    except engines.EngineError as exc:
        raise JobError(str(exc))

    if archetype in ("creature", "views"):
        description = with_element(description, params.get("element"))
    seed = int(params.get("seed") or 2024)
    night = bool(params.get("night"))
    if archetype == "retouch":
        return _run_retouch(job, params, engine, values, description, seed, night)
    frames = int(params.get("frames") or 0) or None
    if frames and _is_wan(engine):
        frames = _wan_frames(frames)
    default_clip = engines.DEFAULT_CLIP.get(archetype, "image")
    out = new_dir(ARCHETYPE_DIR.get(archetype, "image"))

    guide = start = size = None
    words = description
    if archetype == "animation":
        start = _start_image(params.get("png_b64"))
        frames = frames or 16
    else:
        if not description:
            raise JobError("parametre 'description' manquant")
        body = (params.get("body") or "humanoid").strip()
        guide_path, human, note = body_guide(body, out)
        if note:
            job.log(note)
        krea = engine.get("family") == "krea"
        if not krea:
            # SD-family checkpoints copy a coloured guide: grey clay and the short tag prompt (as image_from_text)
            grey = guide_path.with_name(guide_path.name.replace("guide_S_512", "guide_S_grey_512"))
            if grey.is_file():
                guide_path = grey
        words = build_words(description, human, note) if krea else sd_words(description, human, note)
        guide = Image.open(guide_path).convert("RGB")
        size = guide.size if krea else None

    clips = {}
    if FAKE:
        job.progress("Sorties factices (%s)" % engine["id"], stage="paint", pct=15)
        clips = _fake_clips(archetype, default_clip, start, frames or 4)
    else:
        # views / creature paint 7 pictures one after the other (about 5 min each on a 6 GB card)
        # mesuré : un monstre rig (7 vues Krea2 + flux) a pris 170 min sur la 1660 le 2026-12-04 ;
        # 4 h laissent la marge des cartes lentes, la boucle de nuit peut attendre
        timeout = {"animation": 3600.0, "views": 5400.0, "creature": 14400.0}.get(archetype, 2400.0)
        with comfy_session(job, out):
            job.progress("%s travaille (%s)" % (engines.label_of(engine), archetype), stage="paint", pct=15)
            # les noeuds blob (Recaler, Deformer) ecrivent krea_fit/ et <clip>/sprites/ dans ce dossier
            px3d_bridge.set_job_dir(out)
            try:
                _wf, outputs = engines.run_engine_graph(
                    engine, guide=guide, start_image=start, words=words, seed=seed, size=size,
                    frames=frames, params=values, timeout=timeout, job=job, night=night)
                clips = engines.collect_clips(_wf, outputs, default_clip=default_clip)
            except engines.EngineError as exc:
                raise JobError(str(exc))
            finally:
                px3d_bridge.clear_job_dir()
    if not clips:
        raise JobError("le workflow n'a produit aucune image")

    job.progress("Remise en pixels (%s, %d clip(s))" % (archetype, len(clips)), stage="pixel", pct=85)
    results, first = _write_archetype_clips(job, out, archetype, clips,
                                            pixelized=bool(engine.get("pixelized")))
    if first is None:
        raise JobError("aucune direction n'a donné de sprite")
    (out / "job.json").write_text(json.dumps({
        "kind": archetype, "archetype": archetype, "engine": engine["id"], "description": description,
        "seed": seed, "frames": frames, "params": values, "fake": FAKE,
        "clips": [c["clip"] for c in results]}, ensure_ascii=False, indent=1), encoding="utf-8")
    job.result(out_dir=rel(out), archetype=archetype, clips=results, engine=engine["id"],
               engine_label=engines.label_of(engine), engine_label_i18n=engine.get("label") or {},
               params=values, description=description, preview_png_b64=b64png(first), fake=FAKE)
    return 0


# ---------------------------------------------------------------- moteurs (registre, engines.py)
def job_engines_list(job, params):
    """Les moteurs : un par workflow, avec son archetype, son slot (v1), son etat et ses parametres."""
    job.result(engines=engines.list_engines(), wired_flows=list(engines.WIRED_FLOWS),
               archetypes=list(engines.ARCHETYPES))
    return 0


def job_engine_import_workflow(job, params):
    """Importe un workflow ComfyUI (paquet Pixeliate ou export API) comme moteur."""
    json_text = params.get("json_text")
    if not isinstance(json_text, str) or not json_text.strip():
        raise JobError("parametre 'json_text' manquant")
    label = params.get("label") or ""
    slot = params.get("slot") or None
    archetype = params.get("archetype") or None
    dry_run = bool(params.get("dry_run"))
    try:
        engine, slot_guess, roles, missing, warnings = engines.import_workflow(
            json_text, label, slot, dry_run=dry_run, archetype=archetype)
    except engines.EngineError as exc:
        raise JobError(str(exc))
    for warning in warnings:
        job.log(warning)
    job.result(engine=engines.public_engine(engine), archetype=engine.get("archetype"),
               slot_guess=slot_guess, roles=roles, missing_roles=missing, warnings=warnings)
    return 0


def job_engine_remove(job, params):
    """Retire un moteur importe par l'utilisateur."""
    engine_id = str(params.get("id") or "").strip()
    if not engine_id:
        raise JobError("parametre 'id' manquant")
    try:
        removed = engines.remove_engine(engine_id)
    except engines.EngineError as exc:
        raise JobError(str(exc))
    job.result(removed=removed)
    return 0


def job_flows_get(job, params):
    """Le moteur choisi pour chaque flux, et pour chaque archetype (« archetypes »)."""
    job.result(flows=engines.load_flows(), archetypes=list(engines.ARCHETYPES))
    return 0


def job_flows_save(job, params):
    """Enregistre le moteur choisi pour chaque flux (le slot doit correspondre)."""
    try:
        flows = engines.save_flows(params.get("flows"))
    except engines.EngineError as exc:
        raise JobError(str(exc))
    job.result(saved=True, flows=flows)
    return 0


def job_install_deps(job, params):
    """Installe les prerequis acceptes d'un workflow (modeles + custom_nodes), 2026-12-09.

    params: {engine_id, accept: ["model:unet/x.gguf", "node:ComfyUI-GGUF"], pip?: bool}
    """
    engine_id = str(params.get("engine_id") or "").strip()
    if not engine_id:
        raise JobError("parametre 'engine_id' manquant")
    import deps_install  # lazy: le registre des moteurs n'a pas besoin de lui
    try:
        engine = engines.get_engine(engine_id)
        res = deps_install.install(job, engine, params.get("accept") or [],
                                   pip=bool(params.get("pip", True)))
    except (engines.EngineError, deps_install.DepsError) as exc:
        raise JobError(str(exc))
    for warning in res.get("warnings") or []:
        job.log(warning)
    engine = engines.public_engine(engines.get_engine(engine_id))
    job.result(engine=engine, **res)
    return 0


# ---------------------------------------------------------------- capabilities / ComfyUI (CPU, autonome)
def _gallery_count():
    """Le nombre de workflows de la galerie (community-workflows/index.json, fourni avec l'app)."""
    try:
        data = json.loads((px_paths.pixeliate_root() / "community-workflows" / "index.json").read_text(encoding="utf-8"))
        return len(data.get("entries") or [])
    except (OSError, ValueError, AttributeError):
        return 0


def job_capabilities(job, params):
    """Ce que cette installation sait faire : l'arbre de recherche, ComfyUI, la galerie.

    research   : l'arbre de recherche est la (les chaines integrees : blob, personnage 8 directions)
    comfy      : les chemins de ComfyUI trouves (comfy_locate), sinon null
    comfy_up   : ComfyUI repond en ce moment sur son URL
    gallery    : le nombre de workflows de la galerie
    """
    research = px_paths.research_dir()
    found = comfy_locate.comfy_paths()
    job.result(research=research is not None,
               research_dir=(str(research) if research is not None else None),
               comfy=found, comfy_up=comfy_up(), gallery=_gallery_count(),
               pixeliate_root=str(px_paths.pixeliate_root()))
    return 0


def job_comfy_set_root(job, params):
    """Enregistre le dossier de ComfyUI (validé : ComfyUI/main.py doit exister). Erreur en francais sinon."""
    found, error = comfy_locate.set_root(params.get("path"))
    if found is None:
        raise JobError(error)
    job.result(ok=True, comfy=found, overridden_by_env=bool(os.environ.get(comfy_locate.ENV)))
    return 0


# ---------------------------------------------------------------- comfy_answer (CPU)
def job_comfy_answer(job, params):
    """Repond a une question posee par le noeud PxAsk (le graph est en attente)."""
    ask_id = str(params.get("ask_id") or "").strip()
    if not ask_id:
        raise JobError("parametre 'ask_id' manquant")
    answer = params.get("answer")
    if answer is None:
        answer = ""
    try:
        comfy_live.send_answer(ask_id, answer)
    except comfy_live.ComfyLiveError as exc:
        raise JobError(str(exc))
    job.result(ok=True, ask_id=ask_id, answer=answer)
    return 0


JOBS = {
    "hardware_probe": job_hardware_probe,
    "image_from_text": job_image_from_text,
    "character_views": job_character_views,
    "animate_layer": job_animate_layer,
    "run_archetype": job_run_archetype,
    "propagate_master": job_propagate_master,
    "engines_list": job_engines_list,
    "engine_import_workflow": job_engine_import_workflow,
    "engine_remove": job_engine_remove,
    "flows_get": job_flows_get,
    "flows_save": job_flows_save,
    "install_deps": job_install_deps,
    "comfy_answer": job_comfy_answer,
    "capabilities": job_capabilities,
    "comfy_set_root": job_comfy_set_root,
    "install_report": lambda job, params: __import__("install_report").job_install_report(job, params),  # W27, lazy
}
