"""tools/compare_rig_video.py: the clip measures on synthetic sprites (no model, no GPU)."""
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import compare_rig_video as C  # noqa: E402


def _square(x, colour=(200, 40, 40), size=32, side=12):
    f = np.zeros((size, size, 4), np.uint8)
    f[10:10 + side, x:x + side] = colour + (255,)
    return f


def test_a_still_clip_has_no_flicker_no_drift_no_noise():
    m = C.measure([_square(5)] * 6)
    assert m["frames"] == 6 and m["colours"] == 1
    assert m["flicker"] == 0.0 and m["area_drift"] == 0.0 and m["palette_drift"] == 0.0
    assert m["isolated_px"] == 0.0 and m["loop_gap"] is None


def test_specks_count_as_isolated_pixels():
    f = _square(5)
    f[2, 2] = (10, 200, 10, 255)
    f[30, 30] = (10, 10, 200, 255)
    assert C.isolated(f) == 2


def test_a_moving_clip_that_jumps_back_has_a_loop_gap():
    frames = [_square(x) for x in range(2, 14, 2)]       # moves right, then the loop jumps back to the start
    m = C.measure(frames)
    assert m["flicker"] > 0
    assert m["loop_gap"] > 2


def test_palette_drift_sees_new_colours(tmp_path):
    frames = [_square(5), _square(5, (40, 200, 40))]
    for i, f in enumerate(frames):
        Image.fromarray(f, "RGBA").save(tmp_path / ("sprite_%02d.png" % i))
    m = C.measure(C.load(tmp_path))
    assert m["palette_drift"] == 1.0 and m["colours"] == 2
    out = tmp_path / "sheet.png"
    C.sheet({"a": frames}, out)
    assert out.is_file()
