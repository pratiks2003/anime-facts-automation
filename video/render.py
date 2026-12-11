"""Render a Reel from a script JSON.

  python -m video.render content/samples/one_piece_luffy.json
  python -m video.render content/samples/one_piece_luffy.json --stills   # quick design preview

Outputs in output/<script id>/:
  video.mp4  cover.jpg  captions.srt  timeline.json  manifest.json  (+ intermediate wavs)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Optional
from urllib.parse import urlparse

import numpy as np
import soundfile as sf

from .imagegen import BudgetExhausted, ImageGenError, QuotaExceeded, build_prompt
from .localdraw import image_generator
from .official_art import VisionChecker, character_art, character_names, show_art, verify_image
from .media import MediaAsset, Openverse, build_blocklist, credits_text, find_image, find_music
from .script import ScriptError, full_caption, knowledge_ids, load_script
from .sfx import SR as SFX_SR
from .sfx import build_sfx_track
from .tts import Narrator, to_srt
from .validate import validate_video
from . import audio_library
from .cinematic import CinematicRenderer
from .shots import resolve_shots
from .style import resolve_style
from .visuals import FPS, H, W, FrameRenderer

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CHANNEL_FILE = PROJECT_ROOT / "channel.json"
MUSIC_DIR = PROJECT_ROOT / "assets" / "music"
AUDIO_EXT = (".mp3", ".wav", ".ogg", ".m4a", ".flac")


AI_DISCLOSURE = ("🎨 Artwork: AI-generated fan art. Characters and series belong to their creators; "
                 "this is an unofficial fan page.")


OFFICIAL_ART_NOTE = "🖼️ Key art © its studio and publisher."


def log(msg: str) -> None:
    print(f"[render] {msg}", flush=True)


def channel_config() -> dict:
    return json.loads(CHANNEL_FILE.read_text(encoding="utf-8")) if CHANNEL_FILE.exists() else {}


def sources_for(ids: List[str], extra_records: Optional[List[dict]] = None) -> tuple:
    """(sources_note, unverified_ids, missing_ids) from the knowledge base (+ live news facts)."""
    try:
        from rag.knowledge import load_knowledge
        records = {r["id"]: r for r in load_knowledge()}
        records.update({r["id"]: r for r in (extra_records or [])})
    except Exception as exc:  # knowledge problems shouldn't block a design preview
        log(f"warning: could not load knowledge ({exc})")
        return "", [], ids
    missing = [i for i in ids if i not in records]
    used = [records[i] for i in ids if i in records]
    unverified = [r["id"] for r in used if not r["verified"]]
    hosts = sorted({urlparse(r["source_url"]).netloc.replace("en.", "") for r in used})
    licenses = sorted({r.get("license") for r in used if r.get("license")})
    note = f"Sources: {', '.join(hosts)}" + (f" ({', '.join(licenses)})" if licenses else "") if hosts else ""
    return note, unverified, missing


def pick_music(script: dict) -> Optional[Path]:
    mood_dir = MUSIC_DIR / script.get("mood", "default")
    candidates = sorted(p for d in (mood_dir, MUSIC_DIR) if d.is_dir() for p in d.iterdir() if p.suffix.lower() in AUDIO_EXT)
    if not candidates:
        return None
    idx = int(hashlib.sha1(script["id"].encode()).hexdigest(), 16) % len(candidates)
    return candidates[idx]


def run(cmd: List[str]) -> None:
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"command failed: {' '.join(cmd[:4])} ...\n{result.stderr[-2000:]}")


def mix_audio(voice: Path, sfx: Path, music: Optional[Path], duration: float, out: Path, music_volume: float = 0.30) -> None:
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(voice), "-i", str(sfx)]
    if music:
        cmd += ["-stream_loop", "-1", "-i", str(music)]
        graph = (
            "[0:a]aresample=48000,asplit=2[v1][v2];"
            "[1:a]volume=0.9[s];"
            f"[2:a]aresample=48000,atrim=0:{duration:.3f},volume={music_volume:.3f},"
            f"afade=t=out:st={max(0, duration - 1.5):.3f}:d=1.5[m];"
            "[m][v2]sidechaincompress=threshold=0.02:ratio=10:attack=15:release=350[md];"
            "[v1][s][md]amix=inputs=3:normalize=0,"
        )
    else:
        graph = "[0:a]aresample=48000[v1];[1:a]volume=0.9[s];[v1][s]amix=inputs=2:normalize=0,"
    graph += f"apad,atrim=0:{duration:.3f}[out]"
    premix = out.with_name("premix.wav")
    cmd += ["-filter_complex", graph, "-map", "[out]", "-ac", "2", "-ar", "48000", str(premix)]
    run(cmd)
    loudnorm_two_pass(premix, out)


LOUDNESS = "I=-14:TP=-1.5:LRA=11"


def loudnorm_two_pass(src: Path, dst: Path) -> None:
    """Two-pass EBU R128 normalisation to -14 LUFS (single pass undershoots on short clips)."""
    probe = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(src), "-af", f"loudnorm={LOUDNESS}:print_format=json", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    stats_text = probe.stderr[probe.stderr.rfind("{"): probe.stderr.rfind("}") + 1]
    try:
        m = json.loads(stats_text)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"could not read loudness stats: {probe.stderr[-500:]}") from exc
    measured = (f"measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}:"
                f"measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true")
    run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
         "-af", f"loudnorm={LOUDNESS}:{measured},aresample=48000", "-ar", "48000", "-ac", "2", str(dst)])


def encode(renderer: FrameRenderer, audio: Path, out: Path) -> None:
    total = int(round(renderer.duration * FPS))
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
        "-i", str(audio),
        "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-maxrate", "14M", "-bufsize", "28M",
        "-profile:v", "high", "-pix_fmt", "yuv420p", "-g", str(FPS * 2),
        "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart", "-shortest", str(out),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    started = time.time()
    try:
        for n in range(total):
            proc.stdin.write(renderer.frame(n / FPS).tobytes())
            if n and n % (FPS * 5) == 0:
                log(f"  frames {n}/{total} ({(time.time() - started) / n * 1000:.0f} ms/frame)")
        proc.stdin.close()
    except BrokenPipeError:
        pass
    err = proc.stderr.read().decode(errors="replace")
    if proc.wait() != 0:
        raise RuntimeError(f"ffmpeg encode failed:\n{err[-2000:]}")


def blocklist_terms():
    """(phrases, character names) that must never be image search topics."""
    phrases: List[str] = []
    names: List[str] = []
    try:
        from rag.knowledge import load_knowledge, load_metadata
        for entry in load_metadata():
            phrases += [entry["name"], *entry.get("aliases", []), *entry.get("image_block_terms", [])]
        for record in load_knowledge():
            phrases.append(record["anime"])
            names += record["characters"]
    except Exception as exc:
        log(f"warning: could not build full blocklist ({exc})")
    return phrases, names


def gather_media(script: dict, cache: Path, images: bool, music: bool, music_picker=None, recent_music=(),
                 ai_budget: int = 0, look: str = "", model: str = "", neurons_left: Optional[int] = None,
                 draw_primaries: bool = True):
    """Per-scene images and a music track from Openverse (local assets/music wins for music).

    Returns (scene_assets, local_music, music_asset, draw_for). `draw_for` is a Drawer: resolve_shots calls it only
    for a scene that every fetched source left short.

    Owner, 9-10 Dec 2026: "We use real pictures, add our edits, and use Cloudflare where at the end necessary."
    Real pictures come first; drawing (Cloudflare, then local CPU) fills only what nothing real covers.
    `ai_budget` caps how many frames this Reel may draw. `draw_primaries` is for the classic layout, which has no
    resolve_shots: a scene with no real picture gets its one drawn frame here.
    """
    client = Openverse()
    phrases, names = blocklist_terms()
    blocklist = build_blocklist(phrases + [script["anime"]], names)
    scene_assets: List[Optional[MediaAsset]] = []
    used: set = set()
    cast = character_names(script.get("anime") or "")
    # Cloudflare first; when its free Neurons are spent (or it is down) and LOCAL_DRAW is on, the runner's own CPU
    # draws instead (video/localdraw.py). Nothing is drawn here up front any more.
    generator = image_generator(neurons_left=neurons_left) if images else None
    drawer = Drawer(script, cache, generator, ai_budget, look=look, model=model, character_names=cast)
    vision = VisionChecker.from_env() if images else None
    for index, scene in enumerate(script["scenes"]):
        queries = scene.get("visual_queries") or []
        asset = None
        # Real art first: official art for a character scene or an explicit "official" request; the fetched
        # sources (fan wiki, AniList, MAL...) follow in resolve_shots.
        if images and (scene.get("image_source") == "official" or shows_a_character(scene, cast)):
            asset = official_asset(scene, script, index, cache, vision)
        if asset is None and images and queries:
            try:
                asset = find_image(client, queries, cache, blocklist, used)
            except ValueError:
                raise
            except Exception as exc:  # network trouble: fall back to the typographic layout
                log(f"warning: image search failed for {queries} ({exc})")
            if asset:
                used.add(asset.openverse_id)
            else:
                log(f"no suitable image for {queries}; using typographic layout")
        if asset is None and draw_primaries and scene.get("image_prompt"):
            path = drawer(index, scene["image_prompt"], None)  # nothing real found: draw this one
            if path:
                asset = MediaAsset("ai_image", path, scene["headline"], "", "AI-generated", "", "drawn", f"ai-{index}")
        scene_assets.append(asset)

    gather_media.drawer = drawer

    local = pick_music(script)
    music_asset: Optional[MediaAsset] = None
    library_tried = False
    if music and not local and audio_library.music_candidates(script.get("format", ""), script.get("mood", ""), recent_music):
        library_tried = True  # the licensed library has tracks for this format: the Supervisor's verdict is final
        music_asset = audio_library.pick_music(script.get("format", ""), script.get("mood", ""), script["id"],
                                               cache / "audio", recent_music, picker=music_picker)
    if music and not local and not library_tried:
        try:
            music_asset = find_music(client, script.get("mood", "default"), script["id"], cache,
                                     keywords=script.get("music_keywords", ""), picker=music_picker,
                                     format_name=script.get("format", ""))
        except Exception as exc:
            log(f"warning: music search failed ({exc})")
    return scene_assets, local, music_asset, drawer


def shows_a_character(scene: dict, character_names: List[str]) -> bool:
    """Does this scene show a recognisable character?

    Owner, 9 Dec: we draw characters badly - "generic Asta" with the wrong hair, the wrong grimoire,
    a face a fan does not recognise - so characters come from real anime art and the models we pay
    Neurons for are spent on what they are good at: places, objects, weather, mood, abstract shots.
    A wrong Zoro is worse than a fetched Zoro; a drawn storm at sea is better than a fetched one.
    """
    if str(scene.get("image_style") or "").lower() == "character":
        return True
    subject = str(scene.get("image_subject") or "").lower()
    if not subject:
        return False
    # Word boundaries, not substrings: "Ace" must not match "a palace", "Ivy" must not match "ivy-covered".
    from .official_art import match_terms

    return any(re.search(rf"(?<![\w-]){re.escape(term.lower())}(?![\w-])", subject)
               for term in match_terms(list(character_names)))


def shot_shows_character(shot: dict, character_names: List[str]) -> bool:
    """A single planned shot of a named character ("subject": "Yami Sukehiro"), even inside a scenery scene.

    The scene check alone let the Director's "A tall muscular man with black hair..." shot of Yami be drawn in a
    scene marked "scene". Places, objects, groups named with ordinary words ("Black Bulls squad base") still draw.
    """
    subject = str((shot or {}).get("subject") or "").strip()
    if not subject:
        return False
    if shows_a_character({"image_subject": subject}, character_names):
        return True
    from .pronounce import COMMON, is_ordinary_english

    names = [w for w in re.findall(r"\b[A-Z][a-z]+(?:[-'][A-Za-z]+)?\b", subject)
             if w not in COMMON and not is_ordinary_english(w) and len(w) > 2]
    return bool(names)


class Drawer:
    """On-demand drawing, called only for a shot nothing real covers (owner, 10 Dec: real pictures first).

    drawer(scene_index, prompt, shot) -> path or None. It never draws a named character (owner, 9-10 Dec: drawn
    characters never look like the character), never overrules a shot the Director marked "official", stops at the
    Reel's budget and when the allowance runs out, and remembers each drawing so a re-pick reuses it for free.
    """

    def __init__(self, script: dict, cache: Path, generator, budget: int, quota_hit: bool = False,
                 look: str = "", model: str = "", character_names: List[str] = ()):
        self.script, self.cache, self.generator = script, cache, generator
        self.budget, self.quota_hit, self.look, self.model = int(budget or 0), quota_hit, look, model
        self.cast = list(character_names or ())
        self.spent = 0
        self.paths: List[str] = []
        self._memo: dict = {}

    def allowed(self, scene_index: int, shot: Optional[dict] = None) -> bool:
        scenes = self.script.get("scenes") or []
        scene = scenes[scene_index] if 0 <= scene_index < len(scenes) else {}
        if shows_a_character(scene, self.cast):
            return False
        if shot and (shot_shows_character(shot, self.cast) or str(shot.get("source") or "").lower() == "official"):
            return False
        return True

    def __call__(self, scene_index: int, prompt: str, shot: Optional[dict] = None) -> Optional[str]:
        prompt = str(prompt or "").strip()
        key = (scene_index, prompt)
        if key in self._memo:
            return self._memo[key]
        if not prompt or self.generator is None or self.quota_hit or self.spent >= self.budget:
            return None
        if not self.allowed(scene_index, shot):
            self._memo[key] = None
            return None
        try:
            path, used = self.generator.generate(build_prompt(prompt, self.script["anime"], self.look), self.cache,
                                                 seed=5000 + scene_index * 10 + self.spent, prefer=self.model)
        except (QuotaExceeded, BudgetExhausted) as exc:
            self.quota_hit = True
            log(f"warning: {exc}; {self.spent} frame(s) drawn before the allowance ran out")
            return None
        except ImageGenError as exc:
            self._memo[key] = None
            log(f"warning: could not draw for scene {scene_index + 1} ({exc})")
            return None
        self._memo[key] = str(path)
        self.paths.append(str(path))
        self.spent += 1
        log(f"drew a frame for scene {scene_index + 1} (no real picture left): {str(used).rsplit('/', 1)[-1]}")
        return str(path)


def reset(inspector):
    """Fresh duplicate memory before re-picking shots (the same Reel is assembled again); recent Reels' pictures stay banned."""
    if inspector is not None:
        inspector.seen.clear()
    return inspector


def picture_hashes(renderer) -> List[str]:
    """Fingerprints of the stills this Reel shows (stored so the next Reels don't reuse them)."""
    from PIL import Image

    from .image_check import dhash

    out = []
    for shot in renderer.shots:
        src = getattr(shot, "source", None)
        if src and not Path(src).is_dir():
            try:
                with Image.open(src) as im:
                    h = format(dhash(im), "016x")
                if h not in out:
                    out.append(h)
            except Exception:
                continue
    return out


class NotEnoughPictures(RuntimeError):
    """Most scenes have no usable picture, so the Reel would be captions on an empty background."""


def check_enough_pictures(script: dict, shots: List[list], could_not_draw: bool, rejected: int) -> None:
    """Stop BEFORE rendering when fewer than half the scenes have any fitting picture.

    10 Dec: The World's Strongest Witch and Overgeared had ~5 official pictures each, all rejected (text, posters, odd
    shapes), and the day's drawing budget was gone, so both Reels were rendered as captions over a purple pattern and
    scored 1/10. Ten minutes of render and a bank place each, for a Reel nobody would post. Saying so up front lets the
    team pick a show with art (or wait for the drawing budget at 00:00 UTC) instead.
    """
    scenes = len(shots)
    with_art = sum(1 for row in shots if row)
    if scenes and with_art * 2 < scenes:
        why = "nothing can be drawn today (the free drawing budget resets 00:00 UTC)" if could_not_draw else \
            "and drawing did not fill the gap"
        raise NotEnoughPictures(
            f"not enough pictures for {script.get('anime')}: only {with_art} of {scenes} scenes have a usable picture "
            f"({rejected} rejected: text, posters, wrong character, odd shapes) and {why}. A Reel of captions on an "
            "empty background is not worth a bank place - choose a show or story we have art for, or try this one "
            "after the reset.")


def run_visual_qa(script, narration, style, renderer, gemini, channel: dict, beats, repick, rounds: int = 3,
) -> dict:
    """Visual QA agent: watch -> ban wrong shots -> re-pick -> watch again. Returns the report (+ final renderer)."""
    from .visual_qa import CloudflareVision, review

    backup = CloudflareVision.from_env()
    if gemini is None:
        return {"status": "skipped (no GEMINI_API_KEY)"}
    banned: set = set()
    report: dict = {}
    fixed = 0
    # The best round seen so far: (no wrong shots, edit score) -> its report and renderer. Swapping shots often made
    # the edit WORSE and the last round was kept anyway (10 Dec: 8 -> 4 -> 7 -> 5, 7 -> 8 -> 7 -> 6, 8 -> 4 -> 3 -> 2),
    # so a Reel that had already met the bar went to the gate below it and was remade.
    best: Optional[tuple] = None
    last_rank: Optional[tuple] = None
    for attempt in range(rounds + 1):
        result = review(renderer, narration, script, gemini, [sh.source for sh in renderer.shots])
        if result is None and backup is not None:  # Gemini busy: Cloudflare vision checks shot by shot
            from .visual_qa import review_with_cloudflare

            result = review_with_cloudflare(renderer, narration, script, backup, [sh.source for sh in renderer.shots])
        if result is None:
            if report.get("issues") and fixed and report.get("up_to_mark"):
                # wrong shots were replaced on an edit that already met the bar; only the re-check could not run
                report.update(status="fixed (re-check unavailable)", fixed_issues=report.pop("issues"), issues=[])
            report.setdefault("status", "unavailable (Gemini busy)")
            break
        log(f"visual QA round {attempt + 1}: {len(result['bad'])} wrong shot(s), edit score {result['edit_score']}/10 - "
            f"{result['summary']}")
        if result.get("direction_score") is not None:
            log(f"  follows the Showrunner's direction: {result['direction_score']}/10 {result.get('direction_notes') or ''}")
        for issue in result["issues"]:
            log(f"  {issue}")
        report = {"status": "checked", "summary": result["summary"], "issues": result["issues"],
                  "edit_score": result["edit_score"], "up_to_mark": result["up_to_mark"], "edit_notes": result["edit_notes"],
                  "direction_score": result.get("direction_score"), "direction_notes": result.get("direction_notes", []),
                  "rounds": attempt + 1, "fixed": fixed, "fixed_issues": report.get("fixed_issues", []) + report.get("issues", [])
                  if attempt else []}
        rank = (not result["bad"], result["edit_score"] if result["edit_score"] is not None else -1)
        last_rank = rank
        if best is None or rank > best[0]:
            best = (rank, dict(report), renderer)
        # weak shots: when the edit is below 8/10, act on the editor's "show this instead" suggestions
        bar = float(script.get("quality_bar") or 8)
        weak = [(i, better) for i, better in result.get("weak", []) if i not in result["bad"]]
        if result["edit_score"] is not None and result["edit_score"] >= bar:
            weak = []
        # cheap shots (covers, repeats, filler; framed pictures when the edit is below 8) are swapped in this run -
        # the old way held the whole Reel for "edit 6/10: covers..." and paid for a full remake
        taken = {i for i, _ in weak} | set(result["bad"])
        cheap = [(i, kind, better) for i, kind, better, _ in result.get("cheap", [])
                 if i not in taken and (kind != "framed" or (result["edit_score"] or 0) < bar)]
        from .visual_qa import remember, scene_subject

        def scene_of(shot) -> int:
            return next((k for k, sc in enumerate(narration.scenes) if sc.start <= shot.start < sc.end + 0.01),
                        len(narration.scenes) - 1)

        for i in result["bad"]:  # wrong character / wrong show / unsafe: remembered for next time
            shot = renderer.shots[i]
            if shot.source and not Path(shot.source).is_dir():
                remember(shot.source, "final check: wrong for this shot", scene_subject(script["scenes"], scene_of(shot)),
                         result.get("on_screen", {}).get(i, ""), script.get("anime", ""))
        if (not result["bad"] and not weak and not cheap) or attempt == rounds:
            break
        for i, better in weak + [(i, better) for i, _, better in cheap]:
            shot = renderer.shots[i]
            if better:
                scene_index = scene_of(shot)
                # Fetched first: the re-pick searches for this moment; the note is also the first prompt drawn if
                # the scene is still short after every fetched source (owner, 10 Dec: real pictures first).
                plan = script["scenes"][scene_index].setdefault("shots", [])
                plan.insert(0, {"subject": better, "scene": better, "source": "wiki", "prompt": better})
            if shot.source:
                result["bad_sources"].append(shot.source)
        for i, kind, _ in cheap:
            src = renderer.shots[i].source
            if kind == "cover" and src and not Path(src).is_dir():
                remember(src, "cover / poster with big title text", anime=script.get("anime", ""))
        if cheap:
            log(f"  swapping {len(cheap)} cheap shot(s): " + ", ".join(f"{i + 1} ({k})" for i, k, _ in cheap))
        log(f"  editor asks for {len(weak)} better shot(s): " + "; ".join(b for _, b in weak)[:300]) if weak else None
        new = set(result["bad_sources"]) - banned
        if not new:
            break  # nothing new to ban (e.g. the only available picture): leave it to the QA gate
        banned |= new
        fixed += len(new)
        shots = repick(banned)
        renderer = CinematicRenderer(script, narration, style, shots, handle=channel.get("handle", ""), beats=beats)
    if best is not None and last_rank is not None and report.get("status") == "checked" and best[0] > last_rank:
        log(f"visual QA: keeping round {best[1].get('rounds')} (edit {best[1].get('edit_score')}), better than the last "
            f"round (edit {report.get('edit_score')})")
        report, renderer = dict(best[1], fixed=fixed, kept_best_round=True), best[2]
    report["renderer"] = renderer
    report["calls"] = gemini.calls
    return report


def _gemini_calls() -> int:
    """Every Gemini request this run (picture checks, ranking, clip editor, visual QA...): the free quota is per day, so
    the render report shows what each Reel spends."""
    from .visual_qa import Gemini

    return Gemini.total_calls


def direct_the_edit(script: dict, narration, style: dict, base, gemini, out: Path):
    """The Edit Director (Agentforce, video/edit_director.py) builds the scenes it chooses to build; Senpai's eyes,
    the captions and the gobble ending go over the whole Reel. Returns (renderer, report). Never raises: without
    Salesforce, a browser or a working scene, the classic edit stays and only the eyes are added."""
    from .senpai_eyes import SenpaiEyes
    from .web_scene import CompositeRenderer

    report: dict = {}
    web: dict = {}
    spots = [None] * len(narration.scenes)
    track: list = []
    if os.environ.get("EDIT_DIRECTOR", "on").lower() != "off":  # an emergency switch, not a strategy knob
        try:
            from .edit_director import EditDirector, plan_edit

            plan = plan_edit(script, narration, style, base, EditDirector.from_env(), gemini, out)
            web, spots, track, report = plan.web, plan.spots, plan.track, plan.report
        except Exception as exc:
            report = {"error": f"{type(exc).__name__}: {exc}"[:300]}
            log(f"warning: the Edit Director failed ({report['error']}); classic edit")
    else:
        report = {"skipped": "EDIT_DIRECTOR=off"}
    eyes = None
    if style.get("host") == "senpai":
        faces = [((script["scenes"][s.index] if s.index < len(script["scenes"]) else {}) or {}).get("face", "")
                 for s in narration.scenes]

        def focus_at(t: float):
            try:
                return getattr(base.shot_at(t)[1], "focus", None)
            except Exception:
                return None

        eyes = SenpaiEyes([(s.start, s.end, s.role) for s in narration.scenes], narration.duration, narration.audio,
                          narration.sample_rate, track=track, spots=spots, scene_faces=faces,
                          mood=script.get("mood", ""), focus_at=focus_at, seed=script["id"])
        base.host = None  # the corner sticker is retired: Senpai lives in the eyes
    if eyes is None and not web:
        return base, report
    report["senpai"] = "eyes + gobble" if eyes is not None else "off"
    return CompositeRenderer(base, narration, eyes, web, gobble=eyes is not None), report


def senpai_sounds(renderer, narration) -> list:
    """(seconds, sound) for Senpai: a whisper at the open and just before the twist (in the pause, never on a word),
    then the gulp and the chomp of the gobble ending."""
    from .senpai_eyes import CHOMP_AT, chomp, gulp
    from .senpai_host import psst

    out = [(0.0, psst(SFX_SR))]
    for k, sc in enumerate(narration.scenes):
        if sc.role == "twist" and k > 0:
            prev_end = narration.scenes[k - 1].end
            at = max(prev_end + 0.05, sc.start - 0.45)
            if at + 0.25 < sc.start:  # only when the pause is long enough to hold it
                out.append((at, psst(SFX_SR)))
            break
    if getattr(renderer, "gobble_on", False):
        out += [(renderer.spoken + 0.25, gulp(SFX_SR)), (renderer.spoken + CHOMP_AT, chomp(SFX_SR))]
    return out


def final_shot_inventory(renderer, narration) -> dict:
    """Describe the shots and layouts that are in the renderer which actually encoded the Reel."""
    boxed_paths = set(getattr(resolve_shots, "boxed_paths", set()) or ())
    per_scene = [0] * len(narration.scenes)
    final_shots = []
    for i, shot in enumerate(renderer.shots):
        scene_index = next((k for k, scene in enumerate(narration.scenes)
                            if scene.start <= shot.start < scene.end + 0.01),
                           len(narration.scenes) - 1)
        if 0 <= scene_index < len(per_scene):
            per_scene[scene_index] += 1
        source = str(shot.source or "")
        if not source:
            layout = "none"
        elif Path(source).is_dir():
            layout = "clip"
        else:
            layout = "boxed" if source in boxed_paths else "full_bleed"
        final_shots.append({
            "shot": i + 1,
            "scene": scene_index + 1 if scene_index >= 0 else None,
            "source": source,
            "kind": "clip" if layout == "clip" else "picture",
            "layout": layout,
        })
    return {
        "shots": per_scene,
        "shots_boxed": sum(1 for shot in final_shots if shot["layout"] == "boxed"),
        "final_shots": final_shots,
    }


def gather_clips(script: dict, cache: Path, style: dict, inspector, accounts) -> List[str]:
    """Short anime video clips (official trailer / official accounts' Reels about this show), inspected."""
    from .clips import find_clips
    from .official_art import anilist_gallery

    try:
        from .official_accounts import official_accounts

        gallery = anilist_gallery(script["anime"])
        names = [n for n, _, _ in gallery.get("characters", [])][:8]
        wanted = int(sum(1 for _ in script["scenes"]) * 3 * style["clip_ratio"]) + 2
        wiki = official_accounts(script["anime"])
        show_accounts = list(dict.fromkeys(list(gallery.get("instagram", [])) + wiki["show"]))  # all on-topic
        # studios + the agents' own list post about many shows: their captions must mention this one
        watch = list(dict.fromkeys(list(accounts or []) + wiki["studios"] + list(script.get("clip_accounts_extra") or [])))
        return find_clips(script["anime"], cache / "clips", style["grading"], inspector, watch,
                          gallery.get("trailer_id"), names, max_clips=min(20, wanted), show_accounts=show_accounts)
    except Exception as exc:
        log(f"warning: clips unavailable ({type(exc).__name__}: {str(exc)[:160]})")
        return []


def official_asset(scene: dict, script: dict, index: int, cache: Path, vision) -> Optional[MediaAsset]:
    """Official key art / character portrait for a scene, only if it passes verify_image."""
    subject = (scene.get("image_subject") or script["anime"]).strip()
    try:
        if scene.get("image_style") == "character":
            path = character_art(subject, script["anime"], cache)
            kind, background = "portrait", None
            if path:
                art = show_art(script["anime"], cache) if script["anime"] != "Anime" else {}
                background = art.get("banner") or art.get("poster")
        else:
            art = show_art(subject, cache)
            path, kind, background = art.get("poster"), "poster", art.get("banner")
    except Exception as exc:
        log(f"warning: official art lookup failed for {subject!r} ({exc})")
        return None
    if not path:
        log(f"scene {index + 1}: no official art for {subject!r}")
        return None
    ok, reason = verify_image(Path(path), kind, subject, vision)
    log(f"scene {index + 1}: official {kind} for {subject!r} -> {'OK' if ok else 'REJECTED'} ({reason})")
    if not ok:
        return None
    return MediaAsset("official_image", str(path), subject, "", "Official key art", str(background or ""), "anilist", f"official-{index}")


def render(script_path: str, out_root: str = "output", voice: Optional[str] = None,
           speed: Optional[float] = None, stills: bool = False,
           images: bool = True, music: bool = True, extra_records: Optional[List[dict]] = None,
           music_picker=None, recent_music=(), avoid_pictures=(), cover_style: str = "bottom") -> dict:
    script = load_script(script_path)
    try:
        from integrations.instagram import load_env_file
        load_env_file(PROJECT_ROOT / ".env")  # CF_* credentials for local runs
    except Exception:
        pass
    channel = channel_config()
    out = Path(out_root) / script["id"]
    out.mkdir(parents=True, exist_ok=True)
    # a fixed channel voice (owner's choice) beats the Director's suggestion
    voice = voice or channel.get("fixed_voice") or script.get("voice") or channel.get("voice", "am_fenrir")
    style = resolve_style(script.get("style"))
    if style.get("voice_gender") == "female":  # the agents' voice test (scoreboard by_style voice_gender)
        voice = channel.get("female_voice", "af_heart")
        script["voice_locked"] = True
    cinematic = style["layout"] == "cinematic"
    # the style owns pacing in the cinematic layout; classic keeps the old voice speed
    speed = speed or (style["voice_speed"] if cinematic else None) or script.get("speed") or channel.get("speed", 1.1)
    log(f"style: {style['name']} ({style['layout']}, voice x{speed})")

    ids = knowledge_ids(script)
    sources_note, unverified, missing = sources_for(ids, extra_records)

    t0 = time.time()
    from .tts import (PROVIDER_CHAIN, AuraVoice, ChatterboxVoice, EdgeVoice, GeminiVoice, PocketVoice, QwenVoice,
                      voice_provider)

    # Gemini -> Qwen -> Pocket -> Chatterbox -> Kokoro by default; Edge or Aura lead only when voice_provider / VOICE_PROVIDER names them
    chain = PROVIDER_CHAIN[voice_provider(channel)]
    narrator = Narrator(aura=AuraVoice.from_env() if "aura" in chain else None,
                        edge=EdgeVoice.from_env() if "edge" in chain else None,
                        gemini=GeminiVoice.from_env(voice_name=style.get("voice_name", ""),
                                                    delivery=style.get("voice_instruct", "")) if "gemini" in chain else None,
                        qwen=QwenVoice.from_env(instruct=style.get("voice_instruct", "")) if "qwen" in chain else None,
                        pocket=PocketVoice.from_env() if "pocket" in chain else None,
                        chatterbox=ChatterboxVoice.from_env() if "chatterbox" in chain else None)
    if channel.get("random_voice", True) and not channel.get("fixed_voice") and not script.get("voice_locked"):
        narration = narrator.narrate_random(script["scenes"], seed=script["id"], speed=speed)
        voice = f"{narrator.backend}:{narrator.voice_used}"
    else:
        narration = narrator.narrate(script["scenes"], voice=voice, speed=speed)
        voice = f"{narrator.backend}:{narrator.voice_used}"
    duration = narration.duration
    log(f"narration: {voice} - {duration:.1f}s audio in {time.time() - t0:.1f}s")
    (out / "timeline.json").write_text(json.dumps(narration.timeline_dict(), indent=2), encoding="utf-8")
    (out / "captions.srt").write_text(to_srt(narration.scenes), encoding="utf-8")

    scene_assets, local_music, music_asset, drawer = gather_media(
        script, Path(out_root) / "_media_cache", images, music, music_picker, recent_music,
        ai_budget=int(script.get("ai_images_per_reel", channel.get("ai_images_per_reel", 0)) or 0),
        look=style.get("art_direction", ""), model=style.get("image_model", ""),
        neurons_left=script.get("neurons_left"), draw_primaries=not cinematic)
    # Real pictures carry the Reel now, and "none" would send other people's frames out untouched. The gentle
    # house look is the floor: enough to read as one piece of ours, not enough to disfigure a face.
    from . import house_style
    from .house_style import floor_grade

    graded = floor_grade(style.get("grading", ""), any(a is not None and a.kind == "ai_image" for a in scene_assets))
    if graded != style.get("grading"):
        log(f"every frame was fetched, not drawn: grading '{style.get('grading')}' -> '{graded}' so the Reel reads as ours")
        style = dict(style, grading=graded)

    image_specs = [
        None if a is None else
        {"path": a.path, "layout": "poster", "background": a.source_url or None} if a.kind == "official_image" else
        {"path": a.path, "layout": "full", "credit": "AI ART" if channel.get("show_ai_label") else ""}
        if a.kind == "ai_image" else
        {"path": a.path, "credit": f"Photo: {a.creator or 'unknown'} · {a.license}"}
        for a in scene_assets
    ]
    log(f"images: {sum(1 for a in scene_assets if a)}/{len(scene_assets)} scenes")
    on_screen_sources = sources_note if channel.get("show_sources_on_video") else ""
    image_rejections: List[str] = []
    visual_qa: dict = {}
    edit_director: dict = {}
    gemini = None
    if cinematic:
        cache = Path(out_root) / "_media_cache"
        backup = []
        if images and script["anime"] != "Anime":
            try:
                art = show_art(script["anime"], cache)
                backup = [str(p) for p in (art.get("banner"), art.get("poster")) if p]
            except Exception as exc:
                log(f"warning: show art lookup failed ({exc})")
        # stock photos are a last resort in the cinematic look: fan-wiki shots of the actual subject beat them
        primary = [a.path if a and a.kind in ("official_image", "ai_image") else None for a in scene_assets]
        stock = [a.path for a in scene_assets if a and a.kind == "image"]
        from .image_check import Inspector

        inspector = Inspector.create() if images else None
        if inspector is not None and avoid_pictures:
            inspector.preset = [int(h, 16) for h in avoid_pictures if h]
            log(f"skipping {len(inspector.preset)} pictures used in recent Reels")
        clips: List[str] = []
        if images and channel.get("use_clips", True) and style["clip_ratio"] > 0 and script["anime"] != "Anime":
            # footage only from OFFICIAL accounts (channel.json clip_accounts) - never other creators' edits,
            # which carry their own captions and watermarks
            clips = gather_clips(script, cache, style, inspector, channel.get("clip_accounts", ["crunchyroll"]))
        from .visual_qa import Gemini, approve_clips

        gemini = Gemini.from_env() if images else None
        clip_scenes = None
        if clips:
            approval = approve_clips(gemini, clips, [sc.get("narration", "") for sc in script["scenes"]], script["anime"],
                                     direction=" ".join(str((script.get("direction") or {}).get(k) or "") for k in ("topic", "brief"))) \
                if gemini else None
            if approval is None:  # no clip editor available: clips only as generic hook/outro motion
                clip_scenes = {c: None for c in clips}
                log("clip editor unavailable: clips limited to hook/outro")
            else:
                clips = [c for c in clips if c in approval]
                clip_scenes = approval
        vetted_out: set = set()
        library: dict = {}

        def from_library(banned) -> Optional[List[List[str]]]:
            """Every source scanned, every picture described once, matched to the script (video/picture_catalogue.py).
            Built once per Reel; a re-pick after the checker just drops what it banned."""
            if gemini is None:
                return None
            if "rows" not in library:
                from . import picture_catalogue
                from .shots import ShotSources

                library["sources"] = ShotSources(script, cache, widen=2)
                want = [max(1, round(max(0.5, sc.end - sc.start) / style["image_interval"])) for sc in narration.scenes]
                library["rows"] = picture_catalogue.build(script, library["sources"], gemini, want, extra_records)
            rows = library["rows"]
            return [[p for p in row if p not in banned] for row in rows] if rows else None

        def spares() -> List[str]:
            rows = library.get("rows") or []
            return [p for row in rows for p in row]

        def pick(banned=frozenset(), first: bool = False):
            from .picture_catalogue import no_repeats

            return no_repeats(_pick(banned, first), spares())

        def _pick(banned=frozenset(), first: bool = False):
            """Rank-then-pick: a pool of ~3 candidates per shot, judged together, best per scene (picture_ranker).
            Falls back to the inspector's order + the one-by-one vet when the checker is busy."""
            from .picture_ranker import rank_pictures

            insp = inspector if first else reset(inspector)
            if gemini is not None:
                gone = set(banned) | vetted_out
                pools = resolve_shots(script, narration, style, primary, cache, backup, extra_records, stock, inspector=insp,
                                      clips=clips, banned=gone, clip_scenes=clip_scenes, pool=3,
                                      draw_for=drawer, preferred=from_library(gone), sources=library.get("sources"))
                ranked = rank_pictures(script, pools, list(getattr(resolve_shots, "wanted", [])), gemini)
                if ranked is not None:
                    return ranked
                insp = reset(inspector)
            chosen = resolve_shots(script, narration, style, primary, cache, backup, extra_records, stock, inspector=insp,
                                   clips=clips, banned=set(banned) | vetted_out, clip_scenes=clip_scenes, draw_for=drawer)
            if gemini is not None:  # who is in each picture, checked BEFORE rendering
                from .visual_qa import vet_pictures

                out = vet_pictures(script, chosen, gemini)
                if out:
                    vetted_out.update(out)
                    chosen = resolve_shots(script, narration, style, primary, cache, backup, extra_records, stock,
                                           inspector=reset(inspector), clips=clips, banned=set(banned) | vetted_out,
                                           clip_scenes=clip_scenes, draw_for=drawer)
            return chosen

        shots = pick(first=True) if images else [[] for _ in scene_assets]
        image_rejections = list(getattr(resolve_shots, "rejections", []))
        if images:
            check_enough_pictures(script, shots, drawer.quota_hit, len(image_rejections))
        music_file = local_music or (Path(music_asset.path) if music_asset else None)
        beats = audio_library.beat_times(music_file) if music_file else []
        log(f"beat sync: {len(beats)} beats" if beats else "beat sync: off (no steady pulse)")
        renderer = CinematicRenderer(script, narration, style, shots, handle=channel.get("handle", ""), beats=beats)
        visual_qa = run_visual_qa(script, narration, style, renderer, gemini, channel, beats,
                                  lambda banned: pick(banned))
        renderer = visual_qa.pop("renderer", renderer)
        renderer, edit_director = direct_the_edit(script, narration, style, renderer, gemini, out)
        duration = renderer.duration  # + the gobble ending after the last word
    else:
        renderer = FrameRenderer(script, narration, handle=channel.get("handle", ""), sources_note=on_screen_sources,
                                 images=image_specs)
    thumb_t = min(narration.scenes[0].start + 0.9, narration.scenes[0].end - 0.1)
    renderer.frame(thumb_t, captions=False).save(out / "cover.jpg", quality=92)
    cover_info = None
    if cinematic and images:  # designed cover for the profile grid, picked by the quality checker
        try:
            from .cover import make_cover

            cover_info = make_cover(renderer, script, out, gemini, channel.get("handle", ""), cover_style)
        except Exception as exc:
            log(f"warning: cover design failed ({type(exc).__name__}: {exc}); using a video frame")

    if stills:
        for i, s in enumerate(narration.scenes):
            renderer.frame((s.start + s.end) / 2).save(out / f"still_{i + 1:02d}_{s.role}.jpg", quality=88)
        log(f"stills written to {out}")
        return {"out": str(out), "stills": True}

    sf.write(out / "voice.wav", narration.audio, narration.sample_rate)
    scene_starts, roles = [s.start for s in narration.scenes], [s.role for s in narration.scenes]
    sfx_track = None
    if cinematic:
        events = audio_library.sfx_events(scene_starts, roles, [sh.start for sh in renderer.shots], duration, style)
        sfx_track = audio_library.build_sfx_track(duration, events, script["id"], Path(out_root) / "_media_cache" / "audio", SFX_SR,
                                                  style=style)
        log(f"sfx: {len(events)} library effects ({style.get('sfx_palette', 'cinematic')}, {style['sfx_density']})" if sfx_track is not None else "sfx: synthesized")
    sfx_track = sfx_track if sfx_track is not None else build_sfx_track(duration, scene_starts, roles)
    host = getattr(renderer, "host", None)
    sounds = []
    if host is not None:  # the old sticker host: whisper sting at the open and the twist
        from .senpai_host import psst

        sounds = [(at, psst(SFX_SR)) for at in host.sound_times()]
    elif getattr(renderer, "eyes", None) is not None:  # Senpai's eyes: whispers in the pauses, gulp + chomp at the end
        sounds = senpai_sounds(renderer, narration)
    if sounds:
        sfx_track = np.array(sfx_track, dtype=np.float32, copy=True)
        for at, sting in sounds:
            k = int(at * SFX_SR)
            if 0 <= k < len(sfx_track):
                part = sting[: len(sfx_track) - k]
                if sfx_track.ndim > 1:
                    sfx_track[k:k + len(part)] += part[:, None]
                else:
                    sfx_track[k:k + len(part)] += part
    sf.write(out / "sfx.wav", sfx_track, SFX_SR)
    music = local_music or (Path(music_asset.path) if music_asset else None)
    log(f"mixing audio (music: {music_asset.credit() if music_asset else (music.name if music else 'none')})")
    # style music_gain_db: -10 dB ~ the classic 0.30 bed; reference Reels sit around -7 dB
    music_volume = 0.30 * 10 ** ((style["music_gain_db"] + 10) / 20) if cinematic else 0.30
    mix_audio(out / "voice.wav", out / "sfx.wav", music, duration, out / "mix.wav", music_volume=music_volume)

    t1 = time.time()
    log(f"rendering {int(duration * FPS)} frames")
    encode(renderer, out / "mix.wav", out / "video.mp4")
    log(f"encode done in {time.time() - t1:.1f}s")

    errors, warnings, summary = validate_video(str(out / "video.mp4"))
    final_shots = final_shot_inventory(renderer, narration)
    manifest = {
        "id": script["id"],
        "anime": script["anime"],
        "mode": script["mode"],
        "video": str(out / "video.mp4"),
        "cover": str(out / "cover.jpg"),
        "manifest": str(out / "manifest.json"),
        "final_assets": {
            "video": str(out / "video.mp4"),
            "cover": str(out / "cover.jpg"),
            "manifest": str(out / "manifest.json"),
            "timeline": str(out / "timeline.json"),
            "captions": str(out / "captions.srt"),
        },
        "thumb_offset_ms": int(thumb_t * 1000),
        "designed_cover": cover_info,
        "effects_used": getattr(renderer, "fx_used", []),
        "caption": "\n\n".join(x for x in (
            full_caption(script),
            # any drawn frame that made the final cut, primary or on-demand
            AI_DISCLOSURE if (any(a and a.kind == "ai_image" for a in scene_assets)
                              or any(house_style.is_ours(sh.source) for sh in getattr(renderer, "shots", []) if sh.source))
            else "",
            OFFICIAL_ART_NOTE if any(a and a.kind == "official_image" for a in scene_assets) else "",
            credits_text([a for a in scene_assets if a and a.kind == "image"], music_asset)) if x),
        "knowledge_ids": ids,
        "sources": sources_note,  # kept for fact-checking; not shown on the video by default
        "unverified_knowledge_ids": unverified,
        "missing_knowledge_ids": missing,
        "publishable": not errors and not unverified and not missing and bool(ids),
        "neurons_spent": getattr(drawer.generator, "spent", 0),
        # How many frames we drew because nothing real covered them, and whether drawing was possible at all.
        "frames_drawn": drawer.spent,
        "could_not_draw": bool(drawer.quota_hit),
        # Known from the shot list before a frame is rendered, and both are things the Editor marks a Reel
        # down for. Put them where the agents read, not only in a CI log nobody opens.
        "shots_boxed": final_shots["shots_boxed"],
        "scenes_short_of_pictures": getattr(resolve_shots, "short_scenes", []),
        "music": music_asset.to_dict() if music_asset else (music.name if music else None),
        "images": [a.to_dict() if a else None for a in scene_assets],
        "voice": voice,
        "voice_engine": narrator.backend,  # qwen | pocket | chatterbox | kokoro | edge | aura: the scoreboard's "engine" arm
        "voice_engines_skipped": narrator.skipped,
        "voice_credit": narrator.credit,  # licence credit for the YouTube description only ('' for most engines)
        "style": style,
        "image_rejections": image_rejections,
        "picture_hashes": picture_hashes(renderer) if cinematic else [],
        "visual_qa": visual_qa,
        "edit_director": edit_director,
        "gemini_calls": _gemini_calls(),
        "shots": final_shots["shots"] if cinematic else None,
        "final_shots": final_shots["final_shots"] if cinematic else [],
        "validation": {"errors": errors, "warnings": warnings, "summary": summary},
        "render_seconds": round(time.time() - t0, 1),
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Render an Instagram Reel from a script JSON")
    parser.add_argument("script")
    parser.add_argument("--out", default="output")
    parser.add_argument("--voice")
    parser.add_argument("--speed", type=float)
    parser.add_argument("--stills", action="store_true", help="only render preview stills")
    parser.add_argument("--no-images", action="store_true", help="typographic layout only")
    parser.add_argument("--no-music", action="store_true")
    args = parser.parse_args(argv)
    try:
        manifest = render(args.script, args.out, args.voice, args.speed, args.stills,
                          images=not args.no_images, music=not args.no_music)
    except (ScriptError, FileNotFoundError, RuntimeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(manifest, indent=2, ensure_ascii=False))
    if manifest.get("validation", {}).get("errors"):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
