# Wan 2.2 14B first-last frame (loops)

Animates the active layer with Wan 2.2 I2V 14B, with the **first and the last image imposed**. Pixeliate sends the
layer as the first frame *and* as the last one, so the clip closes on itself: a loop, without a cleanup pass.

This workflow is imported from **[JaySpiffy/GameAssetStudio](https://github.com/JaySpiffy/GameAssetStudio)**
(`workflows/video_wan2_2_14B_flf2v.json`), MIT licensed. Changes we made: the graph is converted to the ComfyUI API
format, the base `fp8_scaled` group is kept with the standard 20-step Wan 2.2 schedule (high-noise 0–10, low-noise
10–end), the upstream 4-step LoRA variant is not included, a `PxSeed` node feeds both samplers, and the video output
is replaced by a `SaveImage` node so the job runner needs no video decoder.

## Requirements

- A 24 GB GPU. Upstream measured about **9 minutes** for one 640×640 clip of 81 frames on an RTX 4090D (their note in
  the graph: "fp8_scaled, 640*640, 84 % VRAM, ≈ 536 s"). **This time is theirs, not re-measured by Pixeliate.**
- ComfyUI with the [comfyui-pixeliate](https://github.com/Chamawix/pixeliate/tree/main/comfyui-pixeliate) node pack
  (`PxSeed`).
- The four models below, Apache-2.0, from the Comfy-Org repackaged repos. Pixeliate lists them, tells which are
  missing and never downloads them.

| File | Folder |
|---|---|
| `wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors` | `unet` |
| `wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors` | `unet` |
| `umt5_xxl_fp8_e4m3fn_scaled.safetensors` | `text_encoders` |
| `wan_2.1_vae.safetensors` | `vae` |

## How to read it

- `px:image` is the start frame, `px:last` the end frame. The app sends the same picture to both when the user
  gives no end frame, which is what makes the loop.
- `px:frames` sets the clip length; Wan wants 4n+1 frames (the app rounds), 81 by default.
- `px:out` is an image batch, so Pixeliate can pixelise and import it like any other animation.

## What to expect

A video model still redraws the figure rather than deforming it: expect soft pixel style and some palette drift over
the clip, and a background that can bleed in at the end even with the loop forced. For game sprites of a creature
already modelled as a shape guide, the rigged creature workflows (`px_blob_creature`, `px_creature_rig`) stay cleaner
(measured comparison in `docs/rig-vs-video.md`). This workflow is for free-form motion and for loops on a big card.

## Licence

The original workflow is MIT, Copyright (c) 2026 JaySpiffy:

> Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
> documentation files (the "Software"), to deal in the Software without restriction, including without limitation the
> rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to
> permit persons to whom the Software is furnished to do so, subject to the following conditions:
>
> The above copyright notice and this permission notice shall be included in all copies or substantial portions of
> the Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO
> THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
> AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT,
> TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
> SOFTWARE.

This adapted file is distributed under the same MIT licence.
