"""Installer les prerequis d'un workflow, apres acceptation de leurs licences (2026-12-09).

Le parcours vise par l'auteur : on choisit un workflow, l'app montre ce qu'il lui faut
(modeles et custom_nodes), chacun avec sa licence ; l'utilisateur coche ce qu'il accepte,
puis un seul bouton installe le reste. Rien ne part sans la cle de l'element dans `accept`.

Ce que ce module fait, et rien de plus :
  - modeles : telechargement d'un lien DIRECT (`download`, https seulement) vers
    ComfyUI/models/<folder>/<file>, avec empreinte sha256 facultative ;
  - custom_nodes : le paquet Pixeliate est copie depuis l'application ; un autre noeud est
    pris en zip sur GitHub, puis ses requirements.txt sont installes avec le Python de
    ComfyUI (facultatif, un echec est un avertissement, pas une erreur).

Ce qu'il ne fait jamais : deviner une URL, ecrire hors de models/ et custom_nodes/,
suivre une redirection vers autre chose que https, ecraser un fichier existant.
"""
from __future__ import annotations

import hashlib
import ipaddress
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import comfy_live  # noqa: E402  (le dossier comfyui-pixeliate livre avec l'app)
import comfy_locate  # noqa: E402
import engines  # noqa: E402
import px_paths  # noqa: E402

USER_AGENT = "Pixeliate/0.1 (+https://github.com/Chamawix/pixeliate)"
CHUNK = 256 * 1024
# Les sous-dossiers de ComfyUI/models ou un workflow peut ecrire (jamais ailleurs).
MODEL_FOLDERS = {
    "checkpoints", "unet", "diffusion_models", "text_encoders", "clip", "vae", "loras", "controlnet",
    "style_models", "upscale_models", "clip_vision", "embeddings", "ipadapter", "instantid",
    "photomaker", "gligen", "hypernetworks", "vae_approx",
}
NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,120}$")
NODE_RE = re.compile(r"^[A-Za-z0-9._ -]{1,80}$")
SKIP_COPY = {"__pycache__", "_out", "_paths.json", ".git", "node_modules"}


class DepsError(RuntimeError):
    """Erreur metier : le message (en francais) va dans le resultat du job."""


# ---------------------------------------------------------------- plan
def model_key(model: dict) -> str:
    return "model:%s/%s" % (model.get("folder") or "", model.get("file") or "")


def node_key(node: dict) -> str:
    return "node:%s" % (node.get("name") or "")


def plan(engine: dict) -> dict:
    """Ce qu'il manque au workflow, en deux listes pretes pour l'interface."""
    models = []
    for m in engine.get("models") or []:
        if not isinstance(m, dict) or not m.get("file"):
            continue
        models.append({
            "key": model_key(m), "file": m.get("file"), "folder": m.get("folder") or "",
            "licence": m.get("licence") or "à vérifier", "url": m.get("url") or "",
            "download": m.get("download") or "", "sha256": m.get("sha256") or "",
            "size_gb": m.get("size_gb"),
            "present": engines._model_present(m),
        })
    nodes = []
    for n in engine.get("custom_nodes") or []:
        if not isinstance(n, dict) or not n.get("name"):
            continue
        nodes.append({"key": node_key(n), "name": n["name"], "url": n.get("url") or "",
                      "present": engines._node_present(n["name"])})
    return {"models": models, "nodes": nodes}


# ---------------------------------------------------------------- garde-fous
def check_url(url: str) -> urllib.parse.ParseResult:
    """https seulement, un vrai nom d'hote, jamais une adresse privee."""
    parsed = urllib.parse.urlparse(str(url or "").strip())
    if parsed.scheme != "https":
        raise DepsError("lien refuse (https attendu) : %s" % (url or "vide"))
    host = (parsed.hostname or "").lower()
    if not host or "." not in host or host in ("localhost",) or host.endswith(".local"):
        raise DepsError("lien refuse (hote invalide) : %s" % url)
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None and (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved):
        raise DepsError("lien refuse (adresse privee) : %s" % url)
    return parsed


def target_path(models_dir: Path, model: dict) -> Path:
    folder = str(model.get("folder") or "").strip()
    name = str(model.get("file") or "").strip()
    if folder not in MODEL_FOLDERS:
        raise DepsError("dossier de modele refuse : %r (attendu : %s)" % (folder, ", ".join(sorted(MODEL_FOLDERS))))
    if not name or Path(name).name != name or name in (".", ".."):
        raise DepsError("nom de fichier refuse : %r" % name)
    return Path(models_dir) / folder / name


# ---------------------------------------------------------------- telechargement
def _looks_complete(path: Path, sha256: str) -> bool:
    if not path.is_file():
        return False
    if not sha256:
        return True
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest() == sha256


def download_model(job, model: dict, models_dir: Path, pct_base: float, pct_span: float) -> dict:
    """Telecharge un modele vers models/<folder>/<file>. -> {status, path}."""
    url = str(model.get("download") or "").strip()
    if not url:
        raise DepsError(
            "%s : pas de lien direct. Telecharge-le depuis %s puis place-le dans %s." % (
                model.get("file"), model.get("url") or "sa page", models_dir / str(model.get("folder") or "")))
    check_url(url)
    target = target_path(models_dir, model)
    sha256 = str(model.get("sha256") or "").lower()
    if target.is_file():
        if _looks_complete(target, sha256):
            job.log("%s : deja la, rien a faire" % target.name)
            return {"status": "skipped", "file": str(target)}
        job.log("%s : fichier present mais empreinte differente, il est remplace" % target.name)

    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    digest = hashlib.sha256()
    written = 0
    last_pct, last_time = -1, 0.0
    job.progress("Telechargement de %s" % target.name, stage="download", pct=pct_base)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            check_url(resp.geturl())                       # une redirection doit rester en https
            total = 0
            try:
                total = int(resp.headers.get("Content-Length") or 0)
            except (TypeError, ValueError):
                total = 0
            if total:
                free = shutil.disk_usage(target.parent).free
                if total > free:
                    raise DepsError("%s : %s a besoin de %.1f Go, il reste %.1f Go libres" % (
                        target.name, target.name, total / 1e9, free / 1e9))
            with part.open("wb") as out:
                while True:
                    block = resp.read(CHUNK)
                    if not block:
                        break
                    out.write(block)
                    digest.update(block)
                    written += len(block)
                    now = time.time()
                    frac = (written / total) if total else 0.0
                    pct = int(pct_base + pct_span * frac)
                    if now - last_time > 2 or (total and pct >= last_pct + 2):
                        last_time, last_pct = now, pct
                        shown = ("%d %%" % ((written * 100) // total)) if total else ("%.0f Mo" % (written / 1e6))
                        job.progress("Telechargement de %s : %s" % (target.name, shown), stage="download", pct=pct)
        if sha256 and digest.hexdigest() != sha256:
            raise DepsError("%s : empreinte sha256 differente (fichier suspect, il est supprime)" % target.name)
        os.replace(part, target)
    except urllib.error.HTTPError as exc:
        part.unlink(missing_ok=True)
        if exc.code == 401:
            raise DepsError("%s : telechargement refuse (401). Ce modele demande un compte et "
                            "l'acceptation de sa licence sur son site ; telecharge-le a la main." % target.name)
        if exc.code == 404:
            raise DepsError("%s : lien introuvable (404) : %s" % (target.name, url))
        raise DepsError("%s : erreur HTTP %s" % (target.name, exc.code))
    except DepsError:
        part.unlink(missing_ok=True)
        raise
    except (urllib.error.URLError, OSError) as exc:
        part.unlink(missing_ok=True)
        raise DepsError("%s : telechargement interrompu (%s)" % (target.name, exc))
    job.progress("%s installe (%.0f Mo)" % (target.name, written / 1e6), stage="download",
                 pct=int(pct_base + pct_span))
    return {"status": "installed", "file": str(target), "bytes": written}


# ---------------------------------------------------------------- custom_nodes
def _github_repo(url: str):
    """(owner, repo, branche, sous-dossier) d'une URL GitHub, ou None."""
    parsed = check_url(url)
    if (parsed.hostname or "").lower() not in ("github.com", "www.github.com"):
        return None
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) < 2:
        return None
    owner, repo = parts[0], parts[1]
    if repo.endswith(".git"):
        repo = repo[:-4]
    branch, sub = "", ""
    if len(parts) >= 4 and parts[2] == "tree":
        branch = parts[3]
        sub = "/".join(parts[4:])
    return owner, repo, branch, sub


def _safe_extract(zip_path: Path, into: Path) -> None:
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            name = Path(info.filename)
            if name.is_absolute() or ".." in name.parts:
                raise DepsError("archive GitHub refusee (chemin suspect : %s)" % info.filename)
        zf.extractall(into)


def install_node(job, node: dict, custom_nodes_dir: Path, pip: bool = True) -> dict:
    """Installe un custom_node : copie du paquet Pixeliate, ou zip GitHub. -> {status, path, warnings}."""
    name = str(node.get("name") or "").strip()
    if not NODE_RE.match(name) or name in (".", ".."):
        raise DepsError("nom de noeud refuse : %r" % name)
    target = Path(custom_nodes_dir) / name
    if target.exists():
        job.log("%s : deja installe" % name)
        return {"status": "skipped", "name": name, "path": str(target), "warnings": []}
    warnings = []
    Path(custom_nodes_dir).mkdir(parents=True, exist_ok=True)

    if name.lower() == comfy_live.PACK_NAME:
        source = comfy_live.PACK_SOURCE
        if not source.is_dir():
            raise DepsError("le paquet %s de l'application est introuvable (%s)" % (name, source))
        job.progress("Installation du paquet Pixeliate pour ComfyUI", stage="node", pct=None)
        shutil.copytree(source, target, ignore=shutil.ignore_patterns(*SKIP_COPY))
        return {"status": "installed", "name": name, "path": str(target), "warnings": warnings}

    url = str(node.get("url") or "").strip()
    if not url:
        raise DepsError("%s : aucune adresse (url) dans le workflow, installation impossible" % name)
    repo = _github_repo(url)
    if repo is None:
        raise DepsError("%s : %s n'est pas un depot GitHub installable ici" % (name, url))
    owner, repo_name, branch, sub = repo
    branches = [branch] if branch else ["main", "master"]
    job.progress("Telechargement de %s depuis GitHub" % name, stage="node", pct=None)
    with tempfile.TemporaryDirectory(prefix="pixeliate-node-") as tmp:
        tmpdir = Path(tmp)
        zip_path = None
        last_error = None
        for ref in branches:
            zip_url = "https://codeload.github.com/%s/%s/zip/refs/heads/%s" % (owner, repo_name, ref)
            try:
                req = urllib.request.Request(zip_url, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(req, timeout=60) as resp, (tmpdir / "node.zip").open("wb") as out:
                    shutil.copyfileobj(resp, out)
                zip_path = tmpdir / "node.zip"
                break
            except (urllib.error.URLError, OSError) as exc:
                last_error = exc
        if zip_path is None:
            raise DepsError("%s : depot introuvable sur GitHub (%s)" % (name, last_error))
        _safe_extract(zip_path, tmpdir / "src")
        roots = [p for p in (tmpdir / "src").iterdir() if p.is_dir()]
        if not roots:
            raise DepsError("%s : archive GitHub vide" % name)
        source = roots[0] / sub if sub else roots[0]
        if not source.is_dir():
            raise DepsError("%s : sous-dossier %r absent de l'archive" % (name, sub))
        shutil.copytree(source, target, ignore=shutil.ignore_patterns(*SKIP_COPY))

    req_file = target / "requirements.txt"
    if req_file.is_file():
        found = comfy_locate.comfy_paths()
        python = (found or {}).get("python")
        if not pip or not python:
            warnings.append("%s : requirements.txt present, a installer avec le Python de ComfyUI "
                            "(pip install -r %s)" % (name, req_file))
        else:
            job.progress("Installation des dependances de %s" % name, stage="node", pct=None)
            try:
                proc = subprocess.run([python, "-m", "pip", "install", "-r", str(req_file)],
                                      capture_output=True, text=True, encoding="utf-8", errors="replace",
                                      timeout=900)
                if proc.returncode != 0:
                    tail = (proc.stderr or proc.stdout or "").strip().splitlines()
                    warnings.append("%s : pip a echoue (code %d) : %s" % (
                        name, proc.returncode, tail[-1] if tail else "sans message"))
            except (OSError, subprocess.SubprocessError) as exc:
                warnings.append("%s : pip n'a pas pu tourner (%s)" % (name, exc))
    return {"status": "installed", "name": name, "path": str(target), "warnings": warnings}


# ---------------------------------------------------------------- le job complet
def install(job, engine: dict, accept, models_dir: Path | None = None,
            custom_nodes_dir: Path | None = None, pip: bool = True) -> dict:
    """Installe les elements acceptes du plan. `accept` porte les cles model:... / node:..."""
    accepted = {str(k) for k in (accept or [])}
    if not accepted:
        raise DepsError("rien n'est accepte : coche au moins une licence avant d'installer")
    todo = plan(engine)
    by_key = {item["key"]: item for item in todo["models"] + todo["nodes"]}
    unknown = sorted(accepted - set(by_key))
    if unknown:
        raise DepsError("element inconnu dans ce workflow : %s" % ", ".join(unknown))

    models_dir = Path(models_dir) if models_dir else engines.comfy_models_dir()
    custom_nodes_dir = Path(custom_nodes_dir) if custom_nodes_dir else engines.comfy_custom_nodes_dir()
    if any(k.startswith("model:") for k in accepted) and models_dir is None:
        raise DepsError("ComfyUI est introuvable : dis ou il est (Preferences > Mes creations) avant d'installer des modeles")
    if any(k.startswith("node:") for k in accepted) and custom_nodes_dir is None:
        raise DepsError("ComfyUI est introuvable : dis ou il est (Preferences > Mes creations) avant d'installer des noeuds")

    items = [by_key[k] for k in sorted(accepted)]
    results, warnings = [], []
    for index, item in enumerate(items):
        base = 100.0 * index / len(items)
        span = 100.0 / len(items)
        try:
            if item["key"].startswith("model:"):
                if item.get("present"):
                    results.append({"key": item["key"], "status": "skipped"})
                else:
                    results.append({**download_model(job, item, models_dir, base, span), "key": item["key"]})
            else:
                if item.get("present"):
                    results.append({"key": item["key"], "status": "skipped"})
                else:
                    res = install_node(job, item, custom_nodes_dir, pip=pip)
                    warnings.extend(res.pop("warnings", []) or [])
                    results.append({"key": item["key"], **res})
        except (DepsError, OSError, zipfile.BadZipFile) as exc:
            results.append({"key": item["key"], "status": "failed", "message": str(exc)})
    failed = [r for r in results if r.get("status") == "failed"]
    job.progress("Installation terminee (%d element(s), %d echec(s))" % (len(results), len(failed)),
                 stage="done", pct=100)
    return {"results": results, "failed": failed, "warnings": warnings,
            "installed": [r["key"] for r in results if r.get("status") == "installed"]}
