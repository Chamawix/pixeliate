"""Pilotage de ComfyUI en direct (websocket) pour Pixeliate.

Le runner ne se contente plus d'attendre la fin du graph : il ecoute
ComfyUI pendant l'execution pour

  - montrer les apercus intermediaires (noeud PxPreview ou titre px:preview),
  - poser les questions du graph au chat (noeud PxAsk),
  - relancer le graph avec la graine suivante quand l'utilisateur dit « redo ».

Tout passe par l'URL de PIXELIATE_COMFY_URL (defaut http://127.0.0.1:8188) :
envoi du graph, historique, images (/view), websocket et reponses.

Evenements emis vers le job (run_job.py) :
    {"type":"partial","index","total":null,"label","png_b64"}
    {"type":"ask","ask_id","mode","question","options","default","timeout_s","images_b64"}
    {"type":"ask_timeout","ask_id","answer"}
"""
from __future__ import annotations

import base64
import copy
import hashlib
import io
import json
import sys
import os
import select
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

import px_paths

DEFAULT_URL = "http://127.0.0.1:8188"
PACK_NAME = "comfyui-pixeliate"
MAX_RERUNS = 3
PREVIEW_MAX_PX = 256
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

HERE = Path(__file__).resolve().parent
PACK_SOURCE = px_paths.pixeliate_root() / PACK_NAME    # comfyui-pixeliate livre avec l'app (PIXELIATE_ROOT quand installee)


class ComfyLiveError(RuntimeError):
    """Erreur metier : le message va dans le resultat du job."""


# ---------------------------------------------------------------- l'adresse de ComfyUI
def comfy_url() -> str:
    """L'URL de ComfyUI (PIXELIATE_COMFY_URL ou le defaut)."""
    return (os.environ.get("PIXELIATE_COMFY_URL") or DEFAULT_URL).rstrip("/")


def ws_url(base: str | None = None) -> str:
    base = (base or comfy_url())
    if base.startswith("https://"):
        return "wss://" + base[len("https://"):]
    if base.startswith("http://"):
        return "ws://" + base[len("http://"):]
    return "ws://" + base


def nodes_dir() -> Path | None:
    """Le dossier custom_nodes de ComfyUI (PIXELIATE_COMFY_NODES_DIR pour les tests), ou None si ComfyUI n'est pas trouve."""
    env = os.environ.get("PIXELIATE_COMFY_NODES_DIR")
    if env:
        return Path(env)
    import comfy_locate                 # import tardif : le resolveur ne sert qu'ici
    found = comfy_locate.comfy_paths()
    return Path(found["custom_nodes"]) if found else None


def server_up(timeout: float = 3.0) -> bool:
    try:
        with urllib.request.urlopen(comfy_url() + "/system_stats", timeout=timeout) as r:
            return r.status == 200
    except Exception:                     # noqa: BLE001
        return False


def ping(timeout: float = 5.0) -> dict | None:
    """GET /pixeliate/ping -> le pack est charge (ou None)."""
    try:
        with urllib.request.urlopen(comfy_url() + "/pixeliate/ping", timeout=timeout) as r:
            if r.status != 200:
                return None
            return json.load(r)
    except Exception:                     # noqa: BLE001
        return None


# ---------------------------------------------------------------- HTTP
def _request(url: str, data: bytes | None = None, headers: dict | None = None,
             timeout: float = 60.0):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def post_json(path: str, payload: dict, base: str | None = None, timeout: float = 60.0) -> dict:
    body = json.dumps(payload).encode("utf-8")
    raw = _request((base or comfy_url()) + path, data=body,
                   headers={"Content-Type": "application/json"}, timeout=timeout)
    return json.loads(raw.decode("utf-8"))


def get_json(path: str, base: str | None = None, timeout: float = 60.0) -> dict:
    raw = _request((base or comfy_url()) + path, timeout=timeout)
    return json.loads(raw.decode("utf-8"))


def fetch_raw(entry: dict, base: str | None = None, timeout: float = 300.0) -> bytes:
    """L'image d'une entree {filename, subfolder, type} (comme /view)."""
    q = ("/view?filename=%s&subfolder=%s&type=%s"
         % (urllib.parse.quote(entry.get("filename", "")),
            urllib.parse.quote(entry.get("subfolder", "")),
            urllib.parse.quote(entry.get("type", "temp"))))
    return _request((base or comfy_url()) + q, timeout=timeout)


def upload_image(img, name: str | None = None, base: str | None = None) -> str:
    """Envoie une image dans le dossier input de ComfyUI -> son nom."""
    name = name or ("pixeliate_%s.png" % uuid.uuid4().hex[:12])
    buf = io.BytesIO()
    img.convert("RGBA").save(buf, format="PNG")
    boundary = "----pixeliate" + uuid.uuid4().hex
    body = b""
    body += ("--%s\r\n" % boundary).encode()
    body += ('Content-Disposition: form-data; name="image"; filename="%s"\r\n' % name).encode()
    body += b"Content-Type: image/png\r\n\r\n"
    body += buf.getvalue() + b"\r\n"
    body += ("--%s\r\n" % boundary).encode()
    body += b'Content-Disposition: form-data; name="overwrite"\r\n\r\ntrue\r\n'
    body += ("--%s--\r\n" % boundary).encode()
    raw = _request((base or comfy_url()) + "/upload/image", data=body,
                   headers={"Content-Type": "multipart/form-data; boundary=%s" % boundary},
                   timeout=120)
    return json.loads(raw.decode("utf-8"))["name"]


def image_b64(raw: bytes, max_px: int = PREVIEW_MAX_PX) -> str:
    """Une image (PNG/JPEG...) -> base64 PNG, reduite a max_px de cote."""
    from PIL import Image
    img = Image.open(io.BytesIO(raw))
    img = img.convert("RGBA") if img.mode in ("RGBA", "LA", "P") else img.convert("RGB")
    if max(img.size) > max_px:
        img.thumbnail((max_px, max_px), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


# ---------------------------------------------------------------- le pack dans custom_nodes
_METHOD_REASON = {"jonction": "jonction creee", "lien": "lien symbolique cree", "copie": "copie creee (pas de lien possible)"}


def _is_windows() -> bool:
    return os.name == "nt"           # une fonction pour que les tests simulent Linux et macOS


def make_junction(source: Path, target: Path) -> str:
    """Relie le pack dans custom_nodes : jonction de dossiers Windows (mklink /J), lien symbolique sur Linux et
    macOS, copie en dernier recours. -> « jonction », « lien » ou « copie ». Ne supprime jamais rien : si target
    existe deja (meme casse), on ne touche a rien et on le dit."""
    source = Path(source).resolve()
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() or target.is_symlink():
        raise FileExistsError("deja present : %s" % target)
    if _is_windows():
        # sortie en octets : mklink écrit dans la page de codes de la console (pas en UTF-8)
        result = subprocess.run(["cmd", "/c", "mklink", "/J", str(target), str(source)], capture_output=True)
        if result.returncode == 0:
            return "jonction"
        text = (result.stderr or result.stdout).decode("mbcs", errors="replace").strip()
        link_error = "mklink /J a echoue : %s" % text
    else:
        try:
            os.symlink(source, target, target_is_directory=True)
            return "lien"
        except OSError as exc:
            link_error = "lien symbolique impossible : %s" % exc
    # dernier recours : une copie. Seulement dans un emplacement libre, et on retire la copie seulement si c'est nous.
    try:
        shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__"))
        return "copie"
    except Exception as exc:              # noqa: BLE001
        shutil.rmtree(target, ignore_errors=True)
        raise OSError("%s ; copie impossible : %s" % (link_error, exc)) from exc


PACK_PATHS = "_paths.json"


def write_pack_paths(jobs_dir=None, python=None) -> dict:
    """Ecrit comfyui-pixeliate/_paths.json : ou sont jobs/ (px3d, workflow runner) et le Python de l'app.
    Le pack le lit quand PIXELIATE_ROOT n'est pas dans son environnement (ComfyUI lance a la main)."""
    info = {"root": str(px_paths.pixeliate_root()), "python": str(python or sys.executable),
            "jobs": str(jobs_dir or (px_paths.pixeliate_root() / "jobs"))}
    try:
        (PACK_SOURCE / PACK_PATHS).write_text(json.dumps(info, indent=1), encoding="utf-8")
    except OSError:
        return info
    return info


def ensure_node_pack(log=None) -> dict:
    """Met le pack dans custom_nodes (jonction, lien ou copie) s'il n'y est pas deja."""
    custom = nodes_dir()
    source = PACK_SOURCE
    if custom is None:
        info = {"target": None, "source": str(source), "created": False, "ok": False,
                "reason": "ComfyUI introuvable : pack non installé"}
        if log:
            log(info["reason"])
        return info
    target = custom / PACK_NAME
    info = {"target": str(target), "source": str(source), "created": False, "ok": False}
    if target.exists():
        info["ok"] = True
        info["reason"] = "deja installe"
        return info
    if target.is_symlink():               # lien casse : on le laisse en place (jamais supprime ici)
        info["reason"] = "lien casse dans custom_nodes (non touche) : %s" % target
        if log:
            log(info["reason"])
        return info
    if not source.is_dir():
        info["reason"] = "pack introuvable : %s" % source
        if log:
            log(info["reason"])
        return info
    try:
        method = make_junction(source, target)
        info["created"] = True
        info["ok"] = True
        info["method"] = method
        info["reason"] = _METHOD_REASON[method]
    except Exception as exc:              # noqa: BLE001
        info["reason"] = "jonction impossible : %s" % exc
    if log:
        log("pack %s : %s" % (PACK_NAME, info["reason"]))
    return info


# ---------------------------------------------------------------- websocket
class MiniWebSocket:
    """Client websocket minimal (RFC 6455) : handshake, text frames, ping/pong."""

    def __init__(self, url: str, timeout: float = 30.0):
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname or "127.0.0.1"
        port = parts.port or (443 if parts.scheme in ("wss", "https") else 80)
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(timeout)
        self.closed = False
        self._buf = b""
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        host_header = parts.netloc.split("@")[-1]
        request = ("GET %s HTTP/1.1\r\n"
                   "Host: %s\r\n"
                   "Upgrade: websocket\r\n"
                   "Connection: Upgrade\r\n"
                   "Sec-WebSocket-Key: %s\r\n"
                   "Sec-WebSocket-Version: 13\r\n\r\n") % (path, host_header, key)
        self.sock.sendall(request.encode("ascii"))
        header = self._read_until(b"\r\n\r\n")
        first = header.split(b"\r\n", 1)[0]
        if b" 101 " not in first:
            raise OSError("handshake websocket refuse : %s"
                          % first[:120].decode("utf-8", "replace"))
        expect = base64.b64encode(
            hashlib.sha1((key + WS_GUID).encode("ascii")).digest()).decode("ascii")
        if ("sec-websocket-accept: %s" % expect.lower()) not in header.decode("latin-1").lower():
            raise OSError("handshake websocket : accept invalide")

    def _read_until(self, marker: bytes) -> bytes:
        while marker not in self._buf:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise OSError("handshake websocket : connexion fermee")
            self._buf += chunk
        head, self._buf = self._buf.split(marker, 1)
        return head + marker

    def _take_frame(self):
        buf = self._buf
        if len(buf) < 2:
            return None
        b0, b1 = buf[0], buf[1]
        opcode = b0 & 0x0F
        masked = bool(b1 & 0x80)
        length = b1 & 0x7F
        offset = 2
        if length == 126:
            if len(buf) < offset + 2:
                return None
            length = int.from_bytes(buf[offset:offset + 2], "big")
            offset += 2
        elif length == 127:
            if len(buf) < offset + 8:
                return None
            length = int.from_bytes(buf[offset:offset + 8], "big")
            offset += 8
        mask = b""
        if masked:
            if len(buf) < offset + 4:
                return None
            mask = buf[offset:offset + 4]
            offset += 4
        if len(buf) < offset + length:
            return None
        payload = buf[offset:offset + length]
        if masked:
            payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self._buf = buf[offset + length:]
        return opcode, payload

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        mask = os.urandom(4)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        header = bytes([0x80 | opcode])
        length = len(payload)
        if length < 126:
            header += bytes([0x80 | length])
        elif length < (1 << 16):
            header += bytes([0x80 | 126]) + length.to_bytes(2, "big")
        else:
            header += bytes([0x80 | 127]) + length.to_bytes(8, "big")
        self.sock.sendall(header + mask + masked)

    def recv(self, timeout: float | None = None):
        """Le prochain message texte (None si rien avant le delai)."""
        deadline = None if timeout is None else time.time() + timeout
        while True:
            frame = self._take_frame()
            if frame is not None:
                opcode, payload = frame
                if opcode == 0x1:
                    return payload.decode("utf-8", "replace")
                if opcode == 0x8:
                    self.closed = True
                    return None
                if opcode == 0x9:
                    try:
                        self._send_frame(0xA, payload)
                    except OSError:
                        self.closed = True
                        return None
                continue
            wait = None if deadline is None else deadline - time.time()
            if wait is not None and wait <= 0:
                return None
            try:
                ready, _, _ = select.select([self.sock], [], [], wait)
            except (OSError, ValueError):
                self.closed = True
                return None
            if not ready:
                return None
            try:
                chunk = self.sock.recv(65536)
            except OSError:
                self.closed = True
                return None
            if not chunk:
                self.closed = True
                return None
            self._buf += chunk

    def close(self) -> None:
        self.closed = True
        try:
            self.sock.close()
        except OSError:
            pass


class WebsocketClient:
    """Client websocket du paquet 'websocket-client' (si il est installe)."""

    def __init__(self, url: str, timeout: float = 30.0):
        import websocket
        self._ws = websocket.create_connection(url, timeout=timeout)
        self.closed = False

    def recv(self, timeout: float | None = None):
        import websocket
        self._ws.settimeout(timeout)
        try:
            message = self._ws.recv()
        except websocket.WebSocketTimeoutException:
            return None                     # delai ecoule : la connexion vit toujours
        except Exception:                 # noqa: BLE001
            self.closed = True
            return None
        if message is None:
            self.closed = True
        return message

    def close(self) -> None:
        self.closed = True
        try:
            self._ws.close()
        except Exception:                 # noqa: BLE001
            pass


def open_ws(base: str | None = None, client_id: str | None = None, timeout: float = 30.0):
    """Ouvre le websocket de ComfyUI (avant d'envoyer le graph)."""
    client_id = client_id or uuid.uuid4().hex
    url = "%s/ws?clientId=%s" % (ws_url(base), client_id)
    try:
        import websocket                # noqa: F401
    except ImportError:
        return MiniWebSocket(url, timeout)
    try:
        return WebsocketClient(url, timeout)
    except Exception:                     # noqa: BLE001
        return MiniWebSocket(url, timeout)


# ---------------------------------------------------------------- le runner
def bump_seed(wf: dict) -> dict:
    """Une copie du graph avec toutes les graines +1 (le « redo »)."""
    out = copy.deepcopy(wf or {})
    for node in out.values():
        if not isinstance(node, dict):
            continue
        inputs = node.get("inputs")
        if not isinstance(inputs, dict):
            continue
        for key in ("seed", "noise_seed"):
            value = inputs.get(key)
            if isinstance(value, bool):
                continue
            if isinstance(value, (int, float)):
                inputs[key] = int(value) + 1
    return out


def _comfy_error_text(body: str) -> str:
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
            lines.append("noeud %s (%s) : %s %s" % (nid, ne.get("class_type", "?"),
                                                     e.get("message", ""), e.get("details", "")))
    return " | ".join(lines[:4]) or body[:400]


def _log(job, message: str) -> None:
    if job is not None and hasattr(job, "log"):
        try:
            job.log(message)
        except Exception:                 # noqa: BLE001
            pass


def _partial(job, index: int, label: str, png_b64: str) -> None:
    if job is not None and hasattr(job, "partial"):
        try:
            job.partial(index=index, total=None, label=label, png_b64=png_b64)
        except Exception:                 # noqa: BLE001
            pass


def _ask(job, ask_id, mode, question, options, default, timeout_s, images_b64) -> None:
    if job is not None and hasattr(job, "ask"):
        try:
            job.ask(ask_id=ask_id, mode=mode, question=question, options=options,
                    default=default, timeout_s=timeout_s, images_b64=images_b64)
        except Exception:                 # noqa: BLE001
            pass


def _ask_timeout(job, ask_id, answer) -> None:
    if job is not None and hasattr(job, "ask_timeout"):
        try:
            job.ask_timeout(ask_id=ask_id, answer=answer)
        except Exception:                 # noqa: BLE001
            pass


class _State:
    """Ce qu'on a deja montre (pour ne pas repasser la meme image)."""

    def __init__(self):
        self.seen = set()
        self.index = 0


def _emit_images(base: str, entries: list, state: _State, job, label: str) -> None:
    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        key = (entry.get("filename"), entry.get("subfolder", ""), entry.get("type", "temp"))
        if key in state.seen:
            continue
        state.seen.add(key)
        try:
            raw = fetch_raw(entry, base)
        except Exception as exc:          # noqa: BLE001
            _log(job, "image introuvable (%s)" % exc)
            continue
        try:
            png = image_b64(raw)
        except Exception as exc:          # noqa: BLE001
            _log(job, "image illisible (%s)" % exc)
            continue
        _partial(job, state.index, label, png)
        state.index += 1


def _on_executed(base: str, wf: dict, payload: dict, state: _State, job) -> None:
    node_id = str(payload.get("node") or "")
    node = (wf or {}).get(node_id) or {}
    title = ((node.get("_meta") or {}).get("title") or "")
    class_type = node.get("class_type") or ""
    if class_type != "PxPreview" and not title.lower().startswith("px:preview"):
        return
    output = payload.get("output") or {}
    entries = output.get("images") or []
    _emit_images(base, entries, state, job, title or "apercu")


def _on_ask(base: str, payload: dict, job) -> None:
    images_b64 = []
    for entry in payload.get("images") or []:
        if not isinstance(entry, dict):
            continue
        try:
            images_b64.append(image_b64(fetch_raw(entry, base)))
        except Exception:                 # noqa: BLE001
            continue
    _ask(job, payload.get("ask_id"), payload.get("mode") or "confirm",
         payload.get("question") or "", payload.get("options") or [],
         payload.get("default") or "", int(payload.get("timeout_s") or 0), images_b64)


def _post_prompt(base: str, wf: dict, client_id: str, job, night: bool) -> str:
    job_id = getattr(job, "job_id", None) or ""
    payload = {
        "prompt": wf,
        "client_id": client_id,
        "extra_data": {"extra_pnginfo": {"pixeliate": {"job_id": job_id, "night": bool(night)}}},
    }
    try:
        res = post_json("/prompt", payload, base)
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", "replace")
        except Exception:                 # noqa: BLE001
            body = ""
        raise ComfyLiveError("ComfyUI a refuse le workflow : %s" % _comfy_error_text(body)) from exc
    except urllib.error.URLError as exc:
        raise ComfyLiveError("ComfyUI ne repond pas sur %s : %s" % (base, exc.reason)) from exc
    prompt_id = res.get("prompt_id")
    if not prompt_id:
        raise ComfyLiveError("ComfyUI n'a pas rendu de prompt_id : %s" % json.dumps(res)[:300])
    return str(prompt_id)


def _read_history(base: str, prompt_id: str, timeout: float = 120.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            data = get_json("/history/" + prompt_id, base)
        except Exception as exc:          # noqa: BLE001
            raise ComfyLiveError("historique illisible : %s" % exc) from exc
        entry = (data or {}).get(prompt_id)
        if entry:
            status = entry.get("status") or {}
            if status.get("status_str") == "error":
                raise ComfyLiveError("le workflow a echoue : %s" % json.dumps(status)[:500])
            return entry.get("outputs") or {}
        time.sleep(0.5)
    raise ComfyLiveError("l'historique du workflow est vide")


def _wait_history(base: str, prompt_id: str, timeout: float, job) -> dict:
    """Repli sans websocket : on attend la fin dans l'historique."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            data = get_json("/history/" + prompt_id, base)
        except Exception:                 # noqa: BLE001
            time.sleep(2.0)
            continue
        entry = (data or {}).get(prompt_id)
        if entry:
            status = entry.get("status") or {}
            if status.get("status_str") == "error":
                raise ComfyLiveError("le workflow a echoue : %s" % json.dumps(status)[:500])
            return entry.get("outputs") or {}
        time.sleep(2.0)
    raise ComfyLiveError("le workflow a depasse le temps imparti (%.0f s)" % timeout)


def _listen(ws, base: str, wf: dict, prompt_id: str, state: _State, job, timeout: float) -> str:
    """Ecoute le websocket jusqu'a la fin du graph. -> 'done', 'redo' ou 'closed'."""
    deadline = time.time() + timeout
    last_check = time.time()
    while time.time() < deadline:
        remaining = deadline - time.time()
        try:
            message = ws.recv(timeout=min(5.0, max(0.2, remaining)))
        except Exception as exc:          # noqa: BLE001
            _log(job, "websocket coupe (%s)" % exc)
            return "closed"
        if message is None:
            if getattr(ws, "closed", False):
                return "closed"
            # le graph continue peut-etre : on verifie l'historique de temps en temps
            if time.time() - last_check > 10.0:
                last_check = time.time()
                try:
                    if (get_json("/history/" + prompt_id, base) or {}).get(prompt_id):
                        return "done"
                except Exception:             # noqa: BLE001
                    pass
            continue
        if isinstance(message, bytes):
            continue                        # apercus binaires : on les ignore
        try:
            data = json.loads(message)
        except ValueError:
            continue
        kind = data.get("type")
        payload = data.get("data") or {}
        if kind == "executing":
            if payload.get("prompt_id") == prompt_id and payload.get("node") is None:
                return "done"
        elif kind == "executed":
            if payload.get("prompt_id") in (None, prompt_id):
                _on_executed(base, wf, payload, state, job)
        elif kind == "execution_error":
            if "pixeliate:redo" in json.dumps(payload):
                return "redo"
            raise ComfyLiveError("le workflow a echoue : %s" % json.dumps(payload)[:400])
        elif kind == "pixeliate.preview":
            _emit_images(base, payload.get("images") or [], state, job,
                         payload.get("label") or "apercu")
        elif kind == "pixeliate.ask":
            _on_ask(base, payload, job)
        elif kind == "pixeliate.ask_timeout":
            _ask_timeout(job, payload.get("ask_id"), payload.get("answer"))
    raise ComfyLiveError("le workflow a depasse le temps imparti (%.0f s)" % timeout)


def run_live(wf: dict, job=None, night: bool = False, timeout: float = 2400.0) -> dict:
    """Envoie le graph et l'ecoute en direct. -> les sorties de l'historique."""
    base = comfy_url()
    if not server_up(3.0):
        raise ComfyLiveError("ComfyUI ne repond pas sur %s" % base)
    current = copy.deepcopy(wf or {})
    state = _State()
    for attempt in range(MAX_RERUNS + 1):
        client_id = uuid.uuid4().hex
        ws = None
        try:
            ws = open_ws(base, client_id)
        except Exception as exc:          # noqa: BLE001
            _log(job, "websocket indisponible (%s) : on suit le workflow par l'historique" % exc)
        if ws is None:
            prompt_id = _post_prompt(base, current, client_id, job, night)
            return _wait_history(base, prompt_id, timeout, job)
        try:
            prompt_id = _post_prompt(base, current, client_id, job, night)
            status = _listen(ws, base, current, prompt_id, state, job, timeout)
        finally:
            try:
                ws.close()
            except Exception:             # noqa: BLE001
                pass
        if status == "redo":
            if attempt >= MAX_RERUNS:
                raise ComfyLiveError("l'utilisateur a refuse %d fois : on arrete" % MAX_RERUNS)
            current = bump_seed(current)
            _log(job, "refus (« redo ») : on relance le workflow avec la graine suivante")
            continue
        if status == "closed":
            # le websocket a coupe mais le graph tourne encore : on suit l'historique
            _log(job, "websocket coupe : on suit le workflow par l'historique")
            return _wait_history(base, prompt_id, timeout, job)
        return _read_history(base, prompt_id, timeout=120.0)
    raise ComfyLiveError("le workflow n'a pas pu aboutir")


def send_answer(ask_id: str, answer, base: str | None = None) -> dict:
    """Repond a une question PxAsk (POST /pixeliate/answer)."""
    base = base or comfy_url()
    try:
        return post_json("/pixeliate/answer", {"ask_id": ask_id, "answer": answer}, base)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise ComfyLiveError("question inconnue : %s" % ask_id) from exc
        raise ComfyLiveError("ComfyUI a refuse la reponse (%d)" % exc.code) from exc
    except urllib.error.URLError as exc:
        raise ComfyLiveError("ComfyUI ne repond pas sur %s : %s" % (base, exc.reason)) from exc
