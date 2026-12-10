"""Motivated camera: every move knows what the picture shows and where its subject is (owner, 10 Dec 2026).

The old camera zoomed in or out around the middle and swept wide pictures corner to corner at random, so a face could
drift out of frame and every shot moved the same way. The picture library (video/picture_catalogue.py) now tells us,
per picture, the shot type, the mood and where the main face / subject is. Each shot gets a move that suits it:

- push_in    close-ups, objects, a hook: a slow push that ends framed on the face.
- pull_out   wide shots, groups, settings: start on the subject, open up to reveal the rest.
- snap_in    action and the first shot of a Reel: a fast punch onto the subject, then a slow creep.
- pan_to     a wide picture: travel across it and LAND on the subject (not corner to corner).
- tilt_up    a medium shot with the face high in the frame: start on the body, rise to the face.
- drift      a held, lightly zoomed lateral glide past the subject - the breather between bigger moves.
Tense, dark or angry moments add a slight roll (a dutch angle that settles). No two shots in a row get the same move.

Sub-pixel smooth: the window is sampled with an affine EXTENT transform, so a slow move never jitters a pixel at a time.
"""

from __future__ import annotations

import math
from typing import List, Optional, Sequence, Tuple

from PIL import Image

MOVES = ("push_in", "pull_out", "snap_in", "pan_to", "tilt_up", "drift")
DARK_MOODS = ("tense", "dark", "angry", "ominous", "sinister", "menacing", "scary", "grim", "furious")
DEFAULT_FOCUS = (0.5, 0.4)  # unknown picture: faces sit a little above the middle far more often than below

#: what each move is for, in words, for the agents (exported with the editor capabilities)
CAMERA_GUIDE = {
    "motivated": "Each shot gets a move that suits what it shows and ends on the subject: push in on faces, pull out "
                 "on wide shots and groups, snap in on action and the hook, pan across a wide picture to land on the "
                 "subject, tilt up from body to face, a slow drift between bigger moves; tense or dark shots settle "
                 "out of a slight roll. Never the same move twice in a row.",
    "classic": "The old camera: a random slow zoom in or out around the middle, wide pictures swept edge to edge.",
}


def ease_in_out(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


def ease_out(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return 1 - (1 - x) ** 3


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def is_wide(size: Tuple[int, int], out: Tuple[int, int]) -> bool:
    """A canvas clearly wider than the frame: there is something to travel across."""
    return size[0] / size[1] > (out[0] / out[1]) * 1.3


def choose(shot_type: str, mood: str, wide: bool, focus: Tuple[float, float], index: int, previous: str,
           first: bool) -> Tuple[str, bool]:
    """(move, roll) for one shot."""
    shot_type = (shot_type or "").lower()
    if first:
        move = "snap_in" if shot_type == "action" else "push_in"
    elif wide:
        move = "pan_to"
    elif shot_type == "action":
        move = "snap_in"
    elif shot_type in ("wide", "group", "setting"):
        move = "pull_out"
    elif shot_type == "medium" and focus[1] < 0.35:
        move = "tilt_up"
    elif shot_type in ("close-up", "object", "medium"):
        move = "push_in"
    else:
        move = ("push_in", "pull_out", "drift")[index % 3]
    if move == previous:
        alternatives = {"push_in": ("drift", "pull_out"), "pull_out": ("push_in", "drift"),
                        "snap_in": ("push_in", "drift"), "pan_to": ("pull_out", "push_in"),
                        "tilt_up": ("push_in", "drift"), "drift": ("push_in", "pull_out")}
        move = alternatives[move][0] if alternatives[move][0] != previous else alternatives[move][1]
    roll = any(m in (mood or "").lower() for m in DARK_MOODS)
    return move, roll


def plan(shots: Sequence) -> None:
    """Give every still shot its move (in place: sets shot.move and shot.roll)."""
    previous, rolled_last = "", False
    for i, shot in enumerate(shots):
        if getattr(shot, "clip", None) or getattr(shot, "image", None) is None:
            previous, rolled_last = "", False
            continue
        size = shot.image.size
        from .visuals import H, W

        move, roll = choose(getattr(shot, "shot_type", ""), getattr(shot, "mood", ""), is_wide(size, (W, H)),
                            getattr(shot, "focus", None) or DEFAULT_FOCUS, i, previous, first=i == 0)
        roll = roll and not rolled_last  # a roll on a tense shot, never two in a row: a seasoning, not a style
        shot.move, shot.roll = move, roll
        previous, rolled_last = move, roll


def window(size: Tuple[int, int], out: Tuple[int, int], move: str, focus: Tuple[float, float], progress: float,
           amount: float) -> Tuple[float, float, float, float, float]:
    """(left, top, right, bottom, zoom) of the camera window on the canvas at this point of the shot."""
    bw, bh = size
    ww0 = bh * out[0] / out[1]
    wh0 = bh
    if ww0 > bw:  # canvas narrower than the frame's shape
        ww0, wh0 = bw, bw * out[1] / out[0]
    fx, fy = focus[0] * bw, focus[1] * bh
    cx0, cy0 = bw / 2, bh / 2
    e, a = ease_in_out(progress), max(0.0, min(1.0, amount))
    if is_wide(size, out):
        # the frame already shows only a slice of a wide picture, enlarged to fill the height; zooming further on top
        # gets soft fast (tested 10 Dec on a 1280x720 still), so the moves there travel more and push less
        a *= 0.35
    if move == "push_in":
        z = 1 + 0.30 * a * e
        cx, cy = lerp(cx0, fx, e), lerp(cy0, fy, e)
    elif move == "pull_out":
        z = 1 + 0.30 * a * (1 - e)
        cx, cy = lerp(fx, cx0, e), lerp(fy, cy0, e)
    elif move == "snap_in":
        q = ease_out(progress / 0.18)
        z = 1 + 0.26 * a * q + 0.05 * a * progress
        cx, cy = lerp(cx0, fx, q), lerp(cy0, fy, q)
    elif move == "pan_to":
        z = 1 + 0.06 * a * e
        start = (ww0 / z) / 2 if fx > bw / 2 else bw - (ww0 / z) / 2
        cx, cy = lerp(start, fx, e), lerp(cy0, fy, e)
    elif move == "tilt_up":
        z = 1 + 0.22 * a
        wh = wh0 / z
        cx = fx
        cy = lerp(bh - wh / 2, fy, e)
    else:  # drift
        z = 1 + 0.14 * a
        ww = ww0 / z
        cx = fx + (e - 0.5) * 0.14 * ww * (1 if focus[0] <= 0.5 else -1)
        cy = lerp(cy0, fy, 0.6)
    ww, wh = ww0 / z, wh0 / z
    cx = min(bw - ww / 2, max(ww / 2, cx))
    cy = min(bh - wh / 2, max(wh / 2, cy))
    return cx - ww / 2, cy - wh / 2, cx + ww / 2, cy + wh / 2, z


def render(big: Image.Image, out: Tuple[int, int], move: str, focus: Optional[Tuple[float, float]], progress: float,
           amount: float, roll: bool = False) -> Image.Image:
    """The frame the camera sees at `progress` (0-1) through the shot."""
    focus = focus or DEFAULT_FOCUS
    left, top, right, bottom, _ = window(big.size, out, move, focus, progress, amount)
    if not roll:
        return big.transform(out, Image.EXTENT, (left, top, right, bottom), Image.BILINEAR)
    # a dutch angle that settles: sample a slightly larger window, rotate, keep the middle
    angle = (-2.6 + 2.6 * ease_out(progress)) * max(0.3, amount)
    pad = 1 + abs(math.sin(math.radians(angle))) * 2 + 0.02
    cx, cy, w, h = (left + right) / 2, (top + bottom) / 2, (right - left) * pad, (bottom - top) * pad
    box = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
    over = (int(out[0] * pad), int(out[1] * pad))
    img = big.transform(over, Image.EXTENT, box, Image.BILINEAR).rotate(angle, Image.BILINEAR)
    dx, dy = (over[0] - out[0]) // 2, (over[1] - out[1]) // 2
    return img.crop((dx, dy, dx + out[0], dy + out[1]))


def whip(img: Image.Image, strength: float, direction: int) -> Image.Image:
    """Whip-pan into a shot: the picture arrives sliding fast, smeared along its motion."""
    if strength <= 0.01:
        return img
    w, h = img.size
    smear = img.resize((max(8, int(w / (1 + 30 * strength))), h), Image.BILINEAR).resize((w, h), Image.BILINEAR)
    moved = Image.blend(img, smear, min(1.0, strength * 1.2))
    shift = int(direction * w * 0.35 * strength ** 2)
    out = Image.new("RGB", (w, h))
    out.paste(moved, (shift, 0))
    out.paste(smear.transpose(Image.FLIP_LEFT_RIGHT), (shift - direction * w, 0))  # what is leaving, smeared
    return out


def zoom_burst(img: Image.Image, strength: float) -> Image.Image:
    """Zoom-blur into a shot: it lands out of a fast push, edges streaking toward the middle."""
    if strength <= 0.01:
        return img
    w, h = img.size
    acc = img
    for k in range(1, 4):
        z = 1 + 0.08 * k * strength
        cw, ch = w / z, h / z
        layer = img.transform((w, h), Image.EXTENT, ((w - cw) / 2, (h - ch) / 2, (w + cw) / 2, (h + ch) / 2),
                              Image.BILINEAR)
        acc = Image.blend(acc, layer, 0.5 / k)
    z = 1 + 0.18 * strength
    cw, ch = w / z, h / z
    return acc.transform((w, h), Image.EXTENT, ((w - cw) / 2, (h - ch) / 2, (w + cw) / 2, (h + ch) / 2), Image.BILINEAR)
