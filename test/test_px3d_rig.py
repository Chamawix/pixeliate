"""Workflow creature generique (lot C, 2026-12-02) : Corps, Geometrie, Recaler, Deformer par forme de guides.

  1. catalogue : les formes (assets/guides/<forme>/spec.json), la locomotion, le clip de deplacement (MOVE_CLIP)
  2. passerelle, stub PIXELIATE_PX3D_STUB : les noeuds tournent (Corps 7 images, Recaler 8, Deformer 8 x 16)
  3. passerelle, vraies etapes avec de faux scripts : les commandes (rig_clay, clay_color --rig rest / idle / walk /
     slither, krea_fit sur key_rest, krea_warp --key-renders, hybrid_sprites --name), le cache, les erreurs en francais
  4. la forme depuis la demande (gen_jobs._fill_shape_from_request) et le parametre « shape » (engines)
  5. le fichier px_creature_rig.pxwf.json : ids, cablage des quatre noeuds sur px:param:shape, sorties idle et move,
     metadonnees, import engines en lecture seule
  6. les noeuds ComfyUI enregistres ; en tenseurs si torch est la (sinon sauté)

Aucun GPU, aucun ComfyUI demarre (les tests ComfyUI sont dans test_px3d_lotA / lotB), aucun interpreteur d'Idol :
les scripts de la chaine sont remplacés par de faux scripts qui ecrivent les bons fichiers.
"""
from __future__ import annotations

import json
import re
import sys
import textwrap
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]          # pixeliate/
JOBS_DIR = ROOT / "src-tauri" / "jobs"
PACK_DIR = ROOT / "comfyui-pixeliate"
WF_PATH = JOBS_DIR / "workflows" / "px_creature_rig.pxwf.json"
if str(JOBS_DIR) not in sys.path:
    sys.path.insert(0, str(JOBS_DIR))

import engines  # noqa: E402
import gen_jobs  # noqa: E402
import px3d_bridge as px3d  # noqa: E402
import px_paths  # noqa: E402
import shape_words  # noqa: E402

DIRS8 = list(px3d.DIRS8)                  # S SE E NE N NW W SW
KREA = list(px3d.KREA_VIEWS)              # S SE SW W N NE NW
QUAD = "quadruped_stocky_small"
SERPENT = "serpent_long_long"
SHAPE_ID = "19"                           # le PxText « px:param:shape » du workflow
RIG_CLASSES = {"PxRigBody", "PxRigGeometry", "PxRigFit", "PxRigWarp"}
CODE = {"idle": 1, "move": 2}             # le code de clip que le faux hybrid_sprites ecrit dans les sprites


# ---------------------------------------------------------------- faux scripts de la chaine
FAKE_RIG_CLAY = textwrap.dedent("""\
    import sys
    from pathlib import Path
    spec, out = Path(sys.argv[1]), Path(sys.argv[2])
    with open(Path(__file__).with_name("calls.log"), "a", encoding="utf-8") as f:
        f.write("rig_clay " + " ".join(sys.argv[1:]) + "\\n")
    out.mkdir(parents=True, exist_ok=True)
    (out / "rig.npz").write_bytes(b"npz-factice")
    print("rig_clay", spec.parent.name)
    """)

FAKE_CLAY_COLOR = textwrap.dedent("""\
    import sys
    from pathlib import Path
    import numpy as np
    from PIL import Image
    DIRS8 = ["S", "SE", "E", "NE", "N", "NW", "W", "SW"]
    with open(Path(__file__).with_name("calls.log"), "a", encoding="utf-8") as f:
        f.write("clay_color " + " ".join(sys.argv[1:]) + "\\n")
    out = Path(sys.argv[3])
    rig = sys.argv[sys.argv.index("--rig") + 1]
    if rig == "rest":
        for d in DIRS8:
            arr = np.zeros((512, 512, 4), np.uint8)
            arr[120:400, 200:300] = (90, 90, 90, 255)
            (out / "renders" / d).mkdir(parents=True, exist_ok=True)
            Image.fromarray(arr).save(out / "renders" / d / "f_00.png")
    else:
        frames = int(sys.argv[sys.argv.index("--frames") + 1])
        for d in DIRS8:
            (out / "flow" / d).mkdir(parents=True, exist_ok=True)
            (out / "renders" / d).mkdir(parents=True, exist_ok=True)
            for f in range(frames):
                np.save(out / "flow" / d / ("f_%02d.npy" % f), np.zeros((8, 8, 2), np.float32))
                arr = np.zeros((16, 16, 4), np.uint8)
                arr[..., 3] = 255
                Image.fromarray(arr).save(out / "renders" / d / ("f_%02d.png" % f))
    """)

FAKE_KREA_FIT = textwrap.dedent("""\
    import sys
    from pathlib import Path
    import numpy as np
    from PIL import Image
    kd, rd, od = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    mirror = sys.argv[sys.argv.index("--mirror") + 1] if "--mirror" in sys.argv else ""
    with open(Path(__file__).with_name("calls.log"), "a", encoding="utf-8") as f:
        f.write("krea_fit " + " ".join(sys.argv[1:]) + "\\n")
    if not (rd / "S" / "f_00.png").is_file():
        raise SystemExit("rendus de repos absents : " + str(rd))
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
    if "--key-renders" in sys.argv:
        kr = Path(sys.argv[sys.argv.index("--key-renders") + 1])
        if not (kr / "S" / "f_00.png").is_file():
            raise SystemExit("--key-renders absent : " + str(kr))
    for v in views:
        key = np.asarray(Image.open(kd / v / "f_00.png").convert("RGBA")).copy()
        frames = sorted((rd / v).glob("f_*.png"))
        if not frames:
            raise SystemExit("pas de rendus pour " + v)
        (out / v).mkdir(parents=True, exist_ok=True)
        for f in range(len(frames)):
            img = key.copy()
            img[0, 0, 0] = f                       # l'image f porte son numero dans le rouge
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
    code = {"idle": 1, "move": 2}.get(name, 9)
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

# Le script de test du seam PIXELIATE_PX3D_STUB (il recoit <in> <out>) : sans entree -> 7 vues 512 RGB (Corps) ;
# entrees krea_* -> 8 RGBA 512 (Recaler) ; entrees fit_* -> 128 images (Deformer) ; entrees key_* -> rien (Geometrie).
STUB_RIG = textwrap.dedent("""\
    import sys
    from pathlib import Path
    import numpy as np
    from PIL import Image
    DIRS8 = ["S", "SE", "E", "NE", "N", "NW", "W", "SW"]
    KREA = ["S", "SE", "SW", "W", "N", "NE", "NW"]
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    dst.mkdir(parents=True, exist_ok=True)
    ins = sorted(src.glob("*.png"))
    names = [p.name for p in ins]
    if not ins:
        for i, v in enumerate(KREA):
            arr = np.full((512, 512, 3), 255, np.uint8)
            arr[100:400, 200:300] = (60, 120, 60)
            Image.fromarray(arr).save(dst / ("%02d_%s.png" % (i, v)))
    elif names[0].startswith("krea_"):
        for i, d in enumerate(DIRS8):
            arr = np.zeros((512, 512, 4), np.uint8)
            arr[..., 0] = 10 * i
            arr[..., 3] = 255
            Image.fromarray(arr).save(dst / ("%02d_%s.png" % (i, d)))
    elif names[0].startswith("fit_"):
        for i, d in enumerate(DIRS8):
            for f in range(16):
                arr = np.zeros((128, 128, 4), np.uint8)
                arr[..., 3] = 255
                arr[0, 0] = (f, i, 7, 255)
                Image.fromarray(arr).save(dst / ("%02d_%s_%02d.png" % (i, d, f)))
    print("stub rig", len(ins), "entree(s)")
    """)


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _views7_rgb() -> list:
    """7 peintures 512 RGB : R = 30 x index, G = gradient horizontal, B = 200."""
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


class _Job:
    """Le job du runner : on garde les journaux."""

    job_id = "test-rig"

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
def rig_env(tmp_path, monkeypatch):
    """Les vraies etapes avec de faux scripts ; chaque appel de call() est note dans spy."""
    jobs = tmp_path / "jobs"
    tripo = tmp_path / "tripo"
    _write(tripo / "rig_clay.py", FAKE_RIG_CLAY)
    _write(tripo / "clay_color.py", FAKE_CLAY_COLOR)
    _write(tripo / "krea_fit.py", FAKE_KREA_FIT)
    _write(tripo / "krea_warp.py", FAKE_KREA_WARP)
    _write(tripo / "hybrid_sprites.py", FAKE_HYBRID)
    monkeypatch.setenv("PIXELIATE_JOBS_DIR", str(jobs))
    monkeypatch.setenv("PIXELIATE_PX3D_PY", sys.executable)
    monkeypatch.delenv("PIXELIATE_PX3D_STUB", raising=False)
    monkeypatch.setattr(px3d, "_tripo_dir", lambda: tripo)
    spy = []
    real_call = px3d.call

    def spying(run, node, label, cmd, cwd, env_extra=None):
        spy.append({"label": label, "cmd": [str(c) for c in cmd], "env": dict(env_extra or {})})
        return real_call(run, node, label, cmd, cwd, env_extra)

    monkeypatch.setattr(px3d, "call", spying)
    return {"jobs": jobs, "tripo": tripo, "cache": jobs / "_blob_cache", "spy": spy}


def _cmds(spy: list, script: str) -> list:
    """Les commandes lancees pour un script (rig_clay.py, clay_color.py...), dans l'ordre."""
    return [entry for entry in spy if Path(entry["cmd"][1]).name == script]


def _rig_dir(env, shape=QUAD) -> Path:
    return env["cache"] / "rig" / shape


def _load_nodes():
    import importlib.util
    spec = importlib.util.spec_from_file_location("px_nodes_rig", PACK_DIR / "nodes.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _pkg() -> dict:
    return json.loads(WF_PATH.read_text(encoding="utf-8"))


def _wf() -> dict:
    return _pkg()["workflow"]


# ---------------------------------------------------------------- 1. catalogue
def test_rig_shapes_liste_les_35_formes_avec_spec():
    shapes = px3d.rig_shapes()
    assert len(shapes) == 35, shapes
    assert shapes == sorted(shapes)
    for shape in shapes:
        assert (px_paths.guides_dir() / shape / "spec.json").is_file(), shape
    assert QUAD in shapes and "humanoid_plain_normal" in shapes
    assert "blob_base" not in shapes and "human_normal" not in shapes        # pas de spec.json : pas une forme


def test_chaque_locomotion_a_un_clip_de_deplacement():
    shapes = px3d.rig_shapes()
    assert set(px3d.MOVE_CLIP) == {"quadruped", "multiped", "serpent", "flyer", "swimmer", "hopper", "biped", "blob"}
    locos = {px3d.locomotion(s) for s in shapes}
    assert locos <= set(px3d.MOVE_CLIP), locos - set(px3d.MOVE_CLIP)
    assert px3d.RIG_SLOTS == ("idle", "move")


@pytest.mark.parametrize("shape, clip", [
    (QUAD, "walk"), (SERPENT, "slither"), ("wings_single_narrow", "fly"), ("fish_plain_long", "swim"),
    ("ball_round_round", "hop"), ("humanoid_plain_normal", "walk"), ("armor_hexapod_low", "walk"),
    ("blob_base_wide_small", "hop"),
])
def test_clip_de_deplacement_par_forme(shape, clip):
    assert px3d.rig_clip(shape, "move") == clip
    assert px3d.rig_clip(shape, "idle") == "idle"


def test_slot_de_clip_inconnu_refuse():
    with pytest.raises(px3d.GatewayError, match="emplacement de clip inconnu"):
        px3d.rig_clip(QUAD, "run")


@pytest.mark.research
def test_les_clips_du_mannequin_existent():
    clips = px_paths.research_dir() / "experiments" / "pixel_readability" / "charpipe" / "mannequin" / "clips"
    for loco in px3d.MOVE_CLIP:
        assert (clips / ("%s_idle.json" % loco)).is_file(), loco
        assert (clips / ("%s_%s.json" % (loco, px3d.MOVE_CLIP[loco]))).is_file(), loco


# ---------------------------------------------------------------- 2. passerelle, stub PIXELIATE_PX3D_STUB
def test_stub_corps_recale_deforme(tmp_path, monkeypatch):
    monkeypatch.setenv("PIXELIATE_JOBS_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("PIXELIATE_PX3D_PY", sys.executable)
    monkeypatch.setenv("PIXELIATE_PX3D_STUB", str(_write(tmp_path / "stub_rig.py", STUB_RIG)))
    run, body = px3d.run_node("Pixeliate · Corps (forme)", "rig_corps", None,
                              steps=lambda r, py, n: None)
    assert len(body) == 7 and all(b.shape == (512, 512, 3) for b in body)
    run2, fitted = px3d.run_node("Pixeliate · Recaler (forme)", "rig_recale", {"krea": np.stack(_views7_rgb())},
                                 steps=lambda r, py, n: None, alpha=True)
    assert len(fitted) == 8 and all(f.shape == (512, 512, 4) for f in fitted)
    assert [int(f[0, 0, 0]) for f in fitted] == [10 * i for i in range(8)]          # ordre DIRS8
    _run3, frames = px3d.run_node("Pixeliate · Déformer (forme)", "rig_deforme", {"fit": _views8_rgba()},
                                  steps=lambda r, py, n: px3d.rig_warp_steps(r, py, n, QUAD, "move"), alpha=True)
    assert len(frames) == 8 * px3d.FRAMES == 128
    for di in range(8):
        for f in range(16):
            assert tuple(int(v) for v in frames[di * 16 + f][0, 0]) == (f, di, 7, 255), (di, f)


def test_stub_geometrie_ne_rend_rien(tmp_path, monkeypatch):
    monkeypatch.setenv("PIXELIATE_JOBS_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("PIXELIATE_PX3D_PY", sys.executable)
    monkeypatch.setenv("PIXELIATE_PX3D_STUB", str(_write(tmp_path / "stub_rig.py", STUB_RIG)))
    _run, outs = px3d.run_node("Pixeliate · Géométrie (forme)", "rig_geometrie", {"key": np.stack(_views7_rgb())},
                               steps=lambda r, py, n: None, need_out=False)
    assert outs == []


# ---------------------------------------------------------------- 3. vraies etapes, faux scripts, commandes
def test_corps_forme_commandes_et_sept_entrees(rig_env):
    run, outs = px3d.run_node("Pixeliate · Corps (forme)", "rig_corps", None,
                              steps=lambda r, py, n: px3d.rig_body_steps(r, py, n, QUAD))
    assert len(outs) == 7 and all(o.shape == (512, 512, 3) for o in outs)
    assert sorted(p.name for p in run.out_dir.glob("*.png")) == ["%02d_%s.png" % (i, v) for i, v in enumerate(KREA)]
    clay = _cmds(rig_env["spy"], "rig_clay.py")
    assert len(clay) == 1
    assert Path(clay[0]["cmd"][2]).parts[-2:] == (QUAD, "spec.json")
    assert Path(clay[0]["cmd"][3]) == _rig_dir(rig_env)
    rest = _cmds(rig_env["spy"], "clay_color.py")
    assert len(rest) == 1
    cmd = rest[0]["cmd"]
    assert Path(cmd[2]) == _rig_dir(rig_env) / "rig.npz" and cmd[3] == "-"
    assert cmd[cmd.index("--rig") + 1] == "rest"
    assert all(flag in cmd for flag in ("--eight", "--save-renders")) and cmd[cmd.index("--frames") + 1] == "1"


def test_corps_forme_relance_sans_rien_relancer(rig_env):
    px3d.run_node("Pixeliate · Corps (forme)", "rig_corps", None,
                  steps=lambda r, py, n: px3d.rig_body_steps(r, py, n, QUAD))
    n_before = len(rig_env["spy"])
    px3d.run_node("Pixeliate · Corps (forme)", "rig_corps", None,
                  steps=lambda r, py, n: px3d.rig_body_steps(r, py, n, QUAD))
    assert len(rig_env["spy"]) == n_before                                  # rig.npz et rendus : le cache sert


def test_flux_idle_et_marche_pour_un_quadrupede(rig_env):
    px3d.run_node("Pixeliate · Géométrie (forme)", "rig_geometrie", {"key": np.stack(_views7_rgb())},
                  steps=lambda r, py, n: px3d.rig_flow_steps(r, py, n, QUAD), need_out=False)
    flows = _cmds(rig_env["spy"], "clay_color.py")
    assert [c["cmd"][c["cmd"].index("--rig") + 1] for c in flows] == ["idle", "walk"]
    for c in flows:
        assert "--flow-maps" in c["cmd"] and c["cmd"][c["cmd"].index("--frames") + 1] == "16"
        assert c["env"] == {"OMP_NUM_THREADS": "6"}
    assert (_rig_dir(rig_env) / "flow_idle" / "flow" / "SW" / "f_15.npy").is_file()
    assert (_rig_dir(rig_env) / "flow_move" / "renders" / "SW" / "f_15.png").is_file()


def test_flux_serpent_glisse(rig_env):
    px3d.run_node("Pixeliate · Géométrie (forme)", "rig_geometrie", {"key": np.stack(_views7_rgb())},
                  steps=lambda r, py, n: px3d.rig_flow_steps(r, py, n, SERPENT), need_out=False)
    flows = _cmds(rig_env["spy"], "clay_color.py")
    assert [c["cmd"][c["cmd"].index("--rig") + 1] for c in flows] == ["idle", "slither"]
    assert Path(flows[0]["cmd"][4]).name == "flow_idle" and Path(flows[1]["cmd"][4]).name == "flow_move"


def test_flux_deja_en_cache_ne_recalcule_rien(rig_env):
    run_flow = lambda r, py, n: px3d.rig_flow_steps(r, py, n, QUAD)  # noqa: E731
    px3d.run_node("Pixeliate · Géométrie (forme)", "rig_geometrie", {"key": np.stack(_views7_rgb())},
                  steps=run_flow, need_out=False)
    n_before = len(_cmds(rig_env["spy"], "clay_color.py"))
    px3d.run_node("Pixeliate · Géométrie (forme)", "rig_geometrie", {"key": np.stack(_views7_rgb())},
                  steps=run_flow, need_out=False)
    assert len(_cmds(rig_env["spy"], "clay_color.py")) == n_before


def test_recale_forme_sur_les_rendus_de_repos(rig_env):
    px3d.run_node("Pixeliate · Corps (forme)", "rig_corps", None,
                  steps=lambda r, py, n: px3d.rig_body_steps(r, py, n, QUAD))
    run, outs = px3d.run_node("Pixeliate · Recaler (forme)", "rig_recale", {"krea": np.stack(_views7_rgb())},
                              steps=lambda r, py, n: px3d.rig_fit_steps(r, py, n, QUAD), alpha=True)
    assert len(outs) == 8 and all(o.shape == (512, 512, 4) for o in outs)
    fit = _cmds(rig_env["spy"], "krea_fit.py")
    assert len(fit) == 1
    assert Path(fit[0]["cmd"][3]) == _rig_dir(rig_env) / "key_rest" / "renders"
    assert "--mirror" in fit[0]["cmd"] and "E:W" in fit[0]["cmd"]
    assert int(outs[DIRS8.index("E")][0, 0, 0]) == 90                        # le miroir de W (R = 30 x 3)
    assert int(outs[DIRS8.index("SW")][0, 0, 0]) == 60                       # Krea SW (index 2)
    assert (run.dir / "krea_key" / "SW" / "f_00.png").is_file()


@pytest.mark.parametrize("slot", ["idle", "move"])
def test_deforme_forme_16_images_par_direction_et_dossier_du_job(rig_env, slot):
    job_dir = rig_env["jobs"] / ("creature_" + slot)
    job_dir.mkdir(parents=True)
    px3d.run_node("Pixeliate · Corps (forme)", "rig_corps", None,
                  steps=lambda r, py, n: px3d.rig_body_steps(r, py, n, QUAD))
    px3d.run_node("Pixeliate · Géométrie (forme)", "rig_geometrie", {"key": np.stack(_views7_rgb())},
                  steps=lambda r, py, n: px3d.rig_flow_steps(r, py, n, QUAD), need_out=False)
    px3d.set_job_dir(job_dir)
    try:
        _run, outs = px3d.run_node("Pixeliate · Déformer (forme)", "rig_deforme", {"fit": _views8_rgba()},
                                   steps=lambda r, py, n: px3d.rig_warp_steps(r, py, n, QUAD, slot), alpha=True)
    finally:
        px3d.clear_job_dir()
    assert len(outs) == 128
    for di, d in enumerate(DIRS8):
        for f in range(16):
            assert tuple(int(v) for v in outs[di * 16 + f][0, 0]) == (f, di, CODE[slot], 255), (d, f)
            assert (job_dir / slot / "sprites" / d / ("sprite_%02d.png" % f)).is_file(), (slot, d, f)
    warp = _cmds(rig_env["spy"], "krea_warp.py")
    assert len(warp) == 1
    cmd = warp[0]["cmd"]
    assert "--key-renders" in cmd and Path(cmd[cmd.index("--key-renders") + 1]) == _rig_dir(rig_env) / "key_rest" / "renders"
    assert "--no-shift" in cmd and "--key-alpha" in cmd
    hyb = _cmds(rig_env["spy"], "hybrid_sprites.py")
    assert len(hyb) == 1
    cmd = hyb[0]["cmd"]
    assert cmd[cmd.index("--name") + 1] == slot and cmd[cmd.index("--gate") + 1] == "99" and "--no-align" in cmd


def test_deforme_sans_geometrie_refuse_en_francais(rig_env):
    px3d.run_node("Pixeliate · Corps (forme)", "rig_corps", None,
                  steps=lambda r, py, n: px3d.rig_body_steps(r, py, n, QUAD))
    with pytest.raises(px3d.GatewayError, match="lance d'abord le nœud Géométrie"):
        px3d.run_node("Pixeliate · Déformer (forme)", "rig_deforme", {"fit": _views8_rgba()},
                      steps=lambda r, py, n: px3d.rig_warp_steps(r, py, n, QUAD, "move"))


def test_recale_sans_corps_refuse(rig_env):
    px3d.run_node("Pixeliate · Géométrie (forme)", "rig_geometrie", {"key": np.stack(_views7_rgb())},
                  steps=lambda r, py, n: px3d.rig_flow_steps(r, py, n, QUAD), need_out=False)
    with pytest.raises(px3d.GatewayError, match="lance d'abord le nœud Corps \\(forme\\)"):
        px3d.run_node("Pixeliate · Recaler (forme)", "rig_recale", {"krea": np.stack(_views7_rgb())},
                      steps=lambda r, py, n: px3d.rig_fit_steps(r, py, n, QUAD), alpha=True)


def test_erreurs_de_forme_et_de_clip(rig_env):
    with pytest.raises(px3d.GatewayError, match="forme de corps inconnue"):
        px3d.run_node("Pixeliate · Corps (forme)", "rig_corps", None,
                      steps=lambda r, py, n: px3d.rig_body_steps(r, py, n, "dragon_inconnu"))
    with pytest.raises(px3d.GatewayError, match="forme de corps inconnue"):      # pas de chemin dans un nom
        px3d.run_node("Pixeliate · Corps (forme)", "rig_corps", None,
                      steps=lambda r, py, n: px3d.rig_body_steps(r, py, n, "../quadruped_stocky_small"))
    with pytest.raises(px3d.GatewayError, match="forme de corps inconnue"):
        px3d.run_node("Pixeliate · Géométrie (forme)", "rig_geometrie", {"key": np.stack(_views7_rgb())},
                      steps=lambda r, py, n: px3d.rig_flow_steps(r, py, n, ""), need_out=False)
    px3d.run_node("Pixeliate · Corps (forme)", "rig_corps", None,
                  steps=lambda r, py, n: px3d.rig_body_steps(r, py, n, QUAD))
    px3d.run_node("Pixeliate · Géométrie (forme)", "rig_geometrie", {"key": np.stack(_views7_rgb())},
                  steps=lambda r, py, n: px3d.rig_flow_steps(r, py, n, QUAD), need_out=False)
    with pytest.raises(px3d.GatewayError, match="clip inconnu"):
        px3d.run_node("Pixeliate · Déformer (forme)", "rig_deforme", {"fit": _views8_rgba()},
                      steps=lambda r, py, n: px3d.rig_warp_steps(r, py, n, QUAD, "hop"))
    with pytest.raises(px3d.GatewayError, match="il faut 8 vues recalées"):
        px3d.run_node("Pixeliate · Déformer (forme)", "rig_deforme", {"fit": np.stack(_views7_rgb())},
                      steps=lambda r, py, n: px3d.rig_warp_steps(r, py, n, QUAD, "move"))
    with pytest.raises(px3d.GatewayError, match="il faut 7 vues peintes"):
        px3d.run_node("Pixeliate · Recaler (forme)", "rig_recale", {"krea": np.stack(_views7_rgb()[:6])},
                      steps=lambda r, py, n: px3d.rig_fit_steps(r, py, n, QUAD), alpha=True)


def test_script_en_echec_devient_une_erreur_lisible(rig_env, tmp_path, monkeypatch):
    bad = tmp_path / "tripo_bad"
    _write(bad / "rig_clay.py", "import sys\nprint('ligne du squelette')\nsys.stderr.write('boom: rig\\n')\nsys.exit(4)\n")
    monkeypatch.setattr(px3d, "_tripo_dir", lambda: bad)
    with pytest.raises(px3d.GatewayError) as exc:
        px3d.run_node("Pixeliate · Corps (forme)", "rig_corps", None,
                      steps=lambda r, py, n: px3d.rig_body_steps(r, py, n, QUAD))
    msg = str(exc.value)
    assert "Pixeliate · Corps (forme)" in msg and "a échoué (code 4)" in msg and "boom" in msg


# ---------------------------------------------------------------- 4. la forme depuis la demande
def _shape_engine() -> dict:
    return {"id": "px_creature_rig", "params": [{"id": "shape", "type": "choice", "options": px3d.rig_shapes(),
                                                "default": QUAD}]}


def test_forme_prise_dans_la_demande():
    job, given = _Job(), {}
    gen_jobs._fill_shape_from_request(job, _shape_engine(), given, "un dragon volant")
    assert given == {"shape": "wings_single_narrow"}
    assert any("wings_single_narrow" in line for line in job.logs)
    values = engines.check_param_values(_shape_engine(), given)
    assert values == {"shape": "wings_single_narrow"}


def test_forme_explicite_n_est_pas_ecrasee():
    job, given = _Job(), {"shape": SERPENT}
    gen_jobs._fill_shape_from_request(job, _shape_engine(), given, "un chien")
    assert given == {"shape": SERPENT} and job.logs == []


def test_sans_mot_de_forme_le_defaut_sert():
    job, given = _Job(), {}
    gen_jobs._fill_shape_from_request(job, _shape_engine(), given, "un slime aux grands yeux")
    assert "shape" not in given
    assert engines.check_param_values(_shape_engine(), given) == {"shape": QUAD}
    assert any("le défaut sert" in line for line in job.logs)


def test_moteur_sans_parametre_forme_intact():
    job, given = _Job(), {}
    gen_jobs._fill_shape_from_request(job, {"id": "px_blob_creature", "params": []}, given, "un chien")
    assert given == {} and job.logs == []


def test_valeur_de_forme_inconnue_refusee():
    with pytest.raises(engines.EngineError, match="doit être une de ces valeurs"):
        engines.check_param_values(_shape_engine(), {"shape": "dragon_inconnu"})


# ---------------------------------------------------------------- 5. le fichier de workflow
def test_ids_et_classes_du_workflow():
    wf = _wf()
    assert len(wf) == 107                                     # le blob (106) + le PxText de la forme
    assert all(nid.isdigit() for nid in wf)
    counts = {}
    for node in wf.values():
        counts[node["class_type"]] = counts.get(node["class_type"], 0) + 1
    assert counts["PxRigBody"] == 1 and counts["PxRigGeometry"] == 1 and counts["PxRigFit"] == 1
    assert counts["PxRigWarp"] == 2
    assert not [n for n in wf.values() if n["class_type"].startswith("PxBlob")]


def test_px_param_shape_alimente_les_noeuds_de_forme():
    wf = _wf()
    holders = [nid for nid, n in wf.items() if (n.get("_meta") or {}).get("title") == "px:param:shape"]
    assert holders == [SHAPE_ID] and wf[SHAPE_ID]["class_type"] == "PxText"
    linked = [(nid, n) for nid, n in wf.items() if n["class_type"] in RIG_CLASSES]
    assert len(linked) == 5                                    # Corps, Geometrie, Recaler, Deformer idle et move
    for nid, node in linked:
        assert node["inputs"]["shape"] == [SHAPE_ID, 0], (nid, node["class_type"])


def test_cablage_corps_geometrie_recale_deforme():
    wf = _wf()
    assert wf["18"]["class_type"] == "PxRigGeometry" and wf["18"]["inputs"]["key"] == ["17", 0]
    assert wf["17"]["class_type"] == "PxRigBody"
    assert wf["500"]["inputs"]["images"] == ["305", 0] and wf["305"]["class_type"] == "ImageBatch"
    assert wf["510"]["inputs"]["fitted"] == ["500", 0] and wf["510"]["inputs"]["clip"] == "idle"
    assert wf["520"]["inputs"]["fitted"] == ["500", 0] and wf["520"]["inputs"]["clip"] == "move"
    batches = sorted(n["inputs"]["batch_index"] for n in wf.values() if n["class_type"] == "ImageFromBatch")
    assert batches == list(range(7))
    for nid in ("100", "120", "220"):
        assert wf[nid]["inputs"]["image"] == ["18", 0]
    assert wf["310"]["class_type"] == "PxSplitMirror" and wf["310"]["inputs"]["layout"] == "blob7"


def test_sorties_idle_et_move_huit_directions():
    wf = _wf()
    outs = {}
    for nid, node in wf.items():
        title = (node.get("_meta") or {}).get("title") or ""
        if not title.lower().replace(" ", "").startswith("px:out"):
            continue
        parsed = engines.parse_out_title(title)
        assert parsed is not None, (nid, title)
        clip, direction = parsed
        assert node["class_type"] == "SaveImage", nid
        outs.setdefault(clip, {})[direction] = (node["inputs"]["images"][0], node["inputs"]["images"][1])
    assert sorted(outs) == ["idle", "move"]
    for clip, source in (("idle", "510"), ("move", "520")):
        assert sorted(outs[clip]) == sorted(DIRS8), clip
        for direction, (src, index) in outs[clip].items():
            assert src == source and index == DIRS8.index(direction), (clip, direction)
    assert not [1 for n in wf.values() if str((n.get("_meta") or {}).get("title", "")).startswith("px:out:hop")]


def test_noeuds_du_workflow_existent_dans_le_pack():
    mod = _load_nodes()
    for nid, node in _wf().items():
        if node["class_type"].startswith("Px"):
            assert node["class_type"] in mod.NODE_CLASS_MAPPINGS, (nid, node["class_type"])


def test_meta_du_paquet():
    meta = _pkg()["pixeliate"]
    assert meta["standard"] == 2 and meta["archetype"] == "creature"
    assert meta["pixelized"] is True
    assert meta["minutes"] and all(isinstance(v, (int, float)) and v > 0 for v in meta["minutes"].values())
    assert "comfyui-pixeliate" in [c["name"] for c in meta["custom_nodes"]]
    assert {m["file"] for m in meta["models"]} >= {"krea2_turbo-Q2_K.gguf", "krea2_identity_edit_v1_2.safetensors"}
    for lang in ("en", "fr", "es"):
        assert meta["name"].get(lang) and meta["notes"].get(lang), lang
        note = meta["notes"][lang].lower()
        for bad in ("partial", "partiel", "parcial", "todo", "lot a", "lot c"):
            assert not re.search(r"%s" % re.escape(bad), note), (lang, bad)     # mots entiers (todos != todo)
        assert "px:out:idle:<dir>" in note and "px:out:move:<dir>" in note, lang
        assert "walk" in note or "marche" in note or "caminar" in note, lang


def test_parametre_shape_du_paquet():
    params = _pkg()["pixeliate"]["params"]
    assert len(params) == 1
    spec = params[0]
    assert spec["id"] == "shape" and spec["type"] == "choice"
    assert spec["options"] == px3d.rig_shapes()
    assert spec["default"] == QUAD and spec["default"] in spec["options"]
    for lang in ("en", "fr", "es"):
        assert spec["label"].get(lang), lang


def test_import_en_lecture_seule_et_roles_complets():
    text = WF_PATH.read_text(encoding="utf-8")
    wf = _wf()
    engines_dir = engines.engines_dir()
    before = sorted(p.name for p in engines_dir.glob("*.json")) if engines_dir.is_dir() else []
    engine, slot, roles, missing, _warn = engines.import_workflow(text, dry_run=True)
    after = sorted(p.name for p in engines_dir.glob("*.json")) if engines_dir.is_dir() else []
    assert before == after, "dry_run ne doit rien ecrire"
    assert engine["archetype"] == "creature" and engine["pixelized"] is True and missing == []
    assert wf[roles["prompt"]]["class_type"] == "PxText"
    assert wf[roles["negative"]]["class_type"] == "PxText"
    assert wf[roles["seed"]]["class_type"] == "PxSeed"
    assert wf[roles["size"]]["class_type"] == "EmptySD3LatentImage"
    assert wf[roles["output"]]["class_type"] == "SaveImage"
    assert wf[roles["frames"]]["class_type"] == "PxRigGeometry"
    assert [p["id"] for p in engine["params"]] == ["shape"]
    assert engines.missing_roles(roles, archetype="creature") == []


def test_moteur_fourni_et_ses_parametres():
    engine = engines.get_engine("px_creature_rig")
    assert engine["pixelized"] is True and engine["archetype"] == "creature"
    assert [p["id"] for p in engine["params"]] == ["shape"]
    assert engines.check_param_values(engine, {})["shape"] == QUAD
    assert engines.check_param_values(engine, {"shape": SERPENT})["shape"] == SERPENT


def test_apply_param_values_ecrit_la_forme_dans_px_param_shape():
    wf = _wf()
    engine = engines.get_engine("px_creature_rig")
    missing = engines.apply_param_values(wf, engine, {"shape": SERPENT})
    assert missing == []
    assert wf[SHAPE_ID]["inputs"]["text"] == SERPENT


# ---------------------------------------------------------------- 6. noeuds ComfyUI
def test_noeuds_enregistres_avec_leurs_noms():
    mod = _load_nodes()
    expected = {"PxRigBody": "Pixeliate · Corps (forme)", "PxRigGeometry": "Pixeliate · Géométrie (forme)",
                "PxRigFit": "Pixeliate · Recaler (forme)", "PxRigWarp": "Pixeliate · Déformer (forme)"}
    for cls, display in expected.items():
        assert cls in mod.NODE_CLASS_MAPPINGS, cls
        assert mod.NODE_DISPLAY_NAME_MAPPINGS[cls] == display
        assert mod.NODE_CLASS_MAPPINGS[cls].CATEGORY == "Pixeliate"
    assert mod.PxRigWarp.INPUT_TYPES()["required"]["clip"][0] == ["idle", "move"]
    assert mod.PxRigWarp.RETURN_NAMES == tuple(DIRS8)
    assert mod.PxRigFit.IS_CHANGED() != mod.PxRigFit.IS_CHANGED()          # NaN : toujours rejoue


def test_noeuds_forme_en_tenseurs(tmp_path, monkeypatch):
    torch = pytest.importorskip("torch")
    monkeypatch.setenv("PIXELIATE_JOBS_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("PIXELIATE_PX3D_PY", sys.executable)
    monkeypatch.setenv("PIXELIATE_PX3D_STUB", str(_write(tmp_path / "stub_rig.py", STUB_RIG)))
    mod = _load_nodes()
    (body,) = mod.PxRigBody().body(QUAD)
    assert tuple(body.shape) == (7, 512, 512, 3)
    seven = torch.from_numpy(np.stack(_views7_rgb()).astype(np.float32) / 255.0)
    (fitted,) = mod.PxRigFit().fit(seven, QUAD)
    assert tuple(fitted.shape) == (8, 512, 512, 4)
    frames = mod.PxRigWarp().warp(fitted, QUAD, "move")
    assert len(frames) == 8 and all(tuple(t.shape) == (16, 128, 128, 4) for t in frames)
    with pytest.raises(RuntimeError, match="clip inconnu"):
        mod.PxRigWarp().warp(fitted, QUAD, "hop")
    mod.PxRigGeometry().geometry(seven, QUAD)                              # sans sortie : la forme passe


# ---------------------------------------------------------------- propagate_master on a rigged shape job
class _PropJob:
    def __init__(self):
        self.results = []

    def log(self, *a, **k):
        pass

    def progress(self, *a, **k):
        pass

    def result(self, **fields):
        self.results.append(fields)


def test_propagate_master_uses_the_rig_cache_of_a_shape_job(tmp_path, monkeypatch):
    """A px_creature_rig job (params.shape in job.json): the retouch is re-warped from the rig cache of its shape,
    clips idle + move, with the rest renders as the key (--key-renders)."""
    jobs = tmp_path / "jobs"
    monkeypatch.setenv("PIXELIATE_JOBS_DIR", str(jobs))
    shape = "quadruped_stocky_small"
    rig = px3d._rig_dir(shape)
    for slot in px3d.RIG_SLOTS:
        (rig / ("flow_" + slot)).mkdir(parents=True)
    job_dir = jobs / "creature_rig_prop"
    (job_dir / "krea_fit" / "S").mkdir(parents=True)
    (job_dir / "idle" / "sprites" / "S").mkdir(parents=True)
    (job_dir / "job.json").write_text(json.dumps({"engine": "px_creature_rig", "params": {"shape": shape}}),
                                      encoding="utf-8")
    key = np.zeros((512, 512, 4), np.uint8)
    key[128:384, 128:384] = (200, 60, 30, 255)
    Image.fromarray(key, "RGBA").save(job_dir / "krea_fit" / "S" / "f_00.png")
    sprite = np.zeros((128, 128, 4), np.uint8)
    sprite[32:96, 32:96] = (200, 60, 30, 255)
    Image.fromarray(sprite, "RGBA").save(job_dir / "idle" / "sprites" / "S" / "sprite_00.png")
    edited = sprite.copy()
    edited[60, 60, :3] = (255, 0, 255)
    import base64
    import io
    buf = io.BytesIO()
    Image.fromarray(edited, "RGBA").save(buf, "PNG")

    calls = []
    monkeypatch.setattr(gen_jobs, "research_tripo", lambda: tmp_path)
    monkeypatch.setattr(gen_jobs, "_idol", lambda job, args, folder: calls.append([str(a) for a in args]))
    job = _PropJob()
    rc = gen_jobs.job_propagate_master(job, {"job_dir": str(job_dir), "direction": "S",
                                             "edited_png_b64": base64.b64encode(buf.getvalue()).decode("ascii")})
    assert rc == 0
    assert [c["clip"] for c in job.results[0]["clips"]] == ["idle", "move"]
    warps = [c for c in calls if c[0].endswith("krea_warp.py")]
    assert len(warps) == 2
    for c, slot in zip(warps, ("idle", "move")):
        assert c[1] == str(rig / ("flow_" + slot) / "flow")
        assert c[c.index("--key-renders") + 1] == str(rig / "key_rest" / "renders")
    key_after = np.asarray(Image.open(job_dir / "krea_fit" / "S" / "f_00.png").convert("RGBA"))
    assert np.any(np.all(key_after[..., :3] == (255, 0, 255), axis=-1))
