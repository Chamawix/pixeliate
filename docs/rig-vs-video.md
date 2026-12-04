# Rig chain or video model? A measured comparison (v0.1)

Pixeliate can animate a monster in two ways:

- **Rig chain**: a 3D clay body is posed by bone keyframes, Krea 2 paints it once, and the paint follows the body exactly. Workflows: `px_blob_creature`, and `px_creature_rig` for the other body shapes.
- **Video model**: Wan 2.2 TI2V 5B (GGUF Q4_K_M) animates a picture from a sentence. Workflow: `wan22_ti2v_5b`.

Both ran on the same 6 GB card (GTX 1660 SUPER), on a slime monster. The two subjects differ because each chain painted its own slime, so judge the motion and the cleanliness, not the colours.

![Rows: rig idle, rig hop, Wan raw, Wan after cleanup; 8 frames spread over each clip](img/rig-vs-video.png)

## Numbers (front view S)

Measured with `python tools/compare_rig_video.py` (the definitions are in its header).

| Clip | Frames | Colours | Isolated px / frame | Flicker | Loop gap | Area drift | Palette drift |
|---|---:|---:|---:|---:|---:|---:|---:|
| Rig, idle | 16 | 39 | 283 | 0.21 | 1.32 | 0.04 | 0.00 |
| Rig, hop | 16 | 39 | 258 | 0.67 | 0.55 | 0.19 | 0.00 |
| Wan 2.2 5B, raw | 33 | 32 | 731 | 0.50 | 1.98 | 0.78 | 0.09 |
| Wan 2.2 5B, after cleanup | 27 | 32 | 680 | 0.49 | 1.98 | 0.25 | 0.09 |

How to read the columns:
- **Isolated px**: noise and specks. Lower is cleaner. Gradients and dithering count too, so it is never 0.
- **Loop gap**: how big the jump from the last frame back to the first is, compared with a normal step. About 1 means a seamless loop.
- **Area drift**: how much the body grows or melts over the clip.
- **Palette drift**: the share of the last frame's colours that the first frame does not have.

The hop has high flicker on purpose: the body squashes and stretches. The Wan clip changes as much while barely moving, and that change is noise.

## Time and coverage

| | Rig chain | Wan 2.2 5B |
|---|---|---|
| One run | 73 to 98 min | 10.5 min |
| What one run gives | 8 directions × 2 clips × 16 frames | 1 direction × 1 clip (33 frames, 27 kept) |
| Same look in every direction | yes: one painted body | no: each direction is a separate video |
| Peak VRAM | 5.9 GB | 5.9 GB |

## Verdict

- **The rig chain is the default for game sprites.** It is clean, loops properly, keeps its shape and palette, and covers 8 directions consistently.
- **The video model stays in the gallery as an option.** It is quick for a single view and free-form motion. It drifts after about two thirds of the clip (the background bleeds in), and the cleanup step cuts the clip there.
- Neither has been rated by eye by the owner yet. These numbers say "cleaner", not "more alive".
