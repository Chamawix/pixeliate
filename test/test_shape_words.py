"""La forme du corps depuis la demande (shape_words.infer_shape), FR / EN / ES, accents, specificite (2026-12-02).

  1. la table : chaque mot FR, EN et ES du plan donne la bonne forme (accents retires, traits d'union, majuscules)
  2. la specificite : « dragon volant » avant « dragon », « insecte volant » avant « insecte »
  3. les mots entiers : « verre » ne lit pas « ver », « verte » ne lit pas « ver »
  4. sans mot connu (slime, gelee, blob, texte vide, None) : None
  5. chaque valeur de la table est une forme qui existe (rig_shapes) ; une forme absente des guides ne sort jamais

Aucun GPU, aucun interpreteur d'Idol : rien que le texte et les dossiers de assets/guides.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]          # pixeliate/
JOBS_DIR = ROOT / "src-tauri" / "jobs"
if str(JOBS_DIR) not in sys.path:
    sys.path.insert(0, str(JOBS_DIR))

import px3d_bridge  # noqa: E402
import shape_words  # noqa: E402

QUAD = "quadruped_stocky_small"
SERPENT = "serpent_long_long"
WINGS = "wings_single_narrow"
BUGWINGS = "bugwings_two_broad"
FISH = "fish_plain_long"
SPIDER = "spread_multi_limbs_three_pairs"
TENTACLES = "tentacles_multi_four"
BALL = "ball_round_round"
HUMANOID = "humanoid_plain_normal"
UPRIGHT = "upright_tailed_small"
HEADS = "heads_twin_twin"
ARMOR = "armor_hexapod_low"


@pytest.mark.parametrize("text, shape", [
    # francais, avec et sans accents
    ("un chien", QUAD), ("une chatte", None), ("un chat", QUAD), ("un loup gris", QUAD), ("un renard", QUAD),
    ("un cheval", QUAD), ("un serpent", SERPENT), ("un ver géant", SERPENT), ("une chenille", SERPENT),
    ("un oiseau", WINGS), ("une chauve-souris", WINGS), ("une chauve souris", WINGS),
    ("un papillon bleu", BUGWINGS), ("une abeille", BUGWINGS), ("un insecte volant", BUGWINGS),
    ("un poisson", FISH), ("un requin", FISH), ("une araignée géante", SPIDER), ("un scarabée", SPIDER),
    ("un crabe", SPIDER), ("un insecte", SPIDER), ("une pieuvre", TENTACLES), ("un poulpe", TENTACLES),
    ("une boule", BALL), ("une bille", BALL), ("un golem", HUMANOID), ("un squelette", HUMANOID),
    ("un chevalier", HUMANOID), ("un zombie", HUMANOID), ("un dinosaure", UPRIGHT), ("un kangourou", UPRIGHT),
    ("un lézard debout", UPRIGHT), ("une hydre", HEADS), ("une tortue", ARMOR), ("une carapace", ARMOR),
    ("un dragon", UPRIGHT), ("un dragon volant", WINGS),
    # anglais
    ("a dog", QUAD), ("a cat", QUAD), ("a wolf", QUAD), ("a fox", QUAD), ("a horse", QUAD), ("a rat", QUAD),
    ("a snake", SERPENT), ("a worm", SERPENT), ("a caterpillar", SERPENT), ("a bird", WINGS), ("a bat", WINGS),
    ("a flying dragon", WINGS), ("a butterfly", BUGWINGS), ("a bee", BUGWINGS), ("a flying insect", BUGWINGS),
    ("a fish", FISH), ("a shark", FISH), ("a spider", SPIDER), ("a beetle", SPIDER), ("a crab", SPIDER),
    ("an octopus", TENTACLES), ("a kraken", TENTACLES), ("a ball", BALL), ("an orb", BALL), ("a golem", HUMANOID),
    ("a robot", HUMANOID), ("a knight", HUMANOID), ("a skeleton", HUMANOID), ("a dinosaur", UPRIGHT),
    ("a kangaroo", UPRIGHT), ("a two heads monster", HEADS), ("a hydra", HEADS), ("a turtle", ARMOR),
    ("a dragon", UPRIGHT),
    # espagnol
    ("un perro", QUAD), ("un gato", QUAD), ("un lobo", QUAD), ("una serpiente", SERPENT), ("un pájaro", WINGS),
    ("un murciélago", WINGS), ("una mariposa", BUGWINGS), ("un pez", FISH), ("una araña", SPIDER), ("un pulpo", TENTACLES),
    ("una bola", BALL), ("un caballo", QUAD), ("una tortuga", ARMOR), ("un oso", QUAD),
])
def test_table_lit_la_forme_dans_les_trois_langues(text, shape):
    # les cas « None » de la liste : des mots que la table ne connait pas (le blob les garde)
    expected = shape
    if shape is None:
        assert shape_words.infer_shape(text) is None, text
        return
    assert shape_words.infer_shape(text) == expected, text


@pytest.mark.parametrize("text, shape", [
    ("UN CHIEN", QUAD), ("Une ARAIGNÉE", SPIDER), ("une  chauve-souris !", WINGS), ("un dragon, volant", WINGS),
    ("Un Dragon.", UPRIGHT), ("l'araignée", SPIDER),
])
def test_majuscules_accents_et_ponctuation(text, shape):
    assert shape_words.infer_shape(text) == shape, text


@pytest.mark.parametrize("text, shape", [
    ("un dragon volant", WINGS),          # « dragon volant » (14 caracteres) avant « dragon »
    ("un dragon", UPRIGHT),               # un dragon tout seul : debout a queue
    ("un insecte volant", BUGWINGS),      # avant « insecte » (araignee, six pattes)
    ("un insecte", SPIDER),
    ("a flying dragon", WINGS),
    ("une chauve-souris dragon", WINGS),  # la plus longue expression (« chauve souris ») gagne sur « dragon »
])
def test_la_plus_specifique_gagne(text, shape):
    assert shape_words.infer_shape(text) == shape, text


@pytest.mark.parametrize("text", [
    "verre", "une herbe verte", "vertige", "chatte", "orbite", "bouleau", "ballon de plage",
])
def test_seuls_les_mots_entiers_comptent(text):
    # « ver » ne lit pas « verre » ni « verte » ; « orb » ne lit pas « orbite » ; « boule » ne lit pas « bouleau »
    # (« ballon » non plus). « chatte » n'est pas « chat ». Ces textes n'ont aucun mot entier de la table.
    assert shape_words.infer_shape(text) is None, text


@pytest.mark.parametrize("text", [
    "un slime", "une gelée", "un blob", "un mound", "a slime with big eyes", "quelque chose de rose",
    "", "   ", None,
])
def test_sans_mot_connu_c_est_none(text):
    assert shape_words.infer_shape(text) is None


def test_chaque_valeur_de_la_table_est_une_forme_qui_existe():
    shapes = set(px3d_bridge.rig_shapes())
    assert shapes, "aucune forme : assets/guides introuvable"
    for phrase, shape in shape_words.KEYWORDS:
        assert shape in shapes, (phrase, shape)
        assert phrase == shape_words._fold(phrase).strip(), phrase      # expressions deja normalisees


def test_une_forme_absente_des_guides_ne_sort_jamais(monkeypatch):
    monkeypatch.setattr(px3d_bridge, "rig_shapes", lambda: [])
    assert shape_words.infer_shape("un chien") is None
    monkeypatch.setattr(px3d_bridge, "rig_shapes", lambda: [QUAD])
    assert shape_words.infer_shape("un chien") == QUAD
    assert shape_words.infer_shape("une araignée") is None
