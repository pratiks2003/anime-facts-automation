"""Senpai: the channel's narrator, drawn in every Reel (owner, 11 Dec 2026: "something no one has done - when they see
my content: oh, it's him again"; "let him have a face narrating the whole thing, with expressions").

The character is design 2a from tools/host_designs.py (a round black shadow creature with little horns, smoke curling
off them, glowing pink eyes and a toothy grin, outlined in the page's hot pink), redrawn here in code so it is sharp at
any size and every part moves:
- it TALKS: the mouth opens with the narration's loudness, frame by frame;
- it FEELS: each scene of the script carries a "face" the writer chose for that line (grin, sly, excited, shocked,
  sad, angry, whisper), and the body acts it (bounce, jolt, droop, tremble, lean in);
- it WATCHES: its pupils look towards the character on screen, and it blinks;
- it NEVER COVERS A FACE: every shot it takes the free corner farthest from the picture's subject (the picture library
  records where the face is), and it is drawn under the hook text and captions, so text always stays on top.
Opening: it pops up big and says the hook. Twist: it grows with the scene's face. Ending: the frame dims and Senpai
takes the middle for the question.
"""

from __future__ import annotations

import math
import random
from functools import lru_cache
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

# ---------------------------------------------------------------------------------------------- the drawing
CW, CH = 640, 900          # canonical character canvas (px); drawn at SS x and scaled down
SS = 2
PINK = (255, 84, 178)
PINK_DEEP = (176, 40, 140)
EYE_RING = (255, 112, 196)
EYE_IN = (255, 176, 222)
PUPIL = (104, 26, 76)
INSIDE = (58, 12, 44)
TONGUE = (236, 112, 176)
TOOTH = (250, 248, 255)
TOOTH_SHADE = (190, 170, 220)
SMOKE = (150, 138, 172)

# body outline, clockwise from the top of the head (canvas px)
BODY = [(300, 112), (400, 122), (478, 160), (532, 228), (552, 318), (548, 420), (556, 520), (578, 610), (572, 715),
        (528, 808), (448, 868), (352, 866), (246, 812), (150, 722), (82, 610), (50, 490), (52, 370), (82, 262),
        (138, 184), (212, 134)]
HORN_L = [(118, 222), (84, 200), (56, 178), (40, 156), (74, 160), (112, 170), (156, 178)]
HORN_R = [(466, 152), (500, 140), (534, 126), (566, 112), (556, 140), (540, 176), (526, 214)]
EYES = ((216, 352), (404, 352))
EYE_R = 48
MOUTH_Y = 470


def catmull(points: Sequence[Tuple[float, float]], steps: int = 14, closed: bool = True) -> List[Tuple[float, float]]:
    pts = list(points)
    n = len(pts)
    out = []
    rng = range(n) if closed else range(n - 1)
    for i in rng:
        p0, p1 = pts[(i - 1) % n] if closed or i > 0 else pts[0], pts[i]
        p2 = pts[(i + 1) % n]
        p3 = pts[(i + 2) % n] if closed or i + 2 < n else pts[-1]
        for k in range(steps):
            t = k / steps
            t2, t3 = t * t, t * t * t
            out.append(tuple(0.5 * ((2 * p1[j]) + (-p0[j] + p2[j]) * t + (2 * p0[j] - 5 * p1[j] + 4 * p2[j] - p3[j]) * t2
                                    + (-p0[j] + 3 * p1[j] - 3 * p2[j] + p3[j]) * t3) for j in (0, 1)))
    if not closed:
        out.append(pts[-1])
    return out


def _s(pts):  # canvas -> supersampled px
    return [(x * SS, y * SS) for x, y in pts]


def _mix(a, b, k):
    return tuple(int(a[i] + (b[i] - a[i]) * k) for i in range(3))


@lru_cache(maxsize=1)
def body_layer() -> Image.Image:
    """Body, horns and the pink outline (static: drawn once)."""
    img = Image.new("RGBA", (CW * SS, CH * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for horn in (HORN_L, HORN_R):
        h = _s(catmull(horn, 8))
        d.polygon(h, fill=(0, 0, 0, 255))
        d.line(h + [h[0]], fill=PINK + (255,), width=6 * SS, joint="curve")
    outline = catmull(BODY, 16)
    d.polygon(_s(outline), fill=(2, 1, 4, 255))
    ys = [p[1] for p in outline]
    top, bottom = min(ys), max(ys)
    for a, b in zip(outline, outline[1:] + outline[:1]):  # the outline fades from hot pink to deep plum downwards
        k = ((a[1] + b[1]) / 2 - top) / (bottom - top)
        d.line(_s([a, b]), fill=_mix(PINK, PINK_DEEP, k ** 1.3) + (255,), width=9 * SS)
        d.ellipse([a[0] * SS - 4.5 * SS, a[1] * SS - 4.5 * SS, a[0] * SS + 4.5 * SS, a[1] * SS + 4.5 * SS],
                  fill=_mix(PINK, PINK_DEEP, k ** 1.3) + (255,))
    # a soft plum sheen on the left of the body, like the design's rim light
    sheen = Image.new("L", img.size, 0)
    ImageDraw.Draw(sheen).ellipse([90 * SS, 250 * SS, 210 * SS, 760 * SS], fill=46)
    sheen = sheen.filter(ImageFilter.GaussianBlur(40 * SS))
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).polygon(_s(catmull(BODY, 16)), fill=255)
    tint = Image.new("RGBA", img.size, (120, 40, 110, 0))
    tint.putalpha(Image.fromarray(np.minimum(np.asarray(sheen), np.asarray(mask))))
    img = Image.alpha_composite(img, tint)
    return img.resize((CW, CH), Image.LANCZOS)


@lru_cache(maxsize=24)
def smoke_layer(phase: int) -> Image.Image:
    """Two wisps curling up from the horn tips; phase 0..11 makes them drift."""
    img = Image.new("RGBA", (CW, CH), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    p = phase / 12 * 2 * math.pi
    for (x0, y0, side) in ((42, 156, -1), (564, 112, 1)):
        for k in range(60):
            u = k / 59
            y = y0 - u * 150
            x = x0 + side * 6 + 14 * math.sin(u * 7.5 - p * 1.0 + (0 if side < 0 else 1.7)) * (0.3 + u)
            r = 7.5 * (1 - u) + 1.5
            d.ellipse([x - r, y - r, x + r, y + r], fill=SMOKE + (int(190 * (1 - u ** 1.5)),))
    return img.filter(ImageFilter.GaussianBlur(1.6))


# ---------------------------------------------------------------------------------------------- faces
# eye: scale, pupil (fraction of r), lid (share of the eye covered from the top), tilt (+ inner corner down = angry,
# - outer corner down = sad), sparkle; mouth: shape; act: how the body moves.
FACES: Dict[str, dict] = {
    "grin":    dict(eye=dict(scale=1.0, pupil=0.40, lid=0.0, tilt=0.0), mouth="grin", act="bob"),
    "sly":     dict(eye=dict(scale=1.0, pupil=0.40, lid=0.46, tilt=-0.10), mouth="smirk", act="sway"),
    "excited": dict(eye=dict(scale=1.12, pupil=0.32, lid=0.0, tilt=0.0, sparkle=True), mouth="grin_big", act="bounce"),
    "shocked": dict(eye=dict(scale=1.28, pupil=0.18, lid=0.0, tilt=0.0), mouth="o", act="jolt"),
    "sad":     dict(eye=dict(scale=0.96, pupil=0.42, lid=0.34, tilt=-0.42, look=(0, 0.35)), mouth="frown", act="droop"),
    "angry":   dict(eye=dict(scale=1.0, pupil=0.30, lid=0.38, tilt=0.48), mouth="clench", act="tremble"),
    "whisper": dict(eye=dict(scale=1.0, pupil=0.40, lid=0.30, tilt=0.0), mouth="small", act="lean"),
}
FACE_NAMES = tuple(FACES)
FACE_GUIDE = {
    "grin": "telling a fact with relish (the default)",
    "sly": "a secret, a hint, a mystery, a teasing question",
    "excited": "hype, a big win, a cool power, a release date",
    "shocked": "the twist, a reveal, something nobody expected",
    "sad": "a loss, a death, a goodbye, a sad backstory",
    "angry": "a villain's cruelty, an injustice, a betrayal",
    "whisper": "a spoiler, a quiet confession, 'don't tell anyone'",
}


def default_face(role: str, mood: str = "") -> str:
    """When the script gave no face: the line's role and the Reel's mood decide."""
    role, mood = (role or "").lower(), (mood or "").lower()
    if role == "twist":
        return "shocked"
    if role == "hook":
        return "sly" if mood in ("mystery", "sad") else "excited"
    if role == "outro":
        return "sly"
    if mood == "sad":
        return "sad"
    if mood == "mystery":
        return "sly"
    return "grin"


def _eye(d: ImageDraw.ImageDraw, glow: ImageDraw.ImageDraw, cx: float, cy: float, spec: dict, blink: float,
         look: Tuple[float, float], side: int) -> None:
    r = EYE_R * spec.get("scale", 1.0) * SS
    cx, cy = cx * SS, cy * SS
    glow.ellipse([cx - r * 1.45, cy - r * 1.45, cx + r * 1.45, cy + r * 1.45], fill=PINK + (150,))
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=EYE_RING + (255,))
    ri = r * 0.78
    d.ellipse([cx - ri, cy - ri, cx + ri, cy + ri], fill=EYE_IN + (255,))
    lx, ly = look
    base = spec.get("look", (0, 0))
    px, py = cx + (lx + base[0]) * r * 0.38, cy + (ly + base[1]) * r * 0.38
    rp = r * spec.get("pupil", 0.4)
    d.ellipse([px - rp, py - rp, px + rp, py + rp], fill=PUPIL + (255,))
    d.ellipse([px - rp * 0.75 - r * 0.12, py - rp * 0.9 - r * 0.05, px - rp * 0.15, py - rp * 0.3],
              fill=(255, 235, 248, 230))
    if spec.get("sparkle"):
        sx, sy, sr = cx + r * 0.42, cy - r * 0.42, r * 0.22
        d.polygon([(sx, sy - sr), (sx + sr * 0.3, sy - sr * 0.3), (sx + sr, sy), (sx + sr * 0.3, sy + sr * 0.3),
                   (sx, sy + sr), (sx - sr * 0.3, sy + sr * 0.3), (sx - sr, sy), (sx - sr * 0.3, sy - sr * 0.3)],
                  fill=(255, 255, 255, 255))
    lid = max(spec.get("lid", 0.0), blink)
    if lid > 0.01:
        tilt = spec.get("tilt", 0.0) * (1 - blink)
        inner = 1 if side < 0 else -1          # +x direction towards the nose
        y_mid = cy - r * 1.15 + 2 * r * 1.15 * lid
        y_in, y_out = y_mid + tilt * r, y_mid - tilt * r
        x_in, x_out = cx + inner * r * 1.25, cx - inner * r * 1.25
        lid_mask = Image.new("L", d._image.size, 0)
        md = ImageDraw.Draw(lid_mask)
        md.polygon([(x_out, cy - r * 1.6), (x_in, cy - r * 1.6), (x_in, y_in), (x_out, y_out)], fill=255)
        eye_mask = Image.new("L", d._image.size, 0)
        ImageDraw.Draw(eye_mask).ellipse([cx - r * 1.06, cy - r * 1.06, cx + r * 1.06, cy + r * 1.06], fill=255)
        from PIL import ImageChops
        cut = ImageChops.multiply(lid_mask, eye_mask)
        d._image.paste((2, 1, 4, 255), (0, 0), cut)
        if blink < 0.85:  # the lid's edge, a thin plum line
            k = (y_in - y_out) / (x_in - x_out)
            xs = [cx - r, cx + r]
            pts = [(x, y_out + k * (x - x_out)) for x in xs]
            seg = Image.new("L", d._image.size, 0)
            ImageDraw.Draw(seg).line(pts, fill=255, width=int(4 * SS))
            d._image.paste((150, 40, 110, 255), (0, 0), ImageChops.multiply(seg, eye_mask))
        if blink > 0.85:  # closed: a thin glowing line where the eye was
            d.line([(cx - r * 0.85, cy + r * 0.55), (cx, cy + r * 0.72), (cx + r * 0.85, cy + r * 0.55)],
                   fill=EYE_RING + (255,), width=int(5 * SS))


def _bez(a, c, b, n=24):
    return [((1 - t) ** 2 * a[0] + 2 * (1 - t) * t * c[0] + t * t * b[0],
             (1 - t) ** 2 * a[1] + 2 * (1 - t) * t * c[1] + t * t * b[1]) for t in (i / n for i in range(n + 1))]


def _curve(left, right, mid_y):
    """Quadratic curve from left to right whose middle passes through mid_y."""
    cx = (left[0] + right[0]) / 2
    cy = 2 * mid_y - (left[1] + right[1]) / 2
    return _bez(left, (cx, cy), right)


def _mouth(d: ImageDraw.ImageDraw, kind: str, open_: float) -> None:
    o = max(0.0, min(1.0, open_))
    s = lambda pts: [(x * SS, y * SS) for x, y in pts]  # noqa: E731
    if kind == "o":
        w, h = 66 + 10 * o, 64 + 40 * o
        box = [(308 - w) * SS, (MOUTH_Y + 18 - h / 2) * SS, (308 + w) * SS, (MOUTH_Y + 18 + h / 2) * SS]
        d.ellipse([box[0] - 5 * SS, box[1] - 5 * SS, box[2] + 5 * SS, box[3] + 5 * SS], fill=(40, 34, 48, 255))
        d.ellipse(box, fill=INSIDE + (255,))
        d.ellipse([(308 - w * 0.55) * SS, (MOUTH_Y + 18 + h * 0.12) * SS, (308 + w * 0.55) * SS,
                   (MOUTH_Y + 18 + h / 2 - 2) * SS], fill=TONGUE + (255,))
        for fx in (-0.45, 0.45):  # two little fangs on top
            x = 308 + fx * w
            top = MOUTH_Y + 18 - h / 2 + 6
            d.polygon(s([(x - 12, top), (x + 12, top), (x, top + 24)]), fill=TOOTH + (255,))
        return
    shapes = {  # left corner, right corner, top-middle y, bottom-middle y (closed, open)
        "grin":     ((150, 404), (466, 404), 462, (528, 572)),
        "grin_big": ((136, 392), (480, 392), 456, (548, 596)),
        "smirk":    ((190, 446), (456, 388), 450, (500, 540)),
        "small":    ((248, 452), (368, 452), 470, (486, 512)),
        "frown":    ((214, 520), (402, 520), 482, (500, 530)),
        "clench":   ((176, 436), (440, 436), 440, (488, 512)),
    }
    left, right, top_mid, (b0, b1) = shapes.get(kind, shapes["grin"])
    bottom_mid = b0 + (b1 - b0) * o
    top = _curve(left, right, top_mid)
    bottom = _curve(left, right, bottom_mid)
    if kind == "frown":  # a frown: both curves bow upwards
        top = _curve(left, right, top_mid)
        bottom = _curve((left[0] + 10, left[1] + 2), (right[0] - 10, right[1] + 2), bottom_mid)
    shape = top + bottom[::-1]
    d.polygon(s(shape), fill=(40, 34, 48, 255))
    inner = [(x, y) for x, y in shape]
    d.polygon(s(inner), fill=INSIDE + (255,))
    d.line(s(shape + shape[:1]), fill=(52, 44, 62, 255), width=5 * SS, joint="curve")
    # tongue
    tx = (left[0] + right[0]) / 2
    d.ellipse(s([(tx - 60, bottom_mid - 26 - 20 * o), (tx + 60, bottom_mid + 4)]), fill=TONGUE + (255,))
    d.polygon(s(shape), outline=None)
    n = 9 if kind in ("grin", "grin_big", "clench") else 6
    for i in range(n):  # upper teeth hang from the top curve
        a, b = top[int(i * (len(top) - 1) / n)], top[int((i + 1) * (len(top) - 1) / n)]
        mx = (a[0] + b[0]) / 2
        gap = bottom[int((i + 0.5) * (len(bottom) - 1) / n)][1] - (a[1] + b[1]) / 2
        length = max(10, gap * (0.98 if kind == "clench" else 0.58))
        shade = TOOTH_SHADE if i in (0, n - 1) else TOOTH
        d.polygon(s([a, b, (mx, (a[1] + b[1]) / 2 + length)]), fill=shade + (255,))
    for i in range(n - 1):  # lower teeth point up from the bottom curve
        a, b = bottom[int((i + 0.5) * (len(bottom) - 1) / n)], bottom[int((i + 1.5) * (len(bottom) - 1) / n)]
        mx = (a[0] + b[0]) / 2
        gap = (a[1] + b[1]) / 2 - top[int((i + 1) * (len(top) - 1) / n)][1]
        length = max(8, gap * (0.0 if kind == "clench" else 0.34))
        if length > 9:
            shade = TOOTH_SHADE if i in (0, n - 2) else TOOTH
            d.polygon(s([a, b, (mx, (a[1] + b[1]) / 2 - length)]), fill=shade + (255,))
    d.line(s(shape + shape[:1]), fill=(52, 44, 62, 255), width=4 * SS, joint="curve")


@lru_cache(maxsize=400)
def face_layer(face: str, mouth_open: int, blink: int, look_x: int, look_y: int) -> Image.Image:
    """Eyes + mouth for one expression. Quantised args (cacheable): mouth_open 0..4, blink 0..2, look -2..2."""
    spec = FACES.get(face, FACES["grin"])
    img = Image.new("RGBA", (CW * SS, CH * SS), (0, 0, 0, 0))
    glow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d, g = ImageDraw.Draw(img), ImageDraw.Draw(glow)
    look = (look_x / 2, look_y / 2)
    for side, (cx, cy) in zip((-1, 1), EYES):
        _eye(d, g, cx, cy, spec["eye"], (0, 0.55, 1.0)[blink], look, side)
    _mouth(d, spec["mouth"], mouth_open / 4)
    glow = glow.filter(ImageFilter.GaussianBlur(22 * SS))
    out = Image.alpha_composite(glow, img)
    return out.resize((CW, CH), Image.LANCZOS)


def character(face: str = "grin", mouth_open: float = 0.0, blink: float = 0.0, look: Tuple[float, float] = (0, 0),
              smoke_phase: int = 0) -> Image.Image:
    """The whole character on a transparent canvas (CW x CH)."""
    q = lambda v: int(round(max(-1.0, min(1.0, v)) * 2))  # noqa: E731
    img = Image.alpha_composite(smoke_layer(smoke_phase % 12), body_layer())
    return Image.alpha_composite(img, face_layer(face, int(round(max(0, min(1, mouth_open)) * 4)),
                                                 0 if blink < 0.3 else (1 if blink < 0.8 else 2), q(look[0]), q(look[1])))


def profile_picture(size: int = 1080, face: str = "grin") -> Image.Image:
    """The page's profile picture: the same character, head and grin filling the circle, on the page's navy."""
    bg = Image.new("RGB", (size, size), (9, 7, 24))
    glow = Image.new("L", (size, size), 0)
    ImageDraw.Draw(glow).ellipse([size * 0.18, size * 0.14, size * 0.82, size * 0.86], fill=90)
    glow = glow.filter(ImageFilter.GaussianBlur(size * 0.08))
    bg = Image.composite(Image.new("RGB", bg.size, (70, 18, 72)), bg, glow)
    ch = character(face, 0.0, 0.0, (0, 0), 3)
    k = size * 0.8 / CW
    ch = ch.resize((int(CW * k), int(CH * k)), Image.LANCZOS)
    bg.paste(ch, (size // 2 - int(308 * k), int(size * 0.17 - 100 * k)), ch)
    return bg


# ---------------------------------------------------------------------------------------------- acting + placement
def lip_envelope(audio: np.ndarray, sr: int, fps: int = 30) -> np.ndarray:
    """Mouth openness 0..1 per video frame from the narration's loudness."""
    a = np.asarray(audio, dtype=np.float32)
    if a.ndim > 1:
        a = a.mean(axis=1)
    hop = max(1, sr // fps)
    n = len(a) // hop + 1
    rms = np.array([float(np.sqrt(np.mean(a[i * hop:(i + 1) * hop] ** 2))) if len(a[i * hop:(i + 1) * hop]) else 0.0
                    for i in range(n)])
    voiced = rms[rms > 0.01]
    ref = float(np.percentile(voiced, 85)) if len(voiced) else 1.0
    env = np.clip((rms - 0.012) / max(ref, 1e-4), 0, 1)
    out = env.copy()
    for i in range(1, len(out)):  # fast open, slower close: reads as speech, not flicker
        out[i] = max(env[i], out[i - 1] * 0.55)
    return out


# candidate homes (centre x, centre y as fractions of the frame) - corners and edges, away from the middle where
# characters usually are; the scorer picks the one farthest from this shot's subject
SPOTS = {"top_left": (0.15, 0.17), "top_right": (0.85, 0.17), "low_left": (0.14, 0.72), "mid_left": (0.13, 0.38),
         "mid_right": (0.87, 0.38)}
SPOT_ORDER = ("top_left", "low_left", "top_right", "mid_left", "mid_right")
HOST_H = 0.19      # in-Reel height as a share of the frame height
TUCK_COST = 0.3    # share of skin/detail under its home above which Senpai tucks itself half off-screen
BIG_H = 0.30
OUTRO_H = 0.36
INTRO_LEN = 1.4
TWIST_LEN = 1.6
OUTRO_LEN = 1.8


def _box(spot: Tuple[float, float], h: float, W: int, H: int) -> Tuple[float, float, float, float]:
    hh = h * H
    ww = hh * CW / CH
    cx, cy = spot[0] * W, spot[1] * H
    return cx - ww / 2, cy - hh / 2, cx + ww / 2, cy + hh / 2


def _overlap(a, b) -> float:
    w = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    h = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    return w * h


def subject_box(focus: Optional[Tuple[float, float]], shot_type: str, W: int, H: int):
    """Where the subject (the main face) sits on screen; close-ups are big."""
    fx, fy = focus or (0.5, 0.38)
    big = (shot_type or "").lower() in ("close-up", "closeup", "close_up")
    hw, hh = (0.34, 0.2) if big else (0.2, 0.13)
    return (fx - hw) * W, (fy - hh) * H, (fx + hw) * W, (fy + hh) * H


def detail_focus(img: Image.Image) -> Tuple[float, float]:
    """Where the most detail is (faces, eyes, hair) as fractions of the frame: the subject when nobody recorded it."""
    g = np.asarray(img.convert("L").resize((54, 96)), dtype=np.float32)
    detail = np.abs(np.diff(g, axis=0))[:, :-1] + np.abs(np.diff(g, axis=1))[:-1, :]
    smooth = np.asarray(Image.fromarray(np.clip(detail * 4, 0, 255).astype(np.uint8)).filter(ImageFilter.BoxBlur(6)),
                        dtype=np.float32)
    y, x = np.unravel_index(int(np.argmax(smooth)), smooth.shape)
    return (x + 0.5) / smooth.shape[1], (y + 0.5) / smooth.shape[0]


def cover_cost(img: Image.Image) -> np.ndarray:
    """What Senpai would hide at each point of the frame (0..1, 96 x 54): skin tones (anime faces and hands) and fine
    detail (eyes, mouths, hair edges) cost most; flat background, sky and blur cost nothing."""
    small = img.convert("RGB").resize((54, 96), Image.BILINEAR)
    hsv = np.asarray(small.convert("HSV"), dtype=np.float32)
    h, sat, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    skin = ((h >= 3) & (h <= 28) & (sat >= 35) & (sat <= 175) & (v >= 120)).astype(np.float32)
    g = np.asarray(small.convert("L"), dtype=np.float32)
    detail = np.zeros_like(g)
    detail[:-1, :] += np.abs(np.diff(g, axis=0))
    detail[:, :-1] += np.abs(np.diff(g, axis=1))
    detail = np.clip(detail / 60.0, 0, 1)
    cost = Image.fromarray(np.clip((skin * 0.65 + detail * 0.55) * 255, 0, 255).astype(np.uint8)).filter(
        ImageFilter.BoxBlur(2))
    return np.asarray(cost, dtype=np.float32) / 255.0


def box_cost(cost: np.ndarray, box, W: int, H: int) -> float:
    ch, cw = cost.shape
    x0, y0 = int(max(0, box[0]) / W * cw), int(max(0, box[1]) / H * ch)
    x1, y1 = int(min(W, box[2]) / W * cw) + 1, int(min(H, box[3]) / H * ch) + 1
    part = cost[y0:y1, x0:x1]
    return float(part.mean()) if part.size else 0.0


def choose_spot(subject, h: float, W: int, H: int, previous: Optional[str] = None,
                text_bands: Sequence[Tuple[float, float]] = (), cost: Optional[np.ndarray] = None) -> str:
    """The home that hides the least of the picture: never the subject's face (when the library knows it), then the
    least skin and detail (when we can see the frame); stays put when the current home is still free."""
    best, best_score = SPOT_ORDER[0], -1e18
    for rank, name in enumerate(SPOT_ORDER):
        box = _box(SPOTS[name], h, W, H)
        area = (box[2] - box[0]) * (box[3] - box[1])
        hit = _overlap(box, subject) / area if subject is not None else 0.0
        if subject is not None:
            sx, sy = (subject[0] + subject[2]) / 2, (subject[1] + subject[3]) / 2
            dist = math.hypot((box[0] + box[2]) / 2 - sx, (box[1] + box[3]) / 2 - sy) / H
        else:
            dist = 0.0
        hidden = box_cost(cost, box, W, H) if cost is not None else 0.0
        text = sum(max(0.0, min(box[3], b * H) - max(box[1], a * H)) for a, b in text_bands) / (box[3] - box[1])
        stay = 0.35 if name == previous and hit < 0.02 and hidden < 0.25 else 0.0
        score = -60 * hit + 0.6 * dist - 6.0 * hidden - 1.5 * text - 0.08 * rank + stay
        if score > best_score:
            best, best_score = name, score
    return best


def ease(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


class SenpaiHost:
    """Plans and draws Senpai over a Reel. shots: objects with start, end, focus (on screen, fractions or None),
    shot_type; scenes: (start, end, face) per script scene; audio/sr: the narration."""

    def __init__(self, shots: Sequence, scenes: Sequence[Tuple[float, float, str]], duration: float,
                 audio: Optional[np.ndarray] = None, sr: int = 24000, size: Tuple[int, int] = (1080, 1920),
                 seed: str = "reel", text_bands: Sequence[Tuple[float, float]] = ((0.45, 0.56),),
                 hook_band: Tuple[float, float] = (0.22, 0.32), twist_at: Optional[float] = None):
        self.W, self.H = size
        self.shots, self.scenes, self.duration = list(shots), list(scenes), duration
        self.rng = random.Random(seed)
        self.env = lip_envelope(audio, sr) if audio is not None and len(audio) else np.zeros(1)
        self.twist_at = twist_at
        self.blinks: List[float] = []
        t = 0.9
        while t < duration:
            self.blinks.append(t)
            t += self.rng.uniform(2.0, 4.2)
        # a home per shot, chosen when the shot is first drawn: from the library's subject position, or - when the
        # picture has none - from the frame itself (the most detailed area is where the character is)
        self.spots: List[Optional[str]] = [None] * len(self.shots)
        self.tuck: List[bool] = [False] * len(self.shots)  # a face fills the frame: shrink and peek in from the edge
        self.focus: List[Optional[Tuple[float, float]]] = [None] * len(self.shots)
        hook_end = self.scenes[0][1] if self.scenes else 0.0
        self.bands = [list(text_bands) + ([hook_band] if s.start < hook_end else []) for s in self.shots]

    def spot_for(self, i: int, img: Image.Image) -> str:
        if self.spots[i] is None:
            s = self.shots[i]
            known = getattr(s, "focus", None)
            cost = cover_cost(img)
            self.focus[i] = known or detail_focus(img)
            subj = subject_box(known, getattr(s, "shot_type", ""), self.W, self.H) if known else None
            h = BIG_H if s.start < INTRO_LEN else HOST_H
            prev = self.spots[i - 1] if i > 0 else None
            self.spots[i] = choose_spot(subj, h, self.W, self.H, prev, self.bands[i], cost)
            box = _box(SPOTS[self.spots[i]], h, self.W, self.H)
            self.tuck[i] = box_cost(cost, box, self.W, self.H) > TUCK_COST or (
                subj is not None and _overlap(box, subj) > 0)
        return self.spots[i]

    # -- timeline
    def face_at(self, t: float) -> str:
        for a, b, face in self.scenes:
            if a <= t < b + 0.3:
                return face if face in FACES else "grin"
        return self.scenes[-1][2] if self.scenes else "grin"

    def mouth_at(self, t: float) -> float:
        i = int(t * 30)
        return float(self.env[i]) if 0 <= i < len(self.env) else 0.0

    def blink_at(self, t: float) -> float:
        for b in self.blinks:
            if 0 <= t - b < 0.16:
                x = (t - b) / 0.16
                return 1.0 if 0.25 < x < 0.75 else 0.6
        return 0.0

    def shot_index(self, t: float) -> int:
        for i, s in enumerate(self.shots):
            if t < s.end:
                return i
        return max(0, len(self.shots) - 1)

    def sound_times(self) -> List[float]:
        return [0.0] + ([self.twist_at] if self.twist_at is not None else [])

    # -- drawing
    def apply(self, img: Image.Image, t: float) -> Image.Image:
        W, H = self.W, self.H
        i = self.shot_index(t)
        shot = self.shots[i] if self.shots else None
        face = self.face_at(t)
        act = FACES[face]["act"]
        mouth = self.mouth_at(t)
        spot = SPOTS[self.spot_for(i, img)] if self.shots else SPOTS["top_left"]
        h = HOST_H
        alpha = 1.0
        outro = t > self.duration - OUTRO_LEN
        if t < INTRO_LEN:  # opening: pops up big, says the hook, settles into its spot
            h = BIG_H + (HOST_H - BIG_H) * ease((t - 1.0) / 0.4)
            alpha = ease(t / 0.18)
        if self.twist_at is not None and 0 <= t - self.twist_at < TWIST_LEN:
            x = t - self.twist_at
            h = HOST_H + (BIG_H - HOST_H) * ease(x / 0.22) * (1 - ease((x - TWIST_LEN + 0.35) / 0.35))
        if self.shots and self.tuck[i] and not outro:  # nowhere free: smaller, half behind the frame's edge
            h *= 0.78
            spot = (spot[0] + (-0.075 if spot[0] < 0.5 else 0.075), spot[1])
        if shot is not None and i > 0 and self.spots[i - 1] and self.spots[i] != self.spots[i - 1]:  # moving home
            u = t - shot.start
            if u < 0.28:
                h *= 0.25 + 0.75 * ease(u / 0.28)
        if outro:  # it ducks out of its corner and comes back up in the middle of the dimmed frame - no glide across
            p = (t - (self.duration - OUTRO_LEN)) / OUTRO_LEN
            k = ease(p / 0.4)
            img = Image.blend(img, Image.new("RGB", img.size, (6, 4, 14)), 0.62 * k)
            if p < 0.18:
                h *= 1 - ease(p / 0.18)
            else:
                spot = (0.5, 0.835)  # eyes below the watermark line
                h = OUTRO_H * ease((p - 0.18) / 0.22)
            if h < 0.01:
                return img
        # body acting
        bob = math.sin(t * 2.3) * 0.010
        sx, sy, dx, dy, rot = 1.0, 1.0, 0.0, bob, 0.0
        sy += 0.035 * mouth
        sx -= 0.015 * mouth
        if act == "bounce":
            dy -= abs(math.sin(t * 7.0)) * 0.018
        elif act == "jolt":
            start = next((a for a, b, f in self.scenes if a <= t < b + 0.3), t)
            u = t - start
            if u < 0.35:
                dx += math.sin(u * 80) * 0.012 * (1 - u / 0.35)
                sy += 0.08 * (1 - u / 0.35)
        elif act == "droop":
            sy -= 0.04
            dy += 0.012
        elif act == "tremble":
            dx += math.sin(t * 60) * 0.0025
        elif act == "lean":
            rot = 7 if spot[0] < 0.5 else -7
            sx += 0.05
            sy += 0.05
        elif act == "sway":
            rot = math.sin(t * 1.6) * 4
        # look towards the subject
        focus = (self.focus[i] if self.shots else None) or (0.5, 0.38)
        lx, ly = focus[0] - spot[0], focus[1] - spot[1]
        norm = math.hypot(lx, ly) or 1.0
        look = (lx / norm, ly / norm * 0.6)
        if outro:
            look = (0.0, 0.15)
        ch = character(face, mouth, self.blink_at(t), look, int(t * 8))
        hh = h * H * sy
        ww = h * H * CW / CH * sx
        ch = ch.resize((max(2, int(ww)), max(2, int(hh))), Image.BILINEAR)
        if rot:
            ch = ch.rotate(rot, resample=Image.BICUBIC, expand=True)
        if alpha < 1:
            ch.putalpha(ch.getchannel("A").point(lambda v: int(v * alpha)))
        cx, cy = (spot[0] + dx) * W, (spot[1] + dy) * H
        out = img.copy() if not outro else img
        # a soft shadow under it so it sits IN the frame, not on top of it
        shade = Image.new("L", ch.size, 0)
        shade.paste(ch.getchannel("A").point(lambda v: int(v * 0.55)), (0, 0))
        shade = shade.filter(ImageFilter.GaussianBlur(14))
        out.paste((0, 0, 0), (int(cx - ch.width / 2) + 8, int(cy - ch.height / 2) + 14), shade)
        out.paste(ch, (int(cx - ch.width / 2), int(cy - ch.height / 2)), ch)
        return out


def psst(sr: int = 48000, seed: int = 5) -> np.ndarray:
    """Senpai's whisper sting: a short shaped noise 'psst' (synthesised, no licence)."""
    rng = np.random.default_rng(seed)
    n = int(0.55 * sr)
    noise = rng.standard_normal(n).astype(np.float32)
    t = np.arange(n) / sr
    hp = noise - np.convolve(noise, np.ones(8) / 8, mode="same")
    env = np.clip(t / 0.06, 0, 1) * np.exp(-np.clip(t - 0.12, 0, None) * 7)
    click = np.zeros(n, dtype=np.float32)
    click[: int(0.012 * sr)] = rng.standard_normal(int(0.012 * sr)) * np.linspace(1, 0, int(0.012 * sr))
    return ((hp * env * 0.22) + click * 0.25).astype(np.float32)
