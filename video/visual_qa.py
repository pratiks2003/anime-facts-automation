"""Visual QA agent: watches the Reel before it is published, like a human editor would.

For every shot it looks at a frame together with the sentence being narrated at that moment
(Gemini vision, free tier) and judges: who/what is on screen, does it match the sentence, is it
the right show, any foreign watermark/caption, low quality or unsafe content. Shots that fail are
banned and re-picked by the shot resolver; the Reel is checked again (bounded rounds). Whatever it
still cannot fix is reported to the QA gate (pipeline.run_reel.qa_review).

Needs GEMINI_API_KEY (Google AI Studio, free). Without it the agent is skipped.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
import os
import re
import sys
import time
import urllib.error
import urllib.request
from io import BytesIO
from typing import List, Optional

from . import neuron_meter

# Tried in order; a model that answers 429 (its free quota is used up) or 404 is skipped for the rest of the run.
# Free-tier quotas reset at midnight Pacific and apply per project (ai.google.dev/gemini-api/docs/rate-limits, checked
# 10 Dec 2026). On 10 Dec gemini-3.7-flash answered 429 while 3.6-flash, 3.5-flash and 3.1-flash-lite answered, so the
# longer list keeps the checker alive after the first models run dry. (GitHub Models, the other free option, was retired
# on 30 Jul 2026: docs.github.com/en/github-models.)
MODELS = ["gemini-3.8-flash", "gemini-flash-latest", "gemini-3.5-flash-lite", "gemini-flash-lite-latest",
          "gemini-3.6-flash", "gemini-3.5-flash", "gemini-3.1-flash-lite"]
API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
SECRET_RE = re.compile(r"(EAA[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})")

PROMPT = """You are the supervising editor of "Senpai Secrets" - hired from the biggest anime edit pages on Instagram, with an
eye that knows in one frame whether a Reel looks premium or cheap, and whether every shot matches the words. You judge for
yourself; the points below are what you always check, not the limit of what you may notice.
The Reel is about: {anime}. Below are its shots in order. For each shot you get the sentence the narrator is
saying while it is on screen, then the frame.
Most frames are real show pictures redrawn in our house art style (cel colour, ink lines, an indigo/sakura tint); a
few may be drawn, only where no real picture covered the shot. So a frame being drawn is never itself the fault, and
neither is the house style. Judge it exactly as you judge any other: right character, right show, good enough to post. If it is soft, mangled, off-model
or wrong, say so plainly - that IS the fault, and it is worth saying. The style is not a fault, but what it does to a picture can be:
a face washed out to flat white, visible colour bands, or jagged stair-step outlines make the shot cheap ("lowres").

Judge every shot like a strict human editor:
- on_screen: who/what is shown. Name anime characters when you recognise them.
- matches: does the picture fit the sentence? If the sentence names or is clearly about a character, place or object
  (e.g. "the Elbaf mural"), that exact thing must be visible. Set matches=false (severity "minor") for shots that are
  merely generic when the sentence describes something specific, and say in "better" exactly what to show
  (a short description of the shot, e.g. "Elbaf mural horned figure").
- Right characters in the wrong period do not match: if the sentence is about a particular arc, event or age, the
  same characters older, in a sequel or a later arc (adults, their children, a wedding) is matches=false, minor.
- The FIRST shot carries the hook and the LAST carries the payoff: if either is filler or the wrong period, the edit
  is at most 6, however good the middle is.
- Also fail a shot for: a different anime than {anime}; another creator's watermark or burned-in captions/subtitles;
  text-only / logo / title cards; rough sketches, storyboards or unfinished line art; merchandise, video-game or ad
  content; real-world photos; very low quality; nudity or gore.

Then judge the WHOLE Reel as the channel's final quality checker: would a top anime edit page post this?
Be strict about how it LOOKS, not only whether shots match: small pictures floating on a blurred background, book /
volume covers with big title text, the same artwork REPEATED, and shots that feel like filler all make it
look cheap. One consistent art style across the Reel is not cheap - it is this channel's look, chosen on purpose;
judge whether the frames are good and varied in what they SHOW, not whether they came from the same hand. If more than a quarter of the shots are small framed pictures or text-heavy covers, edit_score is at most 6.
edit_score 1-10 (relevance of every shot to the words, variety, polish, no repeated/boring shots, looks like a real
anime edit). up_to_mark = edit_score >= 7.
Big on-screen words in the middle are OUR captions - ignore them.

For every shot also set "cheap": "cover" (book / volume / magazine cover or poster with big title text), "framed" (small
picture floating on a blurred background), "filler" (generic picture that says nothing about the sentence), "repeat" (same
artwork as an earlier shot), "lowres" (soft, washed out, banded or jagged) or null. Cheap shots are swapped automatically, so tag every one you see.

Return ONLY JSON: {{"shots": [{{"shot": n, "on_screen": str, "matches": bool, "severity": "major"|"minor"|null,
"problem": str|null, "better": "what should be shown instead"|null, "cheap": "cover"|"framed"|"filler"|"repeat"|"lowres"|null}}],
"summary": "one sentence",
"edit_score": 1-10, "up_to_mark": bool, "edit_notes": ["what would make this a better edit"]}}
major = wrong character / wrong show / unsafe / watermark; minor = weak but acceptable."""

DIRECTION = """
The Showrunner (our head of content) directed this edit. Also judge how well the Reel follows that direction:
{direction}
Effects that hit at a scene's start (impact_text, freeze, flash, glitch, shake, zoom_punch) are shown in the extra
"effect check" frames after the shots; versus, letterbox, rank_badge, bw / red_tint / blue_tint last the whole scene.
The narration is the final word on what this Reel is about. The direction was written before the facts were checked;
a beat it asks for that the narration never mentions (a moment, an object, a character) was dropped on purpose because
no verified fact supports it. Do not ask the pictures to show it, and do not lower direction_score or edit_score for
its absence - judge the direction only for what the narration actually says. Picturing a dropped beat would show the
viewer something the voice never explains (10 Dec: the crow was missing from a Reel whose script never names it).
Add to the JSON: "direction_score": 1-10 (did the pictures, tone and effects deliver the brief?),
"direction_notes": ["what is missing or wrong versus the direction, concretely"]."""


def log(msg: str) -> None:
    print(f"[visual-qa] {msg}", file=sys.stderr, flush=True)


class Gemini:
    total_calls = 0      # every Gemini request this run, across all instances (shown in the render report)
    down = False         # set when a call found every model busy: later calls make one quick pass, no long waits

    def __init__(self, key, opener=urllib.request.urlopen):
        # One key or several. Free-tier limits apply per Google Cloud PROJECT (aistudio.google.com/docs/rate-limits,
        # checked 10 Dec 2026), and the three keys come from three accounts, so each is its own allowance. The voice
        # already used all three; vision used only the first until 10 Dec.
        self.keys = [k for k in ([key] if isinstance(key, str) else list(key)) if k]
        self.key = self.keys[0] if self.keys else ""
        self.opener = opener
        self.calls = 0
        self.exhausted: set = set()  # (key index, model) pairs that answered 429 / 404: skipped for this run

    def ping(self) -> bool:
        """Can the checker answer right now? One tiny request (used before re-rendering a Reel just to re-check it)."""
        return self.json([{"text": 'Reply with exactly {"ok": true}'}], rounds=1) is not None

    @classmethod
    def from_env(cls) -> Optional["Gemini"]:
        keys = [os.environ.get(name, "").strip() for name in ("GEMINI_API_KEY", "GEMINI_API_KEY_2", "GEMINI_API_KEY_3")]
        keys = [k for k in dict.fromkeys(keys) if k]
        return cls(keys) if keys else None

    def json(self, parts: list, temperature: float = 0.2, rounds: int = 6) -> Optional[dict]:
        """Ask with model fallback + backoff (free tier is often busy). None if every model is unavailable."""
        safe = [{"text": SECRET_RE.sub("[redacted]", p["text"])} if "text" in p else p for p in parts]
        body = json.dumps({"contents": [{"parts": safe}],
                           "generationConfig": {"response_mime_type": "application/json", "temperature": temperature}}).encode()
        if Gemini.down:
            rounds = 1  # earlier this run every model was busy: one quick pass instead of minutes of back-off
        tries = [(k, model) for model in MODELS for k in range(len(self.keys))]  # best model on every key first
        for attempt in range(rounds):
            for k, model in [t for t in tries if t not in self.exhausted]:
                req = urllib.request.Request(API.format(model=model), data=body,
                                             headers={"Content-Type": "application/json", "x-goog-api-key": self.keys[k]})
                try:
                    self.calls += 1
                    Gemini.total_calls += 1
                    with self.opener(req, timeout=120) as resp:
                        out = json.loads(resp.read().decode())
                    text = out["candidates"][0]["content"]["parts"][-1]["text"]
                    Gemini.down = False
                    return json.loads(text[text.find("{"): text.rfind("}") + 1])
                except urllib.error.HTTPError as exc:
                    if exc.code in (429, 404):
                        self.exhausted.add((k, model))  # quota / retired on this key: don't hammer it again this run
                        continue
                    if exc.code not in (500, 503):
                        log(f"{model}: HTTP {exc.code}")
                        return None
                except (KeyError, ValueError, urllib.error.URLError, TimeoutError):
                    continue
            if len(self.exhausted) >= len(tries):
                break
            time.sleep(15 * (attempt + 1))
        log("all Gemini models busy or unavailable; skipping visual QA")
        Gemini.down = True
        return None


def jpeg_part(img, width: int = 384) -> dict:
    im = img.convert("RGB")
    im = im.resize((width, int(im.height * width / im.width)))
    buf = BytesIO()
    im.save(buf, "JPEG", quality=80)
    return {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(buf.getvalue()).decode()}}


def sentence_at(narration, start: float, end: float) -> str:
    """Words spoken while the shot is on screen (plus a little context)."""
    words = [w.text for sc in narration.scenes for w in sc.words if w.end >= start - 0.6 and w.start <= end + 0.3]
    return " ".join(words)[:300]


def review(renderer, narration, script: dict, gemini: Gemini, shot_sources: List[Optional[str]]) -> Optional[dict]:
    """{"bad": [shot indices], "issues": [str], "summary": str} or None when the agent is unavailable."""
    shots = renderer.shots
    direction = script.get("direction") or {}
    prompt = PROMPT.format(anime=script["anime"])
    if direction:
        prompt += DIRECTION.format(direction=json.dumps(direction, ensure_ascii=False)[:1500])
    parts = [{"text": prompt}]
    for i, shot in enumerate(shots):
        mid = (shot.start + shot.end) / 2
        parts.append({"text": f"Shot {i + 1} ({'video clip' if shot.clip else 'still'}) - narration: "
                              f"\"{sentence_at(narration, shot.start, shot.end)}\""})
        parts.append(jpeg_part(renderer.frame(mid, captions=False)))
    if direction:  # one frame just after each scene start that has a timed effect
        timed = {"impact_text", "freeze", "flash", "glitch", "shake", "zoom_punch"}
        for k, (sc, spec) in enumerate(zip(narration.scenes, script.get("scenes") or [])):
            names = sorted(timed & {str(f.get("fx") if isinstance(f, dict) else f) for f in spec.get("fx") or []})
            if names:
                parts.append({"text": f"Effect check - scene {k + 1} ({sc.role}) at its start: {', '.join(names)}"})
                parts.append(jpeg_part(renderer.frame(sc.start + 0.12, captions=False)))
    result = gemini.json(parts)
    if not result:
        return None
    bad, issues, weak, cheap = [], [], [], []
    for row in result.get("shots") or []:
        try:
            idx = int(row.get("shot")) - 1
        except (TypeError, ValueError):
            continue
        if 0 <= idx < len(shots) and str(row.get("cheap") or "").lower() in ("cover", "framed", "filler", "repeat", "lowres"):
            cheap.append((idx, str(row["cheap"]).lower(), str(row.get("better") or "")[:120], str(row.get("on_screen") or "")))
        if 0 <= idx < len(shots) and row.get("matches") is False and row.get("better"):
            weak.append((idx, str(row["better"])[:120]))  # what the editor wants instead (any severity)
        if 0 <= idx < len(shots) and row.get("matches") is False and row.get("severity") == "major":
            bad.append(idx)
            issues.append(f"shot {idx + 1}: {row.get('problem') or 'mismatch'} (on screen: {row.get('on_screen')}; "
                          f"should show: {row.get('better') or '-'})")
    try:
        score = float(result.get("edit_score"))
    except (TypeError, ValueError):
        score = None
    return {"bad": bad, "issues": issues, "summary": str(result.get("summary") or "")[:300],
            "edit_score": score, "up_to_mark": bool(result.get("up_to_mark", score is None or score >= 7)),
            "edit_notes": [str(n)[:200] for n in (result.get("edit_notes") or [])][:5],
            "direction_score": result.get("direction_score") if direction else None,
            "direction_notes": [str(n)[:200] for n in (result.get("direction_notes") or [])][:5] if direction else [],
            "weak": weak, "cheap": cheap,
            "on_screen": {int(r["shot"]) - 1: str(r.get("on_screen") or "") for r in result.get("shots") or []
                          if str(r.get("shot") or "").isdigit()},
            "bad_sources": [shot_sources[i] for i in bad if i < len(shot_sources) and shot_sources[i]]}


CLIP_PROMPT = """You are the clip editor of a top anime edit page (millions of followers), choosing footage for a Reel about {anime}.
You only use footage that makes the edit look premium and fits the exact words being said. Below are candidate video clips (one frame
each) and the Reel's sentences. Approve a clip only if it is FINISHED {anime} anime footage (final colour animation or a
clean official illustration) - reject rough sketches, storyboards, animation-process footage, logos/title cards, ads,
video-game footage or 3D/CGI renders (game collabs, gacha trailers), merchandise, live action and anything from another show.
The Planner's direction for this Reel: {direction}
If a sentence is about a specific character, only place a clip there when that character is clearly on screen. If the
direction says the Reel is ONLY about one character (e.g. "Zoro only"), reject every clip where another main character is
visible or the character is absent.
For approved clips pick the sentence it fits best (the character/moment described), or null if it is only a generic
hype shot of the show.

Sentences:
{sentences}

Return ONLY JSON: {{"clips": [{{"clip": n, "approved": bool, "scene": sentence_number|null, "why": str}}]}}"""


def approve_clips(gemini: Gemini, clip_dirs: List[str], scene_texts: List[str], anime: str,
                  direction: str = "") -> Optional[dict]:
    """{clip_dir: scene_index|None} for approved clips (rejected ones are left out); None when unavailable."""
    from PIL import Image

    if not clip_dirs:
        return {}
    sentences = "\n".join(f"{i + 1}. {t[:200]}" for i, t in enumerate(scene_texts))
    parts = [{"text": CLIP_PROMPT.format(anime=anime, sentences=sentences, direction=(direction or "(none)")[:900])}]
    for i, d in enumerate(clip_dirs):
        frames = sorted(__import__("pathlib").Path(d).glob("*.jpg"))
        if not frames:
            continue
        parts.append({"text": f"Clip {i + 1}"})
        parts.append(jpeg_part(Image.open(frames[len(frames) // 2]), width=288))
    result = gemini.json(parts)
    if not result:
        return None
    approved = {}
    for row in result.get("clips") or []:
        try:
            idx = int(row.get("clip")) - 1
        except (TypeError, ValueError):
            continue
        if 0 <= idx < len(clip_dirs) and row.get("approved"):
            scene = row.get("scene")
            try:
                scene = int(scene) - 1 if scene is not None else None
            except (TypeError, ValueError):
                scene = None
            approved[clip_dirs[idx]] = scene if scene is None or 0 <= scene < len(scene_texts) else None
    log(f"clip editor approved {len(approved)}/{len(clip_dirs)} clips")
    return approved


class CloudflareVision:
    """Backup eyes when Gemini is busy: Llama 3.2 Vision on Cloudflare Workers AI (one image per call)."""
    MODEL = "@cf/meta/llama-3.2-11b-vision-instruct"

    def __init__(self, account: str, token: str, opener=urllib.request.urlopen):
        self.url = f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{self.MODEL}"
        self.token, self.opener = token, opener
        self.calls = 0

    @classmethod
    def from_env(cls) -> Optional["CloudflareVision"]:
        a, t = os.environ.get("CF_ACCOUNT_ID"), os.environ.get("CF_API_TOKEN")
        return cls(a, t) if a and t else None

    def ask(self, img, question: str) -> Optional[dict]:
        part = jpeg_part(img, width=448)["inline_data"]["data"]
        body = {"messages": [{"role": "user", "content": [
            {"type": "text", "text": question},
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + part}}]}], "max_tokens": 160}
        req = urllib.request.Request(self.url, data=json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
        try:
            self.calls += 1
            with self.opener(req, timeout=90) as resp:
                answer = (json.loads(resp.read().decode()).get("result") or {}).get("response")
            neuron_meter.charge_vision(self.MODEL, str(answer or ""))
            if isinstance(answer, dict):  # Workers AI often returns the JSON already parsed
                return answer
            text = str(answer or "")
            return json.loads(text[text.find("{"): text.rfind("}") + 1])
        except Exception:
            return None


SHOT_QUESTION = """This is one shot of an anime Instagram Reel about {anime}. While it is on screen the narrator says:
"{sentence}". Ignore the big caption words in the middle (they are ours).
Answer ONLY JSON: {{"on_screen": "who/what is shown (name the character if you know them)", "matches": true/false
(does the picture fit what is being said; a named character must be the one shown), "problem": "watermark / text card /
sketch / ad / wrong show / wrong character / unsafe, or null"}}"""


NAME_STOP = {"this", "that", "they", "their", "what", "when", "with", "from", "even", "could", "would", "every",
             "anime", "manga", "season", "episode", "chapter", "fans", "real", "world", "berries", "million"}


VET_PROMPT = """You are the photo editor of "Senpai Secrets", checking pictures BEFORE they are edited into a Reel about {anime}.
The Planner's direction for this Reel: {direction}
Each picture below comes with the narration sentence it will be shown under. REJECT a picture when:
- it is from a different anime than {anime}, live action, a fan crossover / mash-up, merchandise, or mostly text;
- it is a book / manga volume / magazine cover or a poster with a big title logo, a chapter title page, or a game render;
- it is the same artwork as an earlier picture in this list (a repeat);
- it is generic filler (random scenery, a crowd, the sea) while the sentence talks about something specific;
- the sentence (or the Reel's direction) is about a specific character and the picture shows a DIFFERENT main character,
  or - when the direction says the Reel is ONLY about one character (e.g. "Zoro only") - ANY other main character is visible;
- it clearly does not fit what the sentence says.
Keep everything else (the right character, fitting moments, scenery that fits the sentence). The final checker rejects
the whole Reel for covers, repeats and filler, so reject them here, where swapping is cheap.
Return ONLY JSON: {{"reject": [{{"picture": n, "reason": "short reason", "shows": "main character visible, or empty"}}]}}
(empty list if all are fine)."""


def scene_subject(scenes: list, index: int) -> str:
    """The character a scene is about (its first planned shot subject), for subject-scoped rejections."""
    if not 0 <= index < len(scenes):
        return ""
    for shot in scenes[index].get("shots") or []:
        if isinstance(shot, dict) and shot.get("subject"):
            return str(shot["subject"])
    return str(scenes[index].get("subject") or "")


def remember(path, reason: str, subject: str = "", shows: str = "", anime: str = "") -> None:
    """Add a rejected picture to the permanent reject list (never breaks a render)."""
    try:
        from .reject_list import shared

        shared().add(path, reason, subject=subject, shows=shows, anime=anime)
    except Exception as exc:
        log(f"reject list unavailable ({type(exc).__name__})")


def vet_pictures(script: dict, shots: List[List[str]], gemini, limit: int = 40) -> set:
    """One Gemini call over every still picture chosen for the Reel, before rendering. Returns rejected paths."""
    from PIL import Image

    items = []
    seen = set()
    scenes = script.get("scenes") or []
    for si, paths in enumerate(shots):
        for path in paths or []:
            if not path or path in seen or Path(path).is_dir():
                continue  # video clips are vetted by the clip editor
            seen.add(path)
            items.append((si, path))
    items = items[:limit]
    if not items or gemini is None:
        return set()
    direction = script.get("direction") or {}
    brief = " ".join(str(direction.get(k) or "") for k in ("topic", "brief")).strip() or "(none)"
    parts = [{"text": VET_PROMPT.format(anime=script.get("anime", ""), direction=brief[:900])}]
    for k, (si, path) in enumerate(items, start=1):
        sentence = (scenes[si].get("narration") if si < len(scenes) else "") or ""
        try:
            img = Image.open(path).convert("RGB")
        except Exception:
            continue
        parts.append({"text": f"Picture {k} - narration: \"{sentence[:220]}\""})
        parts.append(jpeg_part(img, width=256))
    result = gemini.json(parts)
    if not result:
        log("picture vet unavailable (Gemini busy); the after-render check still runs")
        return set()
    bad = set()
    for row in result.get("reject") or []:
        try:
            k = int(row.get("picture")) - 1
        except (TypeError, ValueError):
            continue
        if 0 <= k < len(items):
            bad.add(items[k][1])
            log(f"picture vet: rejected picture {k + 1} ({row.get('reason')})")
            remember(items[k][1], str(row.get("reason") or ""), scene_subject(scenes, items[k][0]),
                     str(row.get("shows") or ""), script.get("anime", ""))
    log(f"picture vet: {len(bad)} of {len(items)} pictures rejected before rendering")
    return bad


def wrong_character(sentence: str, on_screen: str, script: dict) -> Optional[str]:
    """If the sentence names a character and a DIFFERENT named character is on screen, say so."""
    anime_words = set(re.findall(r"[a-z]+", str(script.get("anime", "")).lower()))
    named = {w.lower() for w in re.findall(r"\b[A-Z][a-z]{3,}\b", sentence)} - NAME_STOP - anime_words
    seen = {w for w in re.findall(r"[a-z]+", on_screen.lower()) if len(w) > 3}
    if not named or not seen or seen & named or not re.search(r"[A-Z][a-z]+", on_screen):
        return None  # nobody named, nothing recognised, a match, or a scene/object on screen
    return f"wrong character: shows {on_screen} while the narration is about {', '.join(sorted(named)).title()}"


def review_with_cloudflare(renderer, narration, script: dict, cf: CloudflareVision, shot_sources) -> Optional[dict]:
    """Per-shot check (backup for Gemini). Edit score = share of shots that match, on a 10-point scale."""
    shots = renderer.shots
    bad, issues, checked, matched = [], [], 0, 0
    for i, shot in enumerate(shots):
        mid = (shot.start + shot.end) / 2
        verdict = cf.ask(renderer.frame(mid, captions=False),
                         SHOT_QUESTION.format(anime=script["anime"], sentence=sentence_at(narration, shot.start, shot.end)))
        if verdict is None:
            continue
        checked += 1
        sentence = sentence_at(narration, shot.start, shot.end)
        wrong = wrong_character(sentence, str(verdict.get("on_screen") or ""), script)
        if wrong:  # this model sees well but rarely says "no" - the code compares names itself
            verdict["problem"] = wrong
        ok = verdict.get("matches") is not False and not verdict.get("problem")
        matched += ok
        if not ok and verdict.get("problem"):
            bad.append(i)
            issues.append(f"shot {i + 1}: {verdict.get('problem')} (on screen: {verdict.get('on_screen')})")
    if checked < max(1, len(shots) // 2):
        return None  # too few answers to judge the Reel
    score = round(10 * matched / checked, 1)
    log(f"Cloudflare vision checked {checked}/{len(shots)} shots: {matched} match")
    return {"bad": bad, "issues": issues, "summary": f"backup check by Cloudflare vision: {matched}/{checked} shots match",
            "edit_score": score, "up_to_mark": score >= 7, "edit_notes": [], "weak": [],
            "bad_sources": [shot_sources[i] for i in bad if i < len(shot_sources) and shot_sources[i]], "checker": "cloudflare"}
