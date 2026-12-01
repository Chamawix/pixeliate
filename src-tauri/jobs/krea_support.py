"""Le minimum de Krea2 dont Pixeliate a besoin (stdlib seulement, 2026-11-30).

Origine : pixelrig/style/krea.py (upload_image, noms des modeles Krea2) : copie a l'identique pour
le comportement. Une seule difference : le serveur n'est plus fixe sur 127.0.0.1:8188, il vient de
comfy_live.comfy_url() (PIXELIATE_COMFY_URL, ou ce meme defaut). Les workflows Krea2 sont dans
workflows/*.pxwf.json : ce module ne construit aucun graphe.
"""
from __future__ import annotations

import io
import json
import urllib.request
import uuid

# Les modeles Krea2 de l'installation de reference (les paquets les demandent par ces noms).
UNET = "krea2_turbo-Q2_K.gguf"
CLIP = "qwen3vl_4b_fp8_scaled.safetensors"
VAE = "qwen_image_vae.safetensors"
LORA = "krea2_identity_edit_v1_2.safetensors"


def _base(base=None) -> str:
    if base:
        return str(base).rstrip("/")
    import comfy_live            # import tardif : pas de cycle au chargement
    return comfy_live.comfy_url()


def upload_image(img, name: str | None = None, base: str | None = None) -> str:
    """Envoie une image (PIL) dans le dossier input de ComfyUI ; renvoie son nom."""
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
    req = urllib.request.Request(
        _base(base) + "/upload/image", data=body,
        headers={"Content-Type": "multipart/form-data; boundary=%s" % boundary})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)["name"]
