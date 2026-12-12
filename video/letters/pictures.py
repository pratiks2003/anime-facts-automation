"""Pictures for a letter Reel: one per line, chosen for the story, the best quality, never seen before.

Owner, 12 Dec 2026: "don't repeat, choose the highest quality, rank them according to story fit and use those" and
"no editing the image or transforming as we have plenty of original content". So a picture is only ever cropped to its
frame (around its subject) and pushed in slowly by the page. No filters, tints, grades or blur.

How
---
1. The letter becomes a "script" the existing picture library understands: one scene per line, its sentence and the
   moment / character the Script Writer said it should show.
2. video/picture_catalogue does the heavy lifting already proven on the old Reels: harvest() from every source (fan
   wiki, official stills, AniList, MyAnimeList, ...), describe() each new picture once (Gemini looks at it and stores
   who, what, period, shot, focus point, quality problems), match() picks per line the best fits (fit 6-10).
3. Here: drop what the last Reels showed and anything repeated in this Reel, then rank each line's candidates by
   story fit first, then quality (pixels on the side that has to fill the frame). Black-and-white manga panels go
   last: one is used only when no colour picture of that line is left. A line that the library could not
   match takes the best unused picture of the same character, then of the show.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional

MIN_SHORT_SIDE = 720       # below this a picture shows its pixels at 1080 wide
GOOD_SHORT_SIDE = 1080
REPEAT_BITS = 8            # same as picture_catalogue.no_repeats


def log(msg: str) -> None:
    print(f"[letter pictures] {msg}", file=sys.stderr, flush=True)


def as_script(letter: dict, anime: str) -> dict:
    """The letter as the picture library's script: scene i = line i."""
    scenes = []
    for line in letter.get("lines") or []:
        who = str(line.get("character") or letter.get("from") or "").strip()
        moment = str(line.get("moment") or "").strip()
        scenes.append({"narration": str(line.get("text") or ""), "image_subject": who,
                       "shots": [{"subject": who, "scene": moment}] if (who or moment) else []})
    script = {"anime": anime, "scenes": scenes,
              "direction": {"topic": letter.get("title") or "", "brief": letter.get("picture_brief") or ""}}
    if letter.get("episode"):
        script["episode"] = letter["episode"]
    return script


YOU = {"you", "your", "yours", "yourself"}
ME = {"i", "me", "my", "mine", "myself", "i'm", "i've", "i'd", "i'll"}
NOT_NAMES = {"the", "and", "his", "her", "who", "you", "king", "queen", "lord", "lady", "master", "young", "old", "san",
             "sama", "kun", "chan", "senpai", "sensei", "dear", "hero", "mage", "priest", "warrior", "princess", "prince"}


def name_index(cast: Iterable[str]) -> Dict[str, str]:
    """word -> full name, for every word of a character's name that can stand for them ("Uryuu", "Lishu", "Maomao")."""
    out: Dict[str, str] = {}
    for full in cast:
        full = " ".join(str(full or "").split())
        for w in re.findall(r"[a-z0-9]+", full.casefold()):
            if len(w) >= 3 and w not in NOT_NAMES:
                out.setdefault(w, full)
    return out


def beats(letter: dict, cast: Iterable[str]) -> List[dict]:
    """The pictures the letter needs, like a story (owner, 12 Dec: "all the pictures of the people mentioned in the
    letter should be there and shown when their name is said"). Each line opens on who it is about: the first person
    it names, else the one it is written to when it says "you", else the writer. Each other person the line names
    gets a cut to their picture as their name is spoken. [{line, word, who, moment}] in screen order."""
    names = name_index(list(cast) + [letter.get("from") or "", letter.get("to") or ""])
    writer, to = letter.get("from") or "", letter.get("to") or ""
    out = []
    for i, line in enumerate(letter.get("lines") or []):
        # word k here is word k of the voice's timing (video.letters.voice.written: the shown text split on spaces)
        tokens = str(line.get("text") or "").split()
        words = [re.sub(r"'s$|[^a-z0-9']", "", t.casefold()) for t in tokens]
        named = []   # (word index, full name), first mention of each person
        for k, w in enumerate(words):
            full = names.get(w) or next((names[x] for x in re.findall(r"[a-z0-9]+", w) if x in names), None)
            if full and full not in [n for _, n in named]:
                named.append((k, full))
        yous = sum(w in YOU for w in words)
        mes = sum(w in ME for w in words)
        # a name early in the line opens on that person; a name later cuts to them as it is spoken
        if named and named[0][0] <= 3:
            lead, rest = named[0][1], named[1:]
        else:
            # a tie goes to whoever the line opens on: "You are the only one who knows where my curiosity sits" is
            # about the one it is written to (test Reel 12 Dec)
            to_them = yous > mes or (yous == mes and yous > 0 and bool(words) and words[0] in YOU)
            lead, rest = (to if to_them else writer), named
        moment = str(line.get("moment") or "") if same_person(lead, line.get("character")) else ""
        out.append({"line": i, "word": 0, "who": lead, "moment": moment})
        for k, full in rest[:2]:   # at most two cuts inside one line
            if k > 0 and not same_person(full, lead):
                out.append({"line": i, "word": k, "who": full, "moment": ""})
    return out


def same_person(a, b) -> bool:
    wa = set(name_index([a or ""])) if a else set()
    wb = set(name_index([b or ""])) if b else set()
    return bool(wa & wb)


def size_of(path: str) -> tuple:
    from PIL import Image

    try:
        with Image.open(path) as im:
            return im.size
    except Exception:
        return (0, 0)


def quality(path: str) -> float:
    """0..1: how well the picture survives 1080x1920 (its short side), with a small step for very small ones."""
    w, h = size_of(path)
    short = min(w, h)
    if short < MIN_SHORT_SIDE * .55:
        return 0.0
    return min(1.0, short / GOOD_SHORT_SIDE)


COLOUR_SHARE = .02   # under 2% clearly coloured pixels (white background left out): a manga panel / sketch


def colourful(path: str) -> bool:
    """False for a black-and-white picture (manga panel, sketch, grey frame). Owner, 12 Dec: "manga picture should
    be our last resort": such a picture is used only when no colour picture of that line is left. Measured on 170
    library pictures: every manga panel is under 1%, character sheets on white and colour stills are over 3%."""
    import numpy as np
    from PIL import Image

    try:
        with Image.open(path) as im:
            im = im.convert("RGB")
            im.thumbnail((160, 160))
            px = np.asarray(im).astype(int).reshape(-1, 3)
    except Exception:
        return True
    px = px[px.min(1) < 235]          # the white page / background says nothing
    if len(px) < 50:
        return False
    return float(((px.max(1) - px.min(1)) > 28).mean()) >= COLOUR_SHARE


def focus_of(path: str) -> List[float]:
    """Where the face / subject is (stored by the picture library when it described the picture)."""
    from video.picture_catalogue import info

    e = info(path) or {}
    f = e.get("focus") or [.5, .4]
    try:
        return [min(.95, max(.05, float(f[0]))), min(.95, max(.05, float(f[1])))]
    except (TypeError, ValueError, IndexError):
        return [.5, .4]


def hex_hash(path: str) -> Optional[str]:
    from video.picture_catalogue import fingerprint

    h = fingerprint(path)
    return format(h, "016x") if h is not None else None


class Chooser:
    """Remembers what is taken (this Reel) and what the last Reels showed; ranks candidates."""

    def __init__(self, recent: Iterable[str] = ()):
        self.seen: List[int] = []
        for h in recent or ():
            try:
                self.seen.append(int(str(h), 16))
            except ValueError:
                continue
        self.used: set = set()

    def fresh(self, path: str) -> bool:
        from video.image_check import hamming
        from video.picture_catalogue import fingerprint

        if not path or path in self.used:
            return False
        fp = fingerprint(path)
        return fp is not None and not any(hamming(fp, s) <= REPEAT_BITS for s in self.seen)

    def take(self, path: str) -> None:
        from video.picture_catalogue import fingerprint

        self.used.add(path)
        fp = fingerprint(path)
        if fp is not None:
            self.seen.append(fp)

    def best(self, ranked: List[str]) -> Optional[str]:
        """`ranked` is in story-fit order. Among the fresh ones, fit leads and quality breaks near-ties: a picture
        one place lower that is much sharper wins; a sharp picture of the wrong moment never does (it is not listed)."""
        fresh = [p for p in ranked if self.fresh(p) and quality(p) > 0]
        if not fresh:
            return None
        score = {p: -i * .35 + quality(p) for i, p in enumerate(fresh)}
        return max(fresh, key=lambda p: score[p])


def choose(letter: dict, anime: str, cache: Path, gemini=None, recent: Iterable[str] = (),
           sources=None, extra_records: Optional[List[dict]] = None, shots: Optional[List[dict]] = None) -> List[Dict]:
    """[{path, focus, hash}] one per letter line (or one per shot of `shots`, see beats()), or raises LookupError
    when the Reel cannot be pictured well."""
    from video import picture_catalogue as cat

    if shots:
        lines = letter.get("lines") or []
        letter = dict(letter, lines=[{"text": " ".join(str(lines[b["line"]].get("text") or "").split()[b["word"]:]),
                                      "character": b["who"], "moment": b.get("moment") or ""} for b in shots])
    script = as_script(letter, anime)
    n = len(script["scenes"])
    if sources is None:
        from video.shots import ShotSources

        sources = ShotSources(script, Path(cache), widen=2)
    paths = cat.harvest(script, sources, extra_records)
    if not paths:
        raise LookupError(f"no usable pictures for {anime}")
    cat.describe(paths, gemini, anime)
    matched = cat.match(script, paths, gemini, [1] * n) or [[] for _ in range(n)]
    from video.reject_list import fingerprint, shared

    bad = shared()   # pictures a finished Reel's visual check caught (photo, watermark, title card...): never again
    usable = [p for p in paths if not (cat.info(p) or {}).get("quality") and not bad.blocked(fingerprint(p))]
    log(f"{sum(not colourful(p) for p in usable)} of {len(usable)} pictures are black-and-white (used last)")
    ok = set(usable)
    matched = [[p for p in m if p in ok] for m in matched]   # a picture flagged text/watermark/cover never goes on screen
    pick = Chooser(recent)
    out: List[Optional[str]] = [None] * n

    def shows(p: str, who: str) -> bool:
        return bool(who) and any(who.split()[0] in c.casefold() for c in (cat.info(p) or {}).get("characters") or [])

    def nobody(p: str) -> bool:
        return not (cat.info(p) or {}).get("characters")

    colour_first = lambda ps: [p for keep in (True, False) for p in ps if colourful(p) == keep]   # owner, 12 Dec
    # The right character beats the right moment, in TIERS: the line's person first, then a picture with no named
    # person (a place, an object), and someone else only when nothing else is left. A sharpness bonus works only
    # inside a tier: test Reel 12 Dec showed a sharp Jinshi for a line about Maomao/Lahan, because quality could lift a
    # matched still of someone else over a softer still of the right person (and earlier: "Jinshi instead of Maomao").
    tiers: List[List[List[str]]] = []
    for i in range(n):
        who = script["scenes"][i]["image_subject"].casefold()
        if who:
            theirs = [p for p in matched[i] if shows(p, who)]
            more = sorted((p for p in usable if shows(p, who) and p not in theirs), key=quality, reverse=True)
            neutral = [p for p in matched[i] if p not in theirs and nobody(p)]
            others = [p for p in matched[i] if p not in theirs and not nobody(p)]
            tiers.append([colour_first(theirs + more), colour_first(neutral), colour_first(others)])
        else:
            tiers.append([colour_first(matched[i])])
    # the hook line first, then the rest in order: the first picture is what stops a thumb. Pass 1: every line from
    # its first two tiers (its person, or nobody named); someone else only in pass 2, after all lines had their turn.
    for i in range(n):
        out[i] = next((c for c in (pick.best(t) for t in tiers[i][:2]) if c), None)
        if out[i]:
            pick.take(out[i])
    for i in range(n):
        if out[i]:
            continue
        who = script["scenes"][i]["image_subject"].casefold()
        same = [p for p in usable if shows(p, who)]
        best_first = lambda ps: sorted(ps, key=lambda p: (colourful(p), quality(p)), reverse=True)
        out[i] = (pick.best(best_first(same)) or pick.best(best_first([p for p in usable if nobody(p)]))
                  or (pick.best(tiers[i][2]) if len(tiers[i]) > 2 else None) or pick.best(best_first(usable)))
        if out[i]:
            pick.take(out[i])
            kind = ("the character" if out[i] in same else "no named person" if nobody(out[i]) else "someone else (nothing left)")
            log(f"line {i + 1}: no exact match; best unused picture of {kind}")
    missing = [i + 1 for i, p in enumerate(out) if not p]
    if missing:
        raise LookupError(f"lines {missing} have no fresh picture")
    return [{"path": p, "focus": focus_of(p), "hash": hex_hash(p), "size": list(size_of(p))} for p in out]
