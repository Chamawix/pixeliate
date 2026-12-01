"""Deterministic in-between frames for the `interpolate_keyframes` action.

Pure Python — no numpy, no torch, no model. The sidecar must be able to
answer a keyframe request without loading a diffusion model, and the
Pixeliate rules forbid inventing motion with diffusion (see
pixeliate/AGENTS.md §1): the motion here is a deterministic blend of
frames the artist already painted.

How a missing frame is built:

  1. the two neighbouring keyframes are located on the timeline (the
     closest keyframe before and the closest keyframe after the missing
     index);
  2. their pixels are mixed with a linear weight in ALPHA-PREMULTIPLIED
     space, so a transparent edge fades without dragging its colour into
     the neighbouring pixel;
  3. the mixed colour is snapped to the nearest colour of the UNION
     palette of the two keyframes (nearest neighbour in colour space), so
     an in-between frame never introduces a colour the artist did not
     paint.

Frames before the first keyframe or after the last one hold the nearest
keyframe: nothing is extrapolated.
"""

from __future__ import annotations

# Colours kept per keyframe for the palette lookup. Pixel art stays well
# below that (32-64 colours); the cap only bounds the cost on
# photographic inputs.
MAX_PALETTE_ENTRIES = 256


# ── Palette helpers ──────────────────────────────────────────────────

def _palette_of(pixels):
    """Distinct RGBA colours of a flat RGBA buffer, most frequent first.

    At most MAX_PALETTE_ENTRIES entries are kept so the snap stays fast;
    the order is deterministic (frequency, then first appearance).
    """
    counts = {}
    order = []
    for i in range(0, len(pixels) - 3, 4):
        colour = (pixels[i], pixels[i + 1], pixels[i + 2], pixels[i + 3])
        if colour in counts:
            counts[colour] += 1
        else:
            counts[colour] = 1
            order.append(colour)
    if len(order) <= MAX_PALETTE_ENTRIES:
        return order
    rank = {colour: i for i, colour in enumerate(order)}
    ranked = sorted(order, key=lambda colour: (-counts[colour], rank[colour]))
    return ranked[:MAX_PALETTE_ENTRIES]


def _union_palette(palette_a, palette_b):
    """Union of two palettes, keeping the origin of every colour.

    Returns a list of (rgba, source) with source in {"a", "b", "both"}.
    """
    union = []
    index = {}
    for colour in palette_a:
        index[colour] = len(union)
        union.append((colour, "a"))
    for colour in palette_b:
        if colour in index:
            i = index[colour]
            union[i] = (union[i][0], "both")
        else:
            index[colour] = len(union)
            union.append((colour, "b"))
    return union


def _premultiply(colour):
    """(r, g, b, a) -> (r*a/255, g*a/255, b*a/255, a)."""
    r, g, b, a = colour
    if a == 0:
        return (0.0, 0.0, 0.0, 0.0)
    f = a / 255.0
    return (r * f, g * f, b * f, float(a))


def _mix(first, second, weight):
    """Linear mix of two premultiplied colours."""
    return (
        first[0] + (second[0] - first[0]) * weight,
        first[1] + (second[1] - first[1]) * weight,
        first[2] + (second[2] - first[2]) * weight,
        first[3] + (second[3] - first[3]) * weight,
    )


def _distance(mixed, colour):
    """Squared distance between a premultiplied colour and a palette entry."""
    pr, pg, pb, pa = _premultiply(colour)
    return (
        (mixed[0] - pr) ** 2
        + (mixed[1] - pg) ** 2
        + (mixed[2] - pb) ** 2
        + (mixed[3] - pa) ** 2
    )


def _ordered_palette(union, prefer):
    """Sort the union palette so the temporally nearer keyframe wins ties."""
    other = "b" if prefer == "a" else "a"
    rank = {"both": 0, prefer: 1, other: 2}
    return sorted(union, key=lambda item: rank[item[1]])


def _snap(mixed, ordered):
    """Nearest palette entry (nearest neighbour in colour space)."""
    best = None
    best_distance = None
    for colour, _source in ordered:
        distance = _distance(mixed, colour)
        if best_distance is None or distance < best_distance:
            best_distance = distance
            best = colour
    return best


# ── Cross-fade ───────────────────────────────────────────────────────

def _cross_fade(pixels_a, pixels_b, weight):
    """Blend two flat RGBA buffers, then snap to the union palette.

    `weight` is the position of the wanted frame between the two
    keyframes (0 = keyframe A, 1 = keyframe B).
    """
    colours_a = _palette_of(pixels_a)
    colours_b = _palette_of(pixels_b)
    union = _union_palette(colours_a, colours_b)
    prefer = "a" if weight < 0.5 else "b"
    ordered = _ordered_palette(union, prefer)

    # The blend only depends on the (colour A, colour B) pair, so the
    # snapped result is cached per pair.
    index_a = {colour: i for i, colour in enumerate(colours_a)}
    index_b = {colour: i for i, colour in enumerate(colours_b)}
    premul_a = [_premultiply(colour) for colour in colours_a]
    premul_b = [_premultiply(colour) for colour in colours_b]

    cache = {}
    out = [0] * len(pixels_a)
    for p in range(0, len(pixels_a), 4):
        colour_a = (pixels_a[p], pixels_a[p + 1], pixels_a[p + 2], pixels_a[p + 3])
        colour_b = (pixels_b[p], pixels_b[p + 1], pixels_b[p + 2], pixels_b[p + 3])
        key = (index_a[colour_a], index_b[colour_b])
        snapped = cache.get(key)
        if snapped is None:
            mixed = _mix(premul_a[key[0]], premul_b[key[1]], weight)
            snapped = _snap(mixed, ordered)
            cache[key] = snapped
        out[p] = snapped[0]
        out[p + 1] = snapped[1]
        out[p + 2] = snapped[2]
        out[p + 3] = snapped[3]
    return out


# ── Public API ───────────────────────────────────────────────────────

def build_inbetween_frames(keyframes, frame_indices, width, height, total_frames=None):
    """Build every frame missing from the timeline.

    keyframes: list of flat RGBA buffers (ints), one per keyframe.
    frame_indices: timeline index of each keyframe.
    Returns the list of the generated frames, ordered by index:
    [{"pixels": [...], "width": w, "height": h, "frame_index": i}, ...]
    """
    width = int(width)
    height = int(height)
    if width <= 0 or height <= 0:
        raise ValueError("width and height must be positive")
    if not keyframes:
        raise ValueError("no keyframe given")
    if len(keyframes) != len(frame_indices):
        raise ValueError("keyframes and frame_indices must have the same length")

    expected = width * height * 4
    for kf in keyframes:
        if len(kf) != expected:
            raise ValueError(f"keyframe must hold {expected} values, got {len(kf)}")

    known = {}
    for kf, index in zip(keyframes, frame_indices):
        known[int(index)] = list(kf)

    total = int(total_frames) if total_frames else 0
    total = max(total, max(known) + 1)

    frames = []
    for index in range(total):
        if index in known:
            continue  # the keyframe itself is already on the timeline
        before = [i for i in known if i < index]
        after = [i for i in known if i > index]
        if not before:
            pixels = list(known[min(after)])
        elif not after:
            pixels = list(known[max(before)])
        else:
            prev_index = max(before)
            next_index = min(after)
            weight = (index - prev_index) / float(next_index - prev_index)
            pixels = _cross_fade(known[prev_index], known[next_index], weight)
        frames.append({
            "pixels": pixels,
            "width": width,
            "height": height,
            "frame_index": index,
        })
    return frames


def interpolate_keyframes(keyframes, frame_indices, width, height,
                          total_frames=None, seed=-1):
    """Sidecar response for the `interpolate_keyframes` action.

    Deterministic: no model, no GPU. The shape matches what the Rust
    command `interpolate_keyframes` expects (status / frames / frame_count).
    """
    try:
        frames = build_inbetween_frames(keyframes, frame_indices, width, height,
                                        total_frames=total_frames)
    except Exception as exc:
        return {"status": "error", "message": f"interpolate_keyframes failed: {exc}"}

    for frame in frames:
        frame["seed"] = int(seed)
    return {
        "status": "ok",
        "frames": frames,
        "frame_count": len(frames),
        "frame_indices": [frame["frame_index"] for frame in frames],
        "width": int(width),
        "height": int(height),
        "method": "deterministic-tween (cross-fade, palette-locked)",
        "message": f"Generated {len(frames)} in-between frame(s) without a model",
    }
