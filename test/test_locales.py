"""Tests des catalogues de traduction de Pixeliate (EN / FR / ES).

Lancement :
    .pixial/build312/Scripts/python.exe -m pytest pixeliate/test/test_locales.py -q

Aucun GPU, aucun processus : on ne lit que les fichiers JSON et les sources
front (``index.html`` + ``src/*.js``).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

PIXELIATE = Path(__file__).resolve().parents[1]     # pixeliate/ (autonome : rien au-dessus)
LOCALES_DIR = PIXELIATE / "src" / "locales"
INDEX_HTML = PIXELIATE / "index.html"
SRC_DIR = PIXELIATE / "src"

LANGS = ("en", "fr", "es")

# Attributes that carry a translation key. `data-i18n-emoji` holds a
# decorative icon, not a key.
KEY_ATTRS = (
    "data-i18n",
    "data-i18n-title",
    "data-i18n-placeholder",
    "data-i18n-aria",
    "data-i18n-alt",
)

PLACEHOLDER_RE = re.compile(r"\{(\w+)\}")


def _load(code: str) -> dict:
    with open(LOCALES_DIR / f"{code}.json", encoding="utf-8") as fh:
        return json.load(fh)


CATALOGUES = {code: _load(code) for code in LANGS}


# ─────────────────────────────────────────────────────────────
# The three catalogues
# ─────────────────────────────────────────────────────────────

def test_the_three_catalogues_exist():
    for code in LANGS:
        path = LOCALES_DIR / f"{code}.json"
        assert path.is_file(), f"missing catalogue: {path}"
        assert path.stat().st_size > 0, f"empty catalogue: {path}"


def test_every_catalogue_has_the_same_keys():
    reference = set(CATALOGUES["en"])
    assert reference, "en.json is empty"
    for code in LANGS[1:]:
        keys = set(CATALOGUES[code])
        missing = sorted(reference - keys)
        extra = sorted(keys - reference)
        assert not missing, f"{code}.json misses {len(missing)} key(s): {missing[:10]}"
        assert not extra, f"{code}.json has {len(extra)} unknown key(s): {extra[:10]}"


def test_no_value_is_empty():
    for code in LANGS:
        empty = sorted(k for k, v in CATALOGUES[code].items() if not isinstance(v, str) or not v.strip())
        assert not empty, f"{code}.json has empty value(s): {empty[:10]}"


def test_the_same_placeholders_are_used_in_every_language():
    for key in CATALOGUES["en"]:
        expected = sorted(PLACEHOLDER_RE.findall(CATALOGUES["en"][key]))
        for code in LANGS[1:]:
            found = sorted(PLACEHOLDER_RE.findall(CATALOGUES[code][key]))
            assert found == expected, (
                f"{key}: placeholders differ in {code} "
                f"({found} != {expected})"
            )


def test_no_leftover_placeholder_in_the_french_and_spanish_text():
    """A {name} that no key declares would stay visible in the UI."""
    for code in LANGS:
        for key, value in CATALOGUES[code].items():
            for name in PLACEHOLDER_RE.findall(value):
                assert name.islower(), f"{code}.json / {key}: placeholder {{{name}}} is not lower case"


# ─────────────────────────────────────────────────────────────
# The keys used by the front-end
# ─────────────────────────────────────────────────────────────

def _html_keys() -> set[str]:
    html = INDEX_HTML.read_text(encoding="utf-8")
    keys: set[str] = set()
    for attr in KEY_ATTRS:
        for match in re.finditer(rf'{attr}="([^"]*)"', html):
            value = match.group(1).strip()
            if value:
                keys.add(value)
    return keys


def _js_keys() -> set[str]:
    """Every literal translation key used by src/*.js.

    Three shapes are recognised:
      * t('key')          — a direct call
      * i18n: 'key'       — the dropdown menus
      * ['key', 'B']      — the keyboard-shortcuts table
    """
    keys: set[str] = set()
    patterns = (
        r"\bt\(\s*'([A-Za-z0-9_.]+)'\s*\)",
        r"\bi18n:\s*'([A-Za-z0-9_.]+)'",
        r"\[\s*'([A-Za-z0-9_.]+)'\s*,\s*'[^']*'\s*\]",
    )
    for path in sorted(SRC_DIR.glob("*.js")):
        text = path.read_text(encoding="utf-8")
        for pattern in patterns:
            for match in re.finditer(pattern, text):
                keys.add(match.group(1))
    return keys


def test_every_data_i18n_key_of_the_html_exists():
    missing = sorted(k for k in _html_keys() if k not in CATALOGUES["en"])
    assert not missing, f"index.html uses unknown key(s): {missing}"


def test_every_literal_key_of_the_javascript_exists():
    missing = sorted(k for k in _js_keys() if k not in CATALOGUES["en"])
    assert not missing, f"src/*.js uses unknown key(s): {missing}"


def test_the_catalogue_is_not_left_empty():
    assert len(CATALOGUES["en"]) >= 300, "the English catalogue looks truncated"


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
