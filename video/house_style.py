"""The channel's house looks: one visual language over every frame, whatever its origin.

Why this exists
---------------
A Reel's pictures come from three different worlds - frames fetched from a wiki or a
gallery, clips from an official account, and shots we draw ourselves. On 9 Dec the
quality checker scored a Reel 5.0 and said "standard anime clips were mixed in
inconsistently" with the drawn shots: two visual languages in thirty seconds.

Putting a look on EVERY picture as the last step before it reaches the timeline makes
that impossible by construction. It also means a fetched frame keeps the real
character's likeness (it IS the character) while still reading as ours - which is the
thing drawing-from-scratch kept failing at.

Pure PIL + numpy: no new dependency, no Cloudflare call, no Neurons. Deterministic -
the same frame always comes out the same way, so a re-render never changes the look.
"""

from __future__ import annotations

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter

RGB = tuple

#: Looks an agent may pick through style["grading"]. "dark"/"vivid"/"none" stay in
#: cinematic.grade() as the plain grades; these are the house transforms.
LOOKS = ("cinematic", "duotone", "screentone")

PAPER: RGB = (250, 244, 230)
INK: RGB = (26, 22, 34)


# ------------------------------------------------------------------ helpers

def _f(img: Image.Image) -> np.ndarray:
    return np.asarray(img.convert("RGB"), dtype=np.float32)


def _i(a: np.ndarray) -> Image.Image:
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def _lum(a: np.ndarray) -> np.ndarray:
    return 0.299 * a[..., 0] + 0.587 * a[..., 1] + 0.114 * a[..., 2]


def _autolevel(l: np.ndarray, lo: float = 2, hi: float = 98) -> np.ndarray:
    """Stretch to the frame's own range.

    A night scene occupies a sliver of the brightness range. Without this it collapses
    onto a single ink and the figure disappears - which is exactly what the first
    version did to a dark action shot.
    """
    a, b = np.percentile(l, lo), np.percentile(l, hi)
    return np.clip((l - a) / (b - a), 0, 1) if b - a > 1e-3 else l


def _grain(a: np.ndarray, amount: float = 5.0, seed: int = 5) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return a + rng.normal(0, amount, a.shape[:2])[..., None]


def _vignette(a: np.ndarray, strength: float = 0.3) -> np.ndarray:
    h, w = a.shape[:2]
    y, x = np.mgrid[0:h, 0:w]
    r = np.hypot((x - w / 2) / (w / 2), (y - h / 2) / (h / 2)) / 1.414
    return a * (1 - strength * np.clip(r, 0, 1) ** 2)[..., None]


def accent_from(img: Image.Image, fallback: RGB = (226, 72, 58)) -> RGB:
    """The picture's own strongest colour, for the duotone ink.

    Sampled rather than looked up: a per-show colour table only ever covered two shows
    (One Piece and Naruto - and "Naruto: Shippuden" missed even that because the key
    did not match), so every other Reel wore a default nobody chose.
    """
    small = img.convert("RGB").resize((64, 64), Image.BILINEAR)
    a = np.asarray(small, dtype=np.float32)
    mx, mn = a.max(axis=2), a.min(axis=2)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1), 0)
    strong = (sat > 0.35) & (mx > 60) & (mx < 250)
    if strong.sum() < 20:
        return fallback
    picked = a[strong].mean(axis=0)
    # push it to an ink that still reads on paper
    picked = picked / max(picked.max(), 1) * 225
    return tuple(int(v) for v in picked)


# ------------------------------------------------------------------ the looks

def cinematic(img: Image.Image, warm: float = 1.0, teal: float = 1.0) -> Image.Image:
    """Keep the anime art, grade it like film: teal shadows, warm highlights, grain, vignette.

    The safe beautiful option - never uglier than the source, and the real colours survive
    (a viewer still recognises a character by hair colour).
    """
    a = _f(img)
    l = _autolevel(_lum(a) / 255.0)[..., None]
    s = l * l * (3 - 2 * l)                                   # smoothstep contrast
    a = a * (0.55 + 0.75 * s)
    a = a + np.array([-6, 4, 16], np.float32) * teal * (1 - s)
    a = a + np.array([16, 6, -10], np.float32) * warm * s
    a = _f(ImageEnhance.Color(_i(a)).enhance(1.12))
    return _i(_grain(_vignette(a, 0.30), 4.5))


def duotone(img: Image.Image, accent: RGB | None = None, levels: int = 12,
            shadow: RGB = (32, 28, 56), paper: RGB = (255, 238, 210)) -> Image.Image:
    """One ink over the whole frame: the strongest house signature.

    Throws hue away, so it unifies a drawn shot and a fetched frame completely. `levels`
    is deliberately high (12, not 5): a coarser posterise reads as a cheap print and
    loses the detail in a face.
    """
    ink = accent or accent_from(img)
    a = _f(img)
    l = _autolevel(_lum(a) / 255.0)
    l = np.floor(l * (levels - 1) + 0.5) / (levels - 1)
    lo, mid, hi = (np.array(c, np.float32) for c in (shadow, ink, paper))
    t = l[..., None]
    out = np.where(t < 0.5, lo + (mid - lo) * (t / 0.5), mid + (hi - mid) * ((t - 0.5) / 0.5))
    return _i(_grain(out, 4.0, seed=21))


def screentone(img: Image.Image, dot: int = 3, levels: int = 6) -> Image.Image:
    """Manga page: a fine 45-degree dot screen in the mid tones, crisp blacks, white paper."""
    a = _f(img)
    l = _autolevel(_lum(a) / 255.0)
    h, w = l.shape
    yy, xx = np.mgrid[0:h, 0:w]
    ang = np.pi / 4
    u = xx * np.cos(ang) + yy * np.sin(ang)
    v = -xx * np.sin(ang) + yy * np.cos(ang)
    cell = (np.sin(u * np.pi / dot) * np.sin(v * np.pi / dot) + 1) / 2
    q = np.floor(l * (levels - 1) + 0.5) / (levels - 1)
    paper, ink = np.array(PAPER, np.float32), np.array(INK, np.float32)
    out = np.where((cell < q)[..., None], paper, ink)
    out = np.where((q >= 0.98)[..., None], paper, out)   # blown highlights stay clean paper
    return _i(out)


#: The gentlest house look. Used as the floor when every frame in a Reel was fetched rather than drawn:
#: it keeps the anime's own colour and adds a film grade, so the Reel reads as one deliberate piece
#: without pushing the art far enough to disfigure a face (owner, 9 Dec).
FLOOR = "cinematic"


def floor_grade(grading: str, drew_anything: bool) -> str:
    """The grade to use, given what we had to work with.

    A Reel built entirely from other people's pictures and then graded "none" is other people's pictures,
    published. That is the one case where no treatment is the wrong answer - for how it looks, and for
    YouTube's reused-content test, which asks whether we added anything. Anywhere else the team's choice
    stands, including a deliberate "none" on a Reel we drew ourselves.
    """
    if drew_anything or grading not in ("", "none", None):
        return grading
    return FLOOR


def apply(img: Image.Image, look: str) -> Image.Image:
    """Dispatch by the agents' style["grading"]. An unknown look returns the picture unchanged."""
    if look == "cinematic":
        return cinematic(img)
    if look == "duotone":
        return duotone(img)
    if look == "screentone":
        return screentone(img)
    return img
