"""Forme du corps depuis la demande (FR, EN, ES), pour le workflow creature generique (2026-12-02).

infer_shape("un chien de feu") -> "quadruped_stocky_small". infer_shape("un slime") -> None : les mots du blob
ne sont pas dans la table, le workflow blob reste la reponse pour eux (et sans mot connu, le defaut du
parametre « shape » sert).

Regles :
  - le texte est mis en minuscules, les accents sont retires, les traits d'union et la ponctuation sont des espaces ;
  - un mot ne compte que s'il est entier (« ver » ne lit pas « vert ») ;
  - la expression la plus longue gagne (« dragon volant » avant « dragon ») ; a longueur egale, l'ordre de la table ;
  - seul un nom de rig_shapes() est renvoye : une forme sans guide ne sort jamais.
"""
from __future__ import annotations

import re
import unicodedata

import px3d_bridge

# (expression, forme). Les expressions sont deja normalisees (minuscules, sans accent, sans trait d'union).
KEYWORDS = (
    # quadrupedes
    ("chien", "quadruped_stocky_small"), ("chat", "quadruped_stocky_small"), ("loup", "quadruped_stocky_small"),
    ("renard", "quadruped_stocky_small"), ("cheval", "quadruped_stocky_small"), ("rat", "quadruped_stocky_small"),
    ("lion", "quadruped_stocky_small"), ("tigre", "quadruped_stocky_small"), ("ours", "quadruped_stocky_small"),
    ("dog", "quadruped_stocky_small"), ("cat", "quadruped_stocky_small"), ("wolf", "quadruped_stocky_small"),
    ("fox", "quadruped_stocky_small"), ("horse", "quadruped_stocky_small"), ("bear", "quadruped_stocky_small"),
    ("tiger", "quadruped_stocky_small"), ("perro", "quadruped_stocky_small"), ("gato", "quadruped_stocky_small"),
    ("lobo", "quadruped_stocky_small"), ("zorro", "quadruped_stocky_small"), ("caballo", "quadruped_stocky_small"),
    ("oso", "quadruped_stocky_small"),
    # serpents et vers
    ("serpent", "serpent_long_long"), ("snake", "serpent_long_long"), ("ver", "serpent_long_long"),
    ("worm", "serpent_long_long"), ("serpiente", "serpent_long_long"), ("chenille", "serpent_long_long"),
    ("caterpillar", "serpent_long_long"), ("couleuvre", "serpent_long_long"), ("vipere", "serpent_long_long"),
    ("viper", "serpent_long_long"),
    # volants
    ("oiseau", "wings_single_narrow"), ("bird", "wings_single_narrow"), ("chauve souris", "wings_single_narrow"),
    ("bat", "wings_single_narrow"), ("pajaro", "wings_single_narrow"), ("murcielago", "wings_single_narrow"),
    ("dragon volant", "wings_single_narrow"), ("flying dragon", "wings_single_narrow"),
    ("papillon", "bugwings_two_broad"), ("abeille", "bugwings_two_broad"), ("butterfly", "bugwings_two_broad"),
    ("bee", "bugwings_two_broad"), ("insecte volant", "bugwings_two_broad"), ("flying insect", "bugwings_two_broad"),
    ("mariposa", "bugwings_two_broad"),
    # poissons
    ("poisson", "fish_plain_long"), ("fish", "fish_plain_long"), ("requin", "fish_plain_long"),
    ("shark", "fish_plain_long"), ("pez", "fish_plain_long"),
    # araignees et insectes a six pattes ou plus
    ("araignee", "spread_multi_limbs_three_pairs"), ("spider", "spread_multi_limbs_three_pairs"),
    ("insecte", "spread_multi_limbs_three_pairs"), ("insect", "spread_multi_limbs_three_pairs"),
    ("scarabee", "spread_multi_limbs_three_pairs"), ("beetle", "spread_multi_limbs_three_pairs"),
    ("crabe", "spread_multi_limbs_three_pairs"), ("crab", "spread_multi_limbs_three_pairs"),
    ("arana", "spread_multi_limbs_three_pairs"),
    # tentacules
    ("pieuvre", "tentacles_multi_four"), ("poulpe", "tentacles_multi_four"), ("octopus", "tentacles_multi_four"),
    ("kraken", "tentacles_multi_four"), ("pulpo", "tentacles_multi_four"),
    # boules
    ("boule", "ball_round_round"), ("ball", "ball_round_round"), ("bille", "ball_round_round"),
    ("orb", "ball_round_round"), ("bola", "ball_round_round"),
    # humanoides
    ("golem", "humanoid_plain_normal"), ("humanoide", "humanoid_plain_normal"), ("humanoid", "humanoid_plain_normal"),
    ("robot", "humanoid_plain_normal"), ("chevalier", "humanoid_plain_normal"), ("knight", "humanoid_plain_normal"),
    ("zombie", "humanoid_plain_normal"), ("squelette", "humanoid_plain_normal"), ("skeleton", "humanoid_plain_normal"),
    # debout a queue, dinosaures, kangourous
    ("dinosaure", "upright_tailed_small"), ("dinosaur", "upright_tailed_small"), ("dino", "upright_tailed_small"),
    ("lezard debout", "upright_tailed_small"), ("kangourou", "upright_tailed_small"),
    ("kangaroo", "upright_tailed_small"), ("dragon", "upright_tailed_small"),
    # hydres, deux tetes
    ("hydre", "heads_twin_twin"), ("hydra", "heads_twin_twin"), ("two heads", "heads_twin_twin"),
    ("deux tetes", "heads_twin_twin"), ("bicephale", "heads_twin_twin"),
    # carapaces
    ("tortue", "armor_hexapod_low"), ("turtle", "armor_hexapod_low"), ("carapace", "armor_hexapod_low"),
    ("tortuga", "armor_hexapod_low"),
    ("armor", "armor_hexapod_low"), ("armure", "armor_hexapod_low"),
)


def _fold(text) -> str:
    """Minuscules, sans accents, ponctuation en espaces, un espace avant et apres (pour lire des mots entiers)."""
    raw = unicodedata.normalize("NFKD", str(text or ""))
    raw = "".join(c for c in raw if not unicodedata.combining(c)).lower()
    return " " + re.sub(r"[^a-z0-9]+", " ", raw).strip() + " "


_BY_LENGTH = sorted(KEYWORDS, key=lambda item: -len(item[0]))     # stable : a longueur egale, l'ordre de la table


def infer_shape(text) -> str | None:
    """La forme de corps que la demande nomme, ou None (aucun mot connu, ou une forme sans guide)."""
    padded = _fold(text)
    if padded.strip() == "":
        return None
    for phrase, shape in _BY_LENGTH:
        if (" %s " % phrase) in padded:
            return shape if shape in px3d_bridge.rig_shapes() else None
    return None
