"""Cinematic renderer (style layout "cinematic"): full-bleed shots that change every few seconds,
constant motion, grading, glitch/flash transitions and one-word captions.

Every visual choice comes from the Style Spec (video/style.py); this module only executes it.
"""

from __future__ import annotations

import math
import random
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageOps

from . import house_style, motion
from .editing import COLORS, scene_fx
from .clips import clip_frames, is_clip
from .tts import Narration, Word
from .visuals import H, W, base_background, clean_text, cover, cover_with_focus, font, pill, theme_for  # noqa: F401

OVERSCAN = 1.16
# wide pictures at least PAN_MIN_HEIGHT tall fill the screen and pan; shared with the shot picker (image_check)
from .image_check import PAN_MIN_HEIGHT, PORTRAIT_TOLERANCE  # noqa: E402
STOPWORDS = {"the", "a", "an", "and", "or", "but", "of", "to", "in", "on", "at", "for", "is", "it", "its", "this", "that",
             "with", "as", "by", "be", "are", "was", "were", "from", "his", "her", "their", "they", "he", "she", "you",
             "your", "we", "our", "i", "my", "me", "so", "if", "not", "do", "does", "did", "just", "than", "then"}


@dataclass
class Shot:
    start: float
    end: float
    image: Optional[Image.Image]  # graded, overscanned canvas (None for clips)
    zoom_in: bool
    pan: Tuple[float, float]      # direction of drift (-1..1)
    clip: Optional[List[str]] = None  # 30 fps frames of a video clip (already 1080x1920 + graded)
    layers: Optional[Tuple[Image.Image, Image.Image]] = None  # 2.5D parallax: (background, subject RGBA)
    source: Optional[str] = None  # picture / clip folder it came from (for the Visual QA agent)
    scene: int = 0                # index of the script scene this shot belongs to
    focus: Optional[Tuple[float, float]] = None  # where the subject is on the canvas (from the picture library)
    shot_type: str = ""           # close-up / medium / wide / group / action / setting / object (library)
    mood: str = ""
    move: str = ""                # the camera move (video/camera.py); "" = the classic random zoom
    roll: bool = False


def grade(img: Image.Image, mode: str) -> Image.Image:
    # The house looks run here, and ONLY here, because every picture in a Reel passes
    # through grade() - a frame fetched from a wiki, a frame cut from an official clip,
    # and a shot we drew ourselves. Putting the look at the one shared funnel is what
    # makes "standard clips mixed in inconsistently with AI shots" impossible rather
    # than merely unlikely. They bring their own contrast and vignette, so they return
    # before the plain-grade vignette below.
    if mode in house_style.LOOKS:
        return house_style.apply(img, mode)
    if mode == "dark":
        img = ImageEnhance.Contrast(img).enhance(1.18)
        img = ImageEnhance.Brightness(img).enhance(0.78)
        img = ImageEnhance.Color(img).enhance(1.1)
    elif mode == "vivid":
        img = ImageEnhance.Color(img).enhance(1.35)
        img = ImageEnhance.Contrast(img).enhance(1.12)
    if mode != "none":  # vignette keeps the eye centred and captions readable
        w, h = img.size
        vignette = Image.new("L", (w // 8, h // 8), 0)
        ImageDraw.Draw(vignette).ellipse([-w // 40, -h // 40, w // 8 + w // 40, h // 8 + h // 40], fill=255)
        vignette = vignette.filter(ImageFilter.GaussianBlur(w // 30)).resize((w, h))
        img = Image.composite(img, Image.new("RGB", (w, h), (0, 0, 0)), vignette.point(lambda v: 90 + v * 165 // 255))
    return img


def prepare(img: Image.Image, mode: str, landscape: str = "pan") -> Image.Image:
    """Fill a 9:16 overscanned canvas. Big portrait art is covered. Sharp wide art fills the full height and is panned
    across by the renderer (landscape="pan", like pro edit pages); small wide art - and any picture too small to fill
    the frame sharply - sits on a blurred copy of itself instead of being blown up."""
    return prepare_framed(img, mode, landscape)[0]


def prepare_framed(img: Image.Image, mode: str, landscape: str = "pan",
                   focus: Optional[Tuple[float, float]] = None) -> Tuple[Image.Image, Tuple[float, float]]:
    """prepare(), plus where the picture's subject (`focus`, fractions of the picture) ends up on the canvas - the
    camera (video/camera.py) aims at it. Crops keep the subject in when we know where it is."""
    fx, fy = focus or (0.5, 0.4)
    size = (int(W * OVERSCAN), int(H * OVERSCAN))
    ratio = img.width / img.height
    if landscape == "pan" and ratio > 1.0 and img.height >= PAN_MIN_HEIGHT:
        wide = img.resize((max(size[0], int(size[1] * ratio)), size[1]), Image.LANCZOS)
        return grade(wide, mode), (fx, fy)
    scale_needed = max(size[0] / img.width, size[1] / img.height)
    if abs(ratio - W / H) <= (W / H) * PORTRAIT_TOLERANCE:
        # Already the Reel's shape: fill the screen whatever its pixel count (owner, 9 Dec, 388f7ea). That decision
        # reached the shot picker's label but not this function, so a 480x864 picture still sat boxed on a dim copy.
        canvas, mapped = cover_with_focus(img, size, focus)
        return grade(canvas, mode), mapped
    if ratio <= 0.75 and scale_needed > 1.6:  # small portrait (e.g. 460x690 poster): framed, at most 2x
        canvas = cover(img, (size[0] // 8, size[1] // 8)).filter(ImageFilter.GaussianBlur(4)).resize(size, Image.BILINEAR)
        canvas = ImageEnhance.Brightness(canvas).enhance(0.5)
        k = min(2.0, size[0] * 0.86 / img.width, size[1] * 0.7 / img.height)
        sharp = img.resize((int(img.width * k), int(img.height * k)), Image.LANCZOS)
        x0, y0 = (size[0] - sharp.width) // 2, (size[1] - sharp.height) // 2
        canvas.paste(sharp, (x0, y0))
        return grade(canvas, mode), ((x0 + fx * sharp.width) / size[0], (y0 + fy * sharp.height) / size[1])
    if ratio > 0.75:  # landscape or square: show it whole over a blurred, darkened extension
        canvas = cover(img, (size[0] // 8, size[1] // 8)).filter(ImageFilter.GaussianBlur(4)).resize(size, Image.BILINEAR)
        canvas = ImageEnhance.Brightness(canvas).enhance(0.55)
        # wide shots are shown big (sides cropped a little) so the subject fills the frame
        target_h = int(size[1] * (0.62 if ratio < 1.25 else 0.56))
        full_w = int(target_h * ratio)
        sharp = img.resize((full_w, target_h), Image.LANCZOS)
        cut = 0
        if full_w > size[0]:
            cut = int(min(full_w - size[0], max(0, fx * full_w - size[0] / 2))) if focus else (full_w - size[0]) // 2
            sharp = sharp.crop((cut, 0, cut + size[0], target_h))
        x0, y0 = (size[0] - sharp.width) // 2, (size[1] - target_h) // 2
        canvas.paste(sharp, (x0, y0))
        return grade(canvas, mode), ((x0 + fx * full_w - cut) / size[0], (y0 + fy * target_h) / size[1])
    canvas, mapped = cover_with_focus(img, size, focus)
    return grade(canvas, mode), mapped


def is_keyword(word: str, index: int, emphasis: set) -> bool:
    bare = re.sub(r"[^\w'-]", "", word)
    if not bare:
        return False
    if bare.upper() in emphasis:
        return True
    if re.search(r"\d", bare):
        return True  # numbers stick
    return index > 0 and bare[0].isupper() and bare.lower() not in STOPWORDS  # proper nouns


def sampled_accent(scene_images: List[List[str]], look_at: int = 4):
    """The dominant colour of this Reel's own pictures, or None if we cannot tell.

    Lets a show with no entry in THEMES still get a palette that belongs to it, instead of
    the one purple default every unlisted show shared.
    """
    paths = [p for shots in scene_images for p in shots if p and not is_clip(p)][:look_at]
    picks = []
    for path in paths:
        try:
            with Image.open(path) as im:
                picks.append(house_style.accent_from(im.convert("RGB"), fallback=None))
        except Exception:
            continue
    picks = [p for p in picks if p]
    if not picks:
        return None
    return tuple(sum(c[i] for c in picks) // len(picks) for i in range(3))


class CinematicRenderer:
    def __init__(self, script: dict, narration: Narration, style: dict, scene_images: List[List[str]],
                 handle: str = "", beats: Optional[List[float]] = None):
        """scene_images: for every scene, the ordered list of image paths for its shots."""
        self.script, self.narration, self.style = script, narration, style
        self.scene_images = scene_images
        self.theme = theme_for(script["anime"], sampled_accent(scene_images))
        self.duration = narration.duration
        self.handle = handle
        self.rng = random.Random(script.get("id", "reel"))
        self.fallback = base_background(self.theme)
        self.shots: List[Shot] = []
        self._clip_cache: Tuple[Optional[str], Optional[Image.Image]] = (None, None)
        cache: Dict[str, Image.Image] = {}
        framing: Dict[str, Tuple[Optional[Tuple[float, float]], str, str]] = {}  # key -> (canvas focus, shot type, mood)
        motivated = style.get("camera", "motivated") == "motivated"
        layer_cache: Dict[str, Optional[Tuple[Image.Image, Image.Image]]] = {}
        interval = style["image_interval"]
        looks = style.get("scene_looks") or {}
        for si, (scene, paths) in enumerate(zip(narration.scenes, scene_images)):
            look = looks.get(str(si + 1)) or looks.get(str(getattr(scene, "role", "") or "").lower()) or style["grading"]
            length = max(0.5, scene.end - scene.start)
            count = max(1, round(length / interval))
            if paths:
                count = min(count, len(paths))  # one shot per distinct picture: fewer, longer shots beat repeats
            for k in range(count):
                path = paths[k] if paths else None
                if path and is_clip(path):
                    frames = [str(f) for f in clip_frames(path)]
                    if frames:
                        start = scene.start + length * k / count
                        end = scene.start + length * (k + 1) / count
                        self.shots.append(Shot(start, end, None, True, (0.0, 0.0), clip=frames, source=path, scene=si))
                        continue
                    path = None
                key = f"{path}|{look}|{style.get('landscape', 'pan')}"
                if path and key not in cache:
                    try:
                        picture = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
                        if style.get("house_art", True) and not house_style.is_ours(path):
                            picture = house_style.senpai(picture)  # every fetched still is redrawn in our style
                        about = None
                        if motivated:
                            from .picture_catalogue import info

                            about = info(path)
                        focus = tuple(about["focus"]) if about and about.get("focus") else None
                        cache[key], canvas_focus = prepare_framed(picture, look, style.get("landscape", "pan"), focus)
                        framing[key] = (canvas_focus if focus else None, (about or {}).get("shot", ""),
                                        (about or {}).get("mood", ""))
                    except Exception:
                        path = None
                img = cache.get(key) if path else prepare(self.fallback, look)
                layers = None
                if path and style.get("parallax", 0) > 0:
                    if key not in layer_cache:
                        depth = motion.Depth.get()
                        layer_cache[key] = motion.split_layers(img, depth(img)) if depth else None
                    layers = layer_cache[key]
                start = scene.start + length * k / count
                end = scene.start + length * (k + 1) / count
                focus, shot_type, mood = framing.get(key, (None, "", "")) if path else (None, "", "")
                self.shots.append(Shot(start, end, img, self.rng.random() < 0.6,
                                       (self.rng.uniform(-1, 1), self.rng.uniform(-0.6, 0.6)), layers=layers,
                                       source=path, scene=si, focus=focus, shot_type=shot_type, mood=mood))
        if beats and len(self.shots) > 1:  # land the cuts on the music's beat
            from .audio_library import snap_to_beats

            bounds = snap_to_beats([sh.start for sh in self.shots[1:]], beats)
            for k, t in enumerate(bounds, start=1):
                t = min(t, self.shots[k].end - 0.4, self.duration - 0.4)
                self.shots[k].start = t
                self.shots[k - 1].end = t
        if motivated:  # every still gets a move that suits it and ends on its subject (video/camera.py)
            from . import camera

            camera.plan(self.shots)
        self.words: List[Tuple[Word, bool]] = []
        for scene, spec in zip(narration.scenes, script["scenes"]):
            emphasis = {clean_text(e).upper().strip(".,!?") for e in spec.get("emphasis", [])}
            for i, w in enumerate(scene.words):
                self.words.append((w, style["keyword_color"] and is_keyword(w.text, i, emphasis)))
        self.font = font("Anton-Regular.ttf", int(style["caption_size"]))
        # stable 2-3 word phrases: a phrase appears, stays while it is spoken, then the next one replaces it
        self.chunks: List[Tuple[float, float, List[int]]] = []
        from .tts import group_words

        spoken = [w for w, _ in self.words]
        for group in group_words(spoken, max_words=3, max_chars=18, gap=0.35):
            self.chunks.append((spoken[group[0]].start, spoken[group[-1]].end, group))
        self.punch_beats = (beats or [])[::2] if style.get("beat_punch", 0) < 0.8 else list(beats or [])
        self.shake_times = sorted({round(w.start, 2) for w, key in self.words if key} |
                                  {round(sc.start, 2) for sc in narration.scenes[1:]})
        self.line_times = [w.start for w, _ in self.words if re.sub(r"[^a-z]", "", w.text.lower()) in motion.ACTION_WORDS]
        self.lines_img = motion.speed_lines((W, H), seed=len(self.words)) if style.get("speed_lines") else None
        # per-scene effects requested by the agents / writer (video/editing.py)
        self.fx: List[Dict[str, dict]] = [scene_fx(spec) for spec in script["scenes"]]
        self._versus: Dict[int, Optional[Image.Image]] = {}
        self.fx_used: List[str] = sorted({name for f in self.fx for name in f})
        self.host = self.make_host() if style.get("host") == "senpai" else None

    def make_host(self):
        """Senpai, the narrator (video/senpai_host.py): a face per scene from the script, lips from the voice, and a
        home in every shot away from the subject's face."""
        from .senpai_host import FACES, SenpaiHost, default_face

        mood = self.script.get("mood", "")
        scenes = []
        for sc in self.narration.scenes:
            spec = self.script["scenes"][sc.index] if sc.index < len(self.script["scenes"]) else {}
            face = str(spec.get("face") or "").strip().lower()
            scenes.append((sc.start, sc.end, face if face in FACES else default_face(sc.role, mood)))
        twist = next((sc.start for sc in self.narration.scenes if str(sc.role).lower() == "twist"), None)
        cy = float(self.style["caption_y"])
        return SenpaiHost(self.shots, scenes, self.duration, self.narration.audio, self.narration.sample_rate, (W, H),
                          self.script.get("id", "reel"), text_bands=((cy - 0.06, cy + 0.06),), twist_at=twist)

    # -------------------------------------------------------------- scene effects

    def scene_index(self, t: float) -> int:
        for k, sc in enumerate(self.narration.scenes):
            if t < sc.end:
                return k
        return len(self.narration.scenes) - 1

    def versus_image(self, si: int) -> Optional[Image.Image]:
        """First two pictures of the scene stacked top/bottom with a VS badge."""
        if si not in self._versus:
            pics = []
            for path in (self.scene_images[si] if si < len(self.scene_images) else []):
                try:
                    pics.append(Image.open(clip_frames(path)[0] if is_clip(path) else path).convert("RGB"))
                except Exception:
                    continue
                if len(pics) == 2:
                    break
            if len(pics) < 2:
                self._versus[si] = None
            else:
                img = Image.new("RGB", (W, H), (0, 0, 0))
                for k, pic in enumerate(pics[:2]):
                    img.paste(grade(cover(pic, (W, H // 2 - 6)), self.style["grading"]), (0, k * (H // 2 + 6)))
                d = ImageDraw.Draw(img)
                d.rectangle([0, H // 2 - 6, W, H // 2 + 6], fill=self.theme.accent)
                r = 110
                d.ellipse([W // 2 - r, H // 2 - r, W // 2 + r, H // 2 + r], fill=(0, 0, 0), outline=self.theme.accent, width=10)
                d.text((W // 2, H // 2), "VS", font=font("Anton-Regular.ttf", 120), fill=(255, 255, 255), anchor="mm")
                self._versus[si] = img
        return self._versus[si]

    def scene_effects(self, img: Image.Image, t: float) -> Image.Image:
        si = self.scene_index(t)
        fx = self.fx[si] if si < len(self.fx) else {}
        if not fx:
            return img
        dt = t - self.narration.scenes[si].start
        if "hide" in fx:  # Guess Who hint scene: nobody can tell who it is until the reveal
            img = img.filter(ImageFilter.GaussianBlur(34))
            img = ImageEnhance.Brightness(ImageEnhance.Color(img).enhance(0.2)).enhance(0.45)
            d = ImageDraw.Draw(img)
            d.text((W // 2, int(H * 0.30)), "?", font=font("Anton-Regular.ttf", 420), fill=(255, 255, 255),
                   anchor="mm", stroke_width=10, stroke_fill=(0, 0, 0))
        if "bw" in fx:
            img = ImageOps.grayscale(img).convert("RGB")
        for name, tint in (("red_tint", (150, 0, 0)), ("blue_tint", (0, 40, 140))):
            if name in fx:
                gray = ImageOps.grayscale(img)
                img = Image.blend(img, ImageOps.colorize(gray, (0, 0, 0), tint).convert("RGB"), 0.55)
        if "freeze" in fx and dt < 0.7:
            img = ImageEnhance.Color(img).enhance(0.15)
            zoom = 1.0 + 0.06 * dt / 0.7
            cw, ch = int(W / zoom), int(H / zoom)
            img = img.crop(((W - cw) // 2, (H - ch) // 2, (W - cw) // 2 + cw, (H - ch) // 2 + ch)).resize((W, H), Image.BILINEAR)
            if dt < 0.15:
                img = Image.blend(img, Image.new("RGB", (W, H), (255, 255, 255)), 0.7 * (1 - dt / 0.15))
        if "zoom_punch" in fx and dt < 0.3:
            zoom = 1.0 + 0.12 * (1 - motion.ease(dt / 0.3))
            cw, ch = int(W / zoom), int(H / zoom)
            img = img.crop(((W - cw) // 2, (H - ch) // 2, (W - cw) // 2 + cw, (H - ch) // 2 + ch)).resize((W, H), Image.BILINEAR)
        if "shake" in fx and dt < 0.45:
            amp = 40 * (1 - dt / 0.45)
            img = ImageChops.offset(img, int(amp * math.sin(t * 95)), int(amp * math.cos(t * 75)))
        if "flash" in fx and dt < 0.18:
            img = Image.blend(img, Image.new("RGB", (W, H), (255, 255, 255)), 0.8 * (1 - dt / 0.18))
        if "glitch" in fx and dt < 0.2:
            r, g, b = img.split()
            shift = int(40 * (1 - dt / 0.2))
            img = Image.merge("RGB", (ImageChops.offset(r, shift, 0), g, ImageChops.offset(b, -shift, 0)))
        d = ImageDraw.Draw(img)
        if "letterbox" in fx:
            bar = int(H * 0.11)
            d.rectangle([0, 0, W, bar], fill=(0, 0, 0))
            d.rectangle([0, H - bar, W, H], fill=(0, 0, 0))
        if "rank_badge" in fx:
            text = clean_text(fx["rank_badge"].get("text") or self.script["scenes"][si].get("headline") or "")[:6].upper()
            if text:
                d.rounded_rectangle([50, 230, 330, 430], radius=36, fill=self.theme.accent)
                d.text((190, 330), text, font=font("Anton-Regular.ttf", 130), fill=(255, 255, 255), anchor="mm",
                       stroke_width=4, stroke_fill=(0, 0, 0))
        if "label" in fx:  # small tag at the top for the whole scene, e.g. "EP 10 SPOILERS"
            text = clean_text(fx["label"].get("text") or "").upper()[:28]
            if text:
                pill(d, W // 2, 150, text, COLORS.get(fx["label"].get("color") or "", (200, 30, 30)), (255, 255, 255), 34)
        if "impact_text" in fx and dt < 1.4:
            spec = fx["impact_text"]
            text = clean_text(spec.get("text") or self.script["scenes"][si].get("headline") or "").upper()[:40]
            if text:
                pop = 1.0 + 0.5 * max(0.0, 1 - dt / 0.15)  # slams in big, settles
                size = int(150 * pop)
                fnt = font("Anton-Regular.ttf", size)
                while fnt.getlength(text) > W - 100 and size > 70:
                    size -= 10
                    fnt = font("Anton-Regular.ttf", size)
                color = COLORS.get(spec.get("color") or "", self.theme.accent)
                d.text((W // 2, int(H * 0.27)), text, font=fnt, fill=color, anchor="mm", stroke_width=10, stroke_fill=(0, 0, 0))
        return img

    # -------------------------------------------------------------- frame

    def shot_at(self, t: float) -> Tuple[int, Shot]:
        for i, s in enumerate(self.shots):
            if t < s.end:
                return i, s
        return len(self.shots) - 1, self.shots[-1]

    def frame(self, t: float, captions: bool = True) -> Image.Image:
        si = self.scene_index(t)
        fx = self.fx[si] if si < len(self.fx) else {}
        if "versus" in fx:
            vs = self.versus_image(si)
            if vs is not None:
                i, _ = self.shot_at(t)
                return self.finish(vs.copy(), t, t - self.narration.scenes[si].start, i, captions)
        if "freeze" in fx and t - self.narration.scenes[si].start < 0.7:
            t_still = self.narration.scenes[si].start  # hold the scene's first frame (scene_effects adds the look)
            i, shot = self.shot_at(t_still)
            u = t_still - shot.start
        else:
            i, shot = self.shot_at(t)
            u = t - shot.start
        progress = min(1.0, max(0.0, u / max(0.1, shot.end - shot.start)))
        m = self.style["motion"]
        if "slow_zoom" in fx:
            m = 1.0
        if shot.clip:
            img = self.clip_frame(shot, u, progress)
            return self.finish(img, t, u, i, captions)
        big = shot.image
        if shot.move and shot.layers is None:
            from . import camera

            img = camera.render(big, (W, H), shot.move, shot.focus, progress, max(m, 0.45), shot.roll)
            return self.finish(img, t, u, i, captions)
        zoom_in = shot.zoom_in or "slow_zoom" in fx
        span = 1.0 + (OVERSCAN - 1.0) * m * (1 - progress if zoom_in else progress)
        cw, ch = int(W * span), int(H * span)
        cw, ch = min(cw, big.width), min(ch, big.height)
        free_x, free_y = big.width - cw, big.height - ch
        px = 0.5 + 0.45 * m * shot.pan[0] * (progress - 0.5)
        if big.width > big.height:  # a full-height wide picture: sweep across it so nothing important stays hidden
            sweep = progress if shot.pan[0] >= 0 else 1 - progress
            px = 0.12 + 0.76 * motion.ease(sweep) if hasattr(motion, "ease") else 0.12 + 0.76 * sweep
        py = 0.5 + 0.45 * m * shot.pan[1] * (progress - 0.5)
        left, top = int(free_x * min(1, max(0, px))), int(free_y * min(1, max(0, py)))
        if shot.layers is None:
            img = big.crop((left, top, left + cw, top + ch)).resize((W, H), Image.BILINEAR)
            return self.finish(img, t, u, i, captions)
        # 2.5D: background follows the camera; the subject drifts further and grows a little
        bg, fg = shot.layers
        img = bg.crop((left, top, left + cw, top + ch)).resize((W, H), Image.BILINEAR)
        par = self.style["parallax"]
        grow = 1.0 + 0.03 * par * (progress if shot.zoom_in else 1 - progress)
        fw, fh = int(cw / grow), int(ch / grow)
        dx = int(0.035 * par * cw * (progress - 0.5) * (1 if shot.pan[0] >= 0 else -1))
        fl, ft = left + (cw - fw) // 2 - dx, top + (ch - fh) // 2
        layer = fg.crop((fl, ft, fl + fw, ft + fh)).resize((W, H), Image.BILINEAR)
        img.paste(layer, (0, 0), layer)
        return self.finish(img, t, u, i, captions)

    def clip_frame(self, shot: Shot, u: float, progress: float) -> Image.Image:
        """Play the clip at its own speed; hold the last frame if the shot outlasts it. Gentle push-in."""
        index = min(len(shot.clip) - 1, int(u * 30))
        path = shot.clip[index]
        if self._clip_cache[0] != path:
            self._clip_cache = (path, Image.open(path).convert("RGB"))
        img = self._clip_cache[1]
        zoom = 1.0 + 0.06 * self.style["motion"] * progress
        if zoom > 1.001:
            cw, ch = int(W / zoom), int(H / zoom)
            left, top = (W - cw) // 2, (H - ch) // 2
            img = img.crop((left, top, left + cw, top + ch)).resize((W, H), Image.BILINEAR)
        else:
            img = img.copy()
        return img

    def effects(self, img: Image.Image, t: float) -> Image.Image:
        """Beat punch + shake (one crop) and speed lines."""
        zoom, ox, oy = 1.0, 0.0, 0.0
        strength = self.style.get("beat_punch", 0)
        if strength and self.punch_beats:
            b = max((x for x in self.punch_beats if x <= t), default=None)
            if b is not None and t - b < 0.2:
                zoom += 0.055 * strength * (1 - motion.ease((t - b) / 0.2))
        amp = 18 * self.style.get("shake", 0)
        if amp:
            hit = max((x for x in self.shake_times if x <= t), default=None)
            if hit is not None and t - hit < 0.25:
                fade = 1 - (t - hit) / 0.25
                ox, oy = amp * fade * math.sin(t * 90), amp * fade * math.cos(t * 70)
                zoom = max(zoom, 1.03)
        if zoom > 1.001:
            cw, ch = W / zoom, H / zoom
            left = min(W - cw, max(0.0, (W - cw) / 2 + ox))
            top = min(H - ch, max(0.0, (H - ch) / 2 + oy))
            img = img.crop((int(left), int(top), int(left + cw), int(top + ch))).resize((W, H), Image.BILINEAR)
        if self.style.get("speed_lines") and self.line_times:
            hit = max((x for x in self.line_times if x <= t), default=None)
            if hit is not None and t - hit < 0.4:
                lines = self.lines_img.copy()
                lines.putalpha(lines.getchannel("A").point(lambda v, f=0.75 * (1 - (t - hit) / 0.4): int(v * f)))
                img.paste(lines, (0, 0), lines)
        return img

    def finish(self, img: Image.Image, t: float, u: float, i: int, captions: bool = True) -> Image.Image:
        img = self.effects(img, t)
        if self.host is not None and captions:  # under the hook text, labels and captions (words stay readable);
            img = self.host.apply(img, t)         # not on the clean frames the picture checkers judge
        img = self.scene_effects(img, t)
        img = self.transition(img, u, i)
        d = ImageDraw.Draw(img)
        if self.style["watermark"]:
            d.text((W // 2, 1395), self.style["watermark"], font=font("Poppins-Bold.ttf", 26),
                   fill=(255, 255, 255), anchor="mm", stroke_width=2, stroke_fill=(0, 0, 0))
        if captions and self.style["caption_mode"] != "none":
            self.caption(img, t)
        last = self.narration.scenes[-1]
        if self.style["outro_cta"] and self.handle and t >= last.start + 0.4:
            pill(d, W // 2, int(H * self.style["caption_y"]) + 190, f"FOLLOW {self.handle}", self.theme.accent2, (255, 255, 255), size=32)
        return img

    def transition(self, img: Image.Image, u: float, index: int) -> Image.Image:
        kind = self.style["transition"]
        if index == 0 and u < 0.12:
            return Image.blend(img, Image.new("RGB", (W, H), (255, 255, 255)), 0.6 * (1 - u / 0.12))
        if kind == "mix":  # cuts inside a scene, a whip at every new scene (direction alternates)
            new_scene = 0 < index < len(self.shots) and self.shots[index].scene != self.shots[index - 1].scene
            kind = "whip" if new_scene else "cut"
        if kind in ("whip", "zoom") and u < 0.16:
            from . import camera

            strength = 1 - motion.ease(u / 0.16)
            return camera.whip(img, strength, 1 if index % 2 else -1) if kind == "whip" else camera.zoom_burst(img, strength)
        if kind in ("cut", "whip", "zoom") or u >= 0.12:
            return img
        strength = 1 - u / 0.12
        if kind == "flash":
            return Image.blend(img, Image.new("RGB", (W, H), (255, 255, 255)), 0.5 * strength)
        # glitch: RGB split + a few shifted slices
        r, g, b = img.split()
        shift = int(28 * strength)
        img = Image.merge("RGB", (ImageChops.offset(r, shift, 0), g, ImageChops.offset(b, -shift, 0)))
        rng = random.Random(index * 97 + int(u * 1000))
        for _ in range(4):
            y0 = rng.randint(0, H - 80)
            hgt = rng.randint(20, 80)
            band = img.crop((0, y0, W, y0 + hgt))
            img.paste(ImageChops.offset(band, rng.randint(-60, 60), 0), (0, y0))
        return img

    def caption(self, img: Image.Image, t: float) -> None:
        if self.style["caption_mode"] == "chunk" and self.chunks:
            return self.caption_chunk(img, t)
        current = None
        for idx, (w, key) in enumerate(self.words):
            if w.start - 0.04 <= t <= w.end + 0.12:
                current = (w, key, idx)
        if current is None:
            return
        w, key, idx = current
        if self.style["caption_mode"] == "chunk":
            text = " ".join(x.text for x, _ in self.words[max(0, idx - 1): idx + 2])
        else:
            text = w.text
        text = clean_text(text).upper().strip(" ,;:")
        if not text:
            return
        fnt = self.font
        while fnt.getlength(text) > W - 120 and fnt.size > 60:
            fnt = font("Anton-Regular.ttf", fnt.size - 8)
        pop = 1.0 + 0.10 * max(0.0, 1 - (t - w.start) / 0.12)  # tiny pop as the word lands
        if pop > 1.001:
            fnt = font("Anton-Regular.ttf", int(fnt.size * pop))
        y = int(H * self.style["caption_y"])
        si = self.scene_index(t)
        if si < len(self.fx) and "versus" in self.fx[si] and abs(y - H // 2) < 200:
            y = H // 2 + 230  # keep the VS badge visible
        color = self.theme.accent if key else (255, 255, 255)
        glow = Image.new("L", (W, H), 0)
        ImageDraw.Draw(glow).text((W // 2, y), text, font=fnt, fill=200, anchor="mm", stroke_width=14, stroke_fill=200)
        img.paste((0, 0, 0), mask=glow.filter(ImageFilter.GaussianBlur(10)))
        ImageDraw.Draw(img).text((W // 2, y), text, font=fnt, fill=color, anchor="mm", stroke_width=6, stroke_fill=(0, 0, 0))

    def caption_chunk(self, img: Image.Image, t: float) -> None:
        """A stable 2-3 word phrase; the word being spoken (and key words) in the accent colour."""
        chunk = None
        for c in self.chunks:
            if c[0] - 0.04 <= t <= c[1] + 0.12:
                chunk = c
        if chunk is None:
            return
        start, _, idxs = chunk
        words = [(clean_text(self.words[i][0].text).upper().strip(" ,;:"), self.words[i]) for i in idxs]
        words = [(txt, wk) for txt, wk in words if txt]
        if not words:
            return
        fnt = self.font
        line = " ".join(txt for txt, _ in words)
        while fnt.getlength(line) > W - 120 and fnt.size > 56:
            fnt = font("Anton-Regular.ttf", fnt.size - 8)
        pop = 1.0 + 0.08 * max(0.0, 1 - (t - start) / 0.12)  # the phrase lands with a small pop
        if pop > 1.001:
            fnt = font("Anton-Regular.ttf", int(fnt.size * pop))
        y = int(H * self.style["caption_y"])
        si = self.scene_index(t)
        if si < len(self.fx) and "versus" in self.fx[si] and abs(y - H // 2) < 200:
            y = H // 2 + 230
        glow = Image.new("L", (W, H), 0)
        ImageDraw.Draw(glow).text((W // 2, y), line, font=fnt, fill=200, anchor="mm", stroke_width=14, stroke_fill=200)
        img.paste((0, 0, 0), mask=glow.filter(ImageFilter.GaussianBlur(10)))
        space = fnt.getlength(" ")
        x = W // 2 - fnt.getlength(line) / 2
        d = ImageDraw.Draw(img)
        for txt, (w, key) in words:
            speaking = w.start - 0.04 <= t <= w.end + 0.06
            color = self.theme.accent if speaking or (key and self.style.get("keyword_color")) else (255, 255, 255)
            if speaking and key:
                color = self.theme.accent2
            d.text((x, y), txt, font=fnt, fill=color, anchor="lm", stroke_width=6, stroke_fill=(0, 0, 0))
            x += fnt.getlength(txt) + space
