"""Chaine 3D en noeuds, lot B (blob) : Recaler (krea_fit), Deformer (krea_warp + hybrid_sprites), sorties animees.

  1. entrees / sorties : 7 vues -> 8 vues RGBA 512 (ordre DIRS8, E = miroir de W) ; 8 vues -> 16 images x 8 dirs
     par clip. Stub PIXELIATE_PX3D_STUB, puis les vraies etapes avec de faux scripts (arguments, dossier du job,
     erreurs en francais).
  2. noeuds ComfyUI PxBlobFit / PxBlobWarp en tenseurs (meme octets que les fonctions).
  3. ComfyUI CPU sur le port 8189 (comme test_px3d_lotA.py, arrete a la fin, jamais le 8188) :
     EmptyImage -> PxBlobFit -> PxBlobWarp idle et hop -> 16 SaveImage px:out:<clip>:<DIR>. Aucun modele.
  4. run_archetype : un moteur « pixelized » garde ses pixels ; propagate_master relit le dossier du job.
  5. workflow : 106 noeuds, ids uniques, cablage, roles creature, meta (pixelized, minutes, notes).
  6. cache blob reel (lecture seule, saute si absent) : krea_fit sur les vrais rendus de repos -> 8 RGBA 512.

Aucun GPU. Les sorties vont dans un dossier temporaire (PIXELIATE_JOBS_DIR), jamais dans le depot.
"""
from __future__ import annotations

import base64
import io
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]          # pixeliate/
JOBS_DIR = ROOT / "src-tauri" / "jobs"
PACK_DIR = ROOT / "comfyui-pixeliate"
WF_PATH = JOBS_DIR / "workflows" / "px_blob_creature.pxwf.json"
if str(JOBS_DIR) not in sys.path:
    sys.path.insert(0, str(JOBS_DIR))

import px3d_bridge as px3d  # noqa: E402
import comfy_live  # noqa: E402
import comfy_locate  # noqa: E402
import engines  # noqa: E402
import gen_jobs  # noqa: E402
import px_paths  # noqa: E402

_FOUND = comfy_locate.comfy_paths()
COMFY_ROOT = Path(_FOUND["root"]) if _FOUND else None
COMFY_PY = Path(_FOUND["python"]) if (_FOUND and _FOUND.get("python")) else None
PORT = int(os.environ.get("PIXELIATE_TEST_COMFY_PORT", "8189"))
URL = "http://127.0.0.1:%d" % PORT
START_TIMEOUT = 120.0

DIRS8 = list(px3d.DIRS8)                 # S SE E NE N NW W SW
KREA = list(px3d.KREA_VIEWS)             # S SE SW W N NE NW
CLIP_CODE = {"idle": 1, "hop": 2}


# ---------------------------------------------------------------- faux scripts et images
FAKE_KREA_FIT = textwrap.dedent("""\
    import sys
    from pathlib import Path
    import numpy as np
    from PIL import Image

    kd, rd, od = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    mirror = sys.argv[sys.argv.index("--mirror") + 1] if "--mirror" in sys.argv else ""
    with open(Path(__file__).with_name("calls.log"), "a", encoding="utf-8") as f:
        f.write("krea_fit " + " ".join(sys.argv[1:]) + "\\n")
    out = {}
    for v in sorted(p.name for p in kd.iterdir() if (p / "f_00.png").exists()):
        rgb = np.asarray(Image.open(kd / v / "f_00.png").convert("RGB"))
        out[v] = np.dstack([rgb, np.full(rgb.shape[:2], 255, np.uint8)])
    for pair in filter(None, mirror.split(",")):
        dst, src = pair.split(":")
        out[dst] = out[src][:, ::-1].copy()
    for v, arr in out.items():
        (od / v).mkdir(parents=True, exist_ok=True)
        Image.fromarray(arr).save(od / v / "f_00.png")
    print("krea_fit", sorted(out))
    """)

FAKE_KREA_WARP = textwrap.dedent("""\
    import sys
    from pathlib import Path
    import numpy as np
    from PIL import Image

    with open(Path(__file__).with_name("calls.log"), "a", encoding="utf-8") as f:
        f.write("krea_warp " + " ".join(sys.argv[1:]) + "\\n")
    fd, kd, rd, out = (Path(a) for a in sys.argv[1:5])
    views = sys.argv[sys.argv.index("--views") + 1].split(",")
    for v in views:
        key = np.asarray(Image.open(kd / v / "f_00.png").convert("RGBA")).copy()
        frames = sorted((rd / v).glob("f_*.png"))
        if not frames:
            raise SystemExit("pas de rendus pour " + v)
        for f in range(len(frames)):
            img = key.copy()
            img[0, 0, 0] = f                       # l'image f porte son numero dans le rouge
            (out / v).mkdir(parents=True, exist_ok=True)
            Image.fromarray(img).save(out / v / ("f_%02d.png" % f))
    """)

FAKE_HYBRID = textwrap.dedent("""\
    import sys
    from pathlib import Path
    import numpy as np
    from PIL import Image

    ORDER = ["S", "SE", "E", "NE", "N", "NW", "W", "SW"]
    with open(Path(__file__).with_name("calls.log"), "a", encoding="utf-8") as f:
        f.write("hybrid " + " ".join(sys.argv[1:]) + "\\n")
    rd, kd, out = (Path(a) for a in sys.argv[1:4])
    views = sys.argv[sys.argv.index("--krea") + 1].split(",")
    name = sys.argv[sys.argv.index("--name") + 1]
    code = {"idle": 1, "hop": 2}.get(name, 9)
    for v in views:
        frames = sorted((kd / v).glob("f_*.png"))
        if len(frames) != 16 or len(sorted((rd / v).glob("f_*.png"))) != 16:
            raise SystemExit("hybrid : 16 images attendues pour " + v)
        for f, p in enumerate(frames):
            src = np.asarray(Image.open(p).convert("RGBA"))
            spr = np.zeros((128, 128, 4), np.uint8)
            spr[..., 3] = 255
            spr[0, 0] = (src[0, 0, 0], ORDER.index(v), code, 255)
            (out / "sprites" / v).mkdir(parents=True, exist_ok=True)
            Image.fromarray(spr).save(out / "sprites" / v / ("sprite_%02d.png" % f))
    """)

FAKE_FAIL = "import sys\nprint('ligne du script de test')\nsys.stderr.write('boom: krea_fit\\n')\nsys.exit(3)\n"

# Le script de test du seam PIXELIATE_PX3D_STUB : il recoit <in> <out>. Recaler (entrees krea_*) -> 8 vues RGBA 512
# (R = 10 x index) ; Deformer (entrees fit_*) -> 128 images, R = image, G = index de direction, B = 7.
STUB_BLOB = textwrap.dedent("""\
    import sys
    from pathlib import Path
    import numpy as np
    from PIL import Image

    DIRS8 = ["S", "SE", "E", "NE", "N", "NW", "W", "SW"]
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    dst.mkdir(parents=True, exist_ok=True)
    ins = sorted(src.glob("*.png"))
    if ins and ins[0].name.startswith("krea_"):
        for i, d in enumerate(DIRS8):
            arr = np.zeros((512, 512, 4), np.uint8)
            arr[..., 0] = 10 * i
            arr[..., 3] = 255
            Image.fromarray(arr).save(dst / ("%02d_%s.png" % (i, d)))
    else:
        for i, d in enumerate(DIRS8):
            for f in range(16):
                arr = np.zeros((128, 128, 4), np.uint8)
                arr[..., 3] = 255
                arr[0, 0] = (f, i, 7, 255)
                Image.fromarray(arr).save(dst / ("%02d_%s_%02d.png" % (i, d, f)))
    print("stub blob", len(ins), "entree(s)")
    """)


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _png(path: Path, size=(8, 8)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", size, (120, 120, 120, 255)).save(path)


def _views7_rgb() -> list:
    """7 peintures 512 RGB : R = 30 x index, G = gradient horizontal (le miroir se voit), B = 200."""
    out = []
    for i in range(7):
        arr = np.zeros((512, 512, 3), np.uint8)
        arr[..., 0] = 30 * i
        arr[..., 1] = (np.arange(512) % 256)[None, :]
        arr[..., 2] = 200
        out.append(arr)
    return out


def _views8_rgba() -> np.ndarray:
    """8 vues recalees RGBA 512 (ordre DIRS8) : R = 20 x index, alpha pleine."""
    out = np.zeros((8, 512, 512, 4), np.uint8)
    for i in range(8):
        out[i, ..., 0] = 20 * i
        out[i, ..., 3] = 255
    return out


def _painted_figures() -> list:
    """7 peintures synthetiques : fond blanc, une figure vert sombre au centre (pour krea_fit sur le vrai cache)."""
    yy, xx = np.mgrid[0:512, 0:512]
    figure = ((xx - 256) / 120.0) ** 2 + ((yy - 300) / 140.0) ** 2 < 1.0
    out = []
    for _ in range(7):
        arr = np.full((512, 512, 3), 255, np.uint8)
        arr[figure] = (60, 120, 60)
        out.append(arr)
    return out


class _Job:
    """Le job du runner : on garde les journaux, les apercus et les resultats."""

    job_id = "test-lot-b"

    def __init__(self):
        self.logs, self.partials, self.results = [], [], []

    def log(self, message, stream=None):
        self.logs.append(str(message))

    def progress(self, *args, **kwargs):
        self.logs.append(str(args[0]) if args else "")

    def partial(self, index=None, total=None, label=None, png_b64=None, **kwargs):
        self.partials.append(label)

    def result(self, **kwargs):
        self.results.append(kwargs)

    def ask(self, *args, **kwargs):
        pass

    def ask_timeout(self, *args, **kwargs):
        pass


@pytest.fixture
def fake_env(tmp_path, monkeypatch):
    """Les vraies etapes, avec de faux scripts : le cache (flux, rendus) et l'arbre des scripts sont dans tmp."""
    jobs = tmp_path / "jobs"
    tripo = tmp_path / "tripo"
    _write(tripo / "krea_fit.py", FAKE_KREA_FIT)
    _write(tripo / "krea_warp.py", FAKE_KREA_WARP)
    _write(tripo / "hybrid_sprites.py", FAKE_HYBRID)
    cache = jobs / "_blob_cache"            # = px3d._cache_dir() quand PIXELIATE_JOBS_DIR pointe sur jobs
    for d in DIRS8:
        _png(cache / "key_rest" / "renders" / d / "f_00.png", (512, 512))
    for clip in ("idle", "hop"):
        for d in DIRS8:
            for f in range(16):
                flow = cache / ("flow_" + clip) / "flow" / d
                flow.mkdir(parents=True, exist_ok=True)
                np.save(flow / ("f_%02d.npy" % f), np.zeros((8, 8, 2), np.float32))
                _png(cache / ("flow_" + clip) / "renders" / d / ("f_%02d.png" % f))
    monkeypatch.setenv("PIXELIATE_JOBS_DIR", str(jobs))
    monkeypatch.setenv("PIXELIATE_PX3D_PY", sys.executable)
    monkeypatch.delenv("PIXELIATE_PX3D_STUB", raising=False)
    monkeypatch.setattr(px3d, "_tripo_dir", lambda: tripo)
    return {"jobs": jobs, "tripo": tripo, "cache": cache}


def _calls(tripo: Path, script: str) -> list:
    log = tripo / "calls.log"
    if not log.is_file():
        return []
    return [line for line in log.read_text(encoding="utf-8").splitlines() if line.startswith(script + " ")]


# ---------------------------------------------------------------- 1. entrees / sorties (stub, puis vraies etapes)
def test_recale_stub_sorties_rgba_512_dans_l_ordre_dirs8(tmp_path, monkeypatch):
    monkeypatch.setenv("PIXELIATE_JOBS_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("PIXELIATE_PX3D_PY", sys.executable)
    monkeypatch.setenv("PIXELIATE_PX3D_STUB", str(_write(tmp_path / "stub_blob.py", STUB_BLOB)))
    run, outs = px3d.run_node("Pixeliate · Recaler", "blob_recale", {"krea": np.stack(_views7_rgb())}, alpha=True)
    assert (run.in_dir / "krea_00.png").is_file() and (run.in_dir / "krea_06.png").is_file()
    assert len(outs) == 8
    assert all(o.shape == (512, 512, 4) for o in outs)
    assert [int(o[0, 0, 0]) for o in outs] == [10 * i for i in range(8)]     # ordre DIRS8


def test_deforme_stub_16_images_par_direction(tmp_path, monkeypatch):
    monkeypatch.setenv("PIXELIATE_JOBS_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("PIXELIATE_PX3D_PY", sys.executable)
    monkeypatch.setenv("PIXELIATE_PX3D_STUB", str(_write(tmp_path / "stub_blob.py", STUB_BLOB)))
    run, outs = px3d.run_node("Pixeliate · Déformer", "blob_deforme", {"fit": _views8_rgba()}, alpha=True)
    assert len(outs) == 8 * px3d.FRAMES == 128
    assert all(o.shape == (128, 128, 4) for o in outs)
    for di in range(8):
        for f in range(16):
            assert tuple(int(v) for v in outs[di * 16 + f][0, 0]) == (f, di, 7, 255), (di, f)


def test_recale_etapes_reelles_layout_et_ordre(fake_env):
    run, outs = px3d.run_node("Pixeliate · Recaler", "blob_recale", {"krea": np.stack(_views7_rgb())},
                              steps=px3d.blob_fit_steps, alpha=True)
    # l'entree de krea_fit : krea_key/<V>/f_00.png pour les 7 vues de Krea2
    for view in KREA:
        assert (run.dir / "krea_key" / view / "f_00.png").is_file(), view
    call = _calls(fake_env["tripo"], "krea_fit")
    assert len(call) == 1
    assert "--mirror E:W" in call[0]
    assert len(outs) == 8 and all(o.shape == (512, 512, 4) for o in outs)
    # ordre DIRS8 : S = Krea S (R 0), SE = 30, SW = 60 (Krea SW), W = 90, E = miroir de W (R 90, G 255 en coin)
    assert int(outs[DIRS8.index("S")][0, 0, 0]) == 0
    assert int(outs[DIRS8.index("SW")][0, 0, 0]) == 60
    assert int(outs[DIRS8.index("W")][0, 0, 0]) == 90
    assert int(outs[DIRS8.index("E")][0, 0, 0]) == 90
    assert int(outs[DIRS8.index("E")][0, 0, 1]) == 255            # le miroir : G du coin droit
    assert int(outs[DIRS8.index("W")][0, 0, 1]) == 0
    assert int(outs[DIRS8.index("SW")][0, 0, 3]) == 255           # RGBA gardee


def test_recale_ecrit_krea_fit_dans_le_dossier_du_job(fake_env):
    job_dir = fake_env["jobs"] / "creature_test"
    job_dir.mkdir(parents=True)
    px3d.set_job_dir(job_dir)
    try:
        run, outs = px3d.run_node("Pixeliate · Recaler", "blob_recale", {"krea": np.stack(_views7_rgb())},
                                  steps=px3d.blob_fit_steps, alpha=True)
    finally:
        px3d.clear_job_dir()
    for d in DIRS8:
        assert (job_dir / "krea_fit" / d / "f_00.png").is_file(), d
    assert not (run.dir / "krea_fit").exists()        # le run ne garde rien : c'est le job qui a la copie
    got = np.asarray(Image.open(job_dir / "krea_fit" / "E" / "f_00.png").convert("RGBA"))
    assert np.array_equal(got, outs[DIRS8.index("E")])


@pytest.mark.parametrize("clip", ["idle", "hop"])
def test_deforme_etapes_reelles_16_images_et_layout_du_job(fake_env, clip):
    job_dir = fake_env["jobs"] / ("creature_" + clip)
    job_dir.mkdir(parents=True)
    px3d.set_job_dir(job_dir)
    try:
        run, outs = px3d.run_node("Pixeliate · Déformer", "blob_deforme", {"fit": _views8_rgba()},
                                  steps=lambda r, py, node: px3d.blob_warp_steps(r, py, node, clip), alpha=True)
    finally:
        px3d.clear_job_dir()
    assert len(outs) == 128
    for di, d in enumerate(DIRS8):
        for f in range(16):
            assert tuple(int(v) for v in outs[di * 16 + f][0, 0]) == (f, di, CLIP_CODE[clip], 255), (d, f)
        for f in range(16):
            assert (job_dir / clip / "sprites" / d / ("sprite_%02d.png" % f)).is_file(), (clip, d, f)
    assert (job_dir / clip / "warp" / "S" / "f_15.png").is_file()
    warp = _calls(fake_env["tripo"], "krea_warp")
    assert len(warp) == 1 and "--key-alpha" in warp[0] and "--no-shift" in warp[0]
    assert str(fake_env["cache"] / ("flow_" + clip)) in warp[0]
    hyb = _calls(fake_env["tripo"], "hybrid")
    assert len(hyb) == 1 and "--name %s" % clip in hyb[0] and "--gate 99" in hyb[0] and "--no-align" in hyb[0]


def test_erreurs_en_francais(fake_env, tmp_path, monkeypatch):
    # 1. un script qui sort avec le code 3 : message francais, nom du noeud, code, fin du journal
    bad = tmp_path / "tripo_bad"
    _write(bad / "krea_fit.py", FAKE_FAIL)
    monkeypatch.setattr(px3d, "_tripo_dir", lambda: bad)
    with pytest.raises(px3d.GatewayError) as exc:
        px3d.run_node("Pixeliate · Recaler", "blob_recale", {"krea": np.stack(_views7_rgb())},
                      steps=px3d.blob_fit_steps)
    msg = str(exc.value)
    assert "Pixeliate · Recaler" in msg and "a échoué (code 3)" in msg and "boom" in msg
    monkeypatch.setattr(px3d, "_tripo_dir", lambda: fake_env["tripo"])
    # 2. rendus de la pose de repos absents
    (fake_env["cache"] / "key_rest" / "renders" / "E" / "f_00.png").unlink()
    with pytest.raises(px3d.GatewayError, match="rendus de la pose de repos absents"):
        px3d.run_node("Pixeliate · Recaler", "blob_recale", {"krea": np.stack(_views7_rgb())},
                      steps=px3d.blob_fit_steps)
    # 3. un flux manquant : Geometrie blob d'abord
    (fake_env["cache"] / "flow_hop" / "flow" / "SW" / "f_15.npy").unlink()
    with pytest.raises(px3d.GatewayError, match="Géométrie blob"):
        px3d.run_node("Pixeliate · Déformer", "blob_deforme", {"fit": _views8_rgba()},
                      steps=lambda r, py, node: px3d.blob_warp_steps(r, py, node, "hop"))
    # 4. mauvais nombre de vues
    with pytest.raises(px3d.GatewayError, match="il faut 8 vues recalées"):
        px3d.run_node("Pixeliate · Déformer", "blob_deforme", {"fit": np.stack(_views7_rgb())},
                      steps=lambda r, py, node: px3d.blob_warp_steps(r, py, node, "idle"))
    with pytest.raises(px3d.GatewayError, match="il faut 7 vues peintes"):
        px3d.run_node("Pixeliate · Recaler", "blob_recale", {"krea": np.stack(_views7_rgb()[:6])},
                      steps=px3d.blob_fit_steps)
    # 5. un clip inconnu
    with pytest.raises(px3d.GatewayError, match="clip inconnu"):
        px3d.run_node("Pixeliate · Déformer", "blob_deforme", {"fit": _views8_rgba()},
                      steps=lambda r, py, node: px3d.blob_warp_steps(r, py, node, "run"))


def test_ticket_du_job_round_trip(tmp_path, monkeypatch):
    monkeypatch.setenv("PIXELIATE_JOBS_DIR", str(tmp_path / "jobs"))
    job = tmp_path / "creature_x"
    job.mkdir()
    assert px3d.current_job_dir() is None
    px3d.set_job_dir(job)
    assert px3d.current_job_dir() == job.resolve()
    px3d.clear_job_dir()
    assert px3d.current_job_dir() is None
    px3d.clear_job_dir()                                  # sans ticket : rien a faire, pas d'erreur


# ---------------------------------------------------------------- 2. noeuds ComfyUI en tenseurs
def _load_nodes():
    import importlib.util
    spec = importlib.util.spec_from_file_location("px_nodes_lot_b", PACK_DIR / "nodes.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_noeuds_recale_et_deforme_en_tenseurs(tmp_path, monkeypatch):
    torch = pytest.importorskip("torch")
    monkeypatch.setenv("PIXELIATE_JOBS_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("PIXELIATE_PX3D_PY", sys.executable)
    monkeypatch.setenv("PIXELIATE_PX3D_STUB", str(_write(tmp_path / "stub_blob.py", STUB_BLOB)))
    mod = _load_nodes()
    seven = torch.from_numpy(np.stack(_views7_rgb()).astype(np.float32) / 255.0)
    (fitted,) = mod.PxBlobFit().fit(seven)
    assert tuple(fitted.shape) == (8, 512, 512, 4)
    got = np.rint(fitted.numpy() * 255.0).astype(np.uint8)
    assert [int(got[i, 0, 0, 0]) for i in range(8)] == [10 * i for i in range(8)]
    frames = mod.PxBlobWarp().warp(fitted, "hop")
    assert len(frames) == 8 and all(tuple(t.shape) == (16, 128, 128, 4) for t in frames)
    w = np.rint(frames[DIRS8.index("W")].numpy() * 255.0).astype(np.uint8)
    assert tuple(int(v) for v in w[5, 0, 0]) == (5, DIRS8.index("W"), 7, 255)
    with pytest.raises(RuntimeError, match="clip inconnu"):
        mod.PxBlobWarp().warp(fitted, "run")
    assert mod.PxBlobWarp.INPUT_TYPES()["required"]["clip"][0] == ["idle", "hop"]
    assert mod.PxBlobWarp.RETURN_NAMES == tuple(DIRS8)
    assert mod.PxBlobFit.IS_CHANGED() != mod.PxBlobFit.IS_CHANGED()      # NaN : toujours rejoue


# ---------------------------------------------------------------- 3. ComfyUI CPU sur 8189 (comme lot A)
def _port_busy(port: int) -> bool:
    import socket
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1.0):
            return True
    except OSError:
        return False


@pytest.fixture(scope="module")
def comfy():
    if COMFY_PY is None or not COMFY_PY.is_file():
        pytest.skip("ComfyUI introuvable (PIXELIATE_COMFY_ROOT ou Mes créations) : test ComfyUI sauté")
    if _port_busy(PORT):
        # un autre processus tient le port : on ne le prend pas et on ne le touche pas
        pytest.skip("port %d deja occupe (processus non lance par ce test)" % PORT)
    base = Path(tempfile.mkdtemp(prefix="pixeliate_px3d_lotb_"))
    for sub in ("input", "output", "temp", "user", "models", "custom_nodes"):
        (base / sub).mkdir(parents=True, exist_ok=True)
    stub = _write(base / "stub_blob.py", STUB_BLOB)
    jobs = base / "jobs"

    saved = {k: os.environ.get(k) for k in ("PIXELIATE_COMFY_NODES_DIR", "PIXELIATE_COMFY_URL",
                                             "PIXELIATE_PX3D_PY", "PIXELIATE_PX3D_STUB", "PIXELIATE_JOBS_DIR")}
    os.environ["PIXELIATE_COMFY_NODES_DIR"] = str(base / "custom_nodes")
    try:
        info = comfy_live.ensure_node_pack()
    finally:
        if saved["PIXELIATE_COMFY_NODES_DIR"] is None:
            os.environ.pop("PIXELIATE_COMFY_NODES_DIR", None)
        else:
            os.environ["PIXELIATE_COMFY_NODES_DIR"] = saved["PIXELIATE_COMFY_NODES_DIR"]
    assert info["ok"], info
    assert (base / "custom_nodes" / "comfyui-pixeliate" / "nodes.py").is_file(), info

    os.environ["PIXELIATE_COMFY_URL"] = URL
    os.environ["PIXELIATE_PX3D_PY"] = sys.executable
    os.environ["PIXELIATE_PX3D_STUB"] = str(stub)
    os.environ["PIXELIATE_JOBS_DIR"] = str(jobs)

    log = open(base / "comfy.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [str(COMFY_PY), "-s", "ComfyUI/main.py", "--cpu", "--port", str(PORT),
         "--listen", "127.0.0.1", "--disable-auto-launch", "--base-directory", str(base),
         "--database-url", "sqlite:///%s" % (base / "user" / "comfyui.db").as_posix()],
        cwd=str(COMFY_ROOT), stdout=log, stderr=log,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        deadline = time.time() + START_TIMEOUT
        up = False
        while time.time() < deadline:
            if proc.poll() is not None:          # notre ComfyUI est mort : on ne lit pas le port d'un autre
                break
            try:
                import urllib.request
                with urllib.request.urlopen(URL + "/system_stats", timeout=2.0):
                    up = True
                    break
            except Exception:  # noqa: BLE001
                time.sleep(1.0)
        if not up:
            log.flush()
            log.close()
            proc.terminate()
            tail = (base / "comfy.log").read_text(encoding="utf-8", errors="replace")[-1500:]
            pytest.skip("ComfyUI n'a pas demarre en %.0f s :\n%s" % (START_TIMEOUT, tail))
        yield {"base": base, "url": URL, "proc": proc}
    finally:
        if proc.poll() is None:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
        try:
            log.close()
        except Exception:  # noqa: BLE001
            pass
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        import shutil
        shutil.rmtree(base, ignore_errors=True)


def g_blob_lot_b() -> dict:
    """EmptyImage (7 vues, sans modele) -> PxBlobFit -> PxBlobWarp idle et hop -> 16 SaveImage px:out:<clip>:<DIR>."""
    wf = {
        "1": {"class_type": "EmptyImage", "inputs": {"width": 512, "height": 512, "batch_size": 7, "color": 0}},
        "2": {"class_type": "PxBlobFit", "inputs": {"images": ["1", 0]}},
        "3": {"class_type": "PxBlobWarp", "inputs": {"fitted": ["2", 0], "clip": "idle"}},
        "4": {"class_type": "PxBlobWarp", "inputs": {"fitted": ["2", 0], "clip": "hop"}},
    }
    nid = 10
    for src, clip in (("3", "idle"), ("4", "hop")):
        for k, d in enumerate(DIRS8):
            wf[str(nid)] = {"class_type": "SaveImage",
                            "inputs": {"images": [src, k], "filename_prefix": "px_test_%s_%s" % (clip, d)},
                            "_meta": {"title": "px:out:%s:%s" % (clip, d)}}
            nid += 1
    return wf


def test_graphe_cpu_fit_puis_deux_clips_16_sorties(comfy):
    """Les 16 titres px:out reviennent : 8 directions x 16 images, 128 px, dans le bon clip."""
    job = _Job()
    wf = g_blob_lot_b()
    try:
        outputs = comfy_live.run_live(wf, job=job, night=False, timeout=180)
    except Exception as exc:  # noqa: BLE001 - on joint le journal de ComfyUI pour voir la vraie cause
        log_text = (comfy["base"] / "comfy.log").read_text(encoding="utf-8", errors="replace")
        raise AssertionError("%s\n--- journal ComfyUI (fin) ---\n%s" % (exc, log_text[-2500:])) from exc
    clips = engines.collect_clips(wf, outputs, default_clip="creature")
    assert set(clips) == {"idle", "hop"}, clips.keys()
    for clip in ("idle", "hop"):
        assert set(clips[clip]) == set(DIRS8), sorted(clips[clip])
        for d in DIRS8:
            frames = clips[clip][d]
            assert len(frames) == 16, (clip, d, len(frames))
            assert all(im.size == (128, 128) for im in frames), (clip, d)
    got = np.asarray(clips["idle"]["E"][3].convert("RGBA"))
    assert tuple(int(v) for v in got[0, 0]) == (3, DIRS8.index("E"), 7, 255)


# ---------------------------------------------------------------- 4. run_archetype et propagate_master
def _sprite_rgba(seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    arr = rng.integers(0, 256, size=(128, 128, 4), dtype=np.uint8)
    arr[..., 3] = 255
    return arr


def test_moteur_pixelized_garde_ses_pixels(tmp_path, monkeypatch):
    """Un clip deja en pixels (Deformer) : copie telle quelle, sans nouvelle palette (pas de double quantification)."""
    monkeypatch.setenv("PIXELIATE_JOBS_DIR", str(tmp_path / "jobs"))
    out = tmp_path / "creature_out"
    out.mkdir()
    job = _Job()
    sprites = {d: [Image.fromarray(_sprite_rgba(i * 10 + k)) for k in range(2)] for i, d in enumerate(DIRS8)}
    results, first = gen_jobs._write_archetype_clips(job, out, "creature", {"idle": sprites}, pixelized=True)
    assert len(job.partials) == 8                     # un apercu par direction
    for i, d in enumerate(DIRS8):
        for k in range(2):
            written = np.asarray(Image.open(out / "idle" / "sprites" / d / ("sprite_%02d.png" % k)).convert("RGBA"))
            assert np.array_equal(written, np.asarray(sprites[d][k])), (d, k)
    assert results[0]["clip"] == "idle" and results[0]["frames"] == 2
    assert first is not None


def test_moteur_pixelized_refuse_une_taille_inattendue(tmp_path, monkeypatch):
    monkeypatch.setenv("PIXELIATE_JOBS_DIR", str(tmp_path / "jobs"))
    out = tmp_path / "creature_out"
    out.mkdir()
    bad = {"S": [Image.new("RGBA", (64, 64), (1, 2, 3, 255))]}
    with pytest.raises(gen_jobs.JobError, match="déjà en pixels"):
        gen_jobs._write_archetype_clips(_Job(), out, "creature", {"idle": bad}, pixelized=True)


def test_pixelize_sans_le_drapeau_requantifie(tmp_path, monkeypatch):
    """Sans le drapeau, le meme clip repasse en pixels : une palette de 32 couleurs au plus (le contraste)."""
    monkeypatch.setenv("PIXELIATE_JOBS_DIR", str(tmp_path / "jobs"))
    out = tmp_path / "creature_out"
    out.mkdir()
    img = Image.fromarray(_sprite_rgba(7))
    gen_jobs._write_archetype_clips(_Job(), out, "creature", {"idle": {d: [img] for d in DIRS8}}, pixelized=False)
    again = np.asarray(Image.open(out / "idle" / "sprites" / "S" / "sprite_00.png").convert("RGBA"))
    assert not np.array_equal(again, np.asarray(img))
    colours = {tuple(int(v) for v in px[:3]) for px in again.reshape(-1, 4) if px[3] > 0}
    assert len(colours) <= gen_jobs.COLOURS


# Les paquets dont les sorties sont deja des sprites : le blob (lot B) et le workflow creature generique (lot C,
# meme chaine de Deformer, meme une palette par clip). Les autres moteurs ne sont pas pixelises.
PIXELIZED_PACKAGES = {"px_blob_creature", "px_creature_rig"}


def test_moteur_blob_marque_pixelized_et_pas_les_autres():
    blob = engines.get_engine("px_blob_creature")
    assert blob["pixelized"] is True
    for engine in engines.builtin_engines():
        if engine["id"] not in PIXELIZED_PACKAGES:
            assert engine.get("pixelized") is False, engine["id"]


def test_propagate_master_relit_le_dossier_du_job(fake_env, monkeypatch):
    """Le dossier du job garde krea_fit/ et idle/sprites/ (layout de propagate_master) : la retouche se propage."""
    job_dir = fake_env["jobs"] / "creature_prop"
    job_dir.mkdir(parents=True)
    px3d.set_job_dir(job_dir)
    try:
        _run, fitted = px3d.run_node("Pixeliate · Recaler", "blob_recale", {"krea": np.stack(_views7_rgb())},
                                     steps=px3d.blob_fit_steps, alpha=True)
        _run2, frames = px3d.run_node("Pixeliate · Déformer", "blob_deforme", {"fit": np.stack(fitted)},
                                      steps=lambda r, py, node: px3d.blob_warp_steps(r, py, node, "idle"),
                                      alpha=True)
    finally:
        px3d.clear_job_dir()
    # run_archetype ecrit les clips (deja en pixels) comme il le fait pour un vrai job
    clip_imgs = {d: [Image.fromarray(frames[i * 16 + k]) for k in range(16)] for i, d in enumerate(DIRS8)}
    gen_jobs._write_archetype_clips(_Job(), job_dir, "creature", {"idle": clip_imgs}, pixelized=True)
    assert (job_dir / "krea_fit" / "S" / "f_00.png").is_file()
    assert (job_dir / "idle" / "sprites" / "S" / "sprite_00.png").is_file()

    calls = []
    monkeypatch.setattr(gen_jobs, "research_tripo", lambda: fake_env["tripo"])
    monkeypatch.setattr(gen_jobs, "_idol", lambda job, args, folder: calls.append([str(a) for a in args]))
    orig = Image.open(job_dir / "idle" / "sprites" / "S" / "sprite_00.png").convert("RGBA")
    ed = np.asarray(orig).copy()
    ys, xs = np.nonzero(ed[..., 3] > 127)
    k = int(np.argmin((ys - ys.mean()) ** 2 + (xs - xs.mean()) ** 2))
    ed[ys[k], xs[k], :3] = (255, 0, 255)
    buf = io.BytesIO()
    Image.fromarray(ed).save(buf, "PNG")
    job = _Job()
    rc = gen_jobs.job_propagate_master(job, {"job_dir": str(job_dir), "direction": "S",
                                             "edited_png_b64": base64.b64encode(buf.getvalue()).decode("ascii")})
    assert rc == 0
    key = np.asarray(Image.open(job_dir / "krea_fit" / "S" / "f_00.png").convert("RGBA"))
    assert np.any(np.all(key[..., :3] == (255, 0, 255), axis=-1))           # la retouche est dans l'image maitre
    assert any("krea_warp.py" in c[0] and "--views" in c and "S" in c for c in calls)
    assert any("hybrid_sprites.py" in c[0] and "--name" in c and "idle" in c for c in calls)
    # les deux flux existent dans le cache : propagate_master refait idle ET hop pour cette direction
    assert job.results and [c["clip"] for c in job.results[0]["clips"]] == ["idle", "hop"]
    assert len(calls) == 4


# ---------------------------------------------------------------- 5. le fichier de workflow
def _no_duplicate_keys(pairs):
    keys = [k for k, _ in pairs]
    dup = sorted({k for k in keys if keys.count(k) > 1})
    assert not dup, "cles dupliquees : %s" % dup
    return dict(pairs)


def _pkg() -> dict:
    return json.loads(WF_PATH.read_text(encoding="utf-8"), object_pairs_hook=_no_duplicate_keys)


def _wf() -> dict:
    return _pkg()["workflow"]


def test_ids_uniques_et_nouveaux_noeuds_depuis_500():
    wf = _wf()
    assert len(wf) == 106
    assert all(nid.isdigit() for nid in wf)
    # lot B : 500 (Recaler), 510 / 520 (Deformer idle / hop), 530-537 (idle), 540-547 (hop) ; 901-904 = style (lot A)
    new = sorted(int(nid) for nid in wf if 500 <= int(nid) < 900)
    assert new == [500, 510, 520] + list(range(530, 538)) + list(range(540, 548))
    assert [wf[str(n)]["class_type"] for n in (500, 510, 520)] == ["PxBlobFit", "PxBlobWarp", "PxBlobWarp"]


def test_cablage_recale_deforme_sorties():
    wf = _wf()
    assert wf["500"]["inputs"]["images"] == ["305", 0]
    assert wf["305"]["class_type"] == "ImageBatch"
    assert wf["510"]["inputs"] == {"fitted": ["500", 0], "clip": "idle"}
    assert wf["520"]["inputs"] == {"fitted": ["500", 0], "clip": "hop"}
    for nid, node in wf.items():
        title = (node.get("_meta") or {}).get("title") or ""
        parsed = engines.parse_out_title(title)
        if parsed is None or parsed[0] not in ("idle", "hop"):
            continue
        clip, d = parsed
        assert node["class_type"] == "SaveImage", nid
        assert node["inputs"]["images"] == [("510" if clip == "idle" else "520"), DIRS8.index(d)], (nid, title)


def test_titres_px_et_sorties_idle_hop():
    wf = _wf()
    outs = {}
    for nid, node in wf.items():
        title = (node.get("_meta") or {}).get("title") or ""
        if not title.replace(" ", "").lower().startswith("px:out"):
            continue
        clip, d = engines.parse_out_title(title)
        outs.setdefault(clip, []).append(d)
    assert sorted(outs) == ["hop", "idle"]
    assert sorted(outs["idle"]) == sorted(DIRS8) and sorted(outs["hop"]) == sorted(DIRS8)
    # les apercus de cles : PxPreview sans titre de sortie
    keys = [(nid, n) for nid, n in wf.items() if n["class_type"] == "PxPreview"
            and n["inputs"]["label"].startswith("clé ")]
    assert len(keys) == 8
    for nid, node in keys:
        assert node["inputs"]["images"][0] == "310" and "_meta" not in node
    assert not [1 for n in wf.values() if str((n.get("_meta") or {}).get("title", "")).startswith("px:out:key")]


def test_roles_creature_et_import_lecture_seule():
    text = WF_PATH.read_text(encoding="utf-8")
    wf = _wf()
    detected, _warn = engines.detect_roles(wf, archetype="creature")
    assert wf[detected["output"]]["class_type"] == "SaveImage"
    assert wf[detected["prompt"]]["class_type"] == "PxText"
    assert wf[detected["frames"]]["class_type"] == "PxBlobGeometry"
    engine, slot, roles, missing, warn = engines.import_workflow(text, dry_run=True)
    assert engine["archetype"] == "creature" and missing == []
    assert engine["pixelized"] is True
    assert engine["params"] == []


def test_meta_lot_b():
    meta = _pkg()["pixeliate"]
    assert meta["standard"] == 2 and meta["archetype"] == "creature"
    assert meta["pixelized"] is True
    assert meta["minutes"] == {"gtx1660_6gb": 79}
    assert meta["vram_gb"] == 5.6
    for lang in ("en", "fr", "es"):
        assert "lot A" not in meta["name"][lang]
        note = meta["notes"][lang].lower()
        for bad in ("partial", "partiel", "parcial", "todo"):
            assert bad not in note, (lang, bad)
        assert "px:out:idle:<dir>" in note and "px:out:hop:<dir>" in note, lang


def test_seul_le_blob_est_pixelized():
    for path in sorted((JOBS_DIR / "workflows").glob("*.pxwf.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        meta = data.get("pixeliate") if isinstance(data.get("pixeliate"), dict) else {}
        if path.name.split(".")[0] in PIXELIZED_PACKAGES:
            assert meta.get("pixelized") is True
        else:
            assert meta.get("pixelized") in (None, False), path.name


# ---------------------------------------------------------------- 6. cache blob reel (lecture seule)
@pytest.mark.research
def test_recale_sur_le_vrai_cache_de_repos(tmp_path, monkeypatch):
    """krea_fit sur les vrais rendus de repos, avec des peintures synthetiques : 8 RGBA 512. Rien n'est ecrit au cache."""
    # le fixture ComfyUI (module) garde PIXELIATE_JOBS_DIR jusqu'a la fin du module : on le retire pour trouver le vrai cache
    monkeypatch.delenv("PIXELIATE_JOBS_DIR", raising=False)
    real = px3d._cache_dir()
    renders = real / "key_rest" / "renders"
    if not all((renders / d / "f_00.png").is_file() for d in DIRS8):
        pytest.skip("cache blob absent : rien a relire")
    research = px_paths.research_dir()
    if research is None or not (research / "experiments" / "idol_probe" / "tripo" / "krea_fit.py").is_file():
        pytest.skip("arbre de recherche absent : krea_fit.py introuvable")
    before = sorted(p.relative_to(real).as_posix() for p in real.rglob("*") if p.is_file())
    monkeypatch.setenv("PIXELIATE_JOBS_DIR", str(tmp_path / "jobs"))   # les sorties vont dans tmp
    monkeypatch.setenv("PIXELIATE_PX3D_PY", sys.executable)            # numpy et PIL suffisent a krea_fit
    monkeypatch.delenv("PIXELIATE_PX3D_STUB", raising=False)
    monkeypatch.setattr(px3d, "_cache_dir", lambda: real)              # lecture seule du vrai cache
    _run, outs = px3d.run_node("Pixeliate · Recaler", "blob_recale", {"krea": np.stack(_painted_figures())},
                               steps=px3d.blob_fit_steps, alpha=True)
    assert len(outs) == 8
    assert all(o.shape == (512, 512, 4) for o in outs)
    assert all(bool((o[..., 3] > 127).any()) for o in outs)
    after = sorted(p.relative_to(real).as_posix() for p in real.rglob("*") if p.is_file())
    assert before == after
