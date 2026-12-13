"""The picture library: every source scanned, every picture LOOKED AT and described once, then matched to the script.

Why (owner, 10 Dec 2026)
------------------------
Pictures used to be collected scene by scene, source by source, and each scene stopped collecting as soon as its pool was
full - so most sources were never looked at, and a picture was only ever judged against the one sentence it was fetched
for. Titles and file names say little ("Itachi's Genjutsu.PNG"); the picture itself says everything.

Now, before a Reel is cut:
1. harvest() pulls candidates from EVERY source for everyone and every moment the Reel talks about - fan wiki (character
   galleries, event pages), AniList, MyAnimeList, Kitsu, Shikimori, Bangumi, TMDB, and the keyed Google Images search
   for a described moment - round-robin, so every source contributes. Duplicates are dropped by visual fingerprint.
2. describe() shows the ones we have never seen to Gemini on numbered contact sheets (72 a call) and stores, per
   picture: who is in it, what is happening, the arc / era, the shot type, the mood, where the main face or subject is,
   and any quality problem. Stored by fingerprint in assets/picture_memory (committed after every run), so a picture
   is described once, ever - the second Reel on a show costs almost nothing.
3. match() gives one text-only call the script's scenes and the whole described library and gets back, per scene, the
   best pictures in order. Those lead each scene's pool; the ranker still checks them with its own eyes.

The renderer uses the same descriptions for the camera (video/camera.py): it knows where the face is and what kind of
shot it is, so the move ends on the subject instead of sweeping corner to corner.

Budget: about 2-4 Gemini calls for a show we have never covered, about 1 (the match) for a show we know. The three
Gemini keys are separate free allowances (limits are per project: aistudio.google.com/docs/rate-limits).
"""

from __future__ import annotations

import json
import re
import sys
from itertools import zip_longest
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Optional, Tuple

MAX_CANDIDATES = 180     # pictures looked at per Reel (new ones are described; known ones are free)
PER_CALL = 72            # 6 contact sheets of 12
MAX_DESCRIBE_CALLS = 3
MIN_SIDE = 400           # resolve_shots never uses smaller pictures either
SHOT_TYPES = ("close-up", "medium", "wide", "group", "action", "setting", "object")
BAD_QUALITY = ("cover", "text", "lowres", "watermark", "merch", "collage", "photo")

DESCRIBE_PROMPT = """You are the picture librarian of "Unsent", an anime Reels channel. These are candidate pictures for
Reels about {anime}. Look at each numbered picture itself (ignore any file name) and describe it so an editor who cannot
see it can pick it for the right sentence.
For EVERY picture return:
- "characters": the characters you recognise, by full name (empty list if none or unsure - never guess).
- "what": one plain sentence of what is happening or shown (e.g. "Itachi's crow with a Sharingan eye perched on Naruto's
  shoulder", "Shikamaru kneels in the exam arena, forfeiting to Temari").
- "period": the arc, era or age you can tell (e.g. "Part I Chunin Exams", "Shippuden war", "Boruto era, adults"), or "".
- "shot": one of close-up, medium, wide, group, action, setting, object.
- "mood": one or two words (tense, sad, funny, triumphant, calm, dark...).
- "focus": [x, y] - where the main face or subject is, as fractions 0-1 of the picture's width and height.
- "quality": null, or one of cover (book/volume/poster with title), text (mostly text, OR a title card, logo, episode
  title or big lettering laid over the picture, in any language), lowres (blurry/pixelated),
  watermark (another creator's logo or burned-in subtitles), merch, collage (several panels/pictures in one), photo
  (anything not drawn: a real-world photo, the live-action series or film, cosplay, real people, figures).
Return ONLY JSON: {{"pictures": [{{"n": number, "characters": [str], "what": str, "period": str, "shot": str,
"mood": str, "focus": [x, y], "quality": str|null}}]}}"""

MATCH_PROMPT = """You are the photo editor of "Unsent", cutting a Reel about {anime}.
The Planner's direction: {direction}
Below are the Reel's scenes - the sentence spoken over each and the shots the Visual Director asked for - and the
picture library: every picture we have for this show, described by someone who looked at it.
For EACH scene list the pictures that best show what that sentence says, best first, up to {per_scene} per scene, each
with a fit 0-10:
- 9-10: exactly the moment / character / thing the sentence names; 6-8: the right character or clearly related.
- The right character in the WRONG period (older, a sequel, a later arc) when the sentence is about a specific time is
  at most 4. A different character from the one the sentence names is 0-2. Skip anything with a quality problem.
- Only list pictures with fit 6 or more. Never give one picture to two scenes.
- Inside a scene prefer different shot types (a close-up and a wide) over two of the same.
- Scene 1 is the hook: its first picture must stop a thumb - a striking face or action that fits the sentence.
- A picture marked SMALL is shown boxed on a blurred background, which viewers read as cheap: prefer one that fills
  the screen whenever it fits about as well.
Scenes:
{scenes}
Library:
{library}
Return ONLY JSON: {{"scenes": [{{"scene": n, "pictures": [{{"p": number, "fit": 0-10}}]}}]}}"""


def log(msg: str) -> None:
    print(f"[library] {msg}", file=sys.stderr, flush=True)


# ------------------------------------------------------------------ descriptions (stored in picture memory)

def fingerprint(path: str) -> Optional[int]:
    from PIL import Image

    from .image_check import dhash

    try:
        with Image.open(path) as im:
            return dhash(im.convert("RGB"))
    except Exception:
        return None


REPEAT_BITS = 8  # of 64 dhash bits: the same picture re-saved, resized or from another site


def no_repeats(scenes: List[List[str]], spares: Iterable[str] = ()) -> List[List[str]]:
    """No picture twice in one Reel (owner, 11 Dec: "I don't want repeated shots"; the Black Clover test showed the
    same Lucifero art 3 times - three copies from different sites). A repeat is the same file or a near-identical
    picture. A scene left with nothing takes an unused spare; only when none is left does it keep one repeat."""
    from .clips import is_clip
    from .image_check import hamming

    seen: List[int] = []
    used = set()

    def repeat(path: str, fp: Optional[int]) -> bool:
        return path in used or (fp is not None and any(hamming(fp, s) <= REPEAT_BITS for s in seen))

    def take(path: str, fp: Optional[int]) -> None:
        used.add(path)
        if fp is not None:
            seen.append(fp)

    spare_list = list(dict.fromkeys(spares))
    out: List[List[str]] = []
    dropped = 0
    for paths in scenes:
        keep: List[str] = []
        for path in paths or []:
            if not path or is_clip(path):
                keep.append(path)
                continue
            fp = fingerprint(path)
            if repeat(path, fp):
                dropped += 1
                continue
            keep.append(path)
            take(path, fp)
        if paths and not keep:
            for spare in spare_list:
                fp = fingerprint(spare)
                if not repeat(spare, fp):
                    keep = [spare]
                    take(spare, fp)
                    break
            else:
                keep = [paths[0]]
        out.append(keep)
    if dropped:
        log(f"no repeats: {dropped} repeated picture(s) taken out")
    return out


def described(entry: Optional[dict]) -> bool:
    return bool(entry and entry.get("what"))


def clean(row: dict) -> dict:
    """A Gemini row -> the stored description (strict types; anything odd becomes empty)."""
    focus = row.get("focus")
    try:
        fx, fy = (min(1.0, max(0.0, float(v))) for v in focus[:2])
    except (TypeError, ValueError, IndexError):
        fx, fy = 0.5, 0.4
    shot = str(row.get("shot") or "").strip().lower()
    quality = str(row.get("quality") or "").strip().lower()
    chars = row.get("characters") if isinstance(row.get("characters"), list) else []
    return {"characters": [str(c)[:40] for c in chars][:5], "what": str(row.get("what") or "")[:200],
            "period": str(row.get("period") or "")[:60], "shot": shot if shot in SHOT_TYPES else "",
            "mood": str(row.get("mood") or "")[:30], "focus": [round(fx, 3), round(fy, 3)],
            "quality": quality if quality in BAD_QUALITY else ""}


def info(path: Optional[str]) -> Optional[dict]:
    """The stored description of a picture (by fingerprint), or None. Used by the renderer's camera."""
    if not path:
        return None
    key = str(path)
    if key in _INFO:
        return _INFO[key]
    from .picture_ranker import memory

    entry = memory().lookup(fingerprint(key))
    _INFO[key] = entry if described(entry) else None
    return _INFO[key]


_INFO: Dict[str, Optional[dict]] = {}
FRESH: set = set()   # pictures described by this process (with the portraits), not just recalled from the memory
_SOURCES: Dict[str, dict] = {}


def remember_source(path: str, url: str, provider: str = "") -> None:
    """Keep the original image URL alongside its downloaded file for the render report."""
    if path and url:
        from urllib.parse import urlparse

        host = urlparse(url).hostname or ""
        _SOURCES[str(path)] = {"provider": provider or host, "url": url}


def source_for(path: Optional[str]) -> Optional[dict]:
    return dict(_SOURCES[str(path)]) if path and str(path) in _SOURCES else None


MAX_REFS = 12   # one contact sheet of reference portraits


def reference_items(refs: Optional[Dict[str, str]]) -> List[Tuple[str, str]]:
    """[("R1", path), ...] for the portraits that exist, at most one sheet."""
    out = []
    for name, path in (refs or {}).items():
        if name and path and Path(path).exists():
            out.append((f"R{len(out) + 1}", path))
        if len(out) >= MAX_REFS:
            break
    return out


def identify_text(cast: Iterable[str], refs: Optional[Dict[str, str]]) -> str:
    """How Gemini may name people: by a reference portrait or the picture's source, never by guessing from a cast list."""
    named = [n for n, p in (refs or {}).items() if n and p and Path(p).exists()][:MAX_REFS]
    out = ""
    if named:
        out += ("\nReference portraits (official character art), on the last sheet: "
                + "; ".join(f"R{i + 1} = {n}" for i, n in enumerate(named)) + ".")
    names = [c for c in dict.fromkeys(cast or ()) if c][:40]
    if names:
        out += "\nCharacters of this show (for spelling): " + ", ".join(names) + "."
    out += ("\nNAMING (most important): put a name in \"characters\" ONLY when that face, hair colour and outfit clearly "
            "match the reference portrait of that character, or the picture's source below names them and the picture "
            "matches. A character with no portrait and no source is named only if unmistakable. When in doubt leave the "
            "name out and say how they look in \"what\" (e.g. \"a brown-haired maid\"): a wrong name puts the wrong "
            "person on screen. Use a name in \"what\" only if it is in \"characters\".")
    return out


def describe(paths: List[str], gemini, anime: str, max_calls: int = MAX_DESCRIBE_CALLS,
             hints: Optional[Dict[str, str]] = None, cast: Iterable[str] = (), refs: Optional[Dict[str, str]] = None,
             fresh: bool = False) -> int:
    """Describe every picture we have never seen (contact sheets, 72 a call). Returns how many were described now.
    `hints`: path -> where it came from ("from Ran Mouri's gallery"); `cast`: the show's characters. Both help Gemini
    name lesser-known characters, which it otherwise leaves out (13 Dec: most Magical Explorer pictures had none).
    `refs`: name -> a portrait of that character from their official art (AniList). A character is named only when the
    picture matches a portrait or its source names them: with the cast list alone Gemini guessed (13 Dec: a brown-haired
    maid was "Nia Liston", who has silver hair, and the visual check held nearly every Reel for the wrong person).
    `fresh`: describe again even when the picture memory already has a description (one made before the portraits)."""
    from .picture_ranker import COLS, TILE, contact_sheets, memory
    from .visual_qa import jpeg_part

    mem = memory()
    new: List[Tuple[str, int]] = []
    for path in paths:
        h = fingerprint(path)
        if h is None:
            continue
        known = mem.lookup(h)
        if described(known) and not fresh:
            _INFO[path] = known
        else:
            new.append((path, h))
    done = 0
    for start in range(0, len(new), PER_CALL):
        if start // PER_CALL >= max_calls or gemini is None:
            break
        batch = new[start:start + PER_CALL]
        prompt = DESCRIBE_PROMPT.format(anime=anime)
        prompt += identify_text(cast, refs)
        noted = [f"{n + 1}: {hints[p]}" for n, (p, _) in enumerate(batch) if hints and hints.get(p)]
        if noted:
            prompt += ("\nWhere some pictures came from (a hint, not proof: name the person only if the picture shows "
                       "them): " + "; ".join(noted) + ".")
        parts = [{"text": prompt}]
        for k, sheet in enumerate(contact_sheets([(n + 1, p) for n, (p, _) in enumerate(batch)])):
            parts.append({"text": f"Contact sheet {k + 1}"})
            parts.append(jpeg_part(sheet, width=COLS * TILE))
        ref_items = reference_items(refs)
        if ref_items:
            parts.append({"text": "Reference portraits (tiles R1, R2...; these are NOT pictures to describe)"})
            for sheet in contact_sheets(ref_items):
                parts.append(jpeg_part(sheet, width=COLS * TILE))
        result = gemini.json(parts)
        rows = result.get("pictures") if isinstance(result, dict) else None
        if not isinstance(rows, list):
            log("describing pictures unavailable (Gemini busy); matching on what we already know")
            break
        for row in rows:
            try:
                n = int(row.get("n"))
            except (TypeError, ValueError, AttributeError):
                continue
            if not 1 <= n <= len(batch):
                continue
            path, h = batch[n - 1]
            entry = clean(row)
            shows = ", ".join(entry["characters"]) or entry["what"][:60]
            mem.save_details(h, shows, anime, entry)
            _INFO[path] = mem.lookup(h)
            FRESH.add(str(path))
            done += 1
    return done


# ------------------------------------------------------------------ harvest (every source)

def round_robin(streams: Iterable[Iterator[str]]) -> Iterator[str]:
    """One from each source in turn, so a long first source cannot crowd out the rest."""
    live = [iter(s) for s in streams]
    while live:
        nxt = []
        for s in live:
            try:
                yield next(s)
                nxt.append(s)
            except StopIteration:
                continue
            except Exception as exc:  # one source failing never stops the others
                log(f"a picture source failed ({type(exc).__name__}); carrying on with the rest")
        live = nxt


def wanted_subjects(script: dict, extra_records: Optional[List[dict]] = None) -> Tuple[List[str], List[str]]:
    """(people / things the Reel names, moments its shots describe)."""
    from .shots import named_in, record_characters

    subjects: List[str] = []
    moments: List[str] = []
    narration = " ".join(str(sc.get("narration") or "") for sc in script.get("scenes") or [])
    for scene in script.get("scenes") or []:
        for shot in scene.get("shots") or []:
            if isinstance(shot, dict):
                subjects.append(str(shot.get("subject") or ""))
                moments.append(str(shot.get("scene") or ""))
        subjects.append(str(scene.get("image_subject") or ""))
        subjects += named_in(narration, record_characters(scene, extra_records))
    anime = script.get("anime", "")
    subjects = [s for s in dict.fromkeys(x.strip() for x in subjects) if s and s != anime]
    moments = [m for m in dict.fromkeys(x.strip() for x in moments) if m]
    return subjects, moments


def episode_pictures(script: dict, sources) -> List[str]:
    """Stills of the very episode a current-season Reel tells: its fan wiki episode page and gallery."""
    ep = script.get("episode") or {}
    official: List[str] = []
    try:  # the studio's own frames of this episode (official site story page) lead: 4-10 a week, the day it airs
        from .official_stills import episode_stills

        official = episode_stills(ep["show"], int(ep["number"]), Path(sources.cache) / "official")
        log(f"episode {ep.get('number')}: {len(official)} official stills")
    except Exception as exc:
        log(f"official stills unavailable ({type(exc).__name__})")
    return official + _fan_wiki_pictures(ep, sources)


def _fan_wiki_pictures(ep: dict, sources) -> List[str]:
    try:
        from pipeline.episodes import fan_wiki_episode_page

        found = fan_wiki_episode_page({"name": ep["show"], "aliases": ep.get("aliases") or []}, int(ep["number"]),
                                      int(ep["aired_at"]))
        if not found:
            log(f"no fan wiki page for {ep.get('show')} episode {ep.get('number')}")
            return []
        wiki, page, _ = found
        paths = [str(p) for p in wiki.page_pictures(page, Path(sources.cache), limit=16)]
        log(f"episode {ep['number']} page {page!r}: {len(paths)} stills")
        return paths
    except Exception as exc:
        log(f"episode stills unavailable ({type(exc).__name__}: {str(exc)[:120]})")
        return []


def harvest(script: dict, sources, extra_records: Optional[List[dict]] = None, banned: Iterable[str] = (),
            limit: int = MAX_CANDIDATES) -> List[str]:
    """Candidate pictures from every source, fingerprint-deduplicated, technically usable, at most `limit`."""
    from PIL import Image

    from .clips import is_clip
    from .image_check import technical
    from .reject_list import MATCH_BITS, hamming

    subjects, moments = wanted_subjects(script, extra_records)
    streams: List[Iterator[str]] = [iter(episode_pictures(script, sources))] if script.get("episode") else []
    streams += [sources.for_scene(m) for m in moments]
    streams += [sources.for_subject(s) for s in subjects]
    streams.append(iter(sources.general()))
    banned = set(banned or ())
    seen: List[int] = []
    out: List[str] = []
    for path in round_robin(streams):
        if len(out) >= limit:
            break
        if not path or path in out or path in banned or is_clip(path):
            continue
        try:
            with Image.open(path) as im:
                im = im.convert("RGB")
                if min(im.size) < MIN_SIDE or technical(im):
                    continue
        except Exception:
            continue
        h = fingerprint(path)
        if h is None or any(hamming(h, k) <= MATCH_BITS for k in seen):
            continue
        seen.append(h)
        out.append(path)
    log(f"harvested {len(out)} distinct pictures from every source for {len(subjects)} subjects, {len(moments)} moments")
    return out


# ------------------------------------------------------------------ match

def library_lines(paths: List[str]) -> Tuple[List[str], Dict[int, str]]:
    lines, numbers = [], {}
    for path in paths:
        e = info(path)
        if not e or e.get("quality"):
            continue
        n = len(numbers) + 1
        numbers[n] = path
        who = ", ".join(e.get("characters") or []) or "no named character"
        from .picture_ranker import framed

        size = " | SMALL: shown boxed, use only if nothing that fills the screen fits" if framed(path) else ""
        lines.append(f"P{n}: {who} | {e.get('what', '')} | period: {e.get('period') or '?'} | {e.get('shot') or '?'}, "
                     f"{e.get('mood') or ''}{size}")
    return lines, numbers


def match(script: dict, paths: List[str], gemini, wanted: List[int]) -> Optional[List[List[str]]]:
    """Per scene, the library's best pictures in order (text-only call). None when Gemini cannot answer."""
    lines, numbers = library_lines(paths)
    if not lines or gemini is None:
        return None
    scenes = script.get("scenes") or []
    scene_lines = []
    for i, sc in enumerate(scenes):
        asks = "; ".join(f"{s.get('subject') or ''}: {s.get('scene') or ''}".strip(": ")
                         for s in (sc.get("shots") or []) if isinstance(s, dict))
        scene_lines.append(f"Scene {i + 1}: \"{str(sc.get('narration') or '')[:240]}\"" + (f" (shots asked: {asks[:240]})" if asks else ""))
    direction = script.get("direction") or {}
    brief = " ".join(str(direction.get(k) or "") for k in ("topic", "brief")).strip() or "(none)"
    per_scene = max(3, 2 * max(wanted or [1]))
    result = gemini.json([{"text": MATCH_PROMPT.format(anime=script.get("anime", ""), direction=brief[:600],
                                                       scenes="\n".join(scene_lines), library="\n".join(lines),
                                                       per_scene=per_scene)}])
    rows = result.get("scenes") if isinstance(result, dict) else None
    if not isinstance(rows, list):
        log("matching unavailable (Gemini busy); the scene-by-scene search fills the Reel")
        return None
    out: List[List[str]] = [[] for _ in scenes]
    used = set()
    for row in rows:
        try:
            si = int(row.get("scene")) - 1
        except (TypeError, ValueError, AttributeError):
            continue
        if not 0 <= si < len(scenes):
            continue
        picks = sorted((p for p in row.get("pictures") or [] if isinstance(p, dict)),
                       key=lambda p: -float(p.get("fit") or 0))
        for p in picks:
            try:
                n, fit = int(str(p.get("p")).lstrip("Pp")), float(p.get("fit") or 0)
            except (TypeError, ValueError):
                continue
            path = numbers.get(n)
            if path and fit >= 6 and path not in used:
                out[si].append(path)
                used.add(path)
    log("matched from the library: " + ", ".join(f"scene {i + 1} {len(r)}" for i, r in enumerate(out)))
    return out


def build(script: dict, sources, gemini, wanted: List[int], extra_records: Optional[List[dict]] = None,
          banned: Iterable[str] = ()) -> Optional[List[List[str]]]:
    """harvest -> describe -> match. Per scene, the pictures to lead its pool with; None if nothing could be matched."""
    try:
        paths = harvest(script, sources, extra_records, banned)
        if not paths:
            return None
        fresh = describe(paths, gemini, script.get("anime", ""))
        log(f"library: {len(paths)} pictures, {fresh} described now, {sum(1 for p in paths if info(p))} described in all")
        return match(script, paths, gemini, wanted)
    except Exception as exc:  # the library is an improvement, never a new way for a Reel to fail
        log(f"library unavailable ({type(exc).__name__}: {str(exc)[:160]}); using the scene-by-scene search")
        return None
