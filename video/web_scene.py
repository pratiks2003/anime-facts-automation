"""Agent-built scenes: the Edit Director agent (Salesforce) writes each scene as a small web page using the house
kit (video/webkit); this module records it frame by frame in a locked-down headless browser and composites the Reel.

Owner, 11 Dec 2026: "I want to dynamically create content, not just slide shows and voice over" -> the agents design
the edit, the pipeline only does the manual work. Safety of running agent-written code:
- the page runs inside Chromium's sandbox, never as Python;
- every network request is aborted except our own pseudo-origin, which serves ONLY the kit, our fonts and this Reel's
  pictures (no file:// pages, no disk access, nothing from the environment: the page cannot see any key);
- timers, clocks, randomness and network APIs are refused before the page is opened (a scene must be a pure function
  of time so that every frame is reproducible);
- any page error, a blank frame or a slow frame aborts that scene; the Reel then shows the classic edit for it.
"""

from __future__ import annotations

import json
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageStat

ROOT = Path(__file__).resolve().parent.parent
KIT = Path(__file__).resolve().parent / "webkit"
FONTS = ROOT / "assets" / "fonts"
ORIGIN = "http://scene.local/"
FPS = 30
W, H = 1080, 1920
FORBIDDEN = re.compile(r"setTimeout|setInterval|requestAnimationFrame|Date\.now|new\s+Date|performance\.now|Math\.random|"
                       r"\bfetch\s*\(|XMLHttpRequest|WebSocket|EventSource|import\s*\(|\bimport\s+|navigator\.|localStorage|"
                       r"sessionStorage|indexedDB|document\.cookie|window\.open|<iframe|<object|<embed|<link|<base|http[s]?://",
                       re.I)
SVG_NS = re.compile(r"http://www\.w3\.org/(?:2000/svg|1999/xlink|1999/xhtml)")  # namespaces, not requests
STATIC = {"house.css": KIT / "house.css", "house.js": KIT / "house.js", "types.js": KIT / "types.js",
          "PermanentMarker-Regular.ttf": KIT / "PermanentMarker-Regular.ttf",
          "Anton-Regular.ttf": FONTS / "Anton-Regular.ttf", "Poppins-ExtraBold.ttf": FONTS / "Poppins-ExtraBold.ttf"}
TYPES = {".css": "text/css", ".js": "text/javascript", ".ttf": "font/ttf", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
         ".png": "image/png", ".webp": "image/webp", ".html": "text/html"}
MAX_FRAME_MS = 1500  # one frame slower than this = a runaway scene


class SceneError(RuntimeError):
    pass


def log(msg: str) -> None:
    print(f"[web-scene] {msg}", flush=True)


def check_fragment(fragment: str) -> None:
    """Refuse anything that is not a pure, offline function of time (see module doc)."""
    if not fragment or not fragment.strip():
        raise SceneError("empty scene")
    if len(fragment) > 60000:
        raise SceneError("scene too long")
    hit = FORBIDDEN.search(SVG_NS.sub("", fragment))
    if hit:
        raise SceneError(f"scene uses a refused feature: {hit.group(0)!r}")


def page_html(fragment: str) -> str:
    return ("<!DOCTYPE html><html><head><meta charset='utf-8'><link rel='stylesheet' href='house.css'>"
            "<script src='house.js'></script><script src='types.js'></script></head><body><div id='viewport'><div id='stage'></div></div>\n"
            f"{fragment}\n</body></html>")


def available() -> bool:
    try:
        import playwright  # noqa: F401
        return True
    except Exception:
        return False


@dataclass
class SceneSpec:
    """Everything one scene page sees (window.SCENE) + its pictures on disk."""
    index: int
    duration: float
    words: List[dict]                       # [{w, s, e}] seconds from the scene start
    band: Dict[str, int]                    # caption band in px {top, bottom}
    eyes: str                               # Senpai's corner this scene
    pics: Dict[str, dict] = field(default_factory=dict)   # id -> {path, w, h, focus, about}

    def window_scene(self) -> dict:
        return {"duration": round(self.duration, 3), "words": self.words, "band": self.band, "eyes": self.eyes,
                "pics": {k: {"src": f"pics/{k}{Path(v['path']).suffix.lower() or '.jpg'}", "w": v.get("w"), "h": v.get("h"),
                             "focus": v.get("focus") or [0.5, 0.4], "about": v.get("about", "")} for k, v in self.pics.items()}}


class Recorder:
    """One headless browser for the whole Reel. Use as a context manager."""

    def __init__(self):
        self._pw = self._browser = None
        self.maps: Dict[float, str] = {}  # screen maps (House.map) from the last inspect, by time
        self.times: List[float] = []      # the moments the last inspect really looked at (at rest)

    def __enter__(self):
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        last = None
        for kw in ({"channel": "chrome"}, {}):  # the runner's Chrome if present, else Playwright's Chromium
            try:
                self._browser = self._pw.chromium.launch(**kw)
                break
            except Exception as exc:
                last = exc
        if self._browser is None:
            self._pw.stop()
            raise SceneError(f"no headless browser: {last}")
        return self

    def __exit__(self, *exc):
        try:
            if self._browser:
                self._browser.close()
        finally:
            if self._pw:
                self._pw.stop()

    def _open(self, fragment: str, spec: SceneSpec):
        check_fragment(fragment)
        files = dict(STATIC)
        for k, v in spec.pics.items():
            files[f"pics/{k}{Path(v['path']).suffix.lower() or '.jpg'}"] = Path(v["path"])
        html = page_html(fragment).encode("utf-8")
        ctx = self._browser.new_context(viewport={"width": W, "height": H}, device_scale_factor=1, service_workers="block",
                                        accept_downloads=False)
        errors: List[str] = []

        def route(r):
            url = r.request.url
            if not url.startswith(ORIGIN):
                return r.abort()
            name = url[len(ORIGIN):].split("?")[0]
            if name in ("", "index.html"):
                return r.fulfill(status=200, body=html, headers={"Content-Type": "text/html"})
            path = files.get(name)
            if path is None or not Path(path).is_file():
                return r.fulfill(status=404, body=b"")
            return r.fulfill(status=200, body=Path(path).read_bytes(),
                             headers={"Content-Type": TYPES.get(Path(path).suffix.lower(), "application/octet-stream")})

        ctx.route("**/*", route)
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "favicon" not in m.text else None)
        page.add_init_script("window.SCENE = " + json.dumps(spec.window_scene()) + ";")
        page.goto(ORIGIN + "index.html", wait_until="load", timeout=30000)
        page.evaluate("document.fonts.ready.then(() => true)")
        if errors:
            ctx.close()
            raise SceneError("page error: " + errors[0][:300])
        if not page.evaluate("typeof window.House === 'object' && typeof window.House.seek === 'function'"):
            ctx.close()
            raise SceneError("kit not loaded")
        return ctx, page, errors

    MOVING = "() => !!document.querySelector('#stage [data-moving=\"1\"]')"
    SEEK = "t => { window.House.seek(t); for (const a of document.getAnimations()) { a.pause(); a.currentTime = t * 1000; } return true; }"

    def stills(self, fragment: str, spec: SceneSpec, times: Sequence[float]) -> List[Image.Image]:
        return self.inspect(fragment, spec, times)[0]

    def inspect(self, fragment: str, spec: SceneSpec, times: Sequence[float]) -> Tuple[List[Image.Image], List[str]]:
        """Stills at the given times, plus the kit's own measurements (House.audit) as 't=..s: problem' notes."""
        import io

        ctx, page, errors = self._open(fragment, spec)
        self.maps, self.times = {}, []
        try:
            out, notes, seen = [], [], set()
            for t0 in times:
                # look at rest: when something is still typing, sliding or slamming in, step on (up to 0.75 s)
                t = float(t0)
                for _ in range(7):
                    page.evaluate(self.SEEK, t)
                    if errors or not page.evaluate(self.MOVING) or t + 0.12 > spec.duration - 0.05:
                        break
                    t += 0.12
                if errors:
                    raise SceneError("page error at %.2fs: %s" % (t, errors[0][:300]))
                out.append(Image.open(io.BytesIO(page.screenshot(type="jpeg", quality=90))).convert("RGB"))
                for problem in page.evaluate("t => window.House.audit(t)", float(t)) or []:
                    if problem not in seen:
                        seen.add(problem)
                        notes.append(f"t={t:.2f}s: {problem}")
                self.maps[round(float(t), 2)] = page.evaluate("t => window.House.map(t)", float(t))
                self.times.append(round(t, 2))
            return out, notes
        finally:
            ctx.close()

    def slots(self, spec: SceneSpec) -> Dict[str, dict]:
        """The named screen areas the kit offers for this scene's layout ({name: {x, y, w, h}}), so the agent
        places things by name instead of guessing pixels."""
        ctx, page, _ = self._open("<div></div>", spec)
        try:
            out = page.evaluate("() => window.House.slots()")
            return {k: {kk: int(round(v[kk])) for kk in ("x", "y", "w", "h") if kk in v} for k, v in (out or {}).items()}
        finally:
            ctx.close()

    def catalogue(self) -> List[dict]:
        """The kit's scene types (House.catalogue(): type, good_for, fields, example) for the Edit Director."""
        spec = SceneSpec(index=0, duration=5.0, words=[], band={"top": 848, "bottom": 1072}, eyes="bottom-left")
        ctx, page, _ = self._open("<div></div>", spec)
        try:
            return list(page.evaluate("() => window.House.catalogue()") or [])
        finally:
            ctx.close()

    def record(self, fragment: str, spec: SceneSpec, out_dir: Path, fps: int = FPS) -> List[Path]:
        """Every frame of the scene as JPEG files. Raises SceneError on any problem."""
        out_dir.mkdir(parents=True, exist_ok=True)
        ctx, page, errors = self._open(fragment, spec)
        frames: List[Path] = []
        try:
            n = max(1, int(round(spec.duration * fps)))
            t0 = time.time()
            for i in range(n):
                s = time.time()
                page.evaluate(self.SEEK, i / fps)
                if errors:
                    raise SceneError("page error at %.2fs: %s" % (i / fps, errors[0][:300]))
                path = out_dir / f"{i:05d}.jpg"
                path.write_bytes(page.screenshot(type="jpeg", quality=92))
                frames.append(path)
                if (time.time() - s) * 1000 > MAX_FRAME_MS:
                    raise SceneError("a frame took too long to draw")
            for k in sorted({0, n // 2, n - 1}):  # a black or empty scene is a failed scene
                with Image.open(frames[k]) as im:
                    if max(ImageStat.Stat(im.convert("L")).stddev) < 4:
                        raise SceneError(f"frame {k} is blank")
            log(f"scene {spec.index + 1}: {n} frames in {time.time() - t0:.1f}s")
            return frames
        finally:
            ctx.close()


class CompositeRenderer:
    """The Reel's final frames: agent-built scenes where they exist, the classic cinematic edit elsewhere; Senpai's
    eyes, the captions and the watermark over everything; the gobble after the last word. Anything else
    (shots, effects, the cover) is the classic renderer's (attribute access falls through to it)."""

    def __init__(self, base, narration, eyes, web: Dict[int, List[Path]], gobble: bool = True):
        from .senpai_eyes import GOBBLE_LEN

        self.base, self.narration, self.eyes, self.web = base, narration, eyes, web
        self.spoken = narration.duration
        self.duration = self.spoken + (GOBBLE_LEN if gobble and eyes is not None else 0.0)
        self.gobble_on = gobble and eyes is not None
        self._last: Optional[Image.Image] = None
        self.host = None  # the corner sticker is retired: Senpai lives in the eyes layer

    def __getattr__(self, name):
        return getattr(self.base, name)

    def _scene_of(self, t: float) -> int:
        for i, sc in enumerate(self.narration.scenes):
            if t < sc.end:
                return i
        return len(self.narration.scenes) - 1

    def clean(self, t: float) -> Image.Image:
        """The picture under the captions and Senpai (what the checkers judge)."""
        i = self._scene_of(t)
        frames = self.web.get(i)
        if frames:
            sc = self.narration.scenes[i]
            k = min(len(frames) - 1, max(0, int((t - sc.start) * FPS)))
            img = Image.open(frames[k]).convert("RGB")
            if self.base.style.get("watermark"):
                from .cinematic import font

                ImageDraw.Draw(img).text((W // 2, 1395), self.base.style["watermark"], font=font("Poppins-Bold.ttf", 26),
                                         fill=(255, 255, 255), anchor="mm", stroke_width=2, stroke_fill=(0, 0, 0))
            return img
        return self.base.frame(t, captions=False)

    def frame(self, t: float, captions: bool = True) -> Image.Image:
        if self.gobble_on and t >= self.spoken:
            if self._last is None:
                self._last = self.frame(max(0.0, self.spoken - 1.0 / FPS), captions=True)
            from .senpai_eyes import SenpaiEyes

            return SenpaiEyes.gobble(self._last, t - self.spoken)
        img = self.clean(t)
        if not captions:
            return img
        if self.eyes is not None:
            img = self.eyes.apply(img, t)
        style = self.base.style
        if style.get("caption_mode", "chunk") != "none":
            self.base.caption(img, t)
        last = self.narration.scenes[-1]
        handle = getattr(self.base, "handle", "")
        if style.get("outro_cta") and handle and t >= last.start + 0.4:
            from .cinematic import pill

            pill(ImageDraw.Draw(img), W // 2, int(H * style["caption_y"]) + 190, f"FOLLOW {handle}",
                 self.base.theme.accent2, (255, 255, 255), size=32)
        return img
