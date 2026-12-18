# Pixeliate Workflow Standard, v2

*How to make a ComfyUI workflow that plugs into Pixeliate.*

> French translation: [pixeliate-workflow-standard.fr.md](pixeliate-workflow-standard.fr.md). If in doubt, this English version is the reference. User guide: [pixeliate-guide-workflows.md](pixeliate-guide-workflows.md).

Pixeliate is a pixel-art editor. Everything that **generates** (draws, builds a 3D shape, animates, calls a cloud service) lives in ComfyUI workflows. Pixeliate keeps what must stay the same whatever the workflow: understanding the request in the chat, turning pictures into clean pixel art with one palette, measuring quality, layers, timeline and export.

A workflow fills an **archetype**. An archetype fixes what goes **in** and what comes **out**. What happens **inside** is free: a 3D chain, a video model, a cloud service, your own LoRA. Pixeliate ships tested workflows for each archetype. The default ones are built for low-spec machines (6 GB cards). You can replace any of them.

Pixeliate starts ComfyUI headless (no window, no browser tab), sends the workflow through ComfyUI's HTTP API, listens to it live and collects the result.

## 1. The five archetypes

| Archetype | In the app | Pixeliate gives | The workflow returns |
|---|---|---|---|
| `image` | **Image** | prompt, seed, size, optional guide picture (body silhouette or clay render, dark figure on white, 512 px) | `px:out`: one image, or a batch (= variants) |
| `views` | **8 directions** | prompt, seed, optional guide | `px:out:views:<DIR>` for each direction it makes (S, SE, E, NE, N, NW, W, SW). Missing W/SW/NW are mirrored from E/SE/NE. |
| `animation` | **Animate a layer** | start image (the user's layer on white), motion prompt, seed, frame count | `px:out:anim:S`: a frame batch, or a video |
| `creature` | **Animated creature** | prompt, seed, optional guide | `px:out:<clip>:<DIR>` for each clip and direction (e.g. `px:out:idle:S`, `px:out:walk:NE`), each a frame batch |
| `retouch` | **Retouch** (the editor's AI buttons: inpaint, enlarge, remove background) | the picture (`px:image`), a mask (`px:mask`, white = area to change; optional), an optional prompt, the `px:param` knobs | `px:out`: one picture. Not pixelised: the size is the input's (× factor for an enlargement) |

Examples of what can fill `creature`: Pixeliate's 3D chain (mannequin → painted front → 3D shape → clay → painted views → warp along the rig: the default for 6 GB cards), or a painted front followed by an image-to-video model per direction, or a cloud node that returns sprite sheets. Pixeliate does not know or care which.

## 2. Mark your nodes: titles that start with `px:`

In ComfyUI, right-click a node › **Title**.

**Inputs** (Pixeliate writes into them)

| Title | On | Input written | Archetypes |
|---|---|---|---|
| `px:prompt` | the positive text node (CLIPTextEncode, or any node with `text` / `prompt`) | `text` / `prompt` | all, **required** |
| `px:negative` | the negative text node | only if the user gives one | all |
| `px:seed` | a sampler or any node with `seed` / `noise_seed` | the seed | all, recommended |
| `px:size` | a node with `width` and `height` | width, height | all |
| `px:guide` | a LoadImage | the guide picture | image, views, creature |
| `px:image` | a LoadImage | the start frame | animation, **required** |
| `px:last` | a second LoadImage | the last frame of a first/last-frame graph; with none given, the app sends the start frame again, so the clip loops | animation, optional |
| `px:frames` | a node with `length` / `frames` / `num_frames` / `video_length` | the frame count | animation, creature |
| `px:mask` | a LoadImageMask (channel red) or a LoadImage | the mask picture: white = the area to change, black = keep | retouch (optional for upscale and background removal) |
| `px:param:<id>` | any node | the input named in the package's `params` (section 4) | all |

**Outputs** (Pixeliate reads them)

| Title | On | Meaning |
|---|---|---|
| `px:out` | SaveImage / PreviewImage | final result of `image` |
| `px:out:<clip>:<DIR>` | SaveImage, or a video saver (SaveAnimatedWEBP, SaveAnimatedPNG, SaveVideo, VHS_VideoCombine) | final frames of one clip in one direction (`views` uses clip `views`, `animation` uses `anim`) |
| `px:preview` or `px:preview:<label>` | any node that outputs images (PreviewImage, SaveImage…) | an **intermediate** picture: Pixeliate shows it in the chat the moment it is computed (partial results) |

Without titles, Pixeliate guesses (text wired to a sampler's `positive`, last SaveImage…) and says so in the import window. Titles are the reliable way. The v1 title `px:output` is still read as `px:out`.

## 3. Talking with the chat: the Pixeliate nodes

Install the small node pack **comfyui-pixeliate** (shipped with Pixeliate, `comfyui-pixeliate/`, copy it into `ComfyUI/custom_nodes/`). It adds two nodes.

**Pixeliate · Preview** (`PxPreview`): passes images through and shows them in Pixeliate's chat with a label. Same effect as a `px:preview` title, usable anywhere.

**Pixeliate · Ask** (`PxAsk`): pauses the graph, asks the user in Pixeliate's chat, and continues with the answer.

| Mode | The chat shows | The node outputs |
|---|---|---|
| `confirm` | the input image(s) + the question, buttons **Yes** / **Redo** | the images (Redo: Pixeliate cancels this run and starts it again with the next seed) |
| `choose` | the input batch, "Which one?" | the chosen image(s) |
| `text` | the question + a text field | the typed text (STRING, to wire into a prompt) |
| `option` | the question + one button per option | the chosen option (STRING) and its index (INT) |

Inputs: `mode`, `question` (text; `{"en":..,"fr":..,"es":..}` JSON is accepted), `options` (comma separated, for `option`), `default` (the answer used when nobody answers), `timeout_s` (0 = wait forever; the night queue uses the default after the timeout and the chat reports which answer was taken).

Without Pixeliate (the workflow run from ComfyUI's own page), `PxAsk` answers its default at once, so the workflow still runs.

**Which questions appear is decided by the workflow, not by the app.** The 3D chain asks "Is this shape right?" after the clay render. A video workflow has no shape step and asks nothing. A cloud workflow may ask "Which of these 4?".

## 4. The package file (`*.pxwf.json`)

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

- `archetype`: `image`, `views`, `animation`, `creature` or `retouch` (v1's `slot` = `image` / `animation` is still read). It decides **where** the workflow appears: one menu per archetype in the app.
- `tool`: only for `retouch`. `inpaint`, `upscale` or `remove_background`: the editor button this workflow fills. Mes créations keeps one default workflow per tool (one select each). A bare `retouch` file with no `tool` is guessed from its nodes (a `PxKeyBackground` = background removal, a sampler = inpaint, an `ImageScaleBy` = upscale). A bare file with a node titled `px:mask` is guessed as `retouch`.
- `pixelized`: `true` when the workflow's outputs are already sprites (128 px, one palette per clip). `run_archetype` then copies them as they are and does not pixelise them a second time. The blob creature package (`px_blob_creature`, lot B) sets it. Absent or `false` = pixelised by Pixeliate, as before.
- `params`: knobs the workflow offers. Each one targets the node titled `px:param:<id>` and its input `input`. They appear in the app's *Advanced* panel, and the chat fills them from the request ("a knight, 16 colours, 8 frames").
- `models`: checked against ComfyUI's model folders (*installed* / *missing: file*). Each entry may add
  `"download"` (a direct `https://` link to the file) and `"sha256"`; after the user ticks that model's licence,
  *Mes créations › Prepare* downloads it into `ComfyUI/models/<folder>/`. With no `download`, the app shows the
  model's page and the exact path to put the file in: it never guesses a URL.
- `custom_nodes`: a name, or `{"name", "url"}`. After consent, the same panel installs it from its GitHub zip
  (the Pixeliate pack is copied from the app itself) and runs its `requirements.txt` with ComfyUI's Python.
  Installing a custom node runs third-party code: the panel says so before anything happens.
- `tiers`: the machine tiers it was tested on (`none`, `light`, `full`, `high`). Pixeliate's own workflows are tested before they are shipped.
- `cloud`: `null`, or `{"provider": "kling", "billing": "comfy.org credits"}` (ComfyUI API nodes) or `{"provider": "minimax", "billing": "your own key"}` (a community node). Marked *online* in the app: the prompt and the input pictures leave the machine.

A bare API export (no package) also works: the import window asks for the archetype and a name.

## 5. Rules

- **Background:** plain and light (white is best). Pixeliate cuts the figure out by colour, scales it to the sprite size and applies one palette per clip.
- **One figure, centred.** With a guide: keep its pose and position, render the silhouette or clay as the character, do not copy its colours.
- **Nothing fixed in `px:prompt`:** Pixeliate overwrites it. Put style words in another node or in a `px:param`.
- **Animations:** at least 8 frames per clip. Loops are better (Pixeliate looks for the smoothest loop window).
- **Headless:** the only interaction allowed is `PxAsk`. No node that waits for a click in ComfyUI's own page.
- **Licences:** give every model's licence in `models`. Workflows shipped *with* Pixeliate only use models whose licence allows it (Apache-2.0 / MIT, or explicitly checked).

## 6. Templates and examples

In [`src-tauri/jobs/workflows/`](../src-tauri/jobs/workflows/):

| File | Archetype | What it shows |
|---|---|---|
| `templates/px_image_template.pxwf.json` | image | the minimal graph (SD1.5 img2img on the guide), every `px:` title in place |
| `templates/px_animation_template.pxwf.json` | animation | Wan 2.2 image-to-video (GGUF + 4-step LoRA): `px:image`, `px:frames`, `px:out` on a frame batch |
| `krea2_q2.pxwf.json`, `krea2_q3.pxwf.json` | image | Pixeliate's default painter (Krea2 identity edit on the guide) |
| `sd15_pixel.json`, `sdxl_pixel.json` | image | quick draft / clean SDXL pixel art |
| `retouch_inpaint_sd15.pxwf.json` | retouch (inpaint) | SD1.5 inpainting on the `px:mask` (same checkpoint family as `sd15_pixel`), `px:param:grow` on a GrowMask |
| `retouch_upscale_nearest.pxwf.json` | retouch (upscale) | no model: `ImageScaleBy` nearest-exact, `px:param:factor` (2 to 8) |
| `retouch_remove_bg.pxwf.json` | retouch (remove_background) | no model: `PxKeyBackground` (comfyui-pixeliate), keys the top-left corner colour, `px:param:tolerance` |
| *(coming)* `pixeliate_3d_creature.pxwf.json` | creature | the default 3D chain, with `PxAsk` after the clay render |

To start: copy a template, rebuild or adapt it in ComfyUI **keeping the `px:` titles**, Export (API), put it in a package, then Pixeliate › Preferences › My creations › Add my ComfyUI workflow (or drop the file in `%APPDATA%/Pixeliate/workflows/`).

## 7. Checking a workflow

The import window lists what it found: *start image: node 12 (LoadImage) · prompt: node 6 · outputs: idle/S…idle/SW (8) · questions: 1 (confirm, after node 31) · params: colours, style*, plus warnings (no seed → same result every time, video output → frames extracted). **Try** runs it once on a sample. If ComfyUI rejects the graph, the message names the node and the reason, e.g. *node 2 (LoraLoader): Required input is missing: clip*.

## Changes from v1

v1 had two slots (`image`, `animation`) and one output title (`px:output`). v2 adds the `views` and `creature` archetypes, per-clip and per-direction outputs, intermediate previews, the `PxAsk` / `PxPreview` nodes that talk with the chat, and `params` the chat can fill. v1 files are still accepted. The fifth archetype, `retouch` (with `px:mask` and `tool`), was added on 2026-11-30 for the editor's AI buttons.

## Sharing your workflow

Once it works, add it to the community gallery: [`community-workflows/`](../community-workflows/README.md). The gallery checker applies this standard, so what passes there imports in Pixeliate.
