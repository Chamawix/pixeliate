"""Conftest de la suite Pixeliate (autonome, 2026-11-30).

  ROOT      : le dossier pixeliate/ (le parent de test/). Rien n'est cherche plus haut.
  JOBS_DIR  : ROOT/src-tauri/jobs, ajoute a sys.path (engines, gen_jobs, run_job, comfy_live...).
  TEST_DIR  : ce dossier (test/), ajoute a sys.path (les tests s'importent entre eux).

Marqueur  @pytest.mark.research  : le test a besoin de l'arbre de recherche (experiments/...,
pixelrig/...). Il est SAUTE quand il n'y en a pas (px_paths.research_dir() is None), avec la raison
ecrite : c'est le meme critere que capabilities.research.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
JOBS_DIR = ROOT / "src-tauri" / "jobs"
TEST_DIR = Path(__file__).resolve().parent
for _p in (JOBS_DIR, TEST_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import px_paths  # noqa: E402

RESEARCH_SKIP = "arbre de recherche absent (PIXELIATE_RESEARCH_DIR) : test de la recherche, sauté"


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "research: needs the research tree (experiments/...); skipped when it is not there")


def pytest_collection_modifyitems(config, items):
    if px_paths.research_dir() is not None:
        return
    skip = pytest.mark.skip(reason=RESEARCH_SKIP)
    for item in items:
        if "research" in item.keywords:
            item.add_marker(skip)
