# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the project follows [Semantic Versioning](https://semver.org/). Before 1.0.0 the minor number may bring breaking
changes: they are always listed.

## [Unreleased]

### Added
- **Prepare a workflow in one panel.** Once a workflow is chosen (or imported), *Mes créations › Préparer* lists
  the models and custom nodes it still needs, with their licences. Ticking a licence allows that download; the
  button then downloads the models that carry a direct `download` link into `ComfyUI/models/` and installs the
  custom nodes (their GitHub zip, and their `requirements.txt` with ComfyUI's Python). Nothing is fetched before
  a licence is ticked, and a model with no direct link says exactly where to put its file.
- Standard v2: `models[]` accepts `download` (direct https link) and `sha256`; `custom_nodes` accepts
  `{"name", "url"}`.

### Changed
- The monster chain (blob, and every rigged body shape) is shipped inside the app: the 3D scripts live in
  `src-tauri/jobs/py3d/`, run with the bundled Python (scipy added), and find their paths through the node
  pack. It no longer needs the development tree, so an installed Pixeliate can generate an animated monster.

## [0.1.0] - 2026-12-04

### Added
- Pixel art editor: drawing tools, selections, layers, frames and tags, palettes, onion skin, tile preview.
- Create tab: chat, plan card, job queue, night queue, partial results as they arrive, Simple and Advanced modes.
- Generation as ComfyUI workflows filling archetypes (`image`, `views`, `animation`, `creature`, `retouch`), with
  the Pixeliate nodes `PxAsk` and `PxPreview` so a workflow can talk with the chat.
- The workflow standard (English and French), templates, an import window with checks, and the community gallery
  with its checker.
- Retouch tools (inpaint, upscale, background removal) run as workflows, without torch.
- Universal export: a PNG sprite sheet plus the Aseprite JSON.
- English, French and Spanish interface.
- Standalone project: the job runner needs nothing outside this folder; ComfyUI is found or chosen in Preferences.
- Windows installer with its own Python for the job runner.
- Linux and macOS builds (experimental, untested).
- Install reports: Preferences > My machine shows a short report of the machine (no name, no path) and opens a
  prefilled GitHub issue that you post yourself; nothing is sent by the app. A public table lists the tested machines.
- A library of 35 generic creature mannequins (body plans such as quadruped, serpent, flyer, multi-legged),
  made from primitives, in `assets/guides/`.
- Video animation on a small card: a Wan 2.2 5B workflow (measured: 33 frames in 10.5 minutes on a 6 GB card),
  with a cleanup step that erases stray pixels and cuts the clip where the video drifts.
- The blob monster chain as ComfyUI nodes (body, geometry, split and mirror).
- The blob monster workflow animates the creature: refit and warp nodes give an idle loop and a hop, 8 directions x 16 frames
  (measured: 73 to 98 minutes on a 6 GB card, 5.9 GB VRAM peak).
- One shared seed for all seven painted views, and a "no grey" sentence for the three back views (Krea2 copied the grey clay there).
- The element picked in the chat (fire, water, ...) is spelled out in the prompt, so the views are painted in its colours.
- Generic creature workflow: every body shape guide (quadruped, serpent, flyer, swimmer, multiped, biped, hopper) is rigged and animated (idle + a travel clip); the shape is picked from the request.

### Known limits
- Alpha. Windows first. No automatic model installation: Pixeliate tells which models are missing.
- The legacy torch tools (old AI panel, model manager) are hidden unless enabled in Preferences.

