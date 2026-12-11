"""Senpai as glowing eyes in the dark (owner, 11 Dec 2026: the corner character "looks like a sticker"; he chose the
eyes-in-the-dark idea and asked that Senpai "gobble up the last frame when the Reel ends").

Senpai has no body on screen any more: a soft shadow pocket opens in one corner of the frame, and his glowing pink
eyes and toothy grin live inside it. That way he belongs to every picture instead of sitting on top of it.
- FEELS: a face per moment ("track": a list of {t, face}); the Edit Director agent chooses them word by word, the
  script's per-scene "face" is the fallback, then the scene's role and the Reel's mood.
- TALKS: the grin opens with the narration's loudness, frame by frame (senpai_host.lip_envelope).
- WATCHES: the pupils look towards the picture's subject (picture library focus) and blink every few seconds.
- NEVER COVERS A FACE: the corner per scene ("spots") is chosen by the agent; without one, the corner farthest
  from the subject.
- ENDS: after the last word the mouth opens wide, the final frame is sucked in, CHOMP, a satisfied grin (gobble).
"""

from __future__ import annotations

import math
from functools import lru_cache
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .senpai_host import FACES, default_face, lip_envelope

W, H = 1080, 1920
PINK = (255, 60, 165)
PINK_LINE = (255, 70, 170)
CORE = (255, 195, 232)
PUPIL = (25, 0, 15)
MAW = (40, 0, 30)
TOOTH = (255, 236, 246)
SPOT_XY = {"bottom-left": (190, 1660), "bottom-right": (890, 1660), "top-left": (190, 250), "top-right": (890, 250)}
SPOTS = tuple(SPOT_XY)
GOBBLE_LEN = 1.4       # seconds added after the last word
CHOMP_AT = 0.78        # seconds into the gobble when the jaws snap shut (the chomp sound goes here)
EYE_W, EYE_H = 360, 280  # the eyes + grin patch (px at 1080 wide)


def spot_for_focus(focus: Optional[Sequence[float]]) -> str:
    """Default corner: away from the picture's subject (focus = [x, y] fractions), bottom first (the top holds hooks)."""
    if not focus:
        return "bottom-left"
    fx, fy = float(focus[0]), float(focus[1])
    if fy > 0.62:  # the subject is low in the frame: go up, to the side away from it
        return "top-right" if fx < 0.5 else "top-left"
    return "bottom-right" if fx < 0.4 else "bottom-left"


@lru_cache(maxsize=4)
def pocket(spot: str) -> Image.Image:
    """A soft dark pool for the eyes to live in (RGBA, full frame)."""
    cx, cy = SPOT_XY[spot]
    m = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m).ellipse((cx - 440, cy - 320, cx + 440, cy + 320), fill=250)
    m = m.filter(ImageFilter.GaussianBlur(105))
    p = Image.new("RGBA", (W, H), (4, 2, 6, 255))
    p.putalpha(m)
    return p


def _almond(cx: float, cy: float, w: float, h: float, top: float, bot: float, slant: float, n: int = 28):
    pts = [(cx - w + 2 * w * i / n, cy - h * top * math.sin(math.pi * i / n) + slant * (i / n - 0.5)) for i in range(n + 1)]
    pts += [(cx - w + 2 * w * i / n, cy + h * bot * math.sin(math.pi * i / n) + slant * (i / n - 0.5)) for i in range(n, -1, -1)]
    return pts


@lru_cache(maxsize=256)
def eyes_patch(face: str, blink: bool, mouth: int, look: Tuple[int, int], scale10: int = 10) -> Image.Image:
    """The eyes + mouth as an RGBA patch (EYE_W x EYE_H at scale 1). mouth: 0-10 how open (speech);
    look: pupils offset in tenths (-10..10, -10..10). Cached: a Reel reuses a few hundred states."""
    s, S = scale10 / 10, 2
    w, h = int(EYE_W * s), int(EYE_H * s)
    lay = Image.new("RGBA", (w * S, h * S), (0, 0, 0, 0))
    glow = Image.new("RGBA", (w * S, h * S), (0, 0, 0, 0))
    d, g = ImageDraw.Draw(lay), ImageDraw.Draw(glow)
    k = s * S
    wide = face == "shocked"
    eh = 3 if blink else 34 if wide else 15 if face == "sad" else 20
    top = 0.5 if face in ("sly", "whisper") else 1.0
    slant = 22 if face == "angry" else -16 if face == "sad" else 0 if wide else 12
    if face == "excited":
        eh, slant = 26, 6
    lx, ly = look[0] / 10, look[1] / 10
    for side, cx in ((-1, 118), (1, 242)):
        sl = slant * -side
        pts = [(x * k, y * k) for x, y in _almond(cx, 105, 46, eh, top, 0.8, sl)]
        g.polygon(pts, fill=PINK + (230,))
        d.polygon(pts, fill=PINK + (255,))
        if not blink:
            core = [(x * k, y * k) for x, y in _almond(cx, 105, 30, eh * 0.55, top, 0.8, sl * 0.6)]
            d.polygon(core, fill=CORE + (255,))
            px, py, pr = (cx + lx * 20) * k, (105 + ly * 6) * k, (9 if wide else 6) * k
            d.ellipse((px - pr, py - eh * 0.7 * k, px + pr, py + eh * 0.62 * k), fill=PUPIL + (255,))
            if face == "excited":  # sparkle
                d.ellipse((px + 2 * k, py - eh * 0.5 * k, px + 7 * k, py - eh * 0.5 * k + 5 * k), fill=(255, 255, 255, 255))
    open_ = mouth / 10
    my = 190 * k
    if wide or face == "whisper":
        r = (30 + 8 * open_) if wide else (10 + 8 * open_)
        box = (180 * k - r * k, my - r * 0.95 * k, 180 * k + r * k, my + r * 0.95 * k)
        g.ellipse(box, fill=PINK + (150,))
        d.ellipse(box, fill=MAW + (255,), outline=PINK_LINE + (255,), width=int(3 * k))
        if wide:
            for i in range(4):
                tx = (180 - r * 0.55 + i * r * 1.1 / 3) * k
                d.polygon([(tx - 5 * k, box[1] + 3 * k), (tx + 5 * k, box[1] + 3 * k), (tx, box[1] + 15 * k)], fill=TOOTH + (255,))
    else:
        sad = face == "sad"
        mw = 60 if sad else 84
        dirn = -1 if sad else 1
        lower = (10 if sad else 22) + 16 * open_

        def top_y(u):
            return 190 - dirn * 12 * abs(u * 2 - 1) ** 2 - 6 * math.sin(math.pi * u)

        def bot_y(u):
            return 190 - dirn * 12 * abs(u * 2 - 1) ** 2 + lower * math.sin(math.pi * u)

        n = 30
        poly = [((180 - mw + 2 * mw * i / n) * k, top_y(i / n) * k) for i in range(n + 1)]
        poly += [((180 - mw + 2 * mw * i / n) * k, bot_y(i / n) * k) for i in range(n, -1, -1)]
        g.polygon(poly, fill=PINK + (150,))
        d.polygon(poly, fill=MAW + (255,), outline=PINK_LINE + (255,))
        if not sad:
            for i in range(1, 11):
                u = i / 11
                tx, ty = (180 - mw + 2 * mw * u) * k, top_y(u) * k
                d.polygon([(tx - 6 * k, ty), (tx + 6 * k, ty), (tx, ty + 13 * k)], fill=TOOTH + (255,))
                if open_ > 0.3:  # lower teeth show when he talks wide
                    by = bot_y(u) * k
                    d.polygon([(tx - 5 * k, by), (tx + 5 * k, by), (tx, by - 9 * k)], fill=TOOTH + (255,))
    glow = glow.filter(ImageFilter.GaussianBlur(10 * k))
    out = Image.alpha_composite(Image.alpha_composite(glow, glow), lay)
    return out.resize((w, h), Image.LANCZOS)


class SenpaiEyes:
    """track: [{"t": seconds, "face": str}] (sorted by t); spots: one corner per scene (None = choose from focus);
    scenes: [(start, end, role)]; focus_at(t) -> subject focus [x, y] of the picture on screen (or None)."""

    def __init__(self, scenes: Sequence[Tuple[float, float, str]], duration: float, audio: Optional[np.ndarray] = None,
                 sr: int = 24000, track: Optional[List[dict]] = None, spots: Optional[List[Optional[str]]] = None,
                 scene_faces: Optional[List[str]] = None, mood: str = "", focus_at=None, seed: str = "reel"):
        self.scenes, self.duration = list(scenes), duration
        self.env = lip_envelope(audio, sr) if audio is not None and len(audio) else np.zeros(1)
        self.focus_at = focus_at or (lambda t: None)
        faces = []
        for i, (a, b, role) in enumerate(self.scenes):
            f = (scene_faces[i] if scene_faces and i < len(scene_faces) else "") or ""
            faces.append(f if f in FACES else default_face(role, mood))
        self.track = sorted(({"t": float(x["t"]), "face": x["face"]} for x in (track or []) if x.get("face") in FACES),
                            key=lambda x: x["t"])
        self.scene_faces = faces
        self.spots = [(s if s in SPOT_XY else None) for s in (spots or [None] * len(self.scenes))]
        self.blinks, t = [], 0.9
        h = sum(map(ord, seed))
        while t < duration:
            self.blinks.append(t)
            h = (h * 1103515245 + 12345) & 0x7FFFFFFF
            t += 2.0 + (h % 2200) / 1000
        self._spot_cache: Dict[int, str] = {}

    def scene_at(self, t: float) -> int:
        for i, (a, b, _) in enumerate(self.scenes):
            if t < b:
                return i
        return max(0, len(self.scenes) - 1)

    def face_at(self, t: float) -> str:
        face = None
        for x in self.track:
            if x["t"] <= t:
                face = x["face"]
        return face or self.scene_faces[self.scene_at(t)] if self.scenes else (face or "grin")

    def spot_at(self, t: float) -> str:
        i = self.scene_at(t)
        if self.spots and i < len(self.spots) and self.spots[i]:
            return self.spots[i]
        if i not in self._spot_cache:
            a, b, _ = self.scenes[i] if self.scenes else (0, 1, "")
            self._spot_cache[i] = spot_for_focus(self.focus_at((a + b) / 2))
        return self._spot_cache[i]

    def apply(self, img: Image.Image, t: float) -> Image.Image:
        """Draw the pocket + eyes onto a finished frame (under the captions)."""
        spot = self.spot_at(t)
        face = self.face_at(t)
        blink = face != "shocked" and any(0 <= t - b < 0.14 for b in self.blinks)
        i = int(t * 30)
        mouth = int(round(10 * float(self.env[i]))) if 0 <= i < len(self.env) else 0
        f = self.focus_at(t)
        cx, cy = SPOT_XY[spot]
        if f:
            lx = max(-10, min(10, int(round(((f[0] * W) - cx) / W * 22))))
            ly = max(-10, min(10, int(round(((f[1] * H) - cy) / H * 22))))
        else:
            lx, ly = (4, -4) if spot.startswith("bottom") else (4, 4)
        # a gentle hover so he is alive between words
        bob = int(round(6 * math.sin(t * 2.1)))
        out = img.convert("RGBA")
        out.alpha_composite(pocket(spot))
        patch = eyes_patch(face, blink, mouth, (lx, ly))
        out.alpha_composite(patch, (int(cx - patch.width / 2), int(cy - patch.height / 2 + bob)))
        return out.convert("RGB")

    # ---------------------------------------------------------------------------------- the gobble ending
    @staticmethod
    def gobble(last: Image.Image, u: float) -> Image.Image:
        """u = seconds after the last word (0..GOBBLE_LEN). The final frame is pulled into a huge mouth: CHOMP."""
        ease = lambda x: (lambda y: y * y * (3 - 2 * y))(min(1.0, max(0.0, x)))
        bg = Image.new("RGB", (W, H), (6, 3, 8))
        mx, my = W / 2, H * 0.66
        # mouth opening: 0 -> 1 over 0-0.30 s, wide while swallowing, SNAP shut at CHOMP_AT
        if u < CHOMP_AT:
            o = ease((u - 0.08) / 0.27)
        else:
            o = max(0.0, 1 - (u - CHOMP_AT) / 0.07)
        # the swallowed frame: full size, then shrinks into the mouth 0.25-0.72 s
        p = 1 - (1 - min(1.0, max(0.0, u / 0.62))) ** 3  # moves at once (ease-out): the eyes appear in the dark it leaves
        if u < CHOMP_AT:
            s = 1 - 0.95 * p
            fw, fh = max(2, int(W * s * (1 - 0.18 * p))), max(2, int(H * s * (1 + 0.10 * p)))
            fr = last.resize((fw, fh), Image.BILINEAR)
            if p > 0:
                fr = fr.rotate(-14 * p, expand=True, resample=Image.BILINEAR, fillcolor=(6, 3, 8))
            dim = Image.new("RGB", fr.size, (0, 0, 0))
            fr = Image.blend(fr, dim, 0.35 * ease(u / 0.25))
            cx, cy = W / 2 + (mx - W / 2) * p, H / 2 + (my - H / 2) * p
            bg.paste(fr, (int(cx - fr.width / 2), int(cy - fr.height / 2)))
        lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(lay)
        mw, mh = W * 0.46, H * 0.20 * o + 6
        if u < CHOMP_AT + 0.07:
            # dark maw drawn as a ring around the (shrinking) frame: lips + teeth, so the frame reads as INSIDE it
            box = (mx - mw, my - mh, mx + mw, my + mh)
            ring = Image.new("L", (W, H), 255)
            ImageDraw.Draw(ring).ellipse(box, fill=0)
            if o < 0.98 or p < 0.05:  # before it opens fully the rest of the screen is still the frame (dimmed)
                pass
            d.ellipse((box[0] - 10, box[1] - 10, box[2] + 10, box[3] + 10), outline=PINK_LINE + (255,), width=10)
            n = 12
            for i in range(n):  # upper teeth hanging down, lower teeth pointing up
                tx = mx - mw * 0.86 + (2 * mw * 0.86) * (i + 0.5) / n
                ty = my - mh * math.sqrt(max(0.0, 1 - ((tx - mx) / mw) ** 2))
                by = my + mh * math.sqrt(max(0.0, 1 - ((tx - mx) / mw) ** 2))
                tw = mw / n * 0.9
                d.polygon([(tx - tw, ty - 4), (tx + tw, ty - 4), (tx, ty + 46 * max(o, 0.3))], fill=TOOTH + (255,))
                d.polygon([(tx - tw, by + 4), (tx + tw, by + 4), (tx, by - 38 * max(o, 0.3))], fill=TOOTH + (255,))
            # darken everything outside the mouth once it is open: the frame is going IN
            shade = Image.new("RGBA", (W, H), (6, 3, 8, 0))
            shade.putalpha(ring.point(lambda v, a=int(200 * ease((u - 0.18) / 0.3)): a if v else 0))
            base = bg.convert("RGBA")
            base.alpha_composite(shade)
            base.alpha_composite(lay)
            bg = base.convert("RGB")
        else:
            # jaws shut: a zig-zag closed grin, cheeks puffed, then a happy settle
            q = u - CHOMP_AT
            zig = []
            for i in range(25):
                x = mx - mw * 0.8 + (1.6 * mw) * i / 24
                zig.append((x, my + (14 if i % 2 else -14)))
            d.line(zig, fill=TOOTH + (255,), width=14)
            d.arc((mx - mw * 0.85, my - 90, mx + mw * 0.85, my + 90), 10, 170, fill=PINK_LINE + (255,), width=10)
            if q < 0.5:  # a little pink burp of sparkles
                for k in range(6):
                    a = k * 1.05 + q * 4
                    r = 60 + 420 * q
                    sx, sy = mx + r * math.cos(a), my - 60 - r * 0.7 * abs(math.sin(a))
                    d.ellipse((sx - 9, sy - 9, sx + 9, sy + 9), fill=PINK + (int(255 * (1 - q / 0.5)),))
            base = bg.convert("RGBA")
            base.alpha_composite(lay)
            bg = base.convert("RGB")
        # the eyes above the mouth: wide while eating, happy-closed after the chomp
        face = "excited" if u < CHOMP_AT else "sly"
        patch = eyes_patch(face, False, 0, (0, 3), 20)
        eye_only = patch.crop((0, 0, patch.width, int(patch.height * 0.58)))
        fade = ease((u - 0.26) / 0.16)
        if fade < 1:
            eye_only.putalpha(eye_only.getchannel("A").point(lambda v, f=fade: int(v * f)))
        ey = H * 0.17
        shake = 0
        if CHOMP_AT <= u < CHOMP_AT + 0.2:
            shake = int(18 * (1 - (u - CHOMP_AT) / 0.2) * (1 if int(u * 60) % 2 else -1))
        out = bg.convert("RGBA")
        out.alpha_composite(eye_only, (int(W / 2 - eye_only.width / 2) + shake, int(ey)))
        return out.convert("RGB")


def chomp(sr: int = 48000) -> np.ndarray:
    """The CHOMP: a low thud + a short crunchy snap (mono float32, ~0.35 s)."""
    n = int(sr * 0.35)
    t = np.arange(n) / sr
    thud = np.sin(2 * np.pi * (95 - 50 * t / 0.35) * t) * np.exp(-t * 18)
    rng = np.random.default_rng(7)
    snap = rng.normal(0, 1, n) * np.exp(-t * 70)
    snap = np.convolve(snap, np.ones(6) / 6, mode="same")
    out = 0.75 * thud + 0.35 * snap
    return (out / max(1e-6, float(np.abs(out).max())) * 0.8).astype(np.float32)


def gulp(sr: int = 48000) -> np.ndarray:
    """A rising slurp while the frame is sucked in (~0.45 s)."""
    n = int(sr * 0.45)
    t = np.arange(n) / sr
    f = 180 + 520 * (t / 0.45) ** 2
    s = np.sin(2 * np.pi * np.cumsum(f) / sr) * np.minimum(1, t / 0.05) * np.exp(-((t - 0.3) ** 2) / 0.02)
    return (s * 0.35).astype(np.float32)
