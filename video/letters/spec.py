"""The Letter Writer's JSON: read it strictly, repair only what is mechanical, refuse what would show on screen wrong.

The agent decides everything a viewer notices; this decides nothing. It only makes sure what the agent wrote can be
rendered and is honest: every line cites verified facts that exist, the form is one the editor can build, lines fit
the screen, and the frame is not the one the last Reel used.
"""

from __future__ import annotations

import json
import re
from typing import Iterable, List, Tuple

from . import catalog

MAX_LINE = 110
MAX_TITLE = 46
MIN_LINES, MAX_LINES = 3, 8
# Owner, 12 Dec: Reels of 30 to 45 s. A Reel is ~8.5 s of reveal, signature and Kon plus the voice at ~2.55 spoken
# words a second (Gemini's pace with pauses, read 10% faster: voice.PACE), so 60-90 words; over MAX_WORDS the writer
# revises. Measured on 12 letter Reels of 12 Dec: 100-142 words made 52-66 s.
KON_CHARS = 70
MAX_WORDS = 85     # a guide only since 13 Dec: around this the Reel reads at the normal pace (voice.PACE)
HARD_WORDS = 150   # over it even the fastest read (voice.MAX_PACE) runs past a minute: the letter is sent back
AGES = ("child", "young", "adult", "older")
PITCHES = ("low", "medium", "high")
TAG_RE = re.compile(r"<[^<>]{1,30}>")
ALLOWED_TAGS = {"<sigh>", "<short pause>", "<laugh>"}


class LetterError(ValueError):
    """The letter cannot be rendered as written (the message says why, for the writer's revision)."""


def parse(text) -> dict:
    if isinstance(text, dict):
        return text
    s = str(text or "")
    s = re.sub(r"^```(?:json)?|```$", "", s.strip(), flags=re.M)
    a, b = s.find("{"), s.rfind("}")
    if a < 0 or b <= a:
        raise LetterError("the reply had no JSON object")
    try:
        value = json.loads(s[a:b + 1])
    except ValueError as exc:
        raise LetterError(f"the reply was not valid JSON ({exc})") from None
    if not isinstance(value, dict):
        raise LetterError("the reply was not a JSON object")
    return value


def clean_say(say: str, text: str) -> str:
    """Only the voice tags the TTS understands; the spoken words must be the shown words."""
    say = str(say or "").strip()
    if not say:
        return text
    kept = TAG_RE.sub(lambda m: m.group(0) if m.group(0).lower() in ALLOWED_TAGS else " ", say)
    words = lambda s: re.findall(r"[a-z0-9']+", TAG_RE.sub(" ", s).casefold())
    return " ".join(kept.split()) if words(kept) == words(text) else text


def split_long(raw: list, notes: list) -> list:
    """A line over MAX_LINE is split in two at a sentence or clause break when both halves fit and the letter stays at
    MAX_LINES or fewer; the halves keep the line's picture, facts and feeling. 13 Dec: two of five drafts were thrown
    away for a line 2-6 characters too long, and the Reel failed with no usable letter."""
    out = []
    room = MAX_LINES - sum(1 for ln in raw if isinstance(ln, dict))
    for ln in raw:
        text = " ".join(TAG_RE.sub(" ", str(ln.get("text") or "")).split()) if isinstance(ln, dict) else ""
        if len(text) <= MAX_LINE or room <= 0:
            out.append(ln)
            continue
        best = None
        for mark in (". ", "! ", "? ", "; ", " - ", ": ", ", "):
            for m in re.finditer(re.escape(mark), text):
                cut = m.start() + len(mark.rstrip())
                a, b = text[:cut].strip(), text[cut:].strip()
                if a and b and len(a) <= MAX_LINE and len(b) <= MAX_LINE:
                    score = abs(len(a) - len(b))
                    if best is None or score < best[0]:
                        best = (score, a, b, mark)
            if best:
                break
        if not best:
            out.append(ln)
            continue
        _, a, b, mark = best
        if mark.strip() in ".!?":
            b = b[0].upper() + b[1:]
        first = dict(ln, text=a)
        second = dict(ln, text=b, cuts=[])
        first["cuts"] = []
        out += [first, second]
        room -= 1
        notes.append(f"a {len(text)}-character line was split in two at a pause")
    return out


def normalise(raw, fact_ids: Iterable[str], avoid_frames: Iterable[str] = ()) -> Tuple[dict, List[str]]:
    """(letter, notes). Raises LetterError when it cannot be used; notes list the mechanical repairs made."""
    d = parse(raw)
    if not d.get("lines"):   # the letter wrapped in another object ({"letter": {...}}): take the inner one
        inner = [v for v in d.values() if isinstance(v, dict) and v.get("lines")]
        if len(inner) == 1:
            d = inner[0]
    notes: List[str] = []
    known = {str(f) for f in fact_ids}
    form = str(d.get("form") or "").strip().lower()
    if form in catalog.RESTING:
        notes.append(f"{form} is resting (being redesigned); using {catalog.RESTING[form]}")
        form = catalog.RESTING[form]
    if form not in catalog.names():
        raise LetterError(f"form {form!r} is not one the editor can build ({', '.join(catalog.names())})")
    try:
        layout = int(d.get("layout") or 0)
    except (TypeError, ValueError):
        layout = 0
    count = catalog.layouts(form)
    if not 0 <= layout < count:
        notes.append(f"layout {layout} does not exist for {form}; using {layout % count}")
        layout %= count
    avoid = set(avoid_frames or ())
    if f"{form}/{layout}" in avoid:
        free = [k for k in range(count) if f"{form}/{k}" not in avoid]
        if free:
            notes.append(f"{form}/{layout} was the last Reel's frame; using {form}/{free[0]}")
            layout = free[0]
    title = " ".join(str(d.get("title") or "").split())
    if not title:
        raise LetterError("no title")
    if len(title) > MAX_TITLE:
        raise LetterError(f"title is {len(title)} characters; at most {MAX_TITLE} so it reads in one second")
    lines = []
    for i, ln in enumerate(split_long(d.get("lines") or [], notes)):
        if not isinstance(ln, dict):
            continue
        text = " ".join(TAG_RE.sub(" ", str(ln.get("text") or "")).split())
        if not text:
            continue
        if len(text) > MAX_LINE:
            raise LetterError(f"line {i + 1} is {len(text)} characters; at most {MAX_LINE} on screen")
        ids = [str(x).strip() for x in (ln.get("fact_ids") or []) if str(x).strip()]
        unknown = [x for x in ids if x not in known]
        if unknown:
            raise LetterError(f"line {i + 1} cites facts that are not in the verified list: {unknown}")
        kind = str(ln.get("kind") or "").strip().lower()
        kind = kind if kind in ("ps", "system") else ""
        if kind == "system" and form != "system":
            kind = ""
        lines.append({"text": text, "say": clean_say(ln.get("say"), text),
                      "emotion": " ".join(str(ln.get("emotion") or "").split())[:120],
                      "character": str(ln.get("character") or d.get("from") or "").strip()[:60],
                      "moment": " ".join(str(ln.get("moment") or "").split())[:160],
                      "picture": str(ln.get("picture") or "").strip()[:12],
                      "fact_ids": ids, "kind": kind})
    if not MIN_LINES <= len(lines) <= MAX_LINES:
        raise LetterError(f"{len(lines)} lines; a letter has {MIN_LINES} to {MAX_LINES}")
    if not any(ln["fact_ids"] for ln in lines):
        raise LetterError("no line cites a verified fact: the story must rest on at least one")
    narration = {}
    for part in ("opening", "closing"):   # the narrator's words around the letter (spoken, never on the paper)
        n = d.get(part) if isinstance(d.get(part), dict) else {"text": d.get(part)} if isinstance(d.get(part), str) else {}
        text = " ".join(str(n.get("text") or "").split())[:200]
        if text:
            narration[part] = {"text": text, "say": clean_say(n.get("say"), text),
                               "emotion": " ".join(str(n.get("emotion") or "").split())[:120]}
    v = d.get("voice") if isinstance(d.get("voice"), dict) else {}
    gender = str(v.get("gender") or "").lower()
    voice = {"gender": gender if gender in ("male", "female") else "neutral",
             "age": str(v.get("age") or "adult").lower() if str(v.get("age") or "").lower() in AGES else "adult",
             "pitch": str(v.get("pitch") or "medium").lower() if str(v.get("pitch") or "").lower() in PITCHES else "medium",
             "accent": str(v.get("accent") or "any")[:20], "words": " ".join(str(v.get("words") or "").split())[:80],
             "design": " ".join(str(v.get("design") or "").split())[:400],
             "voice_id": str(v.get("voice_id") or "").strip().lower()[:40]}
    songs = [{"title": str(s.get("title") or "").strip()[:80], "artist": str(s.get("artist") or "").strip()[:80]}
             for s in (d.get("songs") or []) if isinstance(s, dict) and str(s.get("title") or "").strip()][:6]
    tags = [("#" + re.sub(r"[^\w]", "", str(t).lstrip("#")))[:40] for t in (d.get("hashtags") or [])]
    letter = {
        "title": title, "from": str(d.get("from") or "").strip()[:60], "to": str(d.get("to") or "").strip()[:30],
        "signature": " ".join(str(d.get("signature") or "").split())[:40], "kind": str(d.get("kind") or "unsent")[:20],
        "form": form, "layout": layout, "lines": lines, "voice": voice, "songs": songs,
        "opening": narration.get("opening"), "closing": narration.get("closing"),
        "music_mood": str(d.get("music_mood") or "emotional").strip().lower()[:20],
        "ema_kanji": (str(d.get("ema_kanji") or "").strip() or "願")[:1],
        "caption": str(d.get("caption") or "").strip()[:2000],
        "hashtags": [t for t in tags if len(t) > 2][:6],
        "first_comment": " ".join(str(d.get("first_comment") or "").split())[:200],
        "youtube_title": " ".join(str(d.get("youtube_title") or "").split())[:90], "why": str(d.get("why") or "")[:600],
        # what fans type into search (owner, 12 Dec: "are we using the seo keywords"): YouTube reads title and description
        # most, tags little (support.google.com/youtube/answer/146402); Instagram search matches caption text
        "keywords": [" ".join(str(k).split())[:40] for k in (d.get("keywords") or []) if str(k).strip()][:10],
        "youtube_description": str(d.get("youtube_description") or "").strip()[:1200],
        # Kon's own words (optional): the courier's one line, written on the wall as he walks off. A person behind the
        # channel, not a template (YouTube's inauthentic-content policy; owner, 12 Dec plan)
        # the page signs it "— Kon": a signature the writer added is dropped (test Reel 12 Dec showed it twice)
        "kon": re.sub(r"\s*[-–—~]+\s*kon\.?\s*$", "", " ".join(str(d.get("kon") or "").split()), flags=re.I)[:KON_CHARS],
    }
    if not letter["signature"]:
        raise LetterError("no signature: the character signs the letter")
    if not letter["caption"]:
        raise LetterError("no caption")
    n = spoken_words(letter)
    if n > HARD_WORDS:
        raise LetterError(f"{n} spoken words: even read fast that runs past a minute. Cut the lines that slow it down "
                          "or repeat a feeling, keep the turn")
    return letter, notes


def caption_text(letter: dict) -> str:
    tags = " ".join(letter.get("hashtags") or [])
    return (letter["caption"].rstrip() + ("\n\n" + tags if tags else ""))[:2200]


def spoken_words(letter: dict) -> int:
    parts = [letter.get("opening"), *letter["lines"], letter.get("closing")]
    return sum(len(TAG_RE.sub(" ", ln["say"]).split()) for ln in parts if ln)


def frame_of(letter: dict) -> str:
    return f"{letter['form']}/{letter['layout']}"


def brief_of(letter: dict) -> dict:
    """The casting brief for video/letters/voice.cast: the channel narrator's voice (gender, pitch, accent, words,
    description, and the narrator's voice id once chosen)."""
    v = letter["voice"]
    age_words = {"child": "child young", "young": "young", "adult": "", "older": "mature older"}[v["age"]]
    return {"gender": v["gender"], "pitch": v["pitch"], "accent": v["accent"], "words": f"{v['words']} {age_words}".strip(),
            "design": v.get("design") or "", "voice_id": v.get("voice_id") or "",
            "character": letter.get("from") or "", "anime": letter.get("anime") or ""}


def recent_frames(rows: List[dict]) -> List[str]:
    out = []
    for r in rows or []:
        try:
            s = json.loads(r.get("Script_JSON__c") or "{}")
        except (TypeError, ValueError):
            continue
        if s.get("form"):
            out.append(f"{s['form']}/{int(s.get('layout') or 0)}")
    return out
