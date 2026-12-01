#!/usr/bin/env python3
"""
Generate pose reference images for sprite animation.

Creates simple stick-figure/silhouette poses at 512×512 for each frame
of each animation type. These are used as ControlNet inputs to guide
the structural layout of each animation frame.

The poses are drawn as black silhouettes on a transparent background.
When fed to the Canny edge detector, only the figure edges matter —
the background stays clean and won't contaminate the generated frame.
"""
import os
from PIL import Image, ImageDraw

OUTPUT_DIR = os.path.dirname(os.path.abspath(__file__))
SIZE = 512  # ControlNet generation resolution

# Transparent background, black figure
BG = (255, 255, 255, 0)   # transparent
FIGURE = (0, 0, 0, 255)   # black silhouette


def new_canvas():
    img = Image.new("RGBA", (SIZE, SIZE), BG)
    return img, ImageDraw.Draw(img)


def draw_figure(draw, joints, limbs=None, head_r=35, limb_w=28, body_h=80):
    """Draw a stick figure from joint coordinates.

    Args:
        joints: dict with keys: head, neck, chest, hip, l_shoulder, r_shoulder,
                l_elbow, r_elbow, l_hand, r_hand,
                l_hip, r_hip, l_knee, r_knee, l_foot, r_foot
    """
    j = joints

    # Head (circle)
    draw.ellipse(
        [j["head"][0] - head_r, j["head"][1] - head_r,
         j["head"][0] + head_r, j["head"][1] + head_r],
        fill=FIGURE
    )

    # Body: neck → chest → hip
    draw.line([j["neck"], j["chest"], j["hip"]], fill=FIGURE, width=body_h)

    # Arms: shoulder → elbow → hand
    if limbs is None or "l_arm" in limbs:
        draw.line([j["r_shoulder"], j["r_elbow"], j["r_hand"]], fill=FIGURE, width=limb_w)
        draw.line([j["l_shoulder"], j["l_elbow"], j["l_hand"]], fill=FIGURE, width=limb_w)

    # Legs: hip → knee → foot
    if limbs is None or "l_leg" in limbs:
        draw.line([j["r_hip"], j["r_knee"], j["r_foot"]], fill=FIGURE, width=limb_w)
        draw.line([j["l_hip"], j["l_knee"], j["l_foot"]], fill=FIGURE, width=limb_w)

    # Joints (circles for better edge detection)
    for key in ["r_hand", "l_hand", "r_foot", "l_foot",
                 "r_elbow", "l_elbow", "r_knee", "l_knee"]:
        if key in j:
            r = 18
            draw.ellipse(
                [j[key][0] - r, j[key][1] - r,
                 j[key][0] + r, j[key][1] + r],
                fill=FIGURE
            )


def base_pose(cx, cy):
    """Return base standing pose joints centered at (cx, cy)."""
    return {
        "head":       (cx, cy - 180),
        "neck":       (cx, cy - 130),
        "chest":      (cx, cy - 80),
        "hip":        (cx, cy + 20),
        "r_shoulder": (cx - 40, cy - 110),
        "l_shoulder": (cx + 40, cy - 110),
        "r_elbow":    (cx - 60, cy - 30),
        "l_elbow":    (cx + 60, cy - 30),
        "r_hand":     (cx - 55, cy + 40),
        "l_hand":     (cx + 55, cy + 40),
        "r_hip":      (cx - 25, cy + 30),
        "l_hip":      (cx + 25, cy + 30),
        "r_knee":     (cx - 28, cy + 120),
        "l_knee":     (cx + 28, cy + 120),
        "r_foot":     (cx - 32, cy + 210),
        "l_foot":     (cx + 32, cy + 210),
    }


# ════════════════════════════════════════════════════════════
# WALK CYCLE — 4 frames
# ════════════════════════════════════════════════════════════
def walk_poses(cx, cy):
    """4-frame walk cycle. Contact → Recoil → Passing → High-point."""
    poses = []

    # Frame 1: Contact pose (right foot forward, left back)
    j = base_pose(cx, cy)
    j["r_knee"] = (cx - 10, cy + 120)
    j["r_foot"] = (cx + 30, cy + 210)   # right foot forward
    j["l_knee"] = (cx + 45, cy + 110)
    j["l_foot"] = (cx - 45, cy + 210)   # left foot back
    j["r_elbow"] = (cx + 45, cy - 30)   # right arm forward
    j["r_hand"] = (cx + 60, cy + 40)
    j["l_elbow"] = (cx - 45, cy - 30)   # left arm back
    j["l_hand"] = (cx - 60, cy + 40)
    poses.append(j)

    # Frame 2: Recoil (feet together, body slightly lowered)
    j = base_pose(cx, cy + 10)
    j["r_knee"] = (cx - 20, cy + 115)
    j["r_foot"] = (cx + 5, cy + 210)
    j["l_knee"] = (cx + 35, cy + 110)
    j["l_foot"] = (cx - 5, cy + 210)
    j["r_elbow"] = (cx - 50, cy - 20)
    j["r_hand"] = (cx - 40, cy + 50)
    j["l_elbow"] = (cx + 50, cy - 20)
    j["l_hand"] = (cx + 40, cy + 50)
    poses.append(j)

    # Frame 3: Passing (weight on one leg, other lifted)
    j = base_pose(cx, cy - 5)
    j["r_knee"] = (cx - 25, cy + 120)
    j["r_foot"] = (cx - 30, cy + 210)
    j["l_knee"] = (cx + 15, cy + 90)
    j["l_foot"] = (cx + 20, cy + 140)   # left foot lifted
    j["r_elbow"] = (cx - 55, cy - 30)
    j["r_hand"] = (cx - 50, cy + 40)
    j["l_elbow"] = (cx + 50, cy - 30)
    j["l_hand"] = (cx + 50, cy + 40)
    poses.append(j)

    # Frame 4: High point (opposite stride — left foot forward)
    j = base_pose(cx, cy - 10)
    j["r_knee"] = (cx - 45, cy + 110)
    j["r_foot"] = (cx + 45, cy + 210)   # right foot back
    j["l_knee"] = (cx + 10, cy + 120)
    j["l_foot"] = (cx - 30, cy + 210)   # left foot forward
    j["r_elbow"] = (cx - 45, cy - 30)   # right arm back
    j["r_hand"] = (cx - 60, cy + 40)
    j["l_elbow"] = (cx + 45, cy - 30)   # left arm forward
    j["l_hand"] = (cx + 60, cy + 40)
    poses.append(j)

    return poses


# ════════════════════════════════════════════════════════════
# ATTACK SWING — 4 frames
# ════════════════════════════════════════════════════════════
def attack_poses(cx, cy):
    """4-frame overhead attack swing."""
    poses = []

    # Frame 1: Idle stance, weapon lowered
    j = base_pose(cx, cy)
    j["r_hand"] = (cx - 30, cy + 80)    # hand at side
    j["l_hand"] = (cx + 30, cy + 80)
    poses.append(j)

    # Frame 2: Wind up, arms raised overhead
    j = base_pose(cx, cy)
    j["r_elbow"] = (cx - 35, cy - 140)
    j["r_hand"] = (cx - 20, cy - 210)   # raised high
    j["l_elbow"] = (cx + 35, cy - 140)
    j["l_hand"] = (cx + 20, cy - 210)
    poses.append(j)

    # Frame 3: Mid-swing, weapon coming down forward
    j = base_pose(cx, cy + 5)
    j["r_elbow"] = (cx + 20, cy - 80)
    j["r_hand"] = (cx + 60, cy + 20)    # swinging forward
    j["l_elbow"] = (cx - 20, cy - 60)
    j["l_hand"] = (cx - 30, cy + 10)
    poses.append(j)

    # Frame 4: Follow-through, weapon extended
    j = base_pose(cx, cy + 10)
    j["r_elbow"] = (cx + 50, cy - 10)
    j["r_hand"] = (cx + 100, cy + 60)   # fully extended
    j["l_elbow"] = (cx - 30, cy - 30)
    j["l_hand"] = (cx - 50, cy + 20)
    poses.append(j)

    return poses


# ════════════════════════════════════════════════════════════
# IDLE BREATHING — 2 frames with DRAMATICALLY different poses so
# ControlNet is forced to move the character instead of drifting
# only the background.
# ════════════════════════════════════════════════════════════
def idle_poses(cx, cy):
    """2-frame idle breathing cycle with subtle chest/head bob.

    The movement must be small — shoulders/chest rise on frame 1 and fall
    on frame 2. This keeps the character identity while producing a real
    idle animation instead of a scale/distortion artifact.
    """
    poses = []

    # Frame 1: breathing in — chest/head slightly up, shoulders raised
    j = base_pose(cx, cy - 4)
    j["head"] = (cx, cy - 184)
    j["neck"] = (cx, cy - 134)
    j["chest"] = (cx, cy - 84)
    j["hip"] = (cx, cy + 18)
    # shoulders raised slightly
    j["r_shoulder"] = (cx - 42, cy - 114)
    j["l_shoulder"] = (cx + 42, cy - 114)
    j["r_elbow"] = (cx - 58, cy - 28)
    j["l_elbow"] = (cx + 58, cy - 28)
    j["r_hand"] = (cx - 56, cy + 42)
    j["l_hand"] = (cx + 56, cy + 42)
    # hips/legs mostly neutral
    j["r_hip"] = (cx - 25, cy + 28)
    j["l_hip"] = (cx + 25, cy + 28)
    j["r_knee"] = (cx - 28, cy + 120)
    j["l_knee"] = (cx + 28, cy + 120)
    j["r_foot"] = (cx - 32, cy + 210)
    j["l_foot"] = (cx + 32, cy + 210)
    poses.append(j)

    # Frame 2: breathing out — chest/head slightly down, shoulders relaxed
    j = base_pose(cx, cy + 4)
    j["head"] = (cx, cy - 176)
    j["neck"] = (cx, cy - 126)
    j["chest"] = (cx, cy - 76)
    j["hip"] = (cx, cy + 22)
    # shoulders relaxed down
    j["r_shoulder"] = (cx - 40, cy - 108)
    j["l_shoulder"] = (cx + 40, cy - 108)
    j["r_elbow"] = (cx - 55, cy - 20)
    j["l_elbow"] = (cx + 55, cy - 20)
    j["r_hand"] = (cx - 54, cy + 48)
    j["l_hand"] = (cx + 54, cy + 48)
    # legs nearly identical
    j["r_hip"] = (cx - 25, cy + 32)
    j["l_hip"] = (cx + 25, cy + 32)
    j["r_knee"] = (cx - 28, cy + 122)
    j["l_knee"] = (cx + 28, cy + 122)
    j["r_foot"] = (cx - 32, cy + 210)
    j["l_foot"] = (cx + 32, cy + 210)
    poses.append(j)

    return poses


# ════════════════════════════════════════════════════════════
# JUMP — 4 frames
# ════════════════════════════════════════════════════════════
def jump_poses(cx, cy):
    """4-frame jump."""
    poses = []

    # Frame 1: Crouch, preparing to jump
    j = base_pose(cx, cy + 40)
    j["head"] = (cx, cy - 130)
    j["neck"] = (cx, cy - 85)
    j["chest"] = (cx, cy - 35)
    j["hip"] = (cx, cy + 60)
    j["r_knee"] = (cx - 20, cy + 100)
    j["r_foot"] = (cx - 25, cy + 170)
    j["l_knee"] = (cx + 20, cy + 100)
    j["l_foot"] = (cx + 25, cy + 170)
    j["r_hand"] = (cx - 40, cy + 30)
    j["l_hand"] = (cx + 40, cy + 30)
    poses.append(j)

    # Frame 2: Ascending, legs stretching, arms up
    j = base_pose(cx, cy - 30)
    j["head"] = (cx, cy - 210)
    j["r_elbow"] = (cx - 30, cy - 150)
    j["r_hand"] = (cx - 20, cy - 220)
    j["l_elbow"] = (cx + 30, cy - 150)
    j["l_hand"] = (cx + 20, cy - 220)
    j["r_knee"] = (cx - 25, cy + 90)
    j["r_foot"] = (cx - 28, cy + 160)
    j["l_knee"] = (cx + 25, cy + 90)
    j["l_foot"] = (cx + 28, cy + 160)
    poses.append(j)

    # Frame 3: Apex, highest point
    j = base_pose(cx, cy - 60)
    j["head"] = (cx, cy - 240)
    j["r_elbow"] = (cx - 40, cy - 180)
    j["r_hand"] = (cx - 30, cy - 250)
    j["l_elbow"] = (cx + 40, cy - 180)
    j["l_hand"] = (cx + 30, cy - 250)
    j["r_knee"] = (cx - 30, cy + 60)
    j["r_foot"] = (cx - 15, cy + 130)   # tucked
    j["l_knee"] = (cx + 30, cy + 60)
    j["l_foot"] = (cx + 15, cy + 130)
    poses.append(j)

    # Frame 4: Landing, crouched
    j = base_pose(cx, cy + 40)
    j["head"] = (cx, cy - 130)
    j["neck"] = (cx, cy - 85)
    j["chest"] = (cx, cy - 35)
    j["hip"] = (cx, cy + 60)
    j["r_knee"] = (cx - 25, cy + 105)
    j["r_foot"] = (cx - 30, cy + 170)
    j["l_knee"] = (cx + 25, cy + 105)
    j["l_foot"] = (cx + 30, cy + 170)
    j["r_hand"] = (cx - 45, cy + 40)
    j["l_hand"] = (cx + 45, cy + 40)
    poses.append(j)

    return poses


# ════════════════════════════════════════════════════════════
# Main
# ════════════════════════════════════════════════════════════
POSE_GENERATORS = {
    "walk": walk_poses,
    "attack": attack_poses,
    "idle": idle_poses,
    "jump": jump_poses,
}


def generate_all():
    cx, cy = SIZE // 2, SIZE // 2 + 20

    for anim_type, gen_func in POSE_GENERATORS.items():
        joints_list = gen_func(cx, cy)
        for i, joints in enumerate(joints_list):
            img, draw = new_canvas()
            draw_figure(draw, joints)

            path = os.path.join(OUTPUT_DIR, f"{anim_type}_f{i + 1}.png")
            img.save(path)
            print(f"  ✓ {anim_type}_f{i + 1}.png")

    print(f"\nAll pose templates saved to: {OUTPUT_DIR}")


if __name__ == "__main__":
    generate_all()
