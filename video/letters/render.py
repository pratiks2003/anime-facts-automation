"""Record an Unsent letter Reel: the page in video/letters (forms + Kon's ending) frame by frame, then the sound.

    render_letter(letter, pictures, voice, out_dir, music=None) -> dict (video, voice_cut, cover, duration, checks...)

letter   : the agents' letter (see video/letters/spec.py): form, layout, title, to, signature, lines...
pictures : [{"path": local file, "focus": [x, y], "w": px, "h": px}] in the order line["pic"] refers to
voice    : VoiceTrack (video/letters/voice.py): the narration wav and every word's time on the Reel clock
music    : a local music file for the YouTube / Facebook cut (Instagram gets its licensed song at publish time)

Nothing here decides anything about the story: the agents wrote it, this only executes and checks.
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import List, Optional, Sequence

import numpy as np

KIT = Path(__file__).resolve().parent
ROOT = KIT.parent.parent
FONTS = ROOT / "assets" / "fonts"
SFX_DIR = ROOT / "output" / "audio_library"
FPS = 30
SR = 48000
BRAND = "UNSENT"
TAGLINE = "letters anime characters never sent"
SEAL_CHAR = "秘"
MIN_SECONDS, MAX_SECONDS = 20.0, 55.0   # owner, 12 Dec: aim 30-45 s (spec.MAX_WORDS); these are the hard edges


class LetterRenderError(RuntimeError):
    """The page could not build or a check failed: nothing is published from a Reel that raises this."""


def _run(cmd: List[str], **kw) -> subprocess.CompletedProcess:
    res = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if res.returncode != 0:
        raise LetterRenderError(f"{cmd[0]} failed: {res.stderr[-1500:]}")
    return res


# ----------------------------------------------------------------------------------------------------- timing
def plan_timing(letter: dict, voice) -> dict:
    """When the signature is written and when Kon takes the letter, from the voice's real word times.

    The letter is finished AND signed before Kon takes it (owner, 12 Dec: it was taken half-written), and the viewer
    gets about a second with the whole signed letter."""
    last = max(w["e"] for line in voice.lines for w in line)
    sig = str(letter.get("signature") or "")
    sign_len = min(1.1, max(.6, .06 * len(sig))) if sig else .7
    sign_at = [round(last + .2, 3), round(last + .2 + sign_len, 3)]
    spoken_end = max([last] + [w["e"] for w in getattr(voice, "closing", None) or []])
    # the narrator's closing is spoken while the letter is signed and Kon comes for it; Kon leaves after it ends
    take = round(max(sign_at[1] + 1.0, last + 1.9, spoken_end + .5), 3)
    return {"sign_at": sign_at, "take": take, "voice_end": spoken_end}


def _today() -> str:
    from datetime import date

    d = date.today()
    return f"{d.strftime('%b')} {d.day}"


def page_config(letter: dict, pictures: List[dict], voice, timing: dict, seed: int) -> dict:
    lines = []
    for line, words in zip(letter["lines"], voice.lines):
        lines.append({"text": line["text"], "pic": int(line.get("pic") or 0), "kind": line.get("kind") or "",
                      "cuts": [{"pic": int(c["pic"]), "at": int(c["at"])} for c in line.get("cuts") or []],
                      "words": [{"w": w["w"], "s": round(w["s"], 3), "e": round(w["e"], 3)} for w in words]})
    return {
        "form": letter["form"], "layout": int(letter.get("layout") or 0), "seed": int(seed),
        "title": letter.get("title") or "", "to": letter.get("to") or "", "signature": letter.get("signature") or "",
        "anime": letter.get("anime") or "",
        "episode": f"Episode {letter['episode_no']}" if letter.get("episode_no") else "",
        "hook": [Path(f).resolve().as_uri() for f in letter.get("hook_frames") or []],
        "ema_kanji": letter.get("ema_kanji") or "願", "date": letter.get("date") or _today(), "seal_char": SEAL_CHAR, "brand": BRAND, "tagline": TAGLINE,
        "avatar": letter.get("avatar_pic"), "kon": letter.get("kon") or "",
        "pics": [{"src": Path(p["path"]).resolve().as_uri(), "focus": p.get("focus") or [.5, .4],
                  "w": p.get("w") or (p.get("size") or [0, 0])[0], "h": p.get("h") or (p.get("size") or [0, 0])[1]}
                 for p in pictures],
        "lines": lines, "sign_at": timing["sign_at"], "take": timing["take"], "voice_end": timing["voice_end"],
        # while the narrator's opening plays, the letter is taken out of its container (reveal.js); none without one
        "reveal": round(lines[0]["words"][0]["s"], 3) if getattr(voice, "opening", None) and lines and lines[0]["words"] else 0,
    }


def write_page(config: dict, work: Path) -> Path:
    html = (KIT / "page.html").read_text(encoding="utf-8")
    html = html.replace("__FONTS__", FONTS.resolve().as_uri()).replace("__KIT__", KIT.as_uri())
    html = html.replace("__CONFIG__", json.dumps(config, ensure_ascii=False).replace("</", "<\\/"))
    page = work / "letter.html"
    page.write_text(html, encoding="utf-8")
    return page


def check_times(config: dict) -> List[float]:
    """Moments the page audits itself: the middle and end of every line, the signature, just before the take."""
    times = []
    for line in config["lines"]:
        s, e = line["words"][0]["s"], line["words"][-1]["e"]
        times += [(s + e) / 2, e + .05]
    times += [config["sign_at"][1] + .1, config["take"] - .05]
    return sorted(set(round(t, 3) for t in times))


def frame_times(config: dict, fps: int = FPS) -> List[float]:
    """Every frame the final Reel can encode, not only a few representative moments."""
    total = float(config["take"])
    n = int(np.ceil(total * fps))
    return [round(i / fps, 6) for i in range(n)]


# ----------------------------------------------------------------------------------------------------- recording
def browser_channel() -> Optional[str]:
    """Locally the installed Chrome; on GitHub Actions Playwright's own Chromium (reel.yml installs it)."""
    return os.environ.get("LETTER_BROWSER") or (None if os.environ.get("GITHUB_ACTIONS") else "chrome")


SOFT_UPSCALE = 1.6   # a picture enlarged more than this on the 1080x1920 video looks soft


def fit_layout(config: dict, work: Path, avoid: Sequence[str] = ()) -> int:
    """The layout of this form that shows the pictures sharpest, starting with the one the writer chose.

    Each candidate page is only built and measured (no recording): about half a second each. `avoid`: frames
    ("form/layout") the last Reels used, so two Reels in a row never share one."""
    from playwright.sync_api import sync_playwright

    form, chosen = config["form"], int(config.get("layout") or 0)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=browser_channel(), args=["--disable-web-security", "--allow-file-access-from-files"])
        try:
            pg = browser.new_page(viewport={"width": 540, "height": 960})
            scores = {}
            count = None
            order = [chosen]
            i = 0
            while i < len(order):
                lay = order[i]
                i += 1
                page = write_page(dict(config, layout=lay), work)
                pg.goto(page.as_uri())
                if not pg.evaluate("window.ready"):
                    continue
                if count is None:
                    count = int(pg.evaluate(f"LAYOUTS[{json.dumps(form)}] || 1"))
                    order += [k for k in range(count) if k != chosen]
                if f"{form}/{lay}" in avoid and count > 1:
                    continue
                # a layout that fails the page's own checks is skipped here, not found after recording (Actions,
                # 12 Dec: a Reel lost to a signature under the side buttons)
                issues = [x for t in check_times(dict(config, layout=lay)) for x in pg.evaluate(f"window.audit({t})")]
                if issues:
                    print(f"[letters] layout {form}/{lay} fails its checks ({issues[0][:120]}); trying another",
                          file=sys.stderr, flush=True)
                    continue
                scores[lay] = float(pg.evaluate("window.pictureUpscale()"))
                if lay == chosen and scores[lay] <= SOFT_UPSCALE:
                    break
        finally:
            browser.close()
    if not scores:
        return chosen
    sharp = [k for k in order if k in scores and scores[k] <= SOFT_UPSCALE]
    best = sharp[0] if sharp else min(scores, key=scores.get)
    if best != chosen:
        print(f"[letters] layout {form}/{chosen} -> {form}/{best} (picture enlargement "
              f"{scores.get(chosen, 0):.2f} -> {scores[best]:.2f})", file=sys.stderr, flush=True)
    return best


def record(page: Path, video_out: Path, cover_out: Path, config: dict, fps: int = FPS) -> dict:
    from playwright.sync_api import sync_playwright

    errors: List[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=browser_channel(), args=["--disable-web-security", "--allow-file-access-from-files"])
        try:
            pg = browser.new_page(viewport={"width": 540, "height": 960}, device_scale_factor=2)
            pg.on("pageerror", lambda e: errors.append(str(e)[:300]))
            pg.goto(page.as_uri())
            ok = pg.evaluate("window.ready")
            build = pg.evaluate("window.BUILD_ERRORS")
            if not ok or build or errors:
                raise LetterRenderError("the letter page did not build: " + "; ".join((build or []) + errors)[:1200])
            issues = []
            for t in check_times(config):
                issues += [f"{t:.2f}s: {x}" for x in pg.evaluate(f"window.audit({t})")]
            if issues:
                raise LetterRenderError("the letter failed its own checks: " + "; ".join(dict.fromkeys(issues))[:1500])
            info = pg.evaluate("window.layoutInfo()")
            total = float(pg.evaluate("window.TOTAL"))
            take = float(config["take"])
            # the cover: the title screen's picture with the title big (owner, 13 Dec: the signed letter read as no
            # cover); the signed letter only when there is no picture
            if not pg.evaluate("window.drawPoster && window.drawPoster()"):
                pg.evaluate(f"window.draw({config['sign_at'][1] + .2}, {{noKon: true}})")
            cover_out.write_bytes(pg.screenshot(type="jpeg", quality=92))
            n = int(round(total * fps))
            k_frame = int(np.ceil(take * fps))
            enc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(fps), "-c:v", "mjpeg",
                                    "-i", "-", "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
                                    "-r", str(fps), "-movflags", "+faststart", str(video_out)], stdin=subprocess.PIPE)
            stats = []
            try:
                for i in range(n):
                    t = i / fps
                    if i == k_frame:   # Kon takes the Reel itself: its last frame, without him, becomes the paper he folds
                        pg.evaluate(f"window.draw({take}, {{noKon: true}})")
                        snap = base64.b64encode(pg.screenshot(type="jpeg", quality=90)).decode()
                        pg.evaluate(f"window.setSnapshot('data:image/jpeg;base64,{snap}')")
                    pg.evaluate(f"window.draw({t})")
                    frame_issues = pg.evaluate(f"window.audit({t})")
                    if frame_issues:
                        raise LetterRenderError(
                            f"the letter failed its own checks at {t:.2f}s: "
                            + "; ".join(dict.fromkeys(frame_issues))[:1500]
                        )
                    shot = pg.screenshot(type="jpeg", quality=90)
                    enc.stdin.write(shot)
                    if i % fps == 0 or i == n - 1:
                        stats.append((t, frame_stats(shot)))
            finally:
                enc.stdin.close()
                enc.wait(timeout=600)
            if enc.returncode != 0:
                raise LetterRenderError("the video encoder failed")
            if errors:
                raise LetterRenderError("page errors while recording: " + "; ".join(errors)[:800])
        finally:
            browser.close()
    blank = [round(t, 1) for t, (mean, std) in stats if t < take and std < 6]
    if blank:
        raise LetterRenderError(f"blank frames in the letter at {blank[:5]} s")
    return {"frames": n, "duration": n / fps, "take": take, "layout": info}


def frame_stats(jpeg: bytes) -> tuple:
    """(mean, spread) of a frame's brightness: a flat frame is a broken one."""
    import io

    from PIL import Image

    im = Image.open(io.BytesIO(jpeg)).convert("L").resize((54, 96))
    a = np.asarray(im, dtype=np.float32)
    return float(a.mean()), float(a.std())


# ----------------------------------------------------------------------------------------------------- sound
def _decode(path: Path) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "1", "-ar", str(SR), "-"],
                         check=True, capture_output=True, timeout=120).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def sfx_file(kind: str) -> Optional[Path]:
    found = sorted(SFX_DIR.glob(f"sfx_{kind}_*.mp3"))
    return found[0] if found else None


TYPED = ("phone", "system", "notes", "chat", "search")   # soft key taps
SILENT = ("voicemail", "cassette")                       # a recording: no pen, no keys
STAMPED = ("typewriter", "wanted", "postcard")           # a stamp hits the page after the signature


def _click(rnd, dur: float, bright: int = 1) -> np.ndarray:
    n = max(8, int(dur * SR))
    c = rnd.normal(0, 1, n).astype(np.float32) * np.exp(-np.linspace(0, 9, n)).astype(np.float32)
    if bright > 1:   # darker, heavier: a typebar, not a phone key
        c = np.convolve(c, np.ones(bright) / bright, mode="same").astype(np.float32)
    return c


def _bed(rnd, n: int, smooth: int) -> np.ndarray:
    """Quiet filtered noise: rain, surf, tape hiss."""
    noise = rnd.normal(0, 1, n).astype(np.float32)
    return np.convolve(noise, np.ones(smooth) / smooth, mode="same").astype(np.float32)


def _add(out: np.ndarray, at: float, clip: np.ndarray, vol: float) -> None:
    a = int(at * SR)
    if a >= len(out):
        return
    clip = clip[: len(out) - a]
    out[a:a + len(clip)] += vol * clip


def foley(config: dict, total: float, seed: int) -> np.ndarray:
    """The form's own sound, made here (no files), quiet under the voice: pen on paper, key taps, a typewriter, rain on
    the window, the sea on the sand, tape hiss, wind chimes under the tanabata bamboo."""
    rnd = np.random.default_rng(seed)
    n = int(total * SR) + SR
    out = np.zeros(n, dtype=np.float32)
    form = config["form"]
    sa = config["sign_at"][0]
    for line in config["lines"]:
        for w in line["words"]:
            s, e = w["s"], max(w["s"] + .06, w["e"])
            if form in TYPED or form == "typewriter":   # one tap per letter
                k_n = max(1, len(w["w"]))
                for k in range(k_n):
                    if form == "typewriter":
                        _add(out, s + (e - s) * k / k_n, _click(rnd, .03, 5), .16)
                    else:
                        _add(out, s + (e - s) * k / k_n, _click(rnd, .012), .05)
            elif form not in SILENT:   # a pen stroke: filtered noise shaped by the word's length
                a, b = int(s * SR), int(e * SR)
                noise = np.convolve(rnd.normal(0, 1, b - a).astype(np.float32), np.ones(6) / 6, mode="same")
                env = .5 + .5 * np.sin(np.linspace(0, np.pi * max(1, len(w["w"]) // 2), b - a)) ** 2
                out[a:b] += (.008 if form in ("scroll", "tanabata") else .012) * noise * env
        if form == "typewriter" and line["words"]:   # the bell near the end of the line, then the carriage return
            end = line["words"][-1]["e"]
            tt = np.linspace(0, .6, int(.6 * SR), dtype=np.float32)
            _add(out, end + .05, np.sin(2 * np.pi * 2350 * tt) * np.exp(-tt * 9), .05)
            _add(out, end + .25, _bed(rnd, int(.22 * SR), 3) * np.linspace(1, .2, int(.22 * SR), dtype=np.float32), .05)
    tt = np.arange(n, dtype=np.float32) / SR
    if form == "window":    # rain: a soft bed with a few drops
        out += .006 * _bed(rnd, n, 12)
        for at in rnd.uniform(0, total, int(total * 3)):
            _add(out, float(at), _click(rnd, .01, 2), .03)
    elif form == "sand":    # the sea breathing, and the one wave that comes close after the signature
        swell = .5 + .5 * np.sin(2 * np.pi * tt / 4.8) ** 2
        swell += 1.4 * np.exp(-((tt - (sa + 1.2)) ** 2) / .5)
        out += .010 * _bed(rnd, n, 40) * swell.astype(np.float32)
    elif form == "cassette":    # tape hiss while it records, a click at the start and at the stop
        start = config["lines"][0]["words"][0]["s"] - .3 if config["lines"] else 0
        hiss = .0035 * _bed(rnd, n, 2)
        hiss[: int(max(0, start) * SR)] = 0
        hiss[int(sa * SR):] = 0
        out += hiss
        for at in (max(0, start - .05), sa):
            _add(out, at, _click(rnd, .04, 3), .1)
    elif form == "tanabata":    # wind chimes (furin) now and then
        for at in np.arange(.4, total - 1, 3.3) + rnd.uniform(0, .8, len(np.arange(.4, total - 1, 3.3))):
            d = np.linspace(0, 1.6, int(1.6 * SR), dtype=np.float32)
            f = float(rnd.choice([1760, 2093, 2349]))
            _add(out, float(at), (np.sin(2 * np.pi * f * d) + .4 * np.sin(2 * np.pi * f * 2.76 * d)) * np.exp(-d * 3.2), .018)
    return out


REVEAL_KIND = {"letter": "envelope", "postcard": "envelope", "diary": "book", "book": "book", "bottle": "bottle",
               "scroll": "tube", "tanabata": "tube", "ema": "hang", "system": "holo", "window": "glow", "sand": "glow",
               **{f: "folded" for f in ("classnote", "sticky", "wanted", "plane", "crane", "typewriter")},
               **{f: "device" for f in ("phone", "chat", "search", "notes", "voicemail", "cassette")}}


def reveal_sounds(form: str, R: float) -> List[tuple]:
    """The container opening under the narrator (same phases as reveal.js: enter, open, out, zoom)."""
    enter, zoom = min(.9, R * .2), min(.9, R * .22)
    opens, outs = enter, enter + (R - zoom - enter) * .45
    kind = REVEAL_KIND.get(form, "envelope")
    ev = {"envelope": [("whoosh", opens, .22), ("whoosh", outs, .3)],
          "bottle": [("impact", opens + .12, .3), ("whoosh", outs, .25)],
          "tube": [("drop", opens, .28), ("whoosh", outs, .25)],
          "device": [("ding", opens + .2, .3), ("whoosh", outs, .2)], "holo": [("glitch", opens, .35), ("ding", outs, .3)],
          "book": [("whoosh", opens, .3)], "folded": [("whoosh", opens, .2), ("whoosh", outs, .22)],
          "hang": [("drop", .1, .28)], "glow": [("sparkle", opens, .3)]}[kind]
    return ev + [("whoosh", R - zoom, .28)]


def sound_events(config: dict, form_intro: float) -> List[tuple]:
    """(sfx kind, second, volume): the reveal (or the form's opening), its ending, and Kon's ending (take, stamp, bag)."""
    take, form = config["take"], config["form"]
    sa, sb = config["sign_at"]
    k0 = take - 2.0   # Kon's clock starts here (kon.js)
    ev = [("whoosh", k0 + 2.0, .45), ("impact", k0 + 2.97, .8), ("sparkle", k0 + 3.05, .35), ("drop", k0 + 3.62, .45),
          ("whoosh", k0 + 3.95, .3)]
    opening = {"bottle": [("drop", .15, .5)], "system": [("glitch", .02, .5)], "ema": [("drop", .3, .4)],
               "plane": [("whoosh", .05, .4)], "crane": [("sparkle", .35, .3)], "postcard": [("whoosh", .1, .25)],
               "book": [("whoosh", .1, .22)], "classnote": [("whoosh", .0, .22)], "diary": [("whoosh", .05, .2)],
               "wanted": [("impact", .02, .35)], "tanabata": [("drop", .3, .25)]}.get(form, [])
    if config.get("reveal"):   # the form's own opening plays hidden under the reveal: the reveal's sounds instead
        opening = reveal_sounds(form, float(config["reveal"]))
    if form == "sticky":   # each note slapped on
        opening = [("drop", max(0, line["words"][0]["s"] - .3), .25) for line in config["lines"] if line["words"]]
    if form == "system":
        ev += [("ding", line["words"][0]["s"], .5) for line in config["lines"] if line.get("kind") == "system"]
        ev += [("glitch", sa, .5)]
    if form in ("voicemail", "search"):   # the "are you sure?" box
        ev += [("ding", sa, .3)]
    if form == "chat":                    # not delivered
        ev += [("glitch", sa, .2)]
    if form in STAMPED:
        ev += [("impact", sb + .05, .45)]
    return opening + ev


def mix(voice_wav: Path, config: dict, total: float, out_full: Path, out_voice: Path, music: Optional[Path], seed: int,
        form_intro: float) -> None:
    """Two tracks: full (voice + foley + effects + music) for YouTube and Facebook, and voice + foley + effects for
    Instagram, which lays its licensed song under it at publish time."""
    n = int(total * SR)
    voice = _decode(voice_wav)[:n]
    bed = np.zeros(n, dtype=np.float32)
    bed[:len(voice)] += voice
    fol = foley(config, total, seed)[:n]
    bed += fol
    for kind, at, vol in sound_events(config, form_intro):
        f = sfx_file(kind)
        if not f or at >= total:
            continue
        clip = _decode(f) * vol
        a = int(at * SR)
        clip = clip[: max(0, n - a)]
        bed[a:a + len(clip)] += clip
    with tempfile.TemporaryDirectory() as tmp:
        dry = Path(tmp) / "dry.wav"
        _write_wav(dry, bed)
        loudnorm(dry, out_voice)
        if music:
            v_end = config.get("voice_end") or config["sign_at"][0]   # the music rises once the narrator is done
            # under the voice the music sits low and ducks; once the letter is said, it carries the ending
            vol = f"if(lt(t,{v_end:.2f}),0.24,0.24+0.22*min(1,(t-{v_end:.2f})/1.5))"
            graph = (f"[1:a]aresample={SR},atrim=0:{total:.3f},volume='{vol}':eval=frame,"
                     f"afade=t=in:d=0.6,afade=t=out:st={max(0, total - 1.6):.3f}:d=1.6[m];"
                     f"[0:a]asplit=2[v1][v2];[m][v2]sidechaincompress=threshold=0.03:ratio=5:attack=20:release=650[md];"
                     f"[v1][md]amix=inputs=2:normalize=0,apad,atrim=0:{total:.3f}[out]")
            pre = Path(tmp) / "pre.wav"
            _run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(dry), "-stream_loop", "-1", "-i", str(music),
                  "-filter_complex", graph, "-map", "[out]", "-ac", "1", "-ar", str(SR), str(pre)])
            loudnorm(pre, out_full)
        else:
            loudnorm(dry, out_full)


def _write_wav(path: Path, audio: np.ndarray) -> None:
    import soundfile as sf

    peak = float(np.max(np.abs(audio))) if len(audio) else 0
    if peak > .98:
        audio = audio * (.98 / peak)
    sf.write(str(path), audio.astype(np.float32), SR)


def loudnorm(src: Path, dst: Path, target: str = "I=-14:TP=-1.5:LRA=11") -> None:
    res = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(src), "-af", f"loudnorm={target}:print_format=json",
                          "-f", "null", "-"], capture_output=True, text=True)
    blob = res.stderr[res.stderr.rfind("{"): res.stderr.rfind("}") + 1]
    try:
        m = json.loads(blob)
        measured = (f"measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}:"
                    f"measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true")
        af = f"loudnorm={target}:{measured}"
    except Exception:
        af = f"loudnorm={target}"
    _run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-af", af + f",aresample={SR}", "-ar", str(SR), "-ac", "2", str(dst)])


def mux(video: Path, audio: Path, out: Path) -> None:
    _run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-i", str(audio), "-map", "0:v", "-map", "1:a", "-c:v", "copy",
          "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out)])


# ----------------------------------------------------------------------------------------------------- entry
def render_letter(letter: dict, pictures: List[dict], voice, out_dir: Path, music: Optional[Path] = None,
                  seed: int = 1, avoid: Sequence[str] = ()) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    timing = plan_timing(letter, voice)
    config = page_config(letter, pictures, voice, timing, seed)
    config["layout"] = fit_layout(config, out_dir, avoid)
    page = write_page(config, out_dir)
    silent, cover = out_dir / "silent.mp4", out_dir / "cover.jpg"
    rec = record(page, silent, cover, config)
    total = rec["duration"]
    if not MIN_SECONDS <= total <= MAX_SECONDS:
        raise LetterRenderError(f"the Reel is {total:.1f} s long; letters run {MIN_SECONDS:.0f}-{MAX_SECONDS:.0f} s")
    full_a, voice_a = out_dir / "mix_full.wav", out_dir / "mix_voice.wav"
    mix(voice.wav, config, total, full_a, voice_a, music, seed, form_intro=0)
    video, voice_cut = out_dir / "reel.mp4", out_dir / "reel_voice.mp4"
    mux(silent, full_a, video)
    mux(silent, voice_a, voice_cut)
    silent.unlink(missing_ok=True)
    return {"video": str(video), "voice_cut": str(voice_cut), "cover": str(cover), "duration": round(total, 2),
            "take": rec["take"], "sign_at": timing["sign_at"], "layout": rec["layout"], "config": config,
            "frame": f"{config['form']}/{config['layout']}",
            "thumb_offset_ms": int((timing["sign_at"][1] + .2) * 1000)}
