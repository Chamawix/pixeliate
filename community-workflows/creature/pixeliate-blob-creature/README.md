# Blob creature, 8 directions, idle and hop

Turns one sentence into an animated blob monster: Krea2 paints seven views of a grey clay blob, then Pixeliate's
nodes refit the painting on the 3D body and warp it along the body's motion. The result is an idle loop and a hop,
8 directions x 16 frames, in pixels with one shared palette.

## Requirements

- A GPU with 6 GB of video memory (peak measured: 5.9 GB) and 16 GB of system memory.
- ComfyUI with three node packs: [comfyui-pixeliate](https://github.com/Chamawix/pixeliate/tree/main/comfyui-pixeliate)
  (shipped with Pixeliate), [ComfyUI-GGUF](https://github.com/city96/ComfyUI-GGUF) and
  [comfyui-krea2edit](https://github.com/lbouaraba/comfyui-krea2edit).
- The four models listed in `workflow.pxwf.json`. Krea 2 and its identity-edit LoRA (v1.2) are under the
  Krea 2 Community License: free below 1 M USD of yearly revenue. The newer V2 LoRA is non-commercial: do not swap it in
  for commercial work. Pixeliate never downloads a model by itself.
- The refit and warp steps need the 3D helper environment (setting `idol_python`); without it the workflow stops
  with a message saying so.

## How it was tested

Four runs on a GTX 1660 SUPER (6 GB), description "a cute slime monster with two big eyes", element fire.
They took 73 to 98 minutes each (the seven Krea2 views are most of it). The preview is seed 77, after two fixes
those runs found: one seed shared by the seven views, and a "no grey" sentence for the three back views.

## What to expect

The eight directions agree in shape and colour. The back views have no face, as a slime seen from behind should.
The hop squashes and stretches; the idle breathes gently. Expect a long run: start it before a break, or use the
night queue.

## Output

`px:out:idle:<DIR>` and `px:out:hop:<DIR>` for the 8 directions, already in pixels. No questions are asked.
