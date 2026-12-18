# Standard de workflow Pixeliate, v2

> Traduction de la v2 ; en cas de doute, la version anglaise fait foi. Voir [pixeliate-workflow-standard.md](pixeliate-workflow-standard.md).

*Comment faire un workflow ComfyUI qui se branche sur Pixeliate.*

Pixeliate est un éditeur de pixel art. Tout ce qui **génère** (dessine, construit une forme 3D, anime, appelle un service en ligne) vit dans des workflows ComfyUI. Pixeliate garde ce qui doit rester identique quel que soit le workflow : comprendre la demande dans le chat, transformer les images en pixel art propre avec une seule palette, mesurer la qualité, les calques, la timeline et l'export.

Un workflow remplit un **archetype**. Un archetype fixe ce qui **entre** et ce qui **sort**. Ce qui se passe **à l'intérieur** est libre : une chaîne 3D, un modèle vidéo, un service en ligne, votre propre LoRA. Pixeliate livre des workflows testés pour chaque archetype. Les workflows par défaut sont faits pour les machines modestes (cartes à 6 Go). Vous pouvez remplacer n'importe lequel.

Pixeliate démarre ComfyUI en mode sans interface (ni fenêtre, ni onglet de navigateur), envoie le workflow par l'API HTTP de ComfyUI, suit son avancement en direct et récupère le résultat.

## 1. Les cinq archetypes

| Archetype | Dans l'app | Pixeliate fournit | Le workflow renvoie |
|---|---|---|---|
| `image` | **Image** | prompt, graine, taille, image guide facultative (silhouette du corps ou rendu d'argile, figure sombre sur fond blanc, 512 px) | `px:out` : une image, ou un lot (= variantes) |
| `views` | **8 directions** | prompt, graine, guide facultatif | `px:out:views:<DIR>` pour chaque direction produite (S, SE, E, NE, N, NW, W, SW). Les W/SW/NW manquantes sont mises en miroir à partir de E/SE/NE. |
| `animation` | **Animer un calque** | image de départ (le calque de l'utilisateur sur blanc), prompt de mouvement, graine, nombre d'images | `px:out:anim:S` : un lot d'images, ou une vidéo |
| `creature` | **Créature animée** | prompt, graine, guide facultatif | `px:out:<clip>:<DIR>` pour chaque clip et chaque direction (par ex. `px:out:idle:S`, `px:out:walk:NE`), chacun un lot d'images |
| `retouch` | **Retouche** (les boutons IA de l'éditeur : remplir, agrandir, retirer le fond) | l'image (`px:image`), un masque (`px:mask`, blanc = zone à changer ; facultatif), un prompt facultatif, les réglages `px:param` | `px:out` : une image. Pas de pixelisation : la taille est celle de l'entrée (× facteur pour un agrandissement) |

Exemples de ce qui peut remplir `creature` : la chaîne 3D de Pixeliate (mannequin → façade peinte → forme 3D → argile → vues peintes → déformation le long du squelette : la valeur par défaut des cartes à 6 Go), ou une façade peinte suivie d'un modèle image-vers-vidéo par direction, ou un nœud en ligne qui renvoie des planches de sprites. Pixeliate ne sait pas lequel, et n'a pas à le savoir.

## 2. Marquer vos nœuds : des titres qui commencent par `px:`

Dans ComfyUI, clic droit sur un nœud › **Titre**.

**Entrées** (Pixeliate y écrit)

| Titre | Sur | Entrée écrite | Archetypes |
|---|---|---|---|
| `px:prompt` | le nœud de texte positif (CLIPTextEncode, ou tout nœud avec `text` / `prompt`) | `text` / `prompt` | tous, **obligatoire** |
| `px:negative` | le nœud de texte négatif | seulement si l'utilisateur en donne un | tous |
| `px:seed` | un échantillonneur ou tout nœud avec `seed` / `noise_seed` | la graine | tous, recommandé |
| `px:size` | un nœud avec `width` et `height` | width, height | tous |
| `px:guide` | un LoadImage | l'image guide | image, views, creature |
| `px:image` | un LoadImage | l'image de départ | animation, **obligatoire** |
| `px:last` | un second LoadImage | l'image de fin d'un graphe première/dernière ; sans image fournie, l'app renvoie l'image de départ, donc le clip boucle | animation, facultatif |
| `px:frames` | un nœud avec `length` / `frames` / `num_frames` / `video_length` | le nombre d'images | animation, creature |
| `px:mask` | un LoadImageMask (canal rouge) ou un LoadImage | l'image du masque : blanc = zone à changer, noir = à garder | retouch (facultatif pour agrandir et retirer le fond) |
| `px:param:<id>` | n'importe quel nœud | l'entrée nommée dans `params` du paquet (section 4) | tous |

**Sorties** (Pixeliate les lit)

| Titre | Sur | Sens |
|---|---|---|
| `px:out` | SaveImage / PreviewImage | résultat final de `image` |
| `px:out:<clip>:<DIR>` | SaveImage, ou un enregistreur vidéo (SaveAnimatedWEBP, SaveAnimatedPNG, SaveVideo, VHS_VideoCombine) | images finales d'un clip dans une direction (`views` utilise le clip `views`, `animation` utilise `anim`) |
| `px:preview` ou `px:preview:<label>` | tout nœud qui sort des images (PreviewImage, SaveImage…) | une image **intermédiaire** : Pixeliate la montre dans le chat dès qu'elle est calculée (résultats partiels) |

Sans titres, Pixeliate devine (texte relié au `positive` d'un échantillonneur, dernier SaveImage…) et le dit dans la fenêtre d'import. Les titres sont le moyen fiable. Le titre v1 `px:output` est toujours lu comme `px:out`.

## 3. Parler avec le chat : les nœuds Pixeliate

Installez le petit paquet de nœuds **comfyui-pixeliate** (livré avec Pixeliate, `comfyui-pixeliate/`, à copier dans `ComfyUI/custom_nodes/`). Il ajoute deux nœuds.

**Pixeliate · Preview** (`PxPreview`) : laisse passer les images et les montre dans le chat de Pixeliate avec un libellé. Même effet qu'un titre `px:preview`, utilisable n'importe où.

**Pixeliate · Ask** (`PxAsk`) : met le graphe en pause, pose la question dans le chat de Pixeliate, et continue avec la réponse.

| Mode | Le chat affiche | Le nœud renvoie |
|---|---|---|
| `confirm` | la ou les images d'entrée + la question, boutons **Oui** / **Refaire** | les images (Refaire : Pixeliate annule ce passage et le relance avec la graine suivante) |
| `choose` | le lot d'entrée, « Lequel ? » | la ou les images choisies |
| `text` | la question + un champ de texte | le texte saisi (STRING, à relier à un prompt) |
| `option` | la question + un bouton par option | l'option choisie (STRING) et son index (INT) |

Entrées : `mode`, `question` (texte ; un JSON `{"en":..,"fr":..,"es":..}` est accepté), `options` (séparées par des virgules, pour `option`), `default` (la réponse utilisée si personne ne répond), `timeout_s` (0 = attendre sans limite ; la file de nuit prend la réponse par défaut après le délai, et le chat indique la réponse retenue).

Sans Pixeliate (le workflow lancé depuis la page de ComfyUI), `PxAsk` répond tout de suite sa valeur par défaut, si bien que le workflow se termine quand même.

**Ce sont les workflows qui décident des questions posées, pas l'application.** La chaîne 3D demande « Cette forme est-elle juste ? » après le rendu d'argile. Un workflow vidéo n'a pas d'étape de forme et ne pose aucune question. Un workflow en ligne peut demander « Lequel de ces 4 ? ».

## 4. Le fichier de paquet (`*.pxwf.json`)

```json
{
  "pixeliate": {
    "standard": 2,
    "archetype": "creature",
    "name": {"en": "3D chain (6 GB)", "fr": "Chaîne 3D (6 Go)", "es": "Cadena 3D (6 GB)"},
    "notes": {"en": "Mannequin, 3D shape, clay, Krea2 painting, warp. Coherent directions; ~35 min on a GTX 1660.", "fr": "...", "es": "..."},
    "author": "Pixeliate",
    "models": [{"file": "krea2_turbo-Q2_K.gguf", "folder": "unet", "licence": "...", "url": "..."}],
    "custom_nodes": ["comfyui-pixeliate", "ComfyUI-GGUF"],
    "vram_gb": 6,
    "minutes": {"gtx1660_6gb": 35},
    "tiers": ["full", "high"],
    "cloud": null,
    "params": [
      {"id": "colours", "label": {"en": "Colours", "fr": "Couleurs", "es": "Colores"},
       "type": "int", "min": 4, "max": 64, "default": 32, "input": "value"},
      {"id": "style", "label": {"en": "Style", "fr": "Style", "es": "Estilo"},
       "type": "choice", "options": ["16-bit", "8-bit", "chibi"], "default": "16-bit", "input": "text"}
    ]
  },
  "workflow": { "...": "the API export, untouched" }
}
```

- `archetype` : `image`, `views`, `animation`, `creature` ou `retouch` (le `slot` de la v1 = `image` / `animation` est toujours lu). Il décide **où** le workflow apparaît : un menu par archetype dans l'app.
- `tool` : seulement pour `retouch`. `inpaint`, `upscale` ou `remove_background` : le bouton de l'éditeur que ce workflow remplit. Mes créations garde un workflow par défaut par outil (un menu chacun). Un fichier `retouch` nu sans `tool` est deviné d'après ses nœuds (un `PxKeyBackground` = retrait du fond, un échantillonneur = inpainting, un `ImageScaleBy` = agrandissement). Un fichier nu avec un nœud titré `px:mask` est deviné `retouch`.
- `params` : réglages que le workflow propose. Chacun vise le nœud titré `px:param:<id>` et son entrée `input`. Ils apparaissent dans le panneau *Avancé* de l'app, et le chat les remplit à partir de la demande (« un chevalier, 16 couleurs, 8 images »).
- `models` : vérifiés dans les dossiers de modèles de ComfyUI (*installé* / *manquant : fichier*). Chaque entrée peut
  porter `"download"` (un lien direct `https://` vers le fichier) et `"sha256"` ; une fois la licence de ce modèle
  cochée, *Mes créations › Préparer* le télécharge dans `ComfyUI/models/<dossier>/`. Sans `download`, l'app montre
  la page du modèle et le chemin exact où mettre le fichier : elle ne devine jamais une URL.
- `custom_nodes` : un nom, ou `{"name", "url"}`. Après accord, le même panneau l'installe depuis son zip GitHub
  (le paquet Pixeliate est copié depuis l'application) et lance son `requirements.txt` avec le Python de ComfyUI.
  Installer un custom_node exécute du code tiers : le panneau le dit avant toute chose.
- `tiers` : les paliers de machine où il a été testé (`none`, `light`, `full`, `high`). Les workflows de Pixeliate sont testés avant d'être livrés.
- `cloud` : `null`, ou `{"provider": "kling", "billing": "comfy.org credits"}` (nœuds API de ComfyUI) ou `{"provider": "minimax", "billing": "your own key"}` (un nœud de la communauté). Marqué *en ligne* dans l'app : le prompt et les images d'entrée quittent la machine.

Un export API nu (sans paquet) fonctionne aussi : la fenêtre d'import demande alors l'archetype et un nom.

## 5. Règles

- **Fond :** uni et clair (le blanc est le mieux). Pixeliate découpe la figure par couleur, la met à la taille du sprite et applique une palette par clip.
- **Une figure, au centre.** Avec un guide : gardez sa pose et sa position, rendez la silhouette ou l'argile en personnage, ne copiez pas ses couleurs.
- **Rien de fixe dans `px:prompt` :** Pixeliate l'écrase. Mettez les mots de style dans un autre nœud ou dans un `px:param`.
- **Animations :** au moins 8 images par clip. Les boucles sont meilleures (Pixeliate cherche la fenêtre de boucle la plus douce).
- **Sans interface :** la seule interaction permise est `PxAsk`. Aucun nœud qui attend un clic dans la page de ComfyUI.
- **Licences :** indiquez la licence de chaque modèle dans `models`. Les workflows livrés *avec* Pixeliate n'utilisent que des modèles dont la licence le permet (Apache-2.0 / MIT, ou vérifiée explicitement).

## 6. Modèles et exemples

Dans [`src-tauri/jobs/workflows/`](../src-tauri/jobs/workflows/) :

| Fichier | Archetype | Ce qu'il montre |
|---|---|---|
| `templates/px_image_template.pxwf.json` | image | le graphe minimal (img2img SD1.5 sur le guide), chaque titre `px:` en place |
| `templates/px_animation_template.pxwf.json` | animation | image-vers-vidéo Wan 2.2 (GGUF + LoRA 4 pas) : `px:image`, `px:frames`, `px:out` sur un lot d'images |
| `krea2_q2.pxwf.json`, `krea2_q3.pxwf.json` | image | le peintre par défaut de Pixeliate (édition d'identité Krea2 sur le guide) |
| `sd15_pixel.json`, `sdxl_pixel.json` | image | brouillon rapide / pixel art SDXL propre |
| `retouch_inpaint_sd15.pxwf.json` | retouche (inpaint) | inpainting SD1.5 sur le `px:mask` (même famille de checkpoint que `sd15_pixel`), `px:param:grow` sur un GrowMask |
| `retouch_upscale_nearest.pxwf.json` | retouche (upscale) | sans modèle : `ImageScaleBy` nearest-exact, `px:param:factor` (2 à 8) |
| `retouch_remove_bg.pxwf.json` | retouche (remove_background) | sans modèle : `PxKeyBackground` (comfyui-pixeliate), rend transparente la couleur du coin haut-gauche, `px:param:tolerance` |
| *(à venir)* `pixeliate_3d_creature.pxwf.json` | creature | la chaîne 3D par défaut, avec `PxAsk` après le rendu d'argile |

Pour commencer : copiez un modèle, reconstruisez-le ou adaptez-le dans ComfyUI **en gardant les titres `px:`**, Export (API), mettez-le dans un paquet, puis Pixeliate › Préférences › Mes créations › Ajouter mon workflow ComfyUI (ou déposez le fichier dans `%APPDATA%/Pixeliate/workflows/`).

## 7. Vérifier un workflow

La fenêtre d'import liste ce qu'elle a trouvé : *image de départ : nœud 12 (LoadImage) · prompt : nœud 6 · sorties : idle/S…idle/SW (8) · questions : 1 (confirm, après le nœud 31) · paramètres : colours, style*, plus des avertissements (pas de graine → même résultat à chaque fois, sortie vidéo → images extraites). **Essayer** le lance une fois sur un exemple. Si ComfyUI refuse le graphe, le message nomme le nœud et la raison, par ex. *node 2 (LoraLoader): Required input is missing: clip*.

## Changements depuis la v1

La v1 avait deux slots (`image`, `animation`) et un seul titre de sortie (`px:output`). La v2 ajoute les archetypes `views` et `creature`, les sorties par clip et par direction, les aperçus intermédiaires, les nœuds `PxAsk` / `PxPreview` qui parlent avec le chat, et des `params` que le chat peut remplir. Les fichiers v1 sont toujours acceptés. Le cinquième archetype, `retouch` (avec `px:mask` et `tool`), a été ajouté le 2026-11-30 pour les boutons IA de l'éditeur.

## Partager votre workflow

Quand il fonctionne, ajoutez-le à la galerie communautaire : [`community-workflows/`](../community-workflows/README.md). Le vérificateur de la galerie applique ce standard : ce qui y passe s'importe dans Pixeliate.
