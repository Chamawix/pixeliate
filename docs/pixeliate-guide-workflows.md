# Pixeliate : les workflows et tes créations

*Guide pour l'utilisateur. Pour fabriquer un workflow, voir le [standard](pixeliate-workflow-standard.md) (en anglais) et sa [traduction française](pixeliate-workflow-standard.fr.md).*

Pixeliate ne dessine pas tout seul : ce qui génère (dessiner, animer, construire une forme 3D) tourne dans des **workflows ComfyUI**. Tu peux en utiliser ceux que Pixeliate fournit, ou importer les tiens.

## Ce qu'est un archetype

Un **archetype** est un type de création. Il fixe ce qui **entre** dans le workflow (ton texte, ton dessin, un guide) et ce qui **sort** (des images, des clips). Ce qui se passe à l'intérieur est libre : une chaîne 3D, un modèle vidéo, un service en ligne.

Il y a quatre archetypes, un par ligne de **Mes créations** :

| Création | Ce que tu obtiens | Ce que tu fournis |
|---|---|---|
| **Image** | une image fixe, pixelisée (ou plusieurs variantes) | une description |
| **8 directions** | un personnage peint dans 8 directions | une description |
| **Animer un calque** | les images d'animation de ton calque, peintes à partir de ton dessin | ton calque actif (il doit avoir des pixels) et un mouvement |
| **Créature animée** | un clip par direction (par ex. idle, walk) | une description |

Chaque création a un menu : tu y choisis le workflow qui la remplit. Le choix « Pixeliate 3D chain (built in, 6 GB) » est la chaîne intégrée, qui reste le choix par défaut.

## Importer un workflow

1. Ouvre **Préférences › Mes créations** et clique sur **Importer un workflow ComfyUI…**.
2. **Le fichier** : choisis le `.json` exporté depuis ComfyUI. Pixeliate le lit tout de suite, sans lancer de génération.
3. **Ce workflow** : Pixeliate dit ce qu'il a trouvé (le prompt, l'image de départ, les sorties, les modèles, s'il est en ligne). Le type est proposé (par ex. « Dessine une image »). Un paquet Pixeliate impose son type. Un rôle obligatoire manquant bloque l'import et dit pourquoi.
4. **Nom et usage** : donne-lui un nom, et coche « L'utiliser pour : … » si tu veux qu'il remplace le workflow de cette création.
5. **Essayer** : voir plus bas.

Un fichier **enregistré** (« Save ») est refusé : il faut un export **API**. Dans ComfyUI, active les options de développeur dans les réglages, puis Workflow › **Export (API)**.

## Rendre un workflow compatible

Un workflow devient utilisable par Pixeliate si ses nœuds ont des **titres qui commencent par `px:`** (clic droit sur le nœud › Titre) :

- `px:prompt` sur le texte positif (obligatoire) ;
- `px:out` sur la sortie finale (ou `px:out:<clip>:<DIR>` pour une créature) ;
- `px:image` sur l'image de départ, pour une animation ;
- `px:seed`, `px:size`, `px:guide` si le workflow en a besoin.

Pour partir d'un modèle, les workflows de départ sont dans le dossier `src-tauri/jobs/workflows/templates` (le bouton **Copier** de la page d'aide donne le chemin). Le standard complet explique chaque titre, les paramètres (`params`) et les questions (`PxAsk`) : [version anglaise](pixeliate-workflow-standard.md), [traduction française](pixeliate-workflow-standard.fr.md).

**Fond uni et clair, une figure au centre** : c'est ce que Pixeliate découpe le mieux.

## Les questions d'un workflow

Certains workflows te posent des questions pendant leur exécution (par ex. « Cette forme est-elle juste ? »). Dans **Mes créations**, la ligne **« Ce workflow pose des questions : oui / non »** te le dit avant de lancer. Les questions apparaissent dans le chat, avec des boutons. Un workflow qui ne pose aucune question ne t'en posera jamais.

## Essayer

Le bouton **Essayer** (dernière étape de l'import) lance le workflow **une seule fois** sur un exemple fixe :

- la description « un chevalier en armure » ;
- la graine 1 ;
- les réglages par défaut (les valeurs que tu as mémorisées dans Avancé ne sont pas utilisées).

C'est une vraie génération : elle prend du temps sur ta carte et passe par la file de travaux, comme les autres. Pendant qu'elle tourne, la fenêtre montre l'avancement et, dès qu'une première image est prête, sa vignette (un clic l'agrandit).

- **« ça tourne »** : le workflow a fini et renvoyé un résultat. Tu peux le garder et l'utiliser.
- **« ça ne tourne pas : … »** : le message dit pourquoi (par ex. *node 9 (SaveImage): Required input is missing: images*). Corrige le workflow dans ComfyUI, réimporte-le, et réessaie. Le bouton revient disponible.

Pour une animation, « Essayer » prend l'image de ton calque actif. Si ce calque est vide, rien n'est lancé : la fenêtre répond « ça ne tourne pas » et dit qu'il faut d'abord dessiner sur le calque.

Essayer ne change rien à tes choix : il ne remplace pas le workflow de la création et n'enregistre pas de résultat dans ton dessin.

## Où sont les réglages

- **Préférences › Mes créations** : les workflows, leur statut (installé, manquant, en ligne), leur durée et leur note.
- **Créer › Avancé** : les réglages propres à un workflow (couleurs, images, style…), avec leurs bornes. Ta demande peut aussi les fixer : « un chevalier, 16 couleurs, 8 images » règle les couleurs et les images, et le plan l'indique en une ligne. Une valeur hors bornes n'est pas appliquée, et le plan dit pourquoi.
