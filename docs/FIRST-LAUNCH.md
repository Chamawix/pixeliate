# First launch

A one-page guide for a fresh Windows install. Linux and macOS builds are experimental: the same ideas apply,
but nobody has run them on a real machine yet.

## 1. Install

1. Download `Pixeliate_0.1.0_x64-setup.exe` from the release page.
2. The installer is **not code-signed**. Windows SmartScreen says *Windows protected your PC*: click **More
   info**, then **Run anyway**.
3. The installer uses the **per-machine** mode: Windows asks for administrator rights (UAC). Accept, otherwise
   nothing is installed. (If you cannot elevate, use the portable build or run from source.)
4. Start Pixeliate from the Start menu.

The bundled Python (`<install dir>\runtime\python.exe`) is shipped with Pillow, numpy and scipy. You do not
need Python on your machine.

## 2. ComfyUI

Generation runs **inside your own ComfyUI**: Pixeliate sends it a workflow and reads the pictures back. It never
bundles ComfyUI or any model.

- Install [ComfyUI](https://github.com/comfyanonymous/ComfyUI): the Windows portable folder is the easiest.
- In Pixeliate: **Preferences › Mes créations**. If ComfyUI is not found, paste the folder that contains
  `ComfyUI/` (the portable folder, not the `ComfyUI` subfolder itself) and press Check.
- Pixeliate finds it automatically when it sits in the usual places (`~/ComfyUI`, `~/ComfyUI_windows_portable`,
  `C:`–`E:` roots, next to Pixeliate).

## 3. Models and custom nodes

Open **Preferences › Mes créations**: every workflow shows *installed* or what it lacks.

- Select a workflow, then click **Prepare**. The panel lists the missing models and custom nodes **with their
  licences**. Nothing downloads before you tick a licence.
- Models that carry a direct link are downloaded into `ComfyUI/models/<folder>/`; custom nodes are installed
  from their GitHub page into `ComfyUI/custom_nodes/` (their `requirements.txt` runs with ComfyUI's Python).
- A model without a direct link shows the exact folder and file name: download it from its page and put it there.
- Krea 2 weights are under the **Krea 2 Community License** (free below 1 M USD yearly revenue). Read it before
  ticking.

Restart ComfyUI after installing custom nodes.

## 4. What to expect

| Machine | Workflow | Time (measured) |
|---|---|---|
| 6 GB GPU (GTX 1660) | Krea2 image, 512 px | ~5 min per image |
| 6 GB GPU | SD1.5 draft | ~1 min |
| 6 GB GPU | Wan 2.2 5B animation, 33 frames | ~10 min |
| 6 GB GPU | rigged monster, idle + travel, 8 directions | **73 to 170 min** |
| 16 GB+ GPU | Wan 2.2 14B video | minutes per clip |

A monster is a long job on a small card: that is the 3D chain painting 8 directions, not a hang. The job queue
shows each step, and partial pictures arrive as they are made.

## 5. If something fails

| Symptom | Fix |
|---|---|
| *ComfyUI not found* | Preferences › Mes créations: paste the folder that contains `ComfyUI/`, press Check |
| *missing: unet/...* | Prepare the workflow and tick the licence; or put the file in `ComfyUI/models/<folder>/` |
| A node shows as missing | Prepare installs it; restart ComfyUI afterwards |
| SmartScreen blocks the installer | More info › Run anyway (the build is unsigned) |
| The installer says *Access denied* | It needs administrator rights: accept the UAC prompt, or run it as administrator |
| Generation is very slow on 6 GB | Normal for the monster chain (1–3 h); close games and other GPU apps first |
| An error you cannot read | **Preferences › My machine** builds an anonymous report you can paste in an issue |

Nothing is sent anywhere by Pixeliate. Install reports are built locally, shown to you, and posted by you.
