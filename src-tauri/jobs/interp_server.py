"""Serveur llama-server CPU (Gemma 4 E2B + LoRA) pour l'interpreteur fine-tune.

Le serveur est lance DETACHE : il reste up pour les requetes suivantes, son PID
est ecrit dans %TEMP%/pixeliate_interp_server.pid. CPU strict (-ngl 0), aucun
GPU, aucun autre processus touche (on ne tue que le PID que nous ecrivons).
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

def _user_interp_dir() -> Path:
    env = (os.environ.get("PIXELIATE_INTERP_DIR") or "").strip()
    if env:
        return Path(env)
    appdata = (os.environ.get("APPDATA") or "").strip()
    return (Path(appdata) / "Pixeliate" if appdata else Path.home() / ".pixeliate") / "interp"


def _pick(env_name: str, *candidates: Path) -> Path:
    """The path from the environment, else the first candidate that exists, else the first candidate."""
    env = (os.environ.get(env_name) or "").strip()
    if env:
        return Path(env)
    for cand in candidates:
        if cand.exists():
            return cand
    return candidates[0]


# Nothing here is required: without these files the interpreter falls back to the rules. Put them in
# <user dir>/interp/ or point to them with PIXELIATE_LLAMA_SERVER / PIXELIATE_INTERP_BASE_DIR / PIXELIATE_INTERP_LORA.
# The E:\ paths are only candidates (the author's machine), never a default.
_EXE = "llama-server.exe" if os.name == "nt" else "llama-server"
SERVER_EXE = _pick("PIXELIATE_LLAMA_SERVER", _user_interp_dir() / _EXE, Path(r"E:\tools\llama.cpp-b12707\llama-server.exe"))
SNAPSHOT_DIR = _pick("PIXELIATE_INTERP_BASE_DIR", _user_interp_dir() / "base",
                     Path(r"E:\hf_cache\hub\models--unsloth--gemma-4-E2B-it-GGUF\snapshots"))
BASE_GGUF_NAME = "gemma-4-E2B-it-UD-Q4_K_XL.gguf"
LORA_GGUF = _pick("PIXELIATE_INTERP_LORA", _user_interp_dir() / "lora_f16.gguf",
                  Path(r"E:\PixelAI-storage\models\interp\ft_gemma4e2b_v1\lora_f16.gguf"))

HOST = "127.0.0.1"
PORT = 8192
THREADS = 6
CTX = 1024
GPU_LAYERS = 0
HEALTH_TIMEOUT = 90.0

# Prompt exact de l'entrainement (cf. prompt_format.json du LoRA).
PROMPT = ("<|turn>user\nDemande de sprite pour un jeu. Reponds au format type|espece|element.\n"
          "Demande : %s<turn|>\n<|turn>model\n")

PID_FILE = Path(tempfile.gettempdir()) / "pixeliate_interp_server.pid"
LOG_FILE = Path(tempfile.gettempdir()) / "pixeliate_interp_server.log"


def base_model():
    """Chemin du GGUF de base, ou None s'il est absent."""
    if not SNAPSHOT_DIR.is_dir():
        return None
    if (SNAPSHOT_DIR / BASE_GGUF_NAME).is_file():
        return SNAPSHOT_DIR / BASE_GGUF_NAME
    for snap in sorted(p for p in SNAPSHOT_DIR.iterdir() if p.is_dir()):
        candidate = snap / BASE_GGUF_NAME
        if candidate.is_file():
            return candidate
    return None


def models_available():
    return base_model() is not None and SERVER_EXE.is_file() and LORA_GGUF.is_file()


def missing_models():
    missing = []
    if base_model() is None:
        missing.append(str(SNAPSHOT_DIR / "*" / BASE_GGUF_NAME))
    if not SERVER_EXE.is_file():
        missing.append(str(SERVER_EXE))
    if not LORA_GGUF.is_file():
        missing.append(str(LORA_GGUF))
    return missing


def health(timeout=2.0):
    try:
        with urllib.request.urlopen("http://%s:%d/health" % (HOST, PORT), timeout=timeout) as f:
            return f.status == 200
    except Exception:
        return False


def read_pid():
    try:
        raw = PID_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _mark_stopped():
    """Le fichier PID n'est pas supprime (regle 'no file deletion') : on le neutralise."""
    try:
        PID_FILE.write_text("stopped", encoding="utf-8")
    except OSError:
        pass


def start_server():
    """Lance le serveur en detached ; renvoie le PID. Leve si un fichier manque."""
    model = base_model()
    if model is None:
        raise RuntimeError("modele de base introuvable : %s" % (SNAPSHOT_DIR / "*" / BASE_GGUF_NAME))
    if not SERVER_EXE.is_file():
        raise RuntimeError("llama-server introuvable : %s" % SERVER_EXE)
    if not LORA_GGUF.is_file():
        raise RuntimeError("LoRA introuvable : %s" % LORA_GGUF)
    cmd = [str(SERVER_EXE), "-m", str(model), "--lora", str(LORA_GGUF),
           "--host", HOST, "--port", str(PORT),
           "-t", str(THREADS), "-c", str(CTX), "-ngl", str(GPU_LAYERS)]
    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    with open(LOG_FILE, "a", encoding="utf-8") as log:
        proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                creationflags=flags, close_fds=True)
    PID_FILE.write_text(str(proc.pid), encoding="utf-8")
    return proc.pid


def wait_health(timeout=HEALTH_TIMEOUT):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if health():
            return True
        time.sleep(0.5)
    return False


def ensure_server(log=None):
    """(True, message) si le serveur repond, (False, message) sinon. Le lance si besoin."""
    if health():
        return True, "serveur deja actif sur %s:%d" % (HOST, PORT)
    pid = start_server()
    if log:
        log("serveur llama-server lance en arriere-plan (pid %d), attente de /health ..." % pid)
    if wait_health():
        return True, "serveur pret (pid %d)" % pid
    return False, "le serveur llama-server n'a pas repondu /health en %.0f s" % HEALTH_TIMEOUT


def image_name(pid):
    """Nom de l'image du processus (Windows), '' si inconnu."""
    if os.name != "nt":
        return ""
    try:
        out = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/NH", "/FO", "CSV"],
                             capture_output=True, text=True, encoding="utf-8", errors="replace",
                             timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except Exception:
        return ""
    for line in out.splitlines():
        parts = [p.strip().strip('"') for p in line.split('","')]
        if len(parts) > 1 and parts[1].isdigit() and int(parts[1]) == pid:
            return parts[0]
    return ""


def stop_server():
    """Arrete le serveur que nous avons lance (PID file). (True|False, message, pid)."""
    pid = read_pid()
    if pid is None:
        return False, "aucun serveur enregistre (%s)" % PID_FILE, None
    name = image_name(pid)
    if not name:
        _mark_stopped()
        return False, "le processus %d n'existe plus" % pid, pid
    if "llama" not in name.lower():
        return False, "le processus %d est '%s' et non llama-server : non arrete" % (pid, name), pid
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=30,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    else:
        try:
            os.kill(pid, 15)
        except OSError:
            pass
    _mark_stopped()
    return True, "serveur llama-server %d arrete" % pid, pid


def build_grammar(catalogue):
    """Grammaire GBNF de la reponse type|espece|element (meme forme que run_ft)."""
    lit = lambda xs: " | ".join('"%s"' % x for x in xs)
    species = sorted(catalogue["species"], key=len, reverse=True) + ["absent", "none"]
    elements = list(catalogue["elements"]) + ["none"]
    return 'root ::= kind "|" sp "|" el\nkind ::= %s\nsp ::= %s\nel ::= %s\n' % (
        lit(["monstre", "personnage", "objet"]), lit(species), lit(elements))


def completion(prompt, grammar, timeout=600):
    """POST /completion -> texte genere."""
    body = json.dumps({"prompt": prompt, "n_predict": 24, "temperature": 0,
                       "grammar": grammar, "cache_prompt": True}).encode("utf-8")
    req = urllib.request.Request("http://%s:%d/completion" % (HOST, PORT), data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as f:
        data = json.loads(f.read().decode("utf-8"))
    return (data.get("content") or "").strip()
