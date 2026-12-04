# comfyui-pixeliate

Les deux noeuds qui font parler un workflow ComfyUI avec le chat de
Pixeliate : **Pixeliate · Preview** et **Pixeliate · Ask**.

Ce pack fait partie de Pixeliate (`pixeliate/comfyui-pixeliate/`). Pixeliate
le place lui-meme dans `ComfyUI/custom_nodes/comfyui-pixeliate` (une jonction
Windows vers le dossier du depot) : il ne faut rien copier a la main. Voir
`docs/pixeliate-workflow-standard.md` (sections 2 et 3) pour le standard des
workflows.

## Installer

1. Copier (ou, mieux : creer une jonction) ce dossier dans
   `ComfyUI/custom_nodes/comfyui-pixeliate`.
2. Redemarrer ComfyUI. Au demarrage, le log doit montrer :

   ```
   Import times for custom nodes:
      0.0 seconds: ...\custom_nodes\comfyui-pixeliate
   ```

3. Verifier : `GET http://127.0.0.1:8188/pixeliate/ping` ->
   `{"pack": "comfyui-pixeliate", "version": 1}`.

Si ComfyUI tournait deja quand le pack a ete ajoute, il ne le verra pas :
redemarrer. En attendant, `PxAsk` repond avec sa valeur par defaut (le graph
tourne, sans question).

## Pixeliate · Preview (`PxPreview`)

Passe les images a travers et les montre dans le chat, avec une etiquette.

| Entree | Type | Defaut | Role |
|---|---|---|---|
| `images` | IMAGE | — | les images a montrer |
| `label` | STRING | `""` | le texte affiche dans le chat |

Sortie : `images` (IMAGE, inchangee). Le noeud est un `OUTPUT_NODE` : il
enregistre aussi les images dans le dossier `temp` de ComfyUI et renvoie le
`{"ui": {"images": [...]}}` habituel.

Meme effet qu'un titre `px:preview` sur un PreviewImage, mais utilisable
n'importe ou dans le graph.

## Pixeliate · Ask (`PxAsk`)

Pause le graph, pose une question dans le chat, attend la reponse.

| Entree | Type | Defaut | Role |
|---|---|---|---|
| `mode` | confirm / choose / text / option | `confirm` | ce que le chat propose |
| `question` | STRING (multiligne) | `""` | la question ; accepte un JSON `{"en":..,"fr":..,"es":..}` |
| `options` | STRING | `""` | les options, separees par des virgules (mode `option`) |
| `default` | STRING | `""` | la reponse quand personne ne repond |
| `timeout_s` | INT | `0` | `0` = attendre indefiniment |
| `images` | IMAGE (optionnel) | — | les images a montrer avec la question |

Sorties : `images` (IMAGE), `answer` (STRING), `index` (INT).

| Mode | Le chat montre | Sorties |
|---|---|---|
| `confirm` | les images + la question, boutons **Oui** / **Refaire** | `images` inchangees ; `answer` = la reponse ; `index` = -1 |
| `choose` | le lot, « laquelle ? » | les images choisies ; `answer` = la reponse ; `index` = la 1re choisie |
| `text` | la question + un champ de texte | `images` inchangees ; `answer` = le texte tape ; `index` = -1 |
| `option` | la question + un bouton par option | `images` inchangees ; `answer` = l'option ; `index` = sa position (0) |

- `choose` : la reponse est `"2"` ou `"1,3"` (positions dans le lot, en
  starting a 0). Si la reponse ne correspond a aucune image, `default` est
  utilise, sinon la 1re image du lot.
- `option` : la reponse est le texte d'une option, ou sa position **1-based**
  (comme les boutons du chat). `answer` rend toujours le texte de l'option,
  `index` sa position 0-based (-1 si aucune option ne correspond).
- `confirm` : la reponse `redo` (ou `refaire`) annule le run : le noeud leve
  une erreur contenant `pixeliate:redo`, et Pixeliate relance le graph avec la
  graine suivante (3 fois au maximum).
- Hors de Pixeliate (workflow lance depuis la page de ComfyUI) : le noeud
  repond `default` tout de suite, le graph ne fait jamais de pause.
- Run de nuit (`extra_pnginfo.pixeliate.night` = vrai) : l'attente est
  ramenee a 5 s maximum, puis la reponse par defaut est prise et le chat est
  prevenu (`pixeliate.ask_timeout`).

## Le contrat avec Pixeliate

Tout passe par le websocket de ComfyUI et deux routes HTTP.

### Evenements envoyes par le pack (websocket)

| Evenement | Charge |
|---|---|
| `pixeliate.preview` | `{node, label, images:[{filename, subfolder, type:"temp"}]}` |
| `pixeliate.ask` | `{ask_id, node, mode, question, options:[], default, timeout_s, images:[...]}` |
| `pixeliate.ask_timeout` | `{ask_id, answer}` |

### Routes ajoutees par le pack

| Route | Effet |
|---|---|
| `POST /pixeliate/answer` | `{ask_id, answer}` : leve l'attente du noeud `PxAsk`. `404` si `ask_id` inconnu. |
| `GET /pixeliate/ping` | `{pack: "comfyui-pixeliate", version: 1}` |

### Evenements recus par Pixeliate (job runner)

| Evenement | Charge |
|---|---|
| `partial` | `{index, total: null, label, png_b64}` (image brute, reduite a 256 px) |
| `ask` | `{ask_id, mode, question, options, default, timeout_s, images_b64}` |
| `ask_timeout` | `{ask_id, answer}` |

La reponse du chat revient par le job CPU `comfy_answer` :
`{ask_id, answer}` -> `POST /pixeliate/answer`.

## Notes

- Les images sont copiees dans le dossier `temp` de ComfyUI (comme
  `PreviewImage`) : elles sont Servies par `/view`.
- `PxPreview` et `PxAsk` sont toujours rejoues (`IS_CHANGED` = NaN) : une
  question posee une fois n'est jamais reutilisee d'un run a l'autre.
- Le pack n'a besoin d'aucune dependance en dehors de ComfyUI (`numpy`,
  `Pillow` et `aiohttp` sont deja la).

## Chaine blob en noeuds (lot A)

Quatre noeuds de plus, pour le workflow `px_blob_creature.pxwf.json` (le blob
de `experiments/idol_probe/tripo/blob_pipeline.py`, en noeuds). `PxPreview` et
`PxAsk` ne changent pas.

| Noeud | Entrees | Sorties | Ce qu'il fait |
|---|---|---|---|
| **Pixeliate · Corps (blob)** `PxBlobBody` | `guide` IMAGE (facultatif, non utilise par la chaine blob) | `key` IMAGE, 7 images (S, SE, SW, W, N, NE, NW) | Dome generique et rendus gris de la pose de repos, un par vue, prepares pour Krea2 (512 px). Passerelle vers les scripts blob. |
| **Pixeliate · Géométrie blob** `PxBlobGeometry` | `key` IMAGE | `key` IMAGE (la meme, inchangee) | Flux idle et hop (correspondances 3D), calcules une fois puis mis en cache. Passerelle. L'image passe. |
| **Pixeliate · Découper / miroir** `PxSplitMirror` | `images` IMAGE, `layout` : `sheet5` ou `blob7` | 8 sorties IMAGE : S, SE, E, NE, N, NW, W, SW | `sheet5` : feuille de 5 cases (S, SE, E, NE, N) ; W, SW, NW en miroir de E, SE, NE. `blob7` : 7 vues (ordre Krea) ; E en miroir de W. Pixel pres, numpy seul, sans script. |
| **Pixeliate · Texte (partagé)** `PxText` | `text` STRING | `text` STRING | Un seul texte repris par les 7 vues Krea2 (le prompt et le negatif). Ajoute pour que `px:prompt` atteigne les 7 sous-graphes. |

**GPU : aucun pour ces noeuds.** Les noeuds Corps et Géométrie tournent sur le
CPU (numpy et scripts blob). La peinture reste dans les noeuds Krea2 du
workflow, inchanges.

### La passerelle (`src-tauri/jobs/px3d_bridge.py`)

Un noeud passerelle :

1. range ses images d'entree dans `pixeliate_jobs/_px3d/<run_id>/in/<nom>_NN.png` ;
2. lance le script existant dans l'interpreteur du projet (comme l'app le fait
   aujourd'hui) ; le journal est dans `<run_id>/run.log` ;
3. relit `<run_id>/out/*.png` (trie par nom) comme des images ComfyUI.

Un code de sortie different de 0 leve une `RuntimeError` en francais, avec le
code et la fin du journal.

| Variable | Role |
|---|---|
| `PIXELIATE_PX3D_PY` | l'interpreteur des etapes (sinon `IDOL_PY`, sinon le Python de l'environnement Idol, comme `blob_pipeline.py`). `.pixial/build312` n'a pas `plyfile` : `clay_color.py` et `blob_dome.py` n'y tournent pas. |
| `IDOL_PY` | le meme role que dans `gen_jobs.py` et `blob_pipeline.py` |
| `PIXELIATE_JOBS_DIR` | le dossier de sortie (defaut : `experiments/pixel_readability/out/pixeliate_jobs`) |
| `PIXELIATE_PX3D_STUB` | **tests seulement** : remplace les etapes par un script qui recoit `<in> <out>` |

Le cache blob (`_blob_cache`) est partage avec `blob_pipeline.py` et
`gen_jobs.propagate_master` : une etape deja faite n'est pas refaite.

### Le workflow `px_blob_creature.pxwf.json`

Archetype `creature`. Une sous-chaine Krea2 par vue (les moteurs Krea2 de
`krea2_q2`, reglages identiques : 6 pas, CFG 1, euler / simple, ref_boost 1),
un apercu `PxPreview` par vue (label « vue S », « vue SE »…), puis les 7 vues
sont reunies et decoupees en 8 directions.

Titres lus par Pixeliate : `px:prompt` (PxText), `px:negative` (PxText),
`px:seed` (le sampler de la vue S), `px:size` (taille du latent),
`px:frames` (PxBlobGeometry : il n'a pas d'entree de nombre d'images, donc une
demande de frames n'y change rien), et seize `px:out:<clip>:<DIR>` (clips
`idle` et `hop`, huit directions chacun).

Les huit images de cles (sorties de Decouper / miroir) sont des `PxPreview`
« clé <DIR> » : des apercus, pas des sorties.

**Sorties : `px:out:idle:<DIR>` et `px:out:hop:<DIR>`**, chacune un lot de 16
images, 128 px RGBA, une palette par clip (lot B).

## Chaine blob : recalage et deformation (lot B)

Deux noeuds de plus, branches apres les 7 vues peintes :

| Noeud | Entrees | Sorties | Ce qu'il fait |
|---|---|---|---|
| **Pixeliate · Recaler** `PxBlobFit` | `images` IMAGE (les 7 vues peintes, ordre Krea) | `fitted` IMAGE, un lot de 8 images RGBA 512 px (S, SE, E, NE, N, NW, W, SW) | `krea_fit.py` : chaque peinture posee sur la silhouette 3D de la pose de repos ; E en miroir de W. CPU. |
| **Pixeliate · Déformer** `PxBlobWarp` | `fitted` IMAGE (les 8 vues recalees), `clip` : `idle` ou `hop` | 8 sorties IMAGE, un lot de 16 images chacune (S, SE, E, NE, N, NW, W, SW), 128 px RGBA | `krea_warp.py` puis `hybrid_sprites.py` : la peinture suivie sur les 16 images du clip, une palette pour le clip. CPU. |

Les deux noeuds tournent sur le CPU : seul Krea2 utilise la carte. Ils
n'ont pas de cache de sortie (`IS_CHANGED` = toujours rejouer), parce que leurs
fichiers vont dans le dossier du job.

**Le dossier du job.** `run_archetype` ecrit `krea_fit/` et `<clip>/sprites/`
dans son dossier de job (ticket `_px3d/_job_ticket.json`, pose avant le graph,
retire apres). C'est le layout que `propagate_master` relit. Sans ticket (le
workflow lance depuis ComfyUI), les noeuds gardent leurs fichiers dans leur run.

**Pas de seconde pixelisation.** Le paquet `px_blob_creature` a `"pixelized": true` :
`run_archetype` copie ses sprites tels quels (une seule palette, celle de
Deformer) au lieu de les repixeliser.

## Chaine creature generique : une forme de corps (2026-12-02)

Quatre noeuds pour le workflow `px_creature_rig` : le corps, la geometrie, le recalage et la deformation
prennent une `shape` (un dossier de `assets/guides/` avec `spec.json`). Tous CPU, sans GPU :

| Noeud | Entrees | Sorties | Ce qu'il fait |
|---|---|---|---|
| **Pixeliate · Corps (forme)** `PxRigBody` | `shape` STRING, `guide` IMAGE (facultatif, non utilise) | `key` IMAGE, 7 images | Squelette de la forme rendu au repos (rig_clay, clay_color), un rendu gris par vue, prepare pour Krea2. |
| **Pixeliate · Géométrie (forme)** `PxRigGeometry` | `key` IMAGE, `shape` STRING | `key` IMAGE (la meme) | Flux des deux clips (idle, puis le clip de deplacement de la forme), calcules une fois puis en cache. L'image passe. |
| **Pixeliate · Recaler (forme)** `PxRigFit` | `images` IMAGE (les 7 vues peintes), `shape` STRING | `fitted` IMAGE, 8 images RGBA 512 px (S, SE, E, NE, N, NW, W, SW) | krea_fit sur les rendus de repos de la forme ; E en miroir de W. |
| **Pixeliate · Déformer (forme)** `PxRigWarp` | `fitted` IMAGE, `shape` STRING, `clip` : `idle` ou `move` | 8 sorties IMAGE, 16 images chacune, 128 px RGBA | krea_warp puis hybrid_sprites pour le clip choisi. |

`move` est le clip de deplacement de la locomotion de la forme (marche, glissement, vol, nage, saut).
