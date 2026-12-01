"""CLI validation runner — reproduces the V8 roster run.

Usage:
    python -m sprite_pipeline.cli [--model PATH] [--out DIR] [--seeds 42 137]
                                  [--subjects fire_dragon knight] [--masker otsu]

Runs the SAME subjects/prompts/seeds as the validated v8 run
(outputs/v8_pixelart_birefnet) so refactors can be verified by number:
a correct refactor prints identical metrics (cov/comps/flat4/near_white/
mask_parts/color_recovered).
"""
import argparse
import os
import time
from pathlib import Path

from PIL import Image, ImageDraw

from .config import PipelineConfig
from .concept import ConceptGenerator, build_prompt
from .pipeline import SpritePipeline
from .qa import sprite_metrics

# V8 roster (verbatim descriptions)
SUBJECTS = [
    ("fire_dragon", "cute fire dragon with spread wings, orange red scales, cream belly, flame on tail"),
    ("water_blob",  "cute blue water slime monster, translucent round blob body, two big cartoon eyes, small smile"),
    ("grass_beast", "cute leafy plant dinosaur, green skin, fern leaves on its back, long neck, yellow flower on head"),
    ("knight",      "small brave knight in bronze and gold armor, holding round blue shield and sword, red plume on helmet"),
]
DEFAULT_SEEDS = [42, 137]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=os.path.join(os.environ.get("PIXELIATE_MODELS_DIR", "models"), "All-In-One-Pixel-Model"))
    ap.add_argument("--out", default=None, help="output dir (default: experiments/pixel_paint/outputs/v9_refactor)")
    ap.add_argument("--seeds", type=int, nargs="+", default=DEFAULT_SEEDS)
    ap.add_argument("--subjects", nargs="+", default=None)
    ap.add_argument("--masker", default=None, help="birefnet | otsu")
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--retries", type=int, default=1, dest="max_attempts",
                    help="max attempts per sprite (default 1 = exact V8 behavior; "
                         "the app uses 3 with seed retry on bad coverage)")
    args = ap.parse_args()

    # cli.py is at pixeliate/src-tauri/sidecar/sprite_pipeline/cli.py
    root = Path(__file__).resolve().parents[4]
    out = Path(args.out) if args.out else root / "experiments" / "pixel_paint" / "outputs" / "v9_refactor"
    out.mkdir(parents=True, exist_ok=True)

    subjects = [(n, d) for n, d in SUBJECTS if not args.subjects or n in args.subjects]

    cfg = PipelineConfig()
    cfg.max_attempts = max(1, args.max_attempts)
    print("Loading All-In-One-Pixel-Model (fp32)...")
    gen = ConceptGenerator.standalone(args.model, args.device)
    masker = None
    if args.masker:
        from .masker import get_masker
        masker = get_masker(cfg, prefer=args.masker)
    pipe = SpritePipeline(generator=gen, masker=masker, config=cfg)

    t_all = time.time()
    results = []
    for name, desc in subjects:
        for seed in args.seeds:
            t0 = time.time()
            r = pipe.generate_sprite(desc, seed=seed)
            dt = time.time() - t0
            if r["status"] != "ok":
                print(f"{name:12s} s{seed:4d}: FAIL after {r.get('attempts', '?')} attempts "
                      f"({r.get('message', '')[:60]})")
                continue
            d = out / f"{name}_seed{seed}"
            d.mkdir(exist_ok=True)
            # save artifacts (concept is not returned; sprite + palette are)
            r["sprite"].save(d / "sprite64.png")
            r["sprite"].resize((512, 512), Image.NEAREST).save(d / "sprite64_x8.png")
            m = r["metrics"]
            print(f"{name:12s} s{seed:4d}: {dt:4.0f}s cov={m['coverage']*100:5.1f}% "
                  f"comps={m['components']} flat4={m['flat4']*100:3.0f}% "
                  f"near-white={m['near_white']:4d} "
                  f"maskparts={r['mask_parts']} color-recovered={r['color_recovered_px']}px")
            results.append((name, seed, d, r))

    print(f"\ntotal {time.time() - t_all:.0f}s")

    # contact sheet
    rows = []
    for name, seed, d, r in results:
        s = Image.open(d / "sprite64_x8.png").convert("RGB").resize((256, 256), Image.NEAREST)
        row = Image.new("RGB", (260, 256), (40, 40, 40))
        row.paste(s, (2, 0))
        dd = ImageDraw.Draw(row)
        dd.text((4, 4), f"{name} seed {seed}", fill=(255, 255, 0))
        rows.append(row)
    if rows:
        sheet = Image.new("RGB", (260, 256 * len(rows)), (20, 20, 20))
        for i, r_ in enumerate(rows):
            sheet.paste(r_, (0, i * 256))
        sheet.save(out / "contact_sheet.png")
        print(f"[OK] {out / 'contact_sheet.png'}")


if __name__ == "__main__":
    main()
