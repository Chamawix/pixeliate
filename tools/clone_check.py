"""Verifie que pixeliate/ se suffit a lui-meme (publication seule, 2026-11-30).

  1. Copie pixeliate/ dans un dossier temporaire HORS du depot (sans node_modules, target, dist, .git,
     temp, test-results, public_assets, __pycache__).
  2. Force l'absence de l'arbre de recherche et de ComfyUI : PIXELIATE_RESEARCH_DIR et PIXELIATE_COMFY_ROOT
     pointent vers des chemins qui n'existent pas ; PIXELIATE_USER_DIR va dans le dossier temporaire.
  3. Lance pytest sur les fichiers de jobs (test_engines test_slots test_px_archetypes
     test_community_workflows test_locales test_nodepack test_gen_jobs test_jobs test_comfy_locate) dans cette copie.
  4. node --check sur chaque src/*.js.
  5. Refuse le code qui remonte au-dessus de pixeliate/ (parents[2], parents[3], pixelrig) dans les jobs.

Usage : python tools/clone_check.py            (depuis pixeliate/ ou d'ailleurs)
Code de sortie : 0 si tout passe, 1 sinon.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
EXCLUDE = {"node_modules", "target", "dist", ".git", "temp", "test-results", "public_assets", "__pycache__"}
TEST_FILES = [
    "test_engines", "test_slots", "test_px_archetypes", "test_community_workflows",
    "test_locales", "test_nodepack", "test_gen_jobs", "test_jobs", "test_comfy_locate",
    "test_px3d_lotA", "test_retouch", "test_bump_version", "test_video_cleanup", "test_element_looks", "test_px3d_lotB",
    "test_px3d_rig", "test_shape_words", "test_compare_rig_video", "test_py3d_package",
    "test_setup_github", "test_install_report", "test_build_runtime", "test_cross_platform", "test_export_update",
]
# Ce qui ne doit plus remonter au-dessus de pixeliate/ (ou dependre de l'arbre de recherche) dans l'app.
FORBIDDEN = [r"parents\[2\]", r"parents\[3\]", r"import pixelrig", r"from pixelrig"]


def _ignore(_dir, names):
    return [n for n in names if n in EXCLUDE]


def copy_clone(dest: Path) -> Path:
    target = dest / "pixeliate"
    shutil.copytree(ROOT, target, ignore=_ignore)
    return target


def hermetic_env(dest: Path) -> dict:
    """L'environnement de la copie : aucun PIXELIATE_* herite, seulement ce qui isole le test."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("PIXELIATE_")}
    env.update({
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
        "PIXELIATE_RESEARCH_DIR": str(dest / "no-research-tree"),
        "PIXELIATE_COMFY_ROOT": str(dest / "no-comfyui"),
        "PIXELIATE_USER_DIR": str(dest / "user"),
    })
    return env


def check_forbidden(clone: Path) -> list[str]:
    problems = []
    for path in sorted((clone / "src-tauri" / "jobs").glob("*.py")) + sorted((clone / "comfyui-pixeliate").glob("*.py")):
        text = path.read_text(encoding="utf-8", errors="replace")
        for pattern in FORBIDDEN:
            if re.search(pattern, text):
                problems.append("%s : « %s »" % (path.relative_to(clone).as_posix(), pattern))
    return problems


def run_pytest(clone: Path, env: dict) -> int:
    files = ["test/%s.py" % name for name in TEST_FILES]
    cmd = [sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider"] + files
    print("[clone] pytest (%d fichiers) dans %s" % (len(files), clone))
    return subprocess.run(cmd, cwd=str(clone), env=env).returncode


def run_node_check(clone: Path, env: dict) -> int:
    node = shutil.which("node")
    if node is None:
        print("[clone] node introuvable : impossible de vérifier src/*.js")
        return 1
    failures = 0
    for js in sorted((clone / "src").glob("*.js")):
        result = subprocess.run([node, "--check", str(js)], capture_output=True, text=True, env=env)
        if result.returncode:
            failures += 1
            print("[clone] node --check KO : %s\n%s" % (js.name, result.stderr.strip()[-800:]))
        else:
            print("[clone] node --check OK : %s" % js.name)
    return 1 if failures else 0


def main() -> int:
    dest = Path(tempfile.mkdtemp(prefix="pixeliate_clone_"))      # hors du depot
    print("[clone] copie de pixeliate/ dans %s" % dest)
    try:
        clone = copy_clone(dest)
        env = hermetic_env(dest)
        problems = check_forbidden(clone)
        for p in problems:
            print("[clone] remontée interdite : %s" % p)
        pytest_rc = run_pytest(clone, env)
        node_rc = run_node_check(clone, env)
        failed = bool(problems) or pytest_rc != 0 or node_rc != 0
        print("[clone] %s (remontées : %d, pytest : %s, node --check : %s)"
              % ("ECHEC" if failed else "OK", len(problems),
                 "OK" if pytest_rc == 0 else "KO (code %d)" % pytest_rc,
                 "OK" if node_rc == 0 else "KO"))
        return 1 if failed else 0
    finally:
        shutil.rmtree(dest, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
