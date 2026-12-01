"""clean_video_sprites: stray pixels go, the clip stops where the figure drifts."""
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src-tauri" / "jobs"))
import gen_jobs  # noqa: E402


def frame(blob=(40, 88, 40, 88), extra=()):
    arr = np.zeros((128, 128, 4), np.uint8)
    y0, y1, x0, x1 = blob
    arr[y0:y1, x0:x1] = (30, 160, 40, 255)
    for y, x in extra:
        arr[y, x] = (200, 200, 0, 255)
    return Image.fromarray(arr, "RGBA")


def alive(img):
    return int((np.array(img)[..., 3] > 127).sum())


def test_stray_pixels_are_erased_and_the_figure_is_kept():
    base = alive(frame())
    sprites = [frame(extra=[(5, 5), (6, 5), (100, 120)]) for _ in range(10)]
    out, info = gen_jobs.clean_video_sprites(sprites)
    assert all(alive(s) == base for s in out)
    assert info["stray_removed"] == 10 * 3 and info["dropped"] == 0


def test_a_piece_of_four_pixels_or_more_is_kept():
    arr = np.array(frame())
    arr[100:102, 100:102] = (255, 0, 0, 255)                    # 2x2 = 4 px: a real detail (an eye, a spark)
    out, _ = gen_jobs.clean_video_sprites([Image.fromarray(arr, "RGBA")] * 10)
    assert alive(out[0]) == alive(frame()) + 4


def test_the_clip_stops_at_the_first_drifted_frame():
    good = [frame() for _ in range(14)]
    drifted = [frame(blob=(10, 118, 10, 118)) for _ in range(6)]       # the figure suddenly covers far more
    out, info = gen_jobs.clean_video_sprites(good + drifted)
    assert len(out) == 14 and info == {"kept": 14, "dropped": 6, "stray_removed": 0}


def test_a_short_stable_start_never_cuts_below_the_minimum():
    sprites = [frame()] * 3 + [frame(blob=(10, 118, 10, 118))] * 12
    out, info = gen_jobs.clean_video_sprites(sprites)
    assert len(out) == gen_jobs.MIN_KEPT_FRAMES and info["kept"] == gen_jobs.MIN_KEPT_FRAMES


def test_a_gentle_wobble_is_not_cut():
    sprites = [frame(blob=(40, 88 + (i % 3) * 2, 40, 88)) for i in range(20)]       # a few percent of area
    out, info = gen_jobs.clean_video_sprites(sprites)
    assert len(out) == 20 and info["dropped"] == 0


def test_an_empty_clip_is_returned_as_is():
    out, info = gen_jobs.clean_video_sprites([])
    assert out == [] and info["kept"] == 0
