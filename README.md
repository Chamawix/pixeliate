# Pixeliate

**A pixel art editor that turns a sentence into a sprite, with the AI workflows you choose.**
Local first, built to run on a 6 GB graphics card, open source forever (AGPL-3.0 or later).

[![CI](https://github.com/Chamawix/pixeliate/actions/workflows/ci.yml/badge.svg)](https://github.com/Chamawix/pixeliate/actions/workflows/ci.yml)
[![Licence: AGPL-3.0-or-later](https://img.shields.io/badge/licence-AGPL--3.0--or--later-blue.svg)](LICENSE)

> **Status: alpha, Windows first.** The editor and the generation flows are tested end to end, but the first
> public workflows are still few. A Windows installer builds, but is not yet tested on other machines. See [Status](#status) for what works today.

![A fire slime, hopping, seen from the eight directions](docs/img/blob-hop-8dir.gif)

*One sentence ("a cute slime monster with two big eyes", fire) gave these eight directions of a hop, on a 6 GB card (about 75 to 100 minutes, painted by Krea2 and animated by the rig).*

## What it is

Pixeliate is a real pixel art editor (pencil, fill, selection, layers, frames, palettes, onion skin, tile preview,
sprite-sheet export) with a **Create** tab beside it. You describe what you want in a chat ("a fire blob",
"a knight with a sword, 16 colours") and Pixeliate drafts a plan, runs it, shows the pictures as they arrive,
and drops the result into your sprite as layers and frames you can keep editing by hand.

The editor never becomes secondary: everything generated lands in the open sprite, as ordinary pixels.

## Generation is a ComfyUI workflow

Everything that generates is a [ComfyUI](https://github.com/comfyanonymous/ComfyUI) workflow that fills one of
four **archetypes**:

| Archetype | You give | You get |
|---|---|---|
| `image` | a description | one picture |
| `views` | a description | a character in 8 directions |
| `animation` | a layer and a motion sentence | the animated frames |
| `creature` | a description | an animated creature, every clip and direction |

Pixeliate ships tested default workflows and lets you **swap any of them for your own**: another painter,
a video model, a cloud provider (your key, your bill), a LoRA you trained. The app only needs a few nodes titled
`px:...` to know where the prompt goes and where the pictures come out. Two extra nodes let a workflow talk to
the chat (`PxAsk` asks you a question, `PxPreview` shows a partial result).

- The format: [docs/pixeliate-workflow-standard.md](docs/pixeliate-workflow-standard.md)
- Workflows from the community, with their requirements: [community-workflows/](community-workflows/INDEX.md)
- Share yours: [community-workflows/README.md](community-workflows/README.md)

## Machines

| Your machine | What to expect |
|---|---|
| 6 GB GPU (GTX 1660 class) | Images with Krea2 (Q2_K) in about 5 minutes, SDXL or SD1.5 for quicker drafts, video animation with Wan 2.2 5B (about 10 minutes for 33 frames) |
| 16 GB+ GPU | Video workflows for animation (a Wan 2.2 14B example is in the gallery) |
| No usable GPU | The full editor, plus cloud workflows you plug in yourself |

Pixeliate checks which models and custom nodes a workflow needs and shows each licence. *Prepare* (Mes créations)
installs them for you **after you tick the licences**: models with a direct link are downloaded into ComfyUI's
folders, custom nodes from their GitHub page. A model without a direct link says exactly where its file goes;
Pixeliate never guesses a URL.

New to the app? [docs/FIRST-LAUNCH.md](docs/FIRST-LAUNCH.md) walks through the installer, ComfyUI, Prepare and
what to expect on a 6 GB card.

**Platforms.** Windows is tested. Linux (x86_64) and macOS (Apple Silicon and Intel) builds are **experimental,
untested and unsigned**. On macOS, right-click the app and choose Open the first time.

## Run it from source

You need [Node.js](https://nodejs.org/) 20+, [Rust](https://rustup.rs/) (stable), Python 3.12, and for generation
a [ComfyUI](https://github.com/comfyanonymous/ComfyUI) install (the portable folder on Windows, a git clone or
ComfyUI Desktop on Linux and macOS).

```bash
npm install
npm run tauri dev        # the app, with hot reload
npm run tauri build      # a release build
```

Linux (experimental, untested): install the WebKitGTK packages first,
`sudo apt-get install libwebkit2gtk-4.1-dev libappindicator3-dev librsvg2-dev patchelf`.
macOS (experimental, untested): install the Xcode command line tools, `xcode-select --install`.

Tell Pixeliate where ComfyUI is in *Preferences > My creations*, or set `PIXELIATE_COMFY_ROOT`.
ComfyUI is detected in its usual layouts: the Windows portable folder (`ComfyUI/` with `python_embeded/`), a git
clone with its `venv/` or `.venv/` (Linux and macOS), and the ComfyUI Desktop folder on macOS (`~/Documents/ComfyUI`
with `.venv/`).
The `comfyui-pixeliate/` folder holds the small node pack Pixeliate links into ComfyUI on first use.

## Tests

```bash
npm run test:e2e                                   # the app, driven end to end (Playwright)
python tools/community_workflows.py check --strict # the community gallery
python -m pytest test/test_engines.py test/test_px_archetypes.py test/test_community_workflows.py
```

## Status

Works today: the editor; the Create tab (chat, plan card, queue, partial results, night queue); the five
archetypes (image, views, animation, creature, retouch) and the workflow import window with the standard's checks; the Simple / Advanced modes; universal
export (a PNG sprite sheet plus the standard Aseprite JSON, readable by any engine); English, French, Spanish.

Windows is the tested platform; the Linux and macOS builds are experimental. Testers can share a report of their machine, read and posted by themselves, see [install reports](docs/INSTALL_REPORTS.md).

Not yet: automatic model installation, a calibrated quality score, and the character chain as a replaceable workflow. The monster workflows (blob and every rigged body shape) run from the installer: their 3D chain is shipped with the app, and the bundled Python now carries scipy. The roadmap lives in the [milestones](https://github.com/Chamawix/pixeliate/milestones).

## Contributing

Code, workflows, translations and bug reports are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) and the
[code of conduct](CODE_OF_CONDUCT.md). Questions go to [Discussions](https://github.com/Chamawix/pixeliate/discussions), bugs to [issues](https://github.com/Chamawix/pixeliate/issues).
There is no CLA: your contribution stays under the project's licence, and nobody can close the project later.

## Thanks

Thank you to **BunnyUFO** and **Locutus**, who helped unblock key parts of the project along the way.
Pixeliate would not be where it is without them.

## Licence

[GNU AGPL-3.0 or later](LICENSE). Pixeliate is and stays free software: you may use, change and sell it as long as you
give the source of your version, including to people who use it over a network.
The name and logo follow the [trademark policy](TRADEMARK.md). Third-party components and the licence of every
model you may use are listed in [NOTICE](NOTICE).
