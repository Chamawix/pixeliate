#!/usr/bin/env python3
"""Compare two pixel-art animation clips of the same subject (e.g. the rig chain and a video model) with numbers.

    python tools/compare_rig_video.py --clip rig=<sprites dir> --clip video=<sprites dir> [--out sheet.png] [--json out.json]

A <sprites dir> holds sprite_00.png, sprite_01.png ... (RGBA, one direction of one clip). Measures, per clip:
  frames          number of frames
  colours         distinct opaque colours over the whole clip (a pixel-art clip keeps one small palette)
  isolated_px     mean per frame of opaque pixels whose colour matches none of their 8 neighbours (specks, noise)
  flicker         mean share of the silhouette that changes colour between consecutive frames
  loop_gap        change from the last frame back to the first, divided by the mean change between consecutive
                  frames (about 1 = the loop closes as smoothly as any other step; much more = a visible jump)
  area_drift      (max - min) / mean of the opaque area over the clip (the body melting or growing)
  palette_drift   share of the colours of the last frame that the first frame does not have (identity drift)
Stdlib + numpy + Pillow. No model, no GPU.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image


def load(folder: Path) -> list[np.ndarray]:
    frames = sorted(folder.glob("sprite_*.png"))
    if not frames:
        raise SystemExit("no sprite_*.png in %s" % folder)
    return [np.asarray(Image.open(p).convert("RGBA")) for p in frames]


def _key(rgb: np.ndarray) -> np.ndarray:
    rgb = rgb.astype(np.int64)
    return (rgb[..., 0] << 16) | (rgb[..., 1] << 8) | rgb[..., 2]


def isolated(frame: np.ndarray) -> int:
    alpha = frame[..., 3] > 127
    k = np.where(alpha, _key(frame[..., :3]), -1)
    pad = np.pad(k, 1, constant_values=-2)
    h, w = k.shape
    same = np.zeros((h, w), bool)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy == 0 and dx == 0:
                continue
            same |= pad[1 + dy:1 + dy + h, 1 + dx:1 + dx + w] == k
    return int((alpha & ~same).sum())


def change(a: np.ndarray, b: np.ndarray) -> float:
    sil = (a[..., 3] > 127) | (b[..., 3] > 127)
    if not sil.any():
        return 0.0
    diff = (_key(a[..., :3]) != _key(b[..., :3])) | ((a[..., 3] > 127) != (b[..., 3] > 127))
    return float((diff & sil).sum()) / float(sil.sum())


def colours(frame: np.ndarray) -> set:
    alpha = frame[..., 3] > 127
    return set(np.unique(_key(frame[..., :3])[alpha]).tolist())


def measure(frames: list[np.ndarray]) -> dict:
    n = len(frames)
    steps = [change(frames[i], frames[i + 1]) for i in range(n - 1)]
    mean_step = float(np.mean(steps)) if steps else 0.0
    areas = np.array([(f[..., 3] > 127).sum() for f in frames], float)
    allc = set().union(*(colours(f) for f in frames))
    first, last = colours(frames[0]), colours(frames[-1])
    return {
        "frames": n,
        "colours": len(allc),
        "isolated_px": round(float(np.mean([isolated(f) for f in frames])), 1),
        "flicker": round(mean_step, 3),
        "loop_gap": round(change(frames[-1], frames[0]) / mean_step, 2) if mean_step > 0 else None,
        "area_drift": round(float((areas.max() - areas.min()) / max(areas.mean(), 1.0)), 3),
        "palette_drift": round(len(last - first) / max(len(last), 1), 3),
    }


def sheet(clips: dict, out: Path, cells: int = 8, scale: int = 2) -> None:
    rows = []
    for name, frames in clips.items():
        idx = np.linspace(0, len(frames) - 1, cells).round().astype(int)
        rows.append((name, [frames[i] for i in idx]))
    side = max(f.shape[0] for _, fr in rows for f in fr) * scale
    img = Image.new("RGB", (cells * (side + 4) + 4, len(rows) * (side + 4) + 4), (60, 60, 60))
    for r, (_, frames) in enumerate(rows):
        for c, f in enumerate(frames):
            tile = Image.new("RGB", (f.shape[1], f.shape[0]), (214, 214, 214))
            tile.paste(Image.fromarray(f, "RGBA"), (0, 0), Image.fromarray(f, "RGBA"))
            tile = tile.resize((f.shape[1] * scale, f.shape[0] * scale), Image.NEAREST)
            img.paste(tile, (4 + c * (side + 4), 4 + r * (side + 4)))
    img.save(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--clip", action="append", required=True, help="name=<sprites dir>")
    ap.add_argument("--out", help="a sheet PNG: one row per clip, 8 frames spread over it")
    ap.add_argument("--json", help="write the numbers here")
    args = ap.parse_args(argv)
    clips = {}
    for item in args.clip:
        name, _, path = item.partition("=")
        clips[name] = load(Path(path))
    result = {name: measure(frames) for name, frames in clips.items()}
    keys = list(next(iter(result.values())).keys())
    print("%-14s" % "" + "".join("%14s" % k for k in keys))
    for name, m in result.items():
        print("%-14s" % name + "".join("%14s" % m[k] for k in keys))
    if args.out:
        sheet(clips, Path(args.out))
    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
