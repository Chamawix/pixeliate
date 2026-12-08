"""Chaine 3D en noeuds, lot A (blob) : Corps (blob), Geometrie blob, Decouper / miroir, workflow px_blob_creature.

  1. decoupe / miroir : pixel pres (sheet5 et blob7), et egal a gen_jobs.mirror_missing (PIL)
  2. passerelle : dossiers in/ out/ run.log, script de test qui copie in -> out, erreur lisible si code != 0
  3. ComfyUI CPU sur le port 8189 (comme test_nodepack.py, arrete a la fin, jamais le 8188) :
     LoadImage -> PxBlobBody (script de test) -> PxSplitMirror -> 8 SaveImage px:out:views:<DIR>
     Aucun modele n'est charge (ni Krea, ni autre).
  4. workflow px_blob_creature.pxwf.json : titres px: connus, px:out conformes, import engines en lecture seule

Aucun GPU. Les sorties vont dans un dossier temporaire (PIXELIATE_JOBS_DIR), jamais dans le depot.
Si ComfyUI ne demarre pas en 120 s, le test 3 est ignore (pas d'echec), comme test_nodepack.py.

Variables d'environnement :
  PIXELIATE_COMFY_ROOT      racine de ComfyUI (sinon settings.json, puis detection ; sinon le test ComfyUI est sauté)
  PIXELIATE_TEST_COMFY_PORT port du ComfyUI de test (defaut 8189)
"""
from __future__ import annotations

import json
import os
import shutil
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
KREA_WF = JOBS_DIR / "workflows" / "krea2_q2.pxwf.json"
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

SHEET_DIRS = ["S", "SE", "E", "NE", "N"]


# ---------------------------------------------------------------- images de test
def _pattern8(seed: int) -> np.ndarray:
    """Un motif 8 x 8 RGB, different pour chaque graine (pas de symetrie par hasard)."""
    rng = np.random.default_rng(seed)
    return rng.integers(0, 256, size=(8, 8, 3), dtype=np.uint8)


def _sheet5() -> tuple:
    cells = [_pattern8(100 + i) for i in range(5)]
    return np.concatenate(cells, axis=1), cells        # 8 x 40 x 3


def _write_copy_stub(folder: Path) -> Path:
    """Le script de test : il copie les PNG de <in> vers <out>, comme le ferait un script qui ne change rien."""
    stub = folder / "stub_copy.py"
    stub.write_text(textwrap.dedent("""\
        import shutil
        import sys
        from pathlib import Path

        src, dst = Path(sys.argv[1]), Path(sys.argv[2])
        dst.mkdir(parents=True, exist_ok=True)
        files = sorted(src.glob("*.png"))
        for f in files:
            shutil.copy(f, dst / f.name)
        print("stub: %d image(s) copiee(s)" % len(files))
        """), encoding="utf-8")
    return stub


# ---------------------------------------------------------------- 1. decoupe / miroir (pixel pres)
@pytest.mark.research
def test_constantes_identiques_au_projet():
    """Les constantes copiees de gen_jobs et blob_pipeline restent les memes (blob_pipeline = arbre de recherche)."""
    import importlib
    sys.path.insert(0, str(px_paths.research_dir() / "experiments" / "idol_probe" / "tripo"))
    blob_pipeline = importlib.import_module("blob_pipeline")
    assert list(px3d.KREA_VIEWS) == list(blob_pipeline.KREA_VIEWS)
    assert px3d._cache_dir() == blob_pipeline.CACHE
    assert list(px3d.SHEET_DIRS) == list(gen_jobs.VIEW_DIRS)
    assert px3d.MIRROR == gen_jobs.MIRROR
    assert list(px3d.DIRS8) == list(gen_jobs.DIRS8)


def test_decoupe_feuille_pixel_exact():
    """W = miroir horizontal de E, SW = miroir de SE, NW = miroir de NE ; les cinq cases sont telles quelles."""
    sheet, cells = _sheet5()
    out = px3d.split_mirror(sheet[None], "sheet5")
    for i, d in enumerate(SHEET_DIRS):
        assert np.array_equal(out[d][0], cells[i]), d
    assert np.array_equal(out["W"][0], cells[2][:, ::-1])      # W = flip E
    assert np.array_equal(out["SW"][0], cells[1][:, ::-1])     # SW = flip SE
    assert np.array_equal(out["NW"][0], cells[3][:, ::-1])     # NW = flip NE
    assert list(out) == list(px3d.DIRS8)


def test_decoupe_meme_resultat_que_gen_jobs():
    """Le meme resultat que gen_jobs.mirror_missing (PIL) sur les memes cases."""
    sheet, cells = _sheet5()
    out = px3d.split_mirror(sheet[None], "sheet5")
    sprites = {d: [Image.fromarray(cells[i], "RGB")] for i, d in enumerate(SHEET_DIRS)}
    mirrored = gen_jobs.mirror_missing(sprites)
    for d in ("W", "SW", "NW"):
        assert np.array_equal(out[d][0], np.asarray(mirrored[d][0])), d


def test_decoupe_blob7_E_est_le_miroir_de_W():
    """Blob : 7 vues dans l'ordre KREA_VIEWS ; E = miroir horizontal de W (krea_fit --mirror E:W)."""
    views = [_pattern8(200 + i) for i in range(7)]
    out = px3d.split_mirror(np.stack(views), "blob7")
    order = {"S": 0, "SE": 1, "SW": 2, "W": 3, "N": 4, "NE": 5, "NW": 6}
    for d, idx in order.items():
        assert np.array_equal(out[d][0], views[idx]), d
    assert np.array_equal(out["E"][0], views[3][:, ::-1])
    assert out["E"].shape == (1, 8, 8, 3)


def test_decoupe_refuse_un_mauvais_nombre_de_cases():
    with pytest.raises(px3d.GatewayError, match="5 cases"):
        px3d.split_mirror(np.zeros((1, 8, 42, 3), np.uint8), "sheet5")
    with pytest.raises(px3d.GatewayError, match="7 vues"):
        px3d.split_mirror(np.zeros((3, 8, 8, 3), np.uint8), "blob7")


def test_noeud_decoupe_pixel_exact_en_tenseurs():
    """Le noeud ComfyUI (tenseurs float 0..1) rend les memes octets que la fonction."""
    torch = pytest.importorskip("torch")
    import importlib.util
    spec = importlib.util.spec_from_file_location("px_nodes_test", PACK_DIR / "nodes.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    sheet, cells = _sheet5()
    tensor = torch.from_numpy(sheet[None].astype(np.float32) / 255.0)
    result = mod.PxSplitMirror().split(tensor, "sheet5")
    assert len(result) == 8
    got = {d: np.rint(result[i].numpy() * 255.0).astype(np.uint8)[0] for i, d in enumerate(px3d.DIRS8)}
    assert np.array_equal(got["E"], cells[2])
    assert np.array_equal(got["W"], cells[2][:, ::-1])
    assert np.array_equal(got["SW"], cells[1][:, ::-1])
    assert np.array_equal(got["NW"], cells[3][:, ::-1])


# ---------------------------------------------------------------- 2. la passerelle
def test_passerelle_dossiers_et_relecture(tmp_path, monkeypatch):
    """in/ et out/ sous _px3d/<run_id>/, run.log, la sortie relue egale l'entree (script de test)."""
    monkeypatch.setenv("PIXELIATE_JOBS_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("PIXELIATE_PX3D_PY", sys.executable)
    monkeypatch.setenv("PIXELIATE_PX3D_STUB", str(_write_copy_stub(tmp_path)))
    batch = np.stack([_pattern8(300), _pattern8(301)])
    run, outs = px3d.run_node("Pixeliate · Essai", "essai", {"guide": batch})

    assert run.dir.parent == tmp_path / "jobs" / "_px3d"
    assert run.id.startswith("essai_")
    assert (run.in_dir / "guide_00.png").is_file()
    assert (run.in_dir / "guide_01.png").is_file()
    assert (run.out_dir / "guide_00.png").is_file()
    assert run.log.is_file()
    assert "stub: 2 image(s)" in run.log.read_text(encoding="utf-8")
    assert len(outs) == 2
    for got, want in zip(outs, batch):
        assert np.array_equal(got, want)


def test_passerelle_etapes_reelles_avec_un_script(tmp_path, monkeypatch):
    """Sans script de test : les etapes (call) ecrivent dans out/ ; la passerelle relit out/."""
    monkeypatch.setenv("PIXELIATE_JOBS_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("PIXELIATE_PX3D_PY", sys.executable)
    monkeypatch.delenv("PIXELIATE_PX3D_STUB", raising=False)
    maker = tmp_path / "make_one.py"
    maker.write_text(textwrap.dedent("""\
        import sys
        from pathlib import Path
        from PIL import Image
        Image.new("RGB", (8, 4), (10, 20, 30)).save(Path(sys.argv[1]) / "00_S.png")
        """), encoding="utf-8")

    def steps(run, py, node):
        px3d.call(run, node, "fabrication", [py, maker, run.out_dir], cwd=run.dir)

    run, outs = px3d.run_node("Pixeliate · Essai", "essai", None, steps=steps)
    assert len(outs) == 1 and outs[0].shape == (4, 8, 3)
    assert int(outs[0][0, 0, 0]) == 10


def test_code_de_sortie_non_nul_devient_une_erreur_lisible(tmp_path, monkeypatch):
    """Un script qui sort avec le code 3 : RuntimeError en francais, avec le code et la fin du journal."""
    monkeypatch.setenv("PIXELIATE_JOBS_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("PIXELIATE_PX3D_PY", sys.executable)
    fail = tmp_path / "fail.py"
    fail.write_text("import sys\nprint('ligne du script')\nsys.stderr.write('boom: rien ici\\n')\nsys.exit(3)\n",
                    encoding="utf-8")
    monkeypatch.setenv("PIXELIATE_PX3D_STUB", str(fail))
    with pytest.raises(RuntimeError) as exc:
        px3d.run_node("Pixeliate · Essai", "essai", {"guide": np.zeros((8, 8, 3), np.uint8)})
    msg = str(exc.value)
    assert isinstance(exc.value, px3d.GatewayError)
    assert "Pixeliate · Essai" in msg
    assert "a échoué (code 3)" in msg
    assert "boom" in msg and "ligne du script" in msg


def test_interpreteur_absent_devient_une_erreur_lisible(tmp_path, monkeypatch):
    """Depuis l'empaquetage (2026-12-08), le Python du runtime de l'app sert par defaut : pour voir l'erreur, tous
    les candidats doivent manquer (aucune variable, aucun reglage, aucun fichier du pack, pas de runtime)."""
    monkeypatch.setenv("PIXELIATE_JOBS_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("PIXELIATE_PX3D_PY", str(tmp_path / "rien" / "python.exe"))
    monkeypatch.setenv("PIXELIATE_PX3D_STUB", str(_write_copy_stub(tmp_path)))
    monkeypatch.setattr(px3d.px_paths, "pixeliate_root", lambda: tmp_path / "app-sans-runtime")
    monkeypatch.setattr(px3d.px_paths, "idol_python", lambda: None)
    monkeypatch.setattr(px3d, "_pack_paths", lambda: {})
    with pytest.raises(px3d.GatewayError, match="introuvable"):
        px3d.run_node("Pixeliate · Essai", "essai", {"guide": np.zeros((8, 8, 3), np.uint8)})


@pytest.mark.research
def test_corps_sur_le_cache_reel_sans_relancer_les_scripts(tmp_path, monkeypatch):
    """Si le cache blob est deja la (rendus de repos et flux), le corps ne lance rien : il lit et prepare 7 vues.

    Lecture seule : rien n'est ecrit dans le cache, les sorties vont dans le dossier temporaire.
    """
    cache = px3d._cache_dir()
    needed = [cache / "dome" / "painted.npz", cache / "key_rest" / "renders" / "S" / "f_00.png"]
    needed += [cache / "key_rest" / "renders" / v / "f_00.png" for v in px3d.KREA_VIEWS]
    needed += [cache / ("flow_%s" % c) / "flow" / "SW" / "f_15.npy" for c in ("idle", "hop")]
    if not all(p.is_file() for p in needed):
        pytest.skip("cache blob absent : rien a relire")
    monkeypatch.setenv("PIXELIATE_JOBS_DIR", str(tmp_path / "jobs"))
    # the cache normally lives under the jobs folder: keep reading the real one while the outputs go to tmp
    monkeypatch.setattr(px3d, "_cache_dir", lambda: cache)
    monkeypatch.setenv("PIXELIATE_PX3D_PY", sys.executable)
    monkeypatch.delenv("PIXELIATE_PX3D_STUB", raising=False)

    def boom(*args, **kwargs):
        raise AssertionError("un script a ete lance alors que le cache existe")

    monkeypatch.setattr(px3d.subprocess, "run", boom)
    run, outs = px3d.run_node("Pixeliate · Corps (blob)", "blob_corps", None, steps=px3d.blob_body_steps)
    assert len(outs) == 7
    assert all(o.shape == (512, 512, 3) for o in outs)
    # la figure est au centre : pas de fond uniquement blanc
    assert (outs[0] < 240).any()
    # et la geometrie ne lance rien non plus
    run2, outs2 = px3d.run_node("Pixeliate · Géométrie blob", "blob_geometrie", None,
                                steps=px3d.blob_flow_steps, need_out=False)
    assert outs2 == []


# ---------------------------------------------------------------- 3. ComfyUI CPU sur 8189 (comme test_nodepack)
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
    base = Path(tempfile.mkdtemp(prefix="pixeliate_px3d_"))
    for sub in ("input", "output", "temp", "user", "models", "custom_nodes"):
        (base / sub).mkdir(parents=True, exist_ok=True)
    sheet, _cells = _sheet5()
    Image.fromarray(sheet, "RGB").save(base / "input" / "sheet.png")
    stub = _write_copy_stub(base)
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

    # le script de test et l'interpreteur : le ComfyUI de test les voit par l'environnement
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
        shutil.rmtree(base, ignore_errors=True)


class _Job:
    """Le job du runner, pour run_live : on garde les journaux."""

    job_id = "test-px3d"

    def __init__(self):
        self.logs = []

    def log(self, message, stream=None):
        self.logs.append(str(message))

    def partial(self, index, total, label, png_b64):
        pass

    def ask(self, *args, **kwargs):
        pass

    def ask_timeout(self, *args, **kwargs):
        pass


def g_corps_decoupe():
    """LoadImage (feuille 40 x 8) -> PxBlobBody (script de test) -> PxSplitMirror -> 8 sorties px:out:views:<DIR>."""
    wf = {
        "1": {"class_type": "LoadImage", "inputs": {"image": "sheet.png"}},
        "2": {"class_type": "PxBlobBody", "inputs": {"guide": ["1", 0]}},
        "3": {"class_type": "PxSplitMirror", "inputs": {"images": ["2", 0], "layout": "sheet5"}},
    }
    for k, d in enumerate(px3d.DIRS8):
        wf[str(10 + k)] = {"class_type": "SaveImage",
                           "inputs": {"images": ["3", k], "filename_prefix": "px_test_%s" % d},
                           "_meta": {"title": "px:out:views:%s" % d}}
    return wf


def test_graphe_sans_modele_corps_puis_decoupe(comfy):
    """Les 8 directions reviennent, chacune une image, avec le bon titre (collecteur de run_archetype)."""
    job = _Job()
    wf = g_corps_decoupe()
    try:
        outputs = comfy_live.run_live(wf, job=job, night=False, timeout=180)
    except Exception as exc:  # noqa: BLE001 - on joint le journal de ComfyUI pour voir la vraie cause
        log_text = (comfy["base"] / "comfy.log").read_text(encoding="utf-8", errors="replace")
        raise AssertionError("%s\n--- journal ComfyUI (fin) ---\n%s" % (exc, log_text[-2500:])) from exc
    clips = engines.collect_clips(wf, outputs, default_clip="views")
    assert set(clips) == {"views"}, clips.keys()
    dirs = clips["views"]
    assert set(dirs) == set(px3d.DIRS8), sorted(dirs)
    for d in px3d.DIRS8:
        assert len(dirs[d]) == 1, (d, len(dirs[d]))

    sheet, cells = _sheet5()

    def arr(img):
        return np.asarray(img.convert("RGB")) if hasattr(img, "convert") else np.asarray(img)

    assert np.array_equal(arr(dirs["S"][0]), cells[0])
    assert np.array_equal(arr(dirs["E"][0]), cells[2])
    assert np.array_equal(arr(dirs["W"][0]), cells[2][:, ::-1])
    assert np.array_equal(arr(dirs["SW"][0]), cells[1][:, ::-1])
    assert np.array_equal(arr(dirs["NW"][0]), cells[3][:, ::-1])


# ---------------------------------------------------------------- 4. le fichier de workflow
KNOWN_PX_TITLES = {"px:prompt", "px:negative", "px:seed", "px:size", "px:guide", "px:image", "px:frames",
                   "px:out", "px:output", "px:preview"}
KNOWN_CLASSES = {"PxSeed", "PxBlobBody", "PxBlobGeometry", "PxSplitMirror", "PxBlobFit", "PxBlobWarp", "PxText", "PxPreview",
                 "KSampler", "VAEDecode", "VAEEncode", "ImageBatch", "ImageFromBatch", "SaveImage",
                 "UnetLoaderGGUF", "CLIPLoader", "VAELoader", "LoraLoaderModelOnly",
                 "EmptySD3LatentImage", "Krea2EditModelPatch", "Krea2EditGroundedEncode", "StringConcatenate"}
KREA_CLASSES = {"UnetLoaderGGUF", "CLIPLoader", "VAELoader", "LoraLoaderModelOnly", "VAEEncode",
                "Krea2EditModelPatch", "Krea2EditGroundedEncode", "KSampler", "VAEDecode",
                "EmptySD3LatentImage"}


def _package() -> dict:
    return json.loads(WF_PATH.read_text(encoding="utf-8"))


def _nodes() -> dict:
    return _package()["workflow"]


def test_paquet_et_metadonnees():
    data = _package()
    meta = data["pixeliate"]
    assert meta["standard"] == 2
    assert meta["archetype"] == "creature"
    assert "comfyui-pixeliate" in [c["name"] if isinstance(c, dict) else c for c in meta["custom_nodes"]]
    assert {m["file"] for m in meta["models"]} >= {"krea2_turbo-Q2_K.gguf", "krea2_identity_edit_v1_2.safetensors"}
    for lang in ("en", "fr", "es"):
        assert meta["name"].get(lang) and meta["notes"].get(lang)


def test_titres_px_connus_et_sorties_conformes():
    """Chaque titre qui commence par px: est connu ; chaque px:out:<clip>:<DIR> se lit comme le collecteur le lit.
    Lot B : les sorties sont idle et hop (8 directions chacun) ; les apercus de cles sont des PxPreview, sans titre."""
    nodes = _nodes()
    titles = [(nid, n["_meta"]["title"]) for nid, n in nodes.items() if isinstance(n.get("_meta"), dict)
              and n["_meta"].get("title")]
    for nid, title in titles:
        low = title.replace(" ", "").lower()
        if not low.startswith("px"):
            continue
        assert low in KNOWN_PX_TITLES or low.startswith("px:out:") or low.startswith("px:param:"), (nid, title)
    outs = [(nid, t) for nid, t in titles if t.replace(" ", "").lower().startswith("px:out")]
    assert len(outs) == 16, outs
    dirs = {"idle": [], "hop": []}
    for nid, title in outs:
        parsed = engines.parse_out_title(title)
        assert parsed is not None, (nid, title)
        clip, direction = parsed
        assert clip in dirs, (nid, title)
        dirs[clip].append(direction)
        assert nodes[nid]["class_type"] == "SaveImage", (nid, title)
    for clip in ("idle", "hop"):
        assert sorted(dirs[clip]) == sorted(px3d.DIRS8), (clip, dirs[clip])
    assert not [t for _nid, t in titles if t.replace(" ", "").lower().startswith("px:out:key")]


def test_classes_connues_et_liens_valides():
    nodes = _nodes()
    for nid, node in nodes.items():
        assert node["class_type"] in KNOWN_CLASSES, (nid, node["class_type"])
        for key, value in (node.get("inputs") or {}).items():
            if isinstance(value, list) and len(value) == 2 and isinstance(value[0], str):
                assert value[0] in nodes, (nid, key, value)
                assert isinstance(value[1], int) and value[1] >= 0, (nid, key, value)
                src = nodes[value[0]]["class_type"]
                if src in ("PxSplitMirror", "PxBlobWarp"):
                    assert value[1] < 8, (nid, key, value)
                elif src in ("PxBlobBody", "PxBlobGeometry", "PxBlobFit", "PxText"):
                    assert value[1] == 0, (nid, key, value)


def test_pixeliate_cablage_des_sept_vues():
    """Une sous-chaine Krea2 par vue, une image de lot par vue, un apercu par vue, une seule graine px:seed."""
    nodes = _nodes()
    batches = sorted(n["inputs"]["batch_index"] for n in nodes.values() if n["class_type"] == "ImageFromBatch")
    assert batches == list(range(7))
    previews = [n for n in nodes.values() if n["class_type"] == "PxPreview"]
    painted = [p for p in previews if p["inputs"]["label"].startswith("vue ")]
    labels = sorted(p["inputs"]["label"] for p in painted)
    assert labels == sorted("vue %s" % v for v in px3d.KREA_VIEWS)
    for p in painted:
        src = nodes[p["inputs"]["images"][0]]
        assert src["class_type"] == "VAEDecode"
    # lot B : les huit apercus de cles (sorties de Decouper / miroir, plus des sorties px:out)
    keys = [p for p in previews if p["inputs"]["label"].startswith("clé ")]
    assert len(keys) == 8, len(keys)
    for p in keys:
        assert nodes[p["inputs"]["images"][0]]["class_type"] == "PxSplitMirror"
    seeds = [nid for nid, n in nodes.items() if isinstance(n.get("_meta"), dict)
             and n["_meta"].get("title") == "px:seed"]
    assert len(seeds) == 1
    assert nodes[seeds[0]]["class_type"] == "PxSeed"
    split = [n for n in nodes.values() if n["class_type"] == "PxSplitMirror"]
    assert len(split) == 1 and split[0]["inputs"]["layout"] == "blob7"
    assert split[0]["inputs"]["images"] is not None


def test_nodes_krea_inchanges_par_rapport_a_krea2_q2():
    """Memes classes et memes champs que le moteur Krea2 fourni (seul le cablage change)."""
    shipped = json.loads(KREA_WF.read_text(encoding="utf-8"))["workflow"]
    fields = {}
    for node in shipped.values():
        fields.setdefault(node["class_type"], set()).update((node.get("inputs") or {}).keys())
    for node in _nodes().values():
        cls = node["class_type"]
        if cls in KREA_CLASSES:
            assert cls in fields, cls
            assert set(node["inputs"]) <= fields[cls] | {"model", "vae"}, (cls, set(node["inputs"]) - fields[cls])


def test_detect_et_import_en_lecture_seule(tmp_path):
    """engines.detect_workflow et import_workflow (dry_run) : pas d'erreur, archetype creature, roles complets."""
    text = WF_PATH.read_text(encoding="utf-8")
    wf = _nodes()
    detected, warnings = engines.detect_workflow(wf)
    assert detected["output_node"] in {nid for nid, n in wf.items() if n["class_type"] == "SaveImage"}
    engines_dir = engines.engines_dir()
    before = sorted(p.name for p in engines_dir.glob("*.json")) if engines_dir.is_dir() else []
    engine, slot, roles, missing, warn = engines.import_workflow(text, dry_run=True)
    after = sorted(p.name for p in engines_dir.glob("*.json")) if engines_dir.is_dir() else []
    assert before == after, "dry_run ne doit rien ecrire"
    assert engine["archetype"] == "creature"
    assert missing == []
    assert wf[roles["prompt"]]["class_type"] == "PxText"
    assert wf[roles["negative"]]["class_type"] == "PxText"
    assert wf[roles["size"]]["class_type"] == "EmptySD3LatentImage"
    assert wf[roles["seed"]]["class_type"] == "PxSeed"
    assert wf[roles["output"]]["class_type"] == "SaveImage"
    # px:frames : un noeud sans entree de nombre d'images (sinon le « length » des ImageFromBatch serait pris)
    assert wf[roles["frames"]]["class_type"] == "PxBlobGeometry"
    assert not any(k in wf[roles["frames"]]["inputs"] for k in ("length", "frames", "num_frames", "video_length"))
    assert engine["params"] == []


def test_the_style_words_are_not_in_the_px_prompt_node():
    """The app overwrites px:prompt with the user's words: the style must live in other nodes (standard, rule 3)."""
    import json
    pkg = json.loads((Path(__file__).resolve().parent.parent / "src-tauri" / "jobs" / "workflows" / "px_blob_creature.pxwf.json")
                     .read_text(encoding="utf-8"))
    wf = pkg["workflow"]
    prompt = next(n for n in wf.values() if (n.get("_meta") or {}).get("title") == "px:prompt")
    assert "16-bit" not in prompt["inputs"]["text"] and "Repaint" not in prompt["inputs"]["text"]
    encoders = [n for n in wf.values() if n["class_type"] == "Krea2EditGroundedEncode" and n["inputs"].get("prompt")
                and wf[n["inputs"]["prompt"][0]]["class_type"] == "StringConcatenate" and n["inputs"]["prompt"] == ["904", 0]]
    back = [n for n in wf.values() if n["class_type"] == "Krea2EditGroundedEncode" and n["inputs"].get("prompt") == ["907", 0]]
    assert len(encoders) == 4 and len(back) == 3                 # every painted view gets the composed prompt
    assert wf["907"]["inputs"]["string_a"] == ["904", 0]         # the back views add a "no grey" sentence to it
    assert "no grey" in wf[wf["907"]["inputs"]["string_b"][0]]["inputs"]["text"]
    full = []
    node = wf["904"]
    full.append(wf[node["inputs"]["string_b"][0]]["inputs"]["text"])
    assert "Crisp 16-bit pixel art" in full[0]
    head = wf[wf["903"]["inputs"]["string_a"][0]]["inputs"]["text"]
    assert head.startswith("Repaint this grey clay figure")
