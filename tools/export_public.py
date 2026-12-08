#!/usr/bin/env python3
"""Export a clean copy of pixeliate/ that is safe to publish. Nothing in the source tree is changed or deleted.

    python tools/export_public.py --out E:/somewhere/pixeliate-public
    python tools/export_public.py --scan-only          # only report what would block a publication
    python tools/export_public.py --update E:/somewhere/pixeliate   # sync an existing clone, keep its .git

1. copies the tree, leaving out build output, local work, personal experiments and the old model-loading scripts
   (see EXCLUDE_DIRS / TEST_ALLOW below);
2. scans every copied text file for personal paths, user names and secrets, and REFUSES (exit 1, nothing left in
   --out) if it finds one. Fix the source, run again.

First publication: `git init` inside the exported folder, commit, add the empty GitHub repository as `origin`,
push. The exported folder has no history, so no old commit can leak anything.
After that, never empty the clone: `--update` copies what changed, deletes what left, and keeps `.git`;
read `git status` there, then commit on a branch and open a pull request (docs/MAINTAINING.md).
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

EXCLUDE_DIRS = {".git", "node_modules", "dist", "target", "temp", "test-results", ".pytest_cache", "__pycache__",
                "public_assets", "pixeliate", "pixeliate_jobs", "_user", ".venv", "_public_export"}
EXCLUDE_PATHS = ("src-tauri/models/",)               # model weights (folders linked to the author's disks): never exported
MODEL_SUFFIXES = {".safetensors", ".ckpt", ".gguf", ".pt", ".pth", ".onnx", ".bin", ".npz", ".npy"}
MAX_BYTES = 10_000_000                              # nothing bigger than this is published without a decision
EXCLUDE_FILES = {".env", ".env.local", "src-tauri/sidecar/_test_sprite_sidecar.py"}
KEEP_IN = {"src-tauri/runtime/README.md"}           # src-tauri/runtime/* is built, not published
# test/: only what runs without a model, plus its support files. The bake_*/analyze_* scripts are author experiments.
TEST_ALLOW = {"conftest.py", "pytest.ini", "test_engines.py", "test_slots.py", "test_px_archetypes.py",
              "test_community_workflows.py", "test_locales.py", "test_nodepack.py", "test_gen_jobs.py",
              "test_jobs.py", "test_comfy_locate.py", "test_px3d_lotA.py", "test_px3d_lotB.py", "test_retouch.py",
              "test_bump_version.py", "test_video_cleanup.py", "test_element_looks.py", "test_setup_github.py",
              "test_install_report.py", "test_export_update.py", "test_build_runtime.py", "test_cross_platform.py",
              "test_px3d_rig.py", "test_shape_words.py", "test_compare_rig_video.py", "test_py3d_package.py"}
TEXT_SUFFIXES = {".py", ".js", ".mjs", ".ts", ".rs", ".json", ".md", ".toml", ".yml", ".yaml", ".html", ".css",
                 ".txt", ".bat", ".ps1", ".cfg", ".ini"}

# what must never be published
PERSONAL = [
    (re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+(?!(?:you|your|name|username|user|someone|bob|alice|me|\.\.\.|<)\b)(?!\.\.\.)[A-Za-z0-9_.-]+", re.I),
     "a user profile path"),
    (re.compile(r"33674|Maximilien", re.I), "a user name"),
    (re.compile(r"\b[A-Z]:[\\/]+(?:Pixeliate|PixelAI-storage|hf_cache|PixelAI)\b", re.I), "a path on the author's disk"),
    (re.compile(r"(?:sk|hf|ghp|glpat|xox[bp])[-_][A-Za-z0-9]{20,}"), "a token"),
    (re.compile(r"AIza[0-9A-Za-z_-]{30,}"), "a Google key"),
    (re.compile(r"(?:api[_-]?key|secret|password)\"?\s*[:=]\s*[\"'][A-Za-z0-9_\-]{20,}[\"']", re.I), "a key or password"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "a private key"),
    # the shape references are internal only: no name, path or file of them may ship
    (re.compile(r"pok[eé]mon|pokeapi|shape_ref|bulbasaur|pikachu|charmander|squirtle|digimon|digi-api|agumon|yo-?kai|jibanyan|whisper\.png", re.I), "a third-party franchise reference"),
]
# files where an author-machine path is a documented CANDIDATE for auto-detection (never a default)
CANDIDATE_FILES = {"src-tauri/jobs/comfy_locate.py", "src-tauri/jobs/interp_server.py"}
# the scanner and the gallery checker name the patterns they look for
SELF = {"tools/export_public.py", "tools/community_workflows.py", "test/test_community_workflows.py"}
CANDIDATE_OK = re.compile(r"[A-Z]:[\\/]+(?:ComfyUI|tools|hf_cache|PixelAI-storage)", re.I)


def keep(rel: str, path: Path) -> bool:
    parts = rel.split("/")
    if rel.startswith(EXCLUDE_PATHS):
        return False
    if any(p in EXCLUDE_DIRS for p in parts[:-1]) or rel in EXCLUDE_FILES or parts[-1] in EXCLUDE_FILES:
        return False
    if rel.startswith("src-tauri/runtime/"):
        return rel in KEEP_IN
    if parts[0] == "test" and len(parts) >= 2:
        return len(parts) == 2 and parts[1] in TEST_ALLOW
    if parts[0] == "e2e" and parts[1:2] in (["helpers"],):
        return True
    if parts[0] == "e2e" and "screenshots" in parts[-1]:
        return False
    return True


def files() -> list[Path]:
    out = []
    for path in sorted(ROOT.rglob("*")):
        if path.is_file() or path.is_symlink():
            rel = path.relative_to(ROOT).as_posix()
            if path.is_symlink():
                continue
            if keep(rel, path):
                out.append(path)
    return out


def scan(paths: list[Path]) -> list[str]:
    problems = []
    for path in paths:
        rel = path.relative_to(ROOT).as_posix()
        if path.suffix.lower() in MODEL_SUFFIXES:
            problems.append("%s: a model or data weight file, never published" % rel)
            continue
        try:
            if path.stat().st_size > MAX_BYTES:
                problems.append("%s: %d MB, over the %d MB limit" % (rel, path.stat().st_size // 1_000_000, MAX_BYTES // 1_000_000))
                continue
        except OSError:
            continue
        if rel in SELF:
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES and path.name not in {"LICENSE", "NOTICE", ".gitignore"}:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for pattern, what in PERSONAL:
                m = pattern.search(line)
                if not m:
                    continue
                if rel in CANDIDATE_FILES and CANDIDATE_OK.search(m.group(0)) and "candidate" in text.lower():
                    continue
                problems.append("%s:%d: %s (%s)" % (rel, lineno, what, line.strip()[:90]))
    return problems


def update(selected: list[Path], repo: Path) -> dict[str, list[str]]:
    """Bring an existing clone of the public repository in line with the selection, keeping its .git.

    Files that changed or are new are copied; files the clone tracks but the selection no longer has are
    deleted. Nothing outside the clone is touched, nothing is committed: read `git status` there, then commit.
    """
    import subprocess
    want = {path.relative_to(ROOT).as_posix(): path for path in selected}
    tracked = subprocess.run(["git", "-C", str(repo), "ls-files", "-z"], capture_output=True, text=True,
                             check=True).stdout.split("\0")
    report = {"added": [], "changed": [], "deleted": []}
    for rel, src in want.items():
        dest = repo / rel
        if not dest.exists():
            report["added"].append(rel)
        elif dest.read_bytes() != src.read_bytes():
            report["changed"].append(rel)
        else:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
    for rel in tracked:
        if rel and rel not in want and (repo / rel).is_file():
            (repo / rel).unlink()
            report["deleted"].append(rel)
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", help="folder to create (must be empty or missing, outside pixeliate/)")
    ap.add_argument("--update", help="an existing clone of the public repository: sync the files, keep its .git")
    ap.add_argument("--scan-only", action="store_true")
    args = ap.parse_args(argv)
    selected = files()
    problems = scan(selected)
    print("%d files selected, %d blocking findings" % (len(selected), len(problems)))
    for p in problems[:80]:
        print("BLOCK  " + p)
    if len(problems) > 80:
        print("... and %d more" % (len(problems) - 80))
    if problems:
        return 1
    if args.update:
        repo = Path(args.update).resolve()
        if ROOT in repo.parents or repo == ROOT:
            sys.exit("--update must be outside pixeliate/")
        if not (repo / ".git").exists():
            sys.exit("%s is not a git clone (no .git): use --out for a new folder" % repo)
        report = update(selected, repo)
        for kind in ("added", "changed", "deleted"):
            for rel in report[kind]:
                print("%-8s %s" % (kind, rel))
        print("%d added, %d changed, %d deleted in %s (nothing committed)"
              % (len(report["added"]), len(report["changed"]), len(report["deleted"]), repo))
        return 0
    if args.scan_only or not args.out:
        return 0
    out = Path(args.out).resolve()
    if ROOT in out.parents or out == ROOT:
        sys.exit("--out must be outside pixeliate/")
    if out.exists() and any(out.iterdir()):
        sys.exit("%s is not empty" % out)
    for path in selected:
        dest = out / path.relative_to(ROOT)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)
    print("exported to %s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
