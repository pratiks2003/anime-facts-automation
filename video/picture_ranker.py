"""Rank-then-pick: every candidate picture for every scene is judged together, then each scene gets its best one.

Old way: take picture 1; if a checker rejects it, take picture 2 (never compared, never re-checked).
New way:
1. resolve_shots collects a POOL (about 3x the stills each scene needs), already filtered by the free local
   Inspector (covers, text, photos, duplicates, the permanent reject list).
2. ONE quality-checker call sees all candidates as numbered contact sheets next to each scene's sentence and
   returns, per picture: who / what it shows, a fit score 0-10 for its sentence, and a cheap flag.
3. Each scene gets its highest-scoring pictures (no picture used twice). A scene whose best fit is poor gets a
   neutral earlier picture instead of a wrong character.
4. What each picture shows is saved in the picture memory (by visual fingerprint), so the next Reel already knows
   "this is Nico Robin" and the Planner can see how many pictures a character really has.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

TILE = 256
COLS, ROWS = 4, 3
MAX_PICTURES = 72          # 6 contact sheets per call
GOOD_FIT, MIN_FIT = 6, 4   # >= GOOD_FIT preferred; below MIN_FIT never shown
FRAMED_PENALTY = 1.5       # a picture that cannot fill the screen (boxed on a blurred copy) loses this much fit
MEMORY_DIR = Path(__file__).resolve().parent.parent / "assets" / "picture_memory"

PROMPT = """You are the photo editor of "Senpai Secrets", picking pictures for a Reel about {anime}.
The Planner's direction: {direction}
Below are the Reel's scenes (with the sentence spoken over each) and numbered candidate pictures on contact sheets.
Every picture is a candidate for ONE scene (given in the list). For EVERY picture return:
- "shows": the main character(s) you recognise, or what it shows if no character (e.g. "Nico Robin", "Arlong Park",
  "the Straw Hats", "a ship at sea"). Be precise; say "unknown character" if unsure.
- "fit": 0-10, how well it fits ITS scene's sentence: 9-10 = exactly the character / moment named; 6-8 = right
  character or clearly related; 3-5 = generic but harmless (no wrong main character); 0-2 = WRONG character for a
  sentence about someone else, another show, live action, unsafe.
  When the sentence names a character, a picture whose main character is ANYONE ELSE is 0-2 - even a teammate from
  the same squad or show (a Reel about Yami opened on Zora Ideale for 8 seconds). Look at the face, hair and outfit;
  if you are not sure it is the named character, say "unknown character" and score it 3.
  The right character in the WRONG period is not a fit: when the sentence or direction is about a particular arc,
  event or age (e.g. a teen exam match), a picture of the same characters older, in a sequel or a much later arc
  (adults, their children, a wedding) is at most 4 - a Reel about Shikamaru's Part I exam opened on him married.
  Say the period in "shows" when you can tell (e.g. "Shikamaru and Temari as adults, Boruto era").
- "cheap": "cover" (book / volume / magazine cover, poster with big title), "text" (mostly text), "repeat" (same art
  as another candidate), "lowres" or null.
Scenes:
{scenes}
Pictures:
{pictures}
Return ONLY JSON: {{"pictures": [{{"n": number, "shows": str, "fit": 0-10, "cheap": str|null}}]}}"""


def log(msg: str) -> None:
    print(f"[ranker] {msg}", file=sys.stderr, flush=True)


# ------------------------------------------------------------------ picture memory

class PictureMemory:
    """fingerprint -> what the picture shows (one JSONL per run, committed by reel.yml)."""

    def __init__(self, root: Path = MEMORY_DIR, run_id: str = "local"):
        self.root = Path(root)
        self.run_file = self.root / f"{re.sub(r'[^A-Za-z0-9_-]', '_', run_id)}.jsonl"
        self.known: Dict[int, dict] = {}
        if self.root.exists():
            for f in sorted(self.root.glob("*.jsonl")):
                for line in f.read_text(encoding="utf-8").splitlines():
                    try:
                        e = json.loads(line)
                        self.known[int(e["h"], 16)] = e
                    except (ValueError, KeyError):
                        continue

    def lookup(self, h: Optional[int]) -> Optional[dict]:
        if h is None:
            return None
        if h in self.known:
            return self.known[h]
        from .reject_list import MATCH_BITS, hamming

        for k, e in self.known.items():
            if hamming(h, k) <= MATCH_BITS:
                return e
        return None

    def save_details(self, h: Optional[int], shows: str, anime: str, details: dict) -> None:
        """The library's full description of a picture (video/picture_catalogue.py). Replaces a short "shows" entry:
        a picture first met by the ranker gets its description the first time the library looks at it."""
        if h is None:
            return
        old = self.known.get(h) or {}
        if old.get("what"):
            return
        entry = {"h": format(h, "016x"), "shows": str(shows or old.get("shows") or "")[:80],
                 "anime": str(anime)[:60], **details}
        self.root.mkdir(parents=True, exist_ok=True)
        with self.run_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        self.known[h] = entry

    def save(self, h: Optional[int], shows: str, anime: str) -> None:
        if h is None or not shows or self.lookup(h):
            return
        entry = {"h": format(h, "016x"), "shows": str(shows)[:80], "anime": str(anime)[:60]}
        self.root.mkdir(parents=True, exist_ok=True)
        with self.run_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        self.known[h] = entry


def inventory(mem: Optional["PictureMemory"] = None, top: int = 25) -> Dict[str, Dict[str, int]]:
    """Known good pictures per show and subject, e.g. {"One Piece": {"nico robin": 14, ...}} (for the Planner)."""
    mem = mem or memory()
    out: Dict[str, Dict[str, int]] = {}
    for e in mem.known.values():
        anime, shows = str(e.get("anime") or "?"), str(e.get("shows") or "").strip().lower()
        if shows and "unknown" not in shows:
            out.setdefault(anime, {})
            out[anime][shows] = out[anime].get(shows, 0) + 1
    return {a: dict(sorted(s.items(), key=lambda kv: -kv[1])[:top]) for a, s in out.items()}


def memory() -> PictureMemory:
    import os

    global _MEMORY
    try:
        return _MEMORY
    except NameError:
        _MEMORY = PictureMemory(run_id=os.environ.get("REEL_ID") or "local")
        return _MEMORY


# ------------------------------------------------------------------ ranking

def framed(path: str) -> bool:
    """Would the renderer show this boxed on a blurred copy of itself (too small / wrong shape to fill the frame)?"""
    from PIL import Image

    from .clips import is_clip
    from .image_check import full_bleed_ok

    if not path or is_clip(path):
        return False
    try:
        with Image.open(path) as im:
            return not full_bleed_ok(*im.size)
    except Exception:
        return False


def contact_sheets(items: List[Tuple[int, str]]):
    """[(number, path)] -> list of PIL images with numbered tiles (12 per sheet)."""
    from PIL import Image, ImageDraw, ImageOps

    from .visuals import font

    sheets = []
    per = COLS * ROWS
    for start in range(0, len(items), per):
        chunk = items[start:start + per]
        sheet = Image.new("RGB", (COLS * TILE, ROWS * TILE), (0, 0, 0))
        d = ImageDraw.Draw(sheet)
        for k, (n, path) in enumerate(chunk):
            try:
                with Image.open(path) as im:
                    tile = ImageOps.fit(ImageOps.exif_transpose(im).convert("RGB"), (TILE, TILE))
            except Exception:
                continue
            x, y = (k % COLS) * TILE, (k // COLS) * TILE
            sheet.paste(tile, (x, y))
            d.rectangle([x, y, x + 54, y + 40], fill=(0, 0, 0))
            d.text((x + 27, y + 20), str(n), font=font("Poppins-Bold.ttf", 28), fill=(255, 220, 0), anchor="mm")
        sheets.append(sheet)
    return sheets


def is_clip(path: str) -> bool:
    return Path(path).is_dir()


def rank_pictures(script: dict, pools: List[List[str]], wanted: List[int], gemini) -> Optional[List[List[str]]]:
    """pools: per scene, clips + candidate stills (best source first). wanted: stills+clips each scene should get.
    Returns the chosen pictures per scene, or None when the checker is unavailable (caller keeps the old order)."""
    from .image_check import dhash
    from .reject_list import shared as rejects

    if gemini is None:
        return None
    scenes = script.get("scenes") or []
    mem = memory()
    items: List[Tuple[int, int, str]] = []  # (number, scene index, path)
    seen = set()
    for si, pool in enumerate(pools):
        for path in pool:
            if is_clip(path) or path in seen:
                continue
            seen.add(path)
            items.append((len(items) + 1, si, path))
    items = items[:MAX_PICTURES]
    if not items:
        return None
    hashes: Dict[str, Optional[int]] = {}
    for _, _, path in items:
        try:
            from PIL import Image

            with Image.open(path) as im:
                hashes[path] = dhash(im.convert("RGB"))
        except Exception:
            hashes[path] = None
    direction = script.get("direction") or {}
    brief = " ".join(str(direction.get(k) or "") for k in ("topic", "brief")).strip() or "(none)"
    scene_lines = "\n".join(f"Scene {i + 1}: \"{str(sc.get('narration') or '')[:220]}\"" for i, sc in enumerate(scenes))
    picture_lines = []
    for n, si, path in items:
        known = mem.lookup(hashes.get(path))
        hint = ""
        if known and known.get("what"):
            hint = f" (library: {', '.join(known.get('characters') or []) or 'no named character'} - {known['what']}" \
                   + (f"; {known['period']}" if known.get("period") else "") + ")"
        elif known:
            hint = f" (earlier check: shows {known['shows']})"
        picture_lines.append(f"Picture {n} -> scene {si + 1}{hint}")
    from .visual_qa import jpeg_part

    parts = [{"text": PROMPT.format(anime=script.get("anime", ""), direction=brief[:700], scenes=scene_lines,
                                    pictures="\n".join(picture_lines))}]
    for k, sheet in enumerate(contact_sheets([(n, p) for n, _, p in items])):
        parts.append({"text": f"Contact sheet {k + 1}"})
        parts.append(jpeg_part(sheet, width=COLS * TILE))
    result = gemini.json(parts)
    if not isinstance(result, dict) or not isinstance(result.get("pictures"), list):
        log("picture ranking unavailable (checker busy); keeping the inspector's order")
        return None
    verdicts: Dict[int, dict] = {}
    for row in result["pictures"]:
        try:
            verdicts[int(row.get("n"))] = row
        except (TypeError, ValueError):
            continue
    scored: Dict[int, List[Tuple[float, str]]] = {}
    for n, si, path in items:
        v = verdicts.get(n) or {}
        try:
            fit = float(v.get("fit"))
        except (TypeError, ValueError):
            fit = 5.0  # unjudged: harmless middle
        cheap = str(v.get("cheap") or "").lower()
        if cheap in ("cover", "text", "lowres"):
            fit = min(fit, 2.0)
        elif cheap == "repeat":
            fit -= 2
        shows = str(v.get("shows") or "")
        if shows and "unknown" not in shows.lower():
            mem.save(hashes.get(path), shows, script.get("anime", ""))
        subject = subject_of(scenes, si)
        if wrong_character(scenes[si] if si < len(scenes) else {}, subject, shows):
            fit = min(fit, 2.0)
        if fit < MIN_FIT and path:  # remembered: never offered again for this subject (or at all, for covers)
            reason = f"cover / text: {shows}" if cheap in ("cover", "text") else f"ranked {fit:.0f}/10 for this scene - shows {shows}"
            rejects().add(path, reason, subject=subject, shows=shows, anime=script.get("anime", ""), h=hashes.get(path))
        scored.setdefault(si, []).append((fit, path))
    chosen = assign(pools, wanted, scored)
    log("ranked " + str(len(items)) + " pictures: " + ", ".join(
        f"scene {i + 1} best {max((f for f, _ in scored.get(i, [])), default=0):.0f}" for i in range(len(pools))))
    return chosen


NAME = re.compile(r"\b[A-Z][a-z]+(?:[-'][A-Za-z]+)?\b")


def _name_tokens(text: str) -> set:
    from .pronounce import COMMON, is_ordinary_english

    return {w.lower() for w in NAME.findall(text or "") if w not in COMMON and not is_ordinary_english(w) and len(w) > 2}


def wrong_character(scene: dict, subject: str, shows: str) -> bool:
    """Code backstop for the checker: the line names a character and the picture shows a different, named one.

    Only for character scenes, and only when the checker named who it sees: "Zora Ideale" over "Before Yami led the
    Black Bulls" is wrong; "Yami Sukehiro", "the Black Bulls" or "unknown character" are not judged here.
    """
    if not shows or "unknown" in shows.lower() or scene.get("image_style") == "scene":
        return False
    seen = _name_tokens(shows)
    wanted = _name_tokens(str(scene.get("narration") or "")) | _name_tokens(subject)
    named_in_line = _name_tokens(str(scene.get("narration") or ""))
    return bool(seen and named_in_line and not (seen & wanted))


def subject_of(scenes: list, index: int) -> str:
    from .visual_qa import scene_subject

    return scene_subject(scenes, index)


def assign(pools: List[List[str]], wanted: List[int], scored: Dict[int, List[Tuple[float, str]]]) -> List[List[str]]:
    """Each scene: its clips, then its best stills in rank order - if the 1st is used or fails, the 2nd, then the 3rd.

    Never the same picture twice (owner, 10 Dec). When a scene runs short of fitting pictures it takes, in order:
    an unused drawn frame from anywhere in the Reel (ours, generic - it fits any line), then fewer, longer shots.
    Only a scene left with nothing at all reuses a picture, and never the one just shown.
    """
    from .house_style import is_ours

    used = set()
    out: List[List[str]] = []
    best_overall: List[Tuple[float, str]] = sorted((x for rows in scored.values() for x in rows if x[0] >= GOOD_FIT),
                                                   reverse=True)
    drawn_spares = [p for _, p in best_overall if is_ours(p)]
    for si, pool in enumerate(pools):
        clips = [p for p in pool if is_clip(p)]
        need = max(1, wanted[si] if si < len(wanted) else 1)
        stills_needed = max(0, need - len(clips)) if clips else need
        picks = []
        # 1st, 2nd, 3rd... by rank; on an equal score a real picture goes before a drawn one (owner, 10 Dec)
        # A picture shown boxed on a blurred copy ranks FRAMED_PENALTY lower: an equal one that fills the screen wins,
        # a framed one still plays when it is clearly the better fit (10 Dec: 7-14 boxed shots in a scene dragged a
        # test Reel from 9 to 5). Order only - the fit bars below use the checker's own score.
        for fit, path in sorted(scored.get(si, []), key=lambda x: (x[0] - (FRAMED_PENALTY if framed(x[1]) else 0),
                                                                    not is_ours(x[1]), x[1]), reverse=True):
            if len(picks) >= stills_needed:
                break
            if fit >= MIN_FIT and path not in used:
                picks.append(path)
                used.add(path)
        for path in drawn_spares:  # still short: our own generic drawn frames, never shown yet
            if len(picks) >= stills_needed or (clips and picks):
                break
            if path not in used:
                picks.append(path)
                used.add(path)
        row = clips[:need] + picks  # fewer pictures than shots = fewer, longer shots (the renderer never repeats)
        if not row:
            previous = out[-1][-1] if out and out[-1] else None
            reuse = [p for _, p in best_overall if p != previous]
            if reuse:
                row = [reuse[si % len(reuse)]]
                log(f"scene {si + 1}: nothing new fits; reusing one earlier picture")
        out.append(row)
    return out
