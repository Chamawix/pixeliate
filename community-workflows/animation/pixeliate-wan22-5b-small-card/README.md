# Wan 2.2 5B image-to-video (small card)

Animates the active layer from a one-line motion prompt, with the 5B video model. It is the reference
workflow for 6 GB cards; the 14B entry next to it needs 16 GB.

## Requirements

- A GPU with 6 GB of video memory (peak measured: 5.9 GB). The model is offloaded to system memory: plan 16 GB of RAM.
- ComfyUI with the [ComfyUI-GGUF](https://github.com/city96/ComfyUI-GGUF) custom nodes (it needs `Wan22ImageToVideoLatent`, in recent ComfyUI).
- The three models listed in `workflow.pxwf.json` (`models`), all Apache-2.0. Pixeliate shows which are missing and never downloads by itself.

## How it was tested

33 frames at 480 px in 10.5 minutes on a GTX 1660 SUPER (6 GB), prompt "the blob wobbles and bounces gently in place,
static camera", seed 2024, start picture = a pixel art slime. The preview shows the result after Pixeliate's cleanup.

## What to expect

This validates that video animation is possible on a small card, not that it is good. The raw video redraws the
figure instead of deforming it: the pixel style gets soft, and after about two thirds of the clip the background bleeds
into the figure. Pixeliate erases stray pixels and cuts the clip where the figure drifts, so about 27 frames remain.
For monsters, the rig-based creature workflows are cleaner: the measured comparison (noise, loop, drift, time) is in
[docs/rig-vs-video.md](../../../docs/rig-vs-video.md).

## Output

`px:out`, a batch of frames. No questions are asked.
