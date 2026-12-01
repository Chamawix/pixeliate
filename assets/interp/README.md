# Catalogue de l'interpréteur (fourni avec Pixeliate)

`catalogue.json` : les espèces, leurs classes (biped, blob, quadruped…), les éléments et les mots
qui les désignent. C'est la copie du fichier `experiments/pixel_readability/charpipe/interpreter/catalogue.json`
(généré par `build_catalogue.py` de l'arbre de recherche), copié à l'identique.

Il sert à la lecture de la demande dans le chat (job `interpret`, moteur « rules ») quand l'arbre de
recherche n'est pas là. Avec l'arbre, Pixeliate utilise le catalogue de l'arbre (même contenu).

Made by the Pixeliate project, same licence as the app (AGPL-3.0-or-later). Pas de modèle, pas d'image.
