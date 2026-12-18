#!/usr/bin/env python3
"""Check the community workflow gallery and build its index.

    python tools/community_workflows.py check            # exit 1 if an entry is invalid
    python tools/community_workflows.py check --strict   # warnings fail too (used by CI on pull requests)
    python tools/community_workflows.py index            # rewrite community-workflows/index.json and INDEX.md

An entry is a folder `community-workflows/<archetype>/<slug>/` with `workflow.pxwf.json`, `README.md`
and (recommended) `preview.png|gif`. The rules are the ones of the app itself (jobs/engines.py): what passes
here imports in Pixeliate.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GALLERY = ROOT / "community-workflows"
sys.path.insert(0, str(ROOT / "src-tauri" / "jobs"))
import engines  # noqa: E402  (the app's own validation, no GPU at import)

ARCHETYPES = ("image", "views", "animation", "creature", "retouch")   # retouch: inpaint / upscale / remove_background
LICENCES_OK = {"MIT", "Apache-2.0", "BSD-3-Clause", "BSD-2-Clause", "ISC", "CC0-1.0", "CC-BY-4.0",
               "CC-BY-SA-4.0", "GPL-3.0", "AGPL-3.0", "AGPL-3.0-or-later", "Unlicense"}
LICENCES_UNKNOWN = {"", "?", "unknown", "inconnu", "à vérifier", "a verifier", "tbd", "todo"}
NON_COMMERCIAL = re.compile(r"(?:^|[-\s])NC(?:[-\s]|$)|non[- ]?commercial|research[- ]only", re.I)
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{2,60}$")
SECRET = re.compile(r"(sk-[A-Za-z0-9]{20,}|hf_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{30,}|Bearer\s+[A-Za-z0-9._-]{20,}"
                    r"|(?:api[_-]?key|token|secret|password)\"?\s*[:=]\s*\"[^\"]{12,}\")", re.I)
USER_PATH = re.compile(r"[A-Za-z]:\\\\?Users\\\\?|/home/[a-z0-9_-]+/|/Users/[A-Za-z0-9_-]+/")
CLOUD_NODE = re.compile(r"(ApiNode|Kling|Minimax|MiniMax|Veo|Luma|Runway|Pika|Pixverse|Vidu|Sora|Ideogram|Recraft|Stability)", re.I)
MAX_WORKFLOW = 1_000_000
MAX_FOLDER = 6_000_000


def _langs(value) -> dict:
    return value if isinstance(value, dict) else ({"en": value} if isinstance(value, str) and value.strip() else {})


def check_entry(folder: Path) -> tuple[dict | None, list[str], list[str]]:
    """-> (index record or None, errors, warnings)."""
    errors: list[str] = []
    warnings: list[str] = []
    archetype = folder.parent.name
    if archetype not in ARCHETYPES:
        return None, ["folder must sit in one of: %s" % ", ".join(ARCHETYPES)], []
    if not SLUG.match(folder.name):
        errors.append("folder name %r: use lowercase letters, digits and dashes (3-60 chars)" % folder.name)
    pkg_path = folder / "workflow.pxwf.json"
    if not pkg_path.is_file():
        return None, errors + ["missing workflow.pxwf.json"], warnings
    if pkg_path.stat().st_size > MAX_WORKFLOW:
        errors.append("workflow.pxwf.json is over 1 MB")
    if sum(p.stat().st_size for p in folder.rglob("*") if p.is_file()) > MAX_FOLDER:
        errors.append("folder is over 6 MB (keep the preview small, no models in the repo)")
    raw = pkg_path.read_text(encoding="utf-8")
    try:
        pkg = json.loads(raw)
    except ValueError as exc:
        return None, errors + ["workflow.pxwf.json is not valid JSON: %s" % exc], warnings
    meta = pkg.get("pixeliate") if isinstance(pkg, dict) else None
    wf = pkg.get("workflow") if isinstance(pkg, dict) else None
    if not isinstance(meta, dict) or not isinstance(wf, dict):
        return None, errors + ['the file must be {"pixeliate": {...}, "workflow": {...API export...}}'], warnings

    # metadata
    if meta.get("standard") != 2:
        errors.append('"standard" must be 2')
    if meta.get("archetype") != archetype:
        errors.append('"archetype" is %r but the folder is %r' % (meta.get("archetype"), archetype))
    name = _langs(meta.get("name"))
    notes = _langs(meta.get("notes"))
    if not name.get("en"):
        errors.append('"name.en" is required (fr / es are welcome)')
    if not notes.get("en") or len(notes["en"]) < 30:
        errors.append('"notes.en" is required: what it does, how long, on which card (30+ chars)')
    for lang in ("fr", "es"):
        if not name.get(lang):
            warnings.append('no "name.%s": the app falls back to English' % lang)
    if not str(meta.get("author") or "").strip():
        errors.append('"author" is required (your name or handle)')
    lic = str(meta.get("licence") or "").strip()
    if lic not in LICENCES_OK:
        errors.append('"licence" (the licence of the workflow file itself) must be one of: %s' % ", ".join(sorted(LICENCES_OK)))
    if not isinstance(meta.get("vram_gb"), (int, float)) or meta["vram_gb"] <= 0:
        errors.append('"vram_gb" is required: the memory the graph needs, in GB (0 for a cloud-only graph is not allowed: use the smallest GPU you tested)')
    minutes = meta.get("minutes")
    if not isinstance(minutes, dict) or not minutes:
        errors.append('"minutes" is required: {"<card>": <minutes>} measured by you, e.g. {"rtx3060_12gb": 4}')
    cloud = meta.get("cloud")
    if cloud is not None and not (isinstance(cloud, dict) and cloud.get("provider") and cloud.get("billing")):
        errors.append('"cloud" is null or {"provider": ..., "billing": ...}')
    classes = {str(n.get("class_type", "")) for n in wf.values() if isinstance(n, dict)}
    if cloud is None and any(CLOUD_NODE.search(c) for c in classes):
        errors.append('the graph has cloud/API nodes (%s) but "cloud" is null: say who is billed and that the prompt leaves the machine'
                      % ", ".join(sorted(c for c in classes if CLOUD_NODE.search(c))))
    if isinstance(cloud, dict) and not any(CLOUD_NODE.search(c) for c in classes):
        warnings.append('"cloud" is set but no cloud node was recognised in the graph')

    # models and custom nodes: prerequisites
    models = meta.get("models")
    if not isinstance(models, list):
        errors.append('"models" is required (an empty list if none): [{"file","folder","licence","url"}]')
        models = []
    for i, model in enumerate(models):
        if not isinstance(model, dict) or not model.get("file") or not model.get("folder"):
            errors.append("models[%d]: needs file and folder (ComfyUI models/ subfolder)" % i)
            continue
        mlic = str(model.get("licence") or "").strip()
        if mlic.lower() in LICENCES_UNKNOWN:
            errors.append("models[%d] %s: licence unknown. Look it up, a gallery entry must say" % (i, model["file"]))
        elif NON_COMMERCIAL.search(mlic):
            warnings.append("models[%d] %s: non-commercial licence (%s): shown with a warning in the index" % (i, model["file"], mlic))
        if not str(model.get("url") or "").startswith("https://"):
            errors.append("models[%d] %s: an https url where to get it is required" % (i, model["file"]))
        download = str(model.get("download") or "").strip()
        if download and not download.startswith("https://"):
            errors.append("models[%d] %s: download must be a direct https link" % (i, model["file"]))
        sha = str(model.get("sha256") or "").strip()
        if sha and not re.fullmatch(r"[0-9a-fA-F]{64}", sha):
            errors.append("models[%d] %s: sha256 must be 64 hex characters" % (i, model["file"]))
    nodes_needed = meta.get("custom_nodes", [])
    if not isinstance(nodes_needed, list):
        errors.append('"custom_nodes" must be a list')
        nodes_needed = []
    for i, item in enumerate(nodes_needed):
        if isinstance(item, str):
            if item not in ("comfyui-pixeliate", "ComfyUI-GGUF"):
                warnings.append('custom_nodes[%d] %r: prefer {"name", "url"} so people can install it' % (i, item))
        elif not (isinstance(item, dict) and item.get("name") and str(item.get("url", "")).startswith("https://")):
            errors.append('custom_nodes[%d]: a name, or {"name", "url": "https://..."}' % i)

    # the graph: same rules as the import window
    try:
        graph = engines.parse_workflow(json.dumps(wf))
        roles, hwarn = engines.detect_roles(graph, None, archetype)
        missing = engines.missing_roles(roles, None, archetype)
    except engines.EngineError as exc:
        return None, errors + ["workflow: %s" % exc], warnings
    if missing:
        errors.append("the graph lacks required px: roles for %r: %s (see docs/pixeliate-workflow-standard.md)"
                      % (archetype, engines.roles_text(missing)))
    benign = ("plusieurs echantillonneurs", "« size »")   # two-stage models, size found by node inputs: nothing to fix
    warnings.extend("graph: %s" % w for w in hwarn if not any(b in w for b in benign))
    params, pwarn = engines.normalize_params(meta.get("params"))
    warnings.extend("params: %s" % w for w in pwarn)
    if SECRET.search(raw):
        errors.append("something looks like a key or a token inside the file: remove it (a workflow is public)")
    if USER_PATH.search(raw):
        errors.append("a personal path (C:\\Users\\..., /home/...) is inside the file: remove it")

    # documentation
    readme = folder / "README.md"
    if not readme.is_file() or len(readme.read_text(encoding="utf-8").strip()) < 200:
        errors.append("README.md is required (200+ chars): what it makes, requirements, how you tested, example output")
    elif "requirement" not in readme.read_text(encoding="utf-8").lower():
        warnings.append('README.md has no "Requirements" section')
    previews = [p for p in (folder / "preview.png", folder / "preview.gif") if p.is_file()]
    if previews:
        if previews[0].stat().st_size > 2_000_000:
            errors.append("preview is over 2 MB")
    elif not (isinstance(meta.get("no_preview"), str) and len(meta["no_preview"]) >= 20):
        warnings.append("no preview.png / preview.gif: show what it produces (<= 2 MB), or say why in no_preview")

    if errors:
        return None, errors, warnings
    record = {
        "id": "%s/%s" % (archetype, folder.name),
        "archetype": archetype,
        "name": name,
        "notes": notes,
        "author": meta["author"],
        "licence": lic,
        "vram_gb": meta["vram_gb"],
        "minutes": minutes,
        "tiers": meta.get("tiers") or [],
        "cloud": cloud,
        "models": models,
        "custom_nodes": nodes_needed,
        "params": [p["id"] for p in params],
        "asks": engines.workflow_asks(graph),
        "path": "community-workflows/%s/%s/workflow.pxwf.json" % (archetype, folder.name),
        "preview": ("community-workflows/%s/%s/%s" % (archetype, folder.name, previews[0].name)) if previews else None,
        "warnings": [w for w in warnings if w.startswith("models[") and "non-commercial" in w],
    }
    return record, errors, warnings


def entries() -> list[Path]:
    out = []
    for arch in ARCHETYPES:
        base = GALLERY / arch
        if base.is_dir():
            out += sorted(p for p in base.iterdir() if p.is_dir() and not p.name.startswith("_"))
    return out


def run_check(strict: bool) -> tuple[list[dict], int]:
    records, bad = [], 0
    for folder in entries():
        rec, errors, warnings = check_entry(folder)
        rel = folder.relative_to(GALLERY).as_posix()
        for e in errors:
            print("ERROR   %s: %s" % (rel, e))
        for w in warnings:
            print("warning %s: %s" % (rel, w))
        if errors or (strict and warnings):
            bad += 1
        elif rec:
            records.append(rec)
            print("ok      %s" % rel)
    return records, bad


def write_index(records: list[dict]) -> None:
    (GALLERY / "index.json").write_text(
        json.dumps({"schema": 1, "entries": records}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = ["# Workflow index", "", "Generated by `python tools/community_workflows.py index`. Do not edit by hand.", ""]
    for arch in ARCHETYPES:
        rows = [r for r in records if r["archetype"] == arch]
        if not rows:
            continue
        lines += ["## %s" % arch, "", "| Workflow | Author | Needs | Time | Licence | Notes |", "|---|---|---|---|---|---|"]
        for r in rows:
            time = ", ".join("%s: %s min" % (k, v) for k, v in r["minutes"].items())
            flags = []
            if r["cloud"]:
                flags.append("online (%s)" % r["cloud"]["provider"])
            if r["asks"]:
                flags.append("asks questions")
            flags += r["warnings"]
            lines.append("| [%s](%s) | %s | %s GB VRAM, %d model(s) | %s | %s | %s |" % (
                r["name"].get("en"), r["path"].replace("community-workflows/", "", 1).rsplit("/", 1)[0],
                r["author"], r["vram_gb"], len(r["models"]), time, r["licence"], "; ".join(flags) or "-"))
        lines.append("")
    (GALLERY / "INDEX.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("check", "index"))
    ap.add_argument("--strict", action="store_true")
    args = ap.parse_args()
    records, bad = run_check(args.strict)
    if args.command == "index" and not bad:
        write_index(records)
        print("index: %d entries" % len(records))
    print("%d ok, %d with problems" % (len(records), bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
