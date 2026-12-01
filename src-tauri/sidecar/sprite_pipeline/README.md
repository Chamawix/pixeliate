# Sprite Pipeline (V8)

Low-VRAM character sprite generation — validated 2026-08-14 on the
GTX 1660 SUPER 6GB (fp32, Turing NaN workaround).

## Flow

```
description ──> [Stage 1] SD concept 512x512, white bg   concept.py
                     │        All-In-One-Pixel-Model, fp32
                     ▼
                [Stage 2] BiRefNet mask + recovery       masker.py
                     │        rembg birefnet-portrait ONNX
                     │        strong/weak alpha + color rescue (wings!)
                     ▼
                [Stage 3] KMeans-16 palette              palette.py
                     │        subject pixels, luminance-sorted
                     ▼
                [Stage 4] mode-downscale 64x64           downscale.py
                     │        8x8 cells -> mode index, dust removal
                     ▼
                [Stage 5] QA verdict                     qa.py
                              coverage band -> seed retry
```

## Module map

| Module         | Responsibility                          | Swap for                        |
|----------------|-----------------------------------------|---------------------------------|
| `config.py`    | All knobs (`PipelineConfig`)            | —                               |
| `concept.py`   | SD generation adapter                   | SDXL, other checkpoints         |
| `masker.py`    | `BiRefNetMasker` / `OtsuMasker`         | other rembg sessions, SAM       |
| `palette.py`   | KMeans palette                          | fixed game palettes             |
| `downscale.py` | mode-downscale + grid→image             | ordered dithering               |
| `qa.py`        | coverage/flat4 metrics + retry verdict  | learned QA                      |
| `pipeline.py`  | `SpritePipeline` orchestrator           | —                               |
| `deps.py`      | lazy pip deps + ONNX prefetch           | —                               |
| `cli.py`       | V8 roster validation runner             | —                               |

## Usage

Inside the sidecar (engine already has the SD pipeline loaded — it is
passed in, no duplicate VRAM):

```python
from sprite_pipeline import SpritePipeline, ConceptGenerator
pipe = SpritePipeline(generator=ConceptGenerator(engine.pipeline, engine.device))
result = pipe.generate_sprite("cute fire dragon with spread wings")
```

Standalone validation (must reproduce the V8 table):

```
python -m sprite_pipeline.cli --model <models dir>/All-In-One-Pixel-Model
```

Expected (birefnet, seeds 42/137): fire_dragon 31.6%/33.3% cov comps=1,
knight 22.4%/45.1% comps=1 (was 80%/77% with threshold masks),
water_blob s137 ~96% (known fill-frame outlier, retried by QA).

## Validated numbers (V8 run)

| subject      | seed | cov    | comps | flat4 | maskparts |
|--------------|------|--------|-------|-------|-----------|
| fire_dragon  | 42   | 31.6%  | 1     | 25%   | 2 (wing recovered) |
| fire_dragon  | 137  | 33.3%  | 1     | 31%   | 1         |
| water_blob   | 42   | 20.0%  | 1     | 21%   | 1         |
| water_blob   | 137  | 96.5%  | 1     | 25%   | 1 (fill-frame — QA retries) |
| grass_beast  | 42   | 41.4%  | 1     | 14%   | 1         |
| grass_beast  | 137  | 34.1%  | 1     | 26%   | 1         |
| knight       | 42   | 22.4%  | 1     | 6%    | 1         |
| knight       | 137  | 45.1%  | 1     | 14%   | 1         |

## Why these choices (history)

- **Pixel-native generation**: photoreal models (Realistic Vision)
  baked gradients/glow into concepts that no downscaler could fix.
  All-In-One-Pixel-Model generates concepts that are "not pixel perfect
  but fixable with pixelating tools" — our mode-downscaler IS that tool.
- **BiRefNet-portrait**: benchmarked IoU 0.416 / 63.2% wing-keep vs
  u2net 0.390/62.7%, silueta 0.381, isnet 0.339/0% (isnet KILLS wings).
- **Component recovery**: strong/weak alpha split + KMeans color match
  is what saves disconnected wings (see `masker.py` docstring).
- **fp32 everywhere**: Turing GPUs produce NaN in fp16 (all-black frames).
- **White bg prompt**: BiRefNet segments subject-from-white reliably,
  unlike luminance thresholding (knight's silver armor == gray bg).
