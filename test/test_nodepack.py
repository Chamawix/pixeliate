"""Le pack comfyui-pixeliate (PxPreview, PxAsk) et le runner ComfyUI en direct.

Ces tests demarrent LEUR PROPRE ComfyUI (CPU, port 8189) dans un dossier de
fortune (--base-directory) : aucun modele n'est charge, seulement LoadImage,
ImageScale, PxPreview, PxAsk et SaveImage. Si ComfyUI ne demarre pas en 120 s,
les tests sont ignores (pas d'echec).

Variables d'environnement :
  PIXELIATE_COMFY_ROOT     racine de ComfyUI (sinon settings.json, puis detection ; sinon test sauté)
  PIXELIATE_TEST_COMFY_PORT port du ComfyUI de test (defaut 8189)
"""
from __future__ import annotations

import base64
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]          # pixeliate/
JOBS_DIR = ROOT / "src-tauri" / "jobs"
RUN = JOBS_DIR / "run_job.py"
if str(JOBS_DIR) not in sys.path:
    sys.path.insert(0, str(JOBS_DIR))

import comfy_live  # noqa: E402
import comfy_locate  # noqa: E402

# le ComfyUI a lancer pour les tests : celui que comfy_locate trouve (PIXELIATE_COMFY_ROOT, settings.json, detection)
_FOUND = comfy_locate.comfy_paths()
COMFY_ROOT = Path(_FOUND["root"]) if _FOUND else None
COMFY_PY = Path(_FOUND["python"]) if (_FOUND and _FOUND.get("python")) else None
PORT = int(os.environ.get("PIXELIATE_TEST_COMFY_PORT", "8189"))
URL = "http://127.0.0.1:%d" % PORT
START_TIMEOUT = 120.0


# ---------------------------------------------------------------- le ComfyUI de test
def _test_png(path: Path) -> None:
    from PIL import Image
    img = Image.new("RGB", (64, 64), (240, 240, 240))
    for x in range(64):
        for y in range(64):
            if (x // 8 + y // 8) % 2:
                img.putpixel((x, y), (60, 90, 160))
    img.save(path, format="PNG")


@pytest.fixture(scope="module")
def comfy():
    if COMFY_PY is None or not COMFY_PY.is_file():
        pytest.skip("ComfyUI introuvable (PIXELIATE_COMFY_ROOT ou Mes créations) : test ComfyUI sauté")
    base = Path(tempfile.mkdtemp(prefix="pixeliate_comfy_"))
    for sub in ("input", "output", "temp", "user", "models", "custom_nodes"):
        (base / sub).mkdir(parents=True, exist_ok=True)
    _test_png(base / "input" / "test.png")

    # le pack, en jonction, dans custom_nodes (comme le fait le runner)
    old_nodes = os.environ.get("PIXELIATE_COMFY_NODES_DIR")
    os.environ["PIXELIATE_COMFY_NODES_DIR"] = str(base / "custom_nodes")
    try:
        info = comfy_live.ensure_node_pack()
    finally:
        if old_nodes is None:
            os.environ.pop("PIXELIATE_COMFY_NODES_DIR", None)
        else:
            os.environ["PIXELIATE_COMFY_NODES_DIR"] = old_nodes
    assert info["ok"], info
    assert (base / "custom_nodes" / "comfyui-pixeliate" / "nodes.py").is_file(), info

    old_url = os.environ.get("PIXELIATE_COMFY_URL")
    os.environ["PIXELIATE_COMFY_URL"] = URL

    log = open(base / "comfy.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [str(COMFY_PY), "-s", "ComfyUI/main.py", "--cpu", "--port", str(PORT),
         "--listen", "127.0.0.1", "--disable-auto-launch", "--base-directory", str(base),
         # une base a nous : ComfyUI ne doit pas migrer celle de l'install (elle la renommerait)
         "--database-url", "sqlite:///%s" % (base / "user" / "comfyui.db").as_posix()],
        cwd=str(COMFY_ROOT), stdout=log, stderr=log,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        deadline = time.time() + START_TIMEOUT
        up = False
        while time.time() < deadline:
            try:
                with urllib_open(URL + "/system_stats", 2.0):
                    up = True
                    break
            except Exception:  # noqa: BLE001
                if proc.poll() is not None:
                    break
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
        if old_url is None:
            os.environ.pop("PIXELIATE_COMFY_URL", None)
        else:
            os.environ["PIXELIATE_COMFY_URL"] = old_url
        shutil.rmtree(base, ignore_errors=True)


def urllib_open(url: str, timeout: float):
    import urllib.request
    return urllib.request.urlopen(url, timeout=timeout)


# ---------------------------------------------------------------- un job qui ecoute
class FakeJob:
    """Le job du runner : on garde les evenements pour les verifier."""

    def __init__(self):
        self.job_id = "test-job"
        self.partials = []
        self.asks = []
        self.timeouts = []
        self.logs = []
        self.asked = threading.Event()

    def log(self, message, stream=None):
        self.logs.append(str(message))

    def partial(self, index, total, label, png_b64):
        self.partials.append({"index": index, "total": total, "label": label, "png_b64": png_b64})

    def ask(self, ask_id, mode, question, options, default, timeout_s, images_b64):
        self.asks.append({"ask_id": ask_id, "mode": mode, "question": question,
                          "options": list(options or []), "default": default,
                          "timeout_s": timeout_s, "images_b64": list(images_b64 or [])})
        self.asked.set()

    def ask_timeout(self, ask_id, answer):
        self.timeouts.append({"ask_id": ask_id, "answer": answer})


def wait_asks(job: FakeJob, count: int, timeout: float = 60.0) -> bool:
    """Attend qu'on ait recu `count` questions."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if len(job.asks) >= count:
            return True
        time.sleep(0.1)
    return False


def run_graph(wf: dict, job: FakeJob, night: bool = False, timeout: float = 180.0):
    """Lance le graph dans un thread (le graph peut poser une question)."""
    box = {}

    def target():
        try:
            box["outputs"] = comfy_live.run_live(wf, job=job, night=night, timeout=timeout)
        except Exception as exc:  # noqa: BLE001
            box["error"] = exc

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    return thread, box


def answer_job(ask_id: str, answer: str, tmp_path) -> dict:
    """Le job CPU 'comfy_answer' : repond a une question PxAsk."""
    params = tmp_path / "answer.json"
    params.write_text(json.dumps({"ask_id": ask_id, "answer": answer}), encoding="utf-8")
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    out = subprocess.run([sys.executable, str(RUN), "comfy_answer", str(params)],
                         capture_output=True, text=True, encoding="utf-8", env=env, timeout=60)
    lines = [json.loads(l) for l in out.stdout.splitlines() if l.strip().startswith("{")]
    results = [l for l in lines if l.get("type") == "result"]
    assert results, out.stdout + out.stderr
    return results[-1]


def history(prompt_id: str) -> dict:
    import urllib.request
    with urllib.request.urlopen(URL + "/history/" + prompt_id, timeout=30) as r:
        return json.load(r)


def history_all() -> dict:
    import urllib.request
    with urllib.request.urlopen(URL + "/history", timeout=30) as r:
        return json.load(r)


def saved_names(outputs: dict) -> list:
    names = []
    for node_out in (outputs or {}).values():
        for entry in (node_out or {}).get("images") or []:
            names.append(entry.get("filename", ""))
    return names


# ---------------------------------------------------------------- les graphs de test
def g_preview():
    return {
        "1": {"class_type": "LoadImage", "inputs": {"image": "test.png"}},
        "2": {"class_type": "PxPreview", "inputs": {"images": ["1", 0], "label": "apercu de test"},
              "_meta": {"title": "px:preview:test"}},
        "3": {"class_type": "SaveImage", "inputs": {"images": ["2", 0], "filename_prefix": "px_preview"}},
    }


def g_ask(mode="confirm", question="Cette image est-elle bonne ?", options="",
          default="yes", timeout_s=30, extra=None):
    graph = {
        "1": {"class_type": "LoadImage", "inputs": {"image": "test.png"}},
        "2": {"class_type": "PxAsk", "inputs": {"mode": mode, "question": question,
                                                 "options": options, "default": default,
                                                 "timeout_s": timeout_s, "images": ["1", 0]}},
        "3": {"class_type": "SaveImage", "inputs": {"images": ["2", 0], "filename_prefix": "px_ask"}},
    }
    if extra:
        graph.update(extra)
    return graph


def g_text(default="defaut"):
    """La reponse est cablee sur le nom du fichier sauvegarde : on la relit apres coup."""
    return {
        "1": {"class_type": "LoadImage", "inputs": {"image": "test.png"}},
        "2": {"class_type": "PxAsk", "inputs": {"mode": "text", "question": "Quel cheval ?",
                                                 "options": "", "default": default,
                                                 "timeout_s": 30, "images": ["1", 0]}},
        "3": {"class_type": "SaveImage", "inputs": {"images": ["2", 0], "filename_prefix": ["2", 1]}},
    }


# ---------------------------------------------------------------- le pack est charge
def test_le_pack_est_charge(comfy):
    """GET /pixeliate/ping -> le pack a bien ete lu par ComfyUI."""
    import urllib.request
    with urllib.request.urlopen(URL + "/pixeliate/ping", timeout=10) as r:
        assert r.status == 200
        data = json.load(r)
    assert data == {"pack": "comfyui-pixeliate", "version": 1}, data


# ---------------------------------------------------------------- PxPreview
def test_apercu_part_en_partial(comfy):
    """LoadImage -> PxPreview -> SaveImage : un partial avec un PNG decodable."""
    job = FakeJob()
    thread, box = run_graph(g_preview(), job)
    thread.join(timeout=120)
    assert not thread.is_alive(), "le graph n'a pas fini"
    assert "error" not in box, box.get("error")
    assert len(job.partials) == 1, job.partials
    partial = job.partials[0]
    assert partial["total"] is None, partial
    assert partial["label"] == "apercu de test", partial
    raw = base64.b64decode(partial["png_b64"])
    from PIL import Image
    img = Image.open(io.BytesIO(raw))
    assert img.format == "PNG", img.format
    assert max(img.size) <= 256, img.size
    assert saved_names(box["outputs"]), box["outputs"]


# ---------------------------------------------------------------- PxAsk
def test_question_confirm_repondue_yes(comfy, tmp_path):
    """LoadImage -> PxAsk(confirm) -> SaveImage : la question part, le job comfy_answer repond."""
    job = FakeJob()
    thread, box = run_graph(g_ask(), job)
    assert wait_asks(job, 1), "la question n'est jamais posee"
    ask = job.asks[0]
    assert ask["mode"] == "confirm", ask
    assert ask["question"] == "Cette image est-elle bonne ?", ask
    assert ask["default"] == "yes", ask
    assert ask["timeout_s"] == 30, ask
    assert len(ask["images_b64"]) == 1, ask
    from PIL import Image
    img = Image.open(io.BytesIO(base64.b64decode(ask["images_b64"][0])))
    assert img.format == "PNG"

    res = answer_job(ask["ask_id"], "yes", tmp_path)
    assert res["status"] == "ok", res
    assert res["ok"] is True, res

    thread.join(timeout=120)
    assert not thread.is_alive(), "le graph n'a pas fini"
    assert "error" not in box, box.get("error")
    assert saved_names(box["outputs"]), box["outputs"]


def test_question_refaire_relance_avec_la_graine_suivante(comfy, tmp_path):
    """'redo' : le graph est relance avec la graine +1 (et le chat le voit dans le log)."""
    job = FakeJob()
    graph = g_ask(extra={"9": {"class_type": "RandomNoise",
                               "inputs": {"noise_seed": 1234}}})
    thread, box = run_graph(graph, job)
    assert wait_asks(job, 1), "la question n'est jamais posee (%s)" % box.get("error")
    first = job.asks[0]
    answer_job(first["ask_id"], "redo", tmp_path)

    assert wait_asks(job, 2), "le graph n'a pas repose la question"
    assert len(job.asks) == 2, job.asks
    second = job.asks[1]
    assert second["ask_id"] != first["ask_id"], job.asks
    assert any("redo" in line for line in job.logs), job.logs

    answer_job(second["ask_id"], "yes", tmp_path)
    thread.join(timeout=120)
    assert not thread.is_alive(), "le graph n'a pas fini"
    assert "error" not in box, box.get("error")

    # les deux graphes sont dans l'historique : la graine a change
    prompts = []
    for pid, entry in history_all().items():
        posted = entry.get("prompt")
        graph_posted = posted[2] if isinstance(posted, list) else posted
        if isinstance(graph_posted, dict) and "9" in graph_posted:
            prompts.append(graph_posted["9"]["inputs"]["noise_seed"])
    assert len(prompts) == 2, prompts
    assert sorted(prompts) == [1234, 1235], prompts


def test_question_texte(comfy, tmp_path):
    """Mode texte : la reponse typed part dans le nom du fichier sauvegarde."""
    job = FakeJob()
    thread, box = run_graph(g_text(), job)
    assert wait_asks(job, 1), "la question n'est jamais posee"
    ask = job.asks[0]
    assert ask["mode"] == "text", ask
    answer_job(ask["ask_id"], "un chevalier", tmp_path)
    thread.join(timeout=120)
    assert not thread.is_alive(), "le graph n'a pas fini"
    assert "error" not in box, box.get("error")
    names = saved_names(box["outputs"])
    assert names, box["outputs"]
    assert any("chevalier" in n for n in names), names


def test_question_de_nuit_prend_le_defaut(comfy):
    """Run de nuit : au bout de 5 s maximum, la reponse par defaut est prise."""
    job = FakeJob()
    thread, box = run_graph(g_ask(timeout_s=60, default="oui"), job, night=True)
    assert wait_asks(job, 1), "la question n'est jamais posee"
    t0 = time.time()
    deadline = t0 + 20
    while time.time() < deadline and not job.timeouts:
        time.sleep(0.2)
    assert job.timeouts, "le delai n'a pas expire"
    assert time.time() - t0 < 15, "la reponse par defaut a mis trop de temps"
    assert job.timeouts[0]["answer"] == "oui", job.timeouts
    thread.join(timeout=60)
    assert not thread.is_alive(), "le graph n'a pas fini"
    assert "error" not in box, box.get("error")


def test_sans_pixeliate_la_reponse_par_defaut_part_immediate(comfy):
    """Lance sans le marqueur pixeliate : le noeud repond tout de suite (defaut)."""
    import urllib.request
    payload = {"prompt": g_text(default="pardefaut"), "client_id": "test-sans-pixeliate"}
    req = urllib.request.Request(URL + "/prompt", data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        prompt_id = json.load(r)["prompt_id"]
    deadline = time.time() + 60
    entry = None
    while time.time() < deadline:
        entry = (history(prompt_id) or {}).get(prompt_id)
        if entry:
            break
        time.sleep(0.5)
    assert entry, "le graph n'a pas abouti"
    assert (entry.get("status") or {}).get("status_str") != "error", entry.get("status")
    names = saved_names(entry.get("outputs"))
    assert names, entry.get("outputs")
    assert any("pardefaut" in n for n in names), names


def test_reponse_inconnue_refusee(comfy, tmp_path):
    """Un ask_id inconnu : le job comfy_answer le dit (404 de ComfyUI)."""
    res = answer_job("ask-id-qui-nexiste-pas", "yes", tmp_path)
    assert res["status"] == "error", res
    assert "question inconnue" in res["message"], res["message"]


# ---------------------------------------------------------------- la jonction (unitaire)
def test_la_jonction_du_pack(tmp_path):
    """make_junction : un dossier lie vers le pack (sans droits admin)."""
    source = tmp_path / "pack"
    source.mkdir()
    (source / "nodes.py").write_text("# pack\n", encoding="utf-8")
    target = tmp_path / "custom_nodes" / "comfyui-pixeliate"
    comfy_live.make_junction(source, target)
    assert target.is_dir(), "la jonction n'existe pas"
    assert (target / "nodes.py").is_file(), "le contenu du pack n'est pas visible"
    # la source n'a pas bouge
    assert (source / "nodes.py").is_file()


def test_ensure_node_pack_une_seule_fois(tmp_path, monkeypatch):
    """ensure_node_pack : la jonction est creee une fois, puis on ne touche plus a rien."""
    nodes = tmp_path / "custom_nodes"
    monkeypatch.setenv("PIXELIATE_COMFY_NODES_DIR", str(nodes))
    info = comfy_live.ensure_node_pack()
    assert info["ok"] and info["created"], info
    assert (nodes / "comfyui-pixeliate" / "__init__.py").is_file()
    again = comfy_live.ensure_node_pack()
    assert again["ok"] and not again["created"], again
