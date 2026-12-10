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
from pathlib import Path

from PIL import Image, ImageEnhance, ImageFilter, ImageOps

RGB = tuple

#: Looks an agent may pick through style["grading"]. "dark"/"vivid"/"none" stay in
#: cinematic.grade() as the plain grades; these are the house transforms.
LOOKS = ("cinematic", "duotone", "screentone", "neon", "pencil", "watercolor", "pop_art", "vhs", "bloom", "noir",
         "sunset", "ink_wash")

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
    """Keep the anime art, grade it like film: teal shadows, warm mid-tones, grain, vignette.

    The safe beautiful option - never uglier than the source, and the real colours survive
    (a viewer still recognises a character by hair colour).

    10 Dec fix: the first version multiplied every pixel by up to 1.3x after stretching the
    frame's range, so light skin and white shirts clipped to flat white (Temari's face on the
    Shikamaru Reel). Now contrast is a gentle blend toward an S-curve, a pixel is never
    brightened by more than a few percent, and the warm push sits in the mid-tones only.
    """
    a = _f(img)
    l0 = _lum(a) / 255.0
    la = _autolevel(l0, 1, 99.5)
    s = la * la * (3 - 2 * la)                                # smoothstep contrast
    target = np.minimum(0.65 * l0 + 0.35 * s, l0 + 0.05)      # contrast, but highlights are never pushed up
    gain = np.clip(target / np.maximum(l0, 1e-3), 0.55, 1.12)[..., None]
    a = a * gain
    s3 = s[..., None]
    mid = (4 * s3 * (1 - s3))                                  # 1 in the mid-tones, 0 in blacks and whites
    a = a + np.array([-6, 4, 16], np.float32) * teal * (1 - s3) * (1 - s3)
    a = a + np.array([12, 5, -8], np.float32) * warm * mid
    a = _f(ImageEnhance.Color(_i(a)).enhance(1.08))
    return _i(_grain(_vignette(a, 0.28), 4.0))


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


# ------------------------------------------------------------------ more looks (owner, 10 Dec: "keep all in the arsenal")

def neon(img: Image.Image) -> Image.Image:
    """Dark frame, glowing pink outline with a cyan core on every edge."""
    e = ImageOps.grayscale(img).filter(ImageFilter.FIND_EDGES).filter(ImageFilter.MaxFilter(3))
    glow = ImageOps.colorize(e, (0, 0, 0), (255, 60, 200)).filter(ImageFilter.GaussianBlur(3))
    base = ImageEnhance.Brightness(img.convert("RGB")).enhance(0.45)
    core = ImageOps.colorize(e, (0, 0, 0), (120, 230, 255))
    return _i(np.clip(_f(base) + _f(glow) + _f(core), 0, 255))


def pencil(img: Image.Image) -> Image.Image:
    """Graphite sketch on warm paper (colour dropped)."""
    g = ImageOps.grayscale(img)
    a = np.asarray(g, np.float32)
    b = np.asarray(ImageOps.invert(g).filter(ImageFilter.GaussianBlur(8)), np.float32)
    dodge = np.clip(a * 255 / np.maximum(255 - b, 1), 0, 255)
    return _i(dodge[..., None] / 255 * np.array([248, 242, 228], np.float32))


def watercolor(img: Image.Image) -> Image.Image:
    """Soft painted colour, gentle outlines, paper grain."""
    soft = ImageEnhance.Color(img.convert("RGB").filter(ImageFilter.MedianFilter(7)).filter(ImageFilter.SMOOTH_MORE)).enhance(1.25)
    e = np.asarray(ImageOps.grayscale(img).filter(ImageFilter.FIND_EDGES), np.float32)[..., None] / 255
    a = _f(soft) * (1 - e * 0.5)
    return _i(_grain(a * 0.92 + 20, 7.0, seed=3))


def pop_art(img: Image.Image) -> Image.Image:
    """Six bold flat colours, comic-book dots in the shadows, black outlines."""
    q = ImageEnhance.Color(img.convert("RGB")).enhance(1.8).quantize(colors=6, dither=Image.Dither.NONE).convert("RGB")
    a = _f(q)
    h, w = a.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    dots = ((np.sin(xx * 0.5) * np.sin(yy * 0.5)) > 0.3)[..., None]
    lum = a.mean(2, keepdims=True) / 255
    a = np.where(dots & (lum < 0.55), a * 0.6, a)
    e = np.asarray(ImageOps.grayscale(img).filter(ImageFilter.FIND_EDGES), np.float32)[..., None] / 255
    return _i(a * (1 - np.clip((e - 0.15) * 3, 0, 1)))


def vhs(img: Image.Image) -> Image.Image:
    """Old tape: red/blue colour split, scanlines, noise."""
    a = _f(img)
    out = a.copy()
    out[..., 0] = np.roll(a[..., 0], 6, axis=1)
    out[..., 2] = np.roll(a[..., 2], -6, axis=1)
    lines = (np.arange(a.shape[0]) % 4 == 0)[:, None, None] * 18
    return _i(_grain(out - lines, 6.0, seed=5))


def bloom(img: Image.Image) -> Image.Image:
    """Bright areas glow softly; colours a little richer. Dreamy, hopeful."""
    im = img.convert("RGB")
    bright = im.point(lambda v: 255 if v > 190 else int(v * 0.2)).filter(ImageFilter.GaussianBlur(18))
    a, b = _f(im), _f(ImageEnhance.Brightness(bright).enhance(0.8))
    screen = 255 - (255 - a) * (255 - b) / 255
    return ImageEnhance.Color(_i(screen)).enhance(1.15)


def noir(img: Image.Image) -> Image.Image:
    """High-contrast black and white; only strong reds keep their colour (eyes, blood, cloaks)."""
    im = img.convert("RGB")
    g = ImageEnhance.Contrast(ImageOps.autocontrast(ImageOps.grayscale(im), cutoff=2)).enhance(1.5)
    a, src = _f(g.convert("RGB")), _f(im)
    red = src[..., 0] > src[..., 1] + 50
    a[red] = src[red]
    return _i(_vignette(a * 0.9, 0.35))


def sunset(img: Image.Image) -> Image.Image:
    """Warm purple shadows, orange highlights: golden-hour nostalgia."""
    a = _f(img)
    lum = a.mean(2, keepdims=True) / 255
    tint = np.array([60, 20, 90], np.float32) * (1 - lum) + np.array([255, 170, 90], np.float32) * lum
    return _i(a * 0.7 + tint * 0.3)


def ink_wash(img: Image.Image) -> Image.Image:
    """Four grey ink tones on old paper, like a brush painting (colour dropped)."""
    g = ImageOps.grayscale(img.filter(ImageFilter.MedianFilter(5)))
    a = np.asarray(g.quantize(colors=4).convert("L"), np.float32)[..., None] / 255
    ink, paper = np.array([20, 24, 40], np.float32), np.array([236, 228, 210], np.float32)
    out = ink + (paper - ink) * a
    e = np.asarray(ImageOps.grayscale(img).filter(ImageFilter.FIND_EDGES), np.float32)[..., None] / 255
    return _i(out * (1 - np.clip((e - 0.2) * 3, 0, 0.8)))


#: What each look looks like, in words, and what it suits - the agents cannot see pictures, so this is how they choose.
#: Tested on real frames (10 Dec). Faces stay recognisable in all of them; pencil, ink_wash, noir and screentone drop
#: colour, so a character known by hair colour is harder to spot.
LOOK_GUIDE = {
    "none": "The picture as it is. Use only for frames we drew ourselves.",
    "dark": "Darker, more contrast, slightly richer colour, vignette. Suits tension, villains, night scenes, serious lore.",
    "vivid": "Brighter, punchier colour. Suits hype, power-ups, rankings, happy or funny moments.",
    "cinematic": "Film grade: teal shadows, warm highlights, grain, vignette; real colours kept. Safe default for any "
                 "story or backstory.",
    "duotone": "The whole frame in one ink colour taken from the picture, dark navy to cream. Bold and graphic; suits a "
               "single-character focus, quotes, a poster-like hook.",
    "screentone": "Black-and-white manga page with fine dot shading. Suits manga-vs-anime facts, chapter talk, "
                  "'in the manga...' scenes. Colour gone.",
    "neon": "Frame darkened, every outline glows pink with a cyan core, like a neon sign. Very loud; suits a hook, a "
            "reveal, a power moment, a cyber/futuristic show. Detail inside faces is lost - use for a beat, not a Reel.",
    "pencil": "A graphite sketch on warm paper, no colour. Suits origins, memories, 'how it was drawn', author/creator "
              "facts, early-concept talk.",
    "watercolor": "Soft painted colour with gentle outlines and paper grain. Suits emotional, gentle, healing or "
                  "slice-of-life moments, a sad backstory told softly.",
    "pop_art": "Six bold flat colours, comic-book dots, thick black outlines. Suits comedy, gag facts, hype lists, "
               "'did you know' fun. Busy - keep captions short.",
    "vhs": "Old videotape: red/blue edges split, scanlines, noise. Suits nostalgia, 90s/2000s anime, 'this aired in "
           "2002', retro facts, glitchy horror.",
    "bloom": "Bright areas glow softly, colours a little richer. Dreamy and hopeful; suits victories, friendship, "
             "romance, endings.",
    "noir": "High-contrast black and white where only strong reds keep their colour (eyes, blood, red cloaks). Suits "
            "villains, betrayals, deaths, Sharingan/red-eyed characters, dark twists.",
    "sunset": "Warm purple shadows and orange highlights, golden hour. Suits farewells, last episodes, nostalgia, "
              "a hero's final moment.",
    "ink_wash": "Four grey ink tones on old paper, like a brush painting. Suits samurai/historical shows, legends, "
                "ancient lore, calm wisdom.",
}


def apply(img: Image.Image, look: str) -> Image.Image:
    """Dispatch by the agents' style["grading"] (or style["scene_looks"]). An unknown look returns it unchanged."""
    fn = {"cinematic": cinematic, "duotone": duotone, "screentone": screentone, "neon": neon, "pencil": pencil,
          "watercolor": watercolor, "pop_art": pop_art, "vhs": vhs, "bloom": bloom, "noir": noir, "sunset": sunset,
          "ink_wash": ink_wash}.get(look)
    return fn(img) if fn else img

# ------------------------------------------------------------------ the Senpai art style (fetched pictures)
#
# Owner, 10 Dec 2026: "the pictures we choose, we transform them into our own art style so that it is original to
# us." AI drawing never gets a character's face right, so characters come from real art - and every fetched still is
# redrawn in our style before it reaches the timeline: flatter cel-shaded colour, our ink lines, our two-tone tint and
# a print texture. The character stays recognisable (the 9 Dec rule: never disfigure); the picture stops looking like
# the copy everyone else posts. Drawn frames (ai_*.jpg) are already ours and clips are motion: neither is touched.
# The agents' grade (style["grading"]) still goes on top. Whether a platform counts it as original is its call.

SHADOW = np.array([26, 14, 52], dtype=np.float32)      # deep indigo
HIGHLIGHT = np.array([255, 222, 236], dtype=np.float32)  # soft sakura pink
INK_SENPAI = np.array([18, 10, 30], dtype=np.float32)
CEL_COLOURS = 64  # flat cel colour, but enough steps that skin and sky do not band
CEL_MIX = 0.6     # share of the cel colour; the rest is the picture's own smooth colour
WORK_SIDE = 1080  # stylised at reel resolution, not at the source's (fast, and the same line weight everywhere)


def is_ours(path) -> bool:
    """Frames we drew are already our art."""
    return Path(str(path)).name.startswith("ai_")


def _work_size(img: Image.Image) -> Image.Image:
    side = max(img.size)
    if side <= WORK_SIDE:
        return img
    k = WORK_SIDE / side
    return img.resize((max(1, int(img.width * k)), max(1, int(img.height * k))), Image.LANCZOS)


def is_line_art(img: Image.Image) -> bool:
    """A manga page or sketch: almost no colour. It is ink already; flattening it again wipes out the lines."""
    small = np.asarray(img.convert("RGB").resize((96, 96), Image.BILINEAR), dtype=np.float32)
    sat = (small.max(axis=2) - small.min(axis=2)).mean()
    return sat < 14


def senpai(img: Image.Image, strength: float = 1.0) -> Image.Image:
    """Our art style: cel-shaded colour + our ink lines + house two-tone tint + print texture.

    Tuned on the 9 Dec Black Clover frames so a face keeps its features: a light median at reel resolution, a 32-colour
    cel palette (24 lost the eyes), ink only on strong edges. Manga pages and sketches (is_line_art) are already ink -
    they only get the tint and the texture. Returns a new RGB image the size of the input.
    """
    original_size = img.size
    src = _work_size(img.convert("RGB"))
    out = np.asarray(src, dtype=np.float32)
    if not is_line_art(src):
        flat = src.filter(ImageFilter.MedianFilter(3))
        cel = flat.quantize(colors=CEL_COLOURS, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE).convert("RGB")
        # cel colour, softened back toward the original so gradients in skin and hair do not band. 10 Dec: 32 colours
        # at 85% made visible colour bands and turned pale faces into one flat white patch (Temari, Shikamaru Reel).
        out = np.asarray(cel, dtype=np.float32) * CEL_MIX + np.asarray(flat, dtype=np.float32) * (1 - CEL_MIX)
        # ink found on a lightly blurred copy and feathered, so JPEG noise and small sources do not become jagged
        # stair-step lines once the picture is enlarged to fill the frame
        edges = np.asarray(ImageOps.grayscale(src).filter(ImageFilter.GaussianBlur(0.8)).filter(ImageFilter.FIND_EDGES),
                           dtype=np.float32) / 255.0
        ink = np.clip((edges - 0.12) * 3.0, 0.0, 1.0)
        ink = np.asarray(Image.fromarray((ink * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.7)),
                         dtype=np.float32)[..., None] / 255.0 * 0.6 * strength
        out = out * (1 - ink) + INK_SENPAI * ink
    lum = (out @ np.array([0.299, 0.587, 0.114], dtype=np.float32))[..., None] / 255.0
    tint = SHADOW * (1 - lum) + HIGHLIGHT * lum
    amount = (0.55 if is_line_art(src) else 0.2) * strength  # a manga page becomes our two inks: indigo on sakura paper
    out = out * (1 - amount) + tint * amount
    out = (out - 128.0) * (1 + 0.06 * strength) + 128.0
    h, w = out.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    dots = ((np.sin(xx * 0.9) * np.sin(yy * 0.9)) > 0.6).astype(np.float32)[..., None]
    out = out - dots * np.clip(0.6 - lum, 0, 1) * 22.0 * strength   # dot screen in the shadows only
    result = Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), "RGB")
    return result.resize(original_size, Image.LANCZOS) if result.size != original_size else result
