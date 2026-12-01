# Wan 2.2 14B image-to-video (Lightning)

Animates the active layer from a one-line motion prompt ("the knight walks to the right"). It is the reference
workflow of the `animation` archetype and the one to copy when you build your own.

## Requirements

- A GPU with 16 GB of VRAM (measured on a Kaggle T4). It does not fit 6 GB.
- ComfyUI with the [ComfyUI-GGUF](https://github.com/city96/ComfyUI-GGUF) custom nodes.
- The models listed in `workflow.pxwf.json` (`models`), all Apache-2.0. Pixeliate shows which are missing and never downloads by itself.

## How it was tested

49 frames in 401 s on a Kaggle T4 (16 GB). The output is a raw video frame batch: Pixeliate extracts the frames, locks one palette and cleans the stray pixels.

## Output

`px:out`, a batch of frames. No questions are asked.
