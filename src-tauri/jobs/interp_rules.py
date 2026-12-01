"""Catalogue + moteur de regles de l'interpreteur (CPU, aucun modele).

Les regles viennent de `experiments/pixel_readability/charpipe/interpreter/bench.py`
(arbre de recherche, s'il est la). Sans lui (app autonome) : la copie locale des regles
(_FallbackRules) et le catalogue fourni dans assets/interp/catalogue.json (le meme fichier).
bench.py lit `INTERP_TESTS` a l'import : on l'importe avec un garde-fou (un
INTERP_TESTS qui ne pointe pas sur un fichier existant ferait echouer l'import)
et, si l'import echoue quand meme, on retombe sur une copie locale du meme code
de regles (_FallbackRules) pour que le job interprete ne casse jamais.
"""
from __future__ import annotations

import difflib
import importlib.util
import json
import os
import re
import sys
import unicodedata
from pathlib import Path

import px_paths

_RESEARCH = px_paths.research_dir()
INTERP_DIR = (_RESEARCH / "experiments" / "pixel_readability" / "charpipe" / "interpreter") if _RESEARCH else None
_BUNDLED_CATALOGUE = px_paths.pixeliate_root() / "assets" / "interp" / "catalogue.json"
CATALOGUE_PATH = (INTERP_DIR / "catalogue.json") if (INTERP_DIR and (INTERP_DIR / "catalogue.json").is_file()) \
    else _BUNDLED_CATALOGUE

_CATALOGUE = None
_ENGINE = None


def catalogue():
    global _CATALOGUE
    if _CATALOGUE is None:
        _CATALOGUE = json.loads(CATALOGUE_PATH.read_text(encoding="utf-8"))
    return _CATALOGUE


def species_ids():
    return list(catalogue()["species"])


def element_ids():
    return list(catalogue()["elements"])


def species_info(species):
    """{class, status, base} du catalogue, ou None si l'espece est inconnue."""
    v = catalogue()["species"].get(species)
    if not isinstance(v, dict):
        return None
    return {"class": v.get("class"), "status": v.get("status"), "base": v.get("base")}


def _import_bench():
    if INTERP_DIR is None:
        raise ImportError("arbre de recherche absent (PIXELIATE_RESEARCH_DIR)")
    path = INTERP_DIR / "bench.py"
    if not path.is_file():
        raise ImportError("bench.py introuvable : %s" % path)
    saved = os.environ.get("INTERP_TESTS")
    default = INTERP_DIR / "tests_fr.jsonl"
    if saved is None or not (INTERP_DIR / saved).is_file():
        os.environ["INTERP_TESTS"] = default.name
    try:
        spec = importlib.util.spec_from_file_location("pixeliate_interp_bench", path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module
    finally:
        if saved is None:
            os.environ.pop("INTERP_TESTS", None)
        else:
            os.environ["INTERP_TESTS"] = saved


class _FallbackRules:
    """Copie locale du code de regles de bench.py (utilisee si l'import echoue)."""

    OBJ_WORDS = ["epee", "coffre", "potion", "bouclier", "arc", "amulette", "bague", "anneau", "baton",
                 "sceptre", "couronne", "armure", "casque", "hache", "lance", "dague", "livre", "grimoire",
                 "cle", "lanterne", "gemme", "bombe", "fleche", "marteau"]
    CHAR_WORDS = ["chevalier", "archere", "archer", "elfe", "mage", "sorcier", "sorciere", "guerrier",
                  "guerriere", "dresseur", "dresseuse", "voleur", "voleuse", "pretre", "pretresse",
                  "paladin", "ninja", "princesse", "prince", "roi", "reine", "villageois", "marchand"]

    def __init__(self, cat):
        self.species = cat["species"]
        self.elements = cat["elements"]
        self.alias = sorted(((self.norm(a), sid) for sid, v in self.species.items()
                             for a in v["aliases"] + [sid]), key=lambda t: -len(t[0]))
        self.ealias = sorted(((self.norm(a), e) for e, v in self.elements.items()
                              for a in v + [e]), key=lambda t: -len(t[0]))
        words = {w for a, _ in self.alias + self.ealias for w in a.split()}
        words |= set(self.OBJ_WORDS) | set(self.CHAR_WORDS)
        self.vocab = sorted(words)
        self.vocab_set = set(words)

    @staticmethod
    def norm(s):
        s = unicodedata.normalize("NFKD", s.lower())
        s = "".join(c for c in s if not unicodedata.combining(c))
        s = re.sub(r"[^a-z0-9' -]", " ", s).replace("'", " ")
        return " ".join(s.split())

    def fix_typos(self, t):
        out = []
        for w in t.split():
            if len(w) >= 4 and w not in self.vocab_set:
                cand = difflib.get_close_matches(w, self.vocab, n=1, cutoff=0.75)
                w2 = cand[0] if cand else w
                if w2 not in self.vocab_set and w.endswith(("s", "x")):
                    w2 = w[:-1]
                w = w2
            elif w.endswith(("s", "x")) and w[:-1] in self.vocab_set:
                w = w[:-1]
            out.append(w)
        return " ".join(out)

    @staticmethod
    def first_hit(t, table):
        best = None
        for a, k in table:
            m = re.search(r"(^| )" + re.escape(a) + r"s?( |$)", t)
            if m and (best is None or m.start() < best[0]):
                best = (m.start(), k)
        return best

    def rules(self, text):
        t = self.fix_typos(self.norm(text))
        sp = self.first_hit(t, self.alias)
        el = self.first_hit(t, self.ealias)
        obj = self.first_hit(t, [(w, "objet") for w in self.OBJ_WORDS])
        ch = self.first_hit(t, [(w, "personnage") for w in self.CHAR_WORDS])
        kind = "monstre"
        starts = [(x[0], x[1]) for x in (obj, ch) if x]
        if starts and (sp is None or min(starts)[0] < sp[0]):
            kind = min(starts)[1]
        if kind != "monstre":
            species = "none"
        elif sp:
            species = sp[1]
        else:
            species = "absent"
        return {"kind": kind, "species": species, "element": el[1] if el else "none"}


def rules_engine():
    """(rules(text) -> dict, libelle de la source) ; bench.py d'abord, copie locale sinon."""
    global _ENGINE
    if _ENGINE is None:
        try:
            module = _import_bench()
            _ENGINE = (module.rules, "bench.py")
        except Exception as exc:
            _ENGINE = (_FallbackRules(catalogue()).rules, "copie locale de bench.py (%s)" % exc)
    return _ENGINE


def fallback_rules(text):
    """Regles issues de la copie locale du code de bench.py."""
    return _FallbackRules(catalogue()).rules(text)


def rules(text):
    fn, _label = rules_engine()
    return fn(text)
