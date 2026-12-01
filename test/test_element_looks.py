"""with_element: the element's look is spelled out, so Krea2 does not copy the grey clay of the guide."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src-tauri" / "jobs"))
import gen_jobs  # noqa: E402


def test_fire_adds_the_colours():
    out = gen_jobs.with_element("a cute slime with two big eyes", "feu")
    assert out.startswith("a cute slime with two big eyes: ") and "orange-red magma" in out


def test_no_element_or_unknown_leaves_the_words_alone():
    for element in (None, "", "none", "inconnu"):
        assert gen_jobs.with_element("a slime", element) == "a slime"


def test_an_empty_description_still_gets_a_subject():
    assert gen_jobs.with_element("", "eau").startswith("a small cute monster: ") and "blue" in gen_jobs.with_element("", "eau")


def test_every_element_of_the_interpreter_has_a_look():
    catalogue = (ROOT / "assets" / "interp" / "catalogue.json").read_text(encoding="utf-8")
    for element in ("acide", "feu", "eclair", "eau", "glace", "plante", "roche", "air", "lumiere", "tenebres"):
        assert element in gen_jobs.ELEMENT_LOOKS
        assert '"%s"' % element in catalogue
