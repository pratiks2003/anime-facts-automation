"""Names the voice would mispronounce: learned per script, saved to assets/pronunciations.json (committed back).

The narrator speaks a phonetic respelling ("Luffy" -> "Loo-fee") while captions keep the real spelling. New names in a
script (capitalised words not in the list and not common English) are sent to Gemini once, which answers how an
English anime dub says them. One small call per Reel, only when there are new names.
"""

from __future__ import annotations

import gzip
import json
import re
import sys
from functools import lru_cache
from pathlib import Path
from typing import Dict, List

FILE = Path(__file__).resolve().parent.parent / "assets" / "pronunciations.json"
WORDS_FILE = Path(__file__).resolve().parent.parent / "assets" / "english_words.txt.gz"

# Ordinary English words must never be respelled: the voice already says them right, and a guessed respelling makes it
# worse ("Piece" -> "Peese" said "One Peese" on every One Piece Reel; "Tite" -> "Teet" butchered Tite Kubo on a Bleach
# Short, and a viewer told us so). Anything in the dictionary is left alone - except these, which are dictionary words
# AND names the voice gets wrong.
NAMES_ANYWAY = {"asta", "maomao", "sode", "haki"}
COMMON = set("""The This That These Those What Why When Where Who How Which And But Or If Then So Because Even Just Only Also
Every Each All Some Most Many More Less Never Always Before After During While Until Since From Into Over Under Again One Two
Three Four Five Six Seven Eight Nine Ten First Second Third Last Next Season Episode Chapter Part Arc Volume Netflix Crunchyroll
Anime Manga Japan Japanese English Fans Fan Studio Official Instagram YouTube Here There They Their He She His Her It Its We
You Your Our My Me I Not No Yes Do Does Did Is Are Was Were Be Been Being Has Have Had Will Would Could Should Can May Might
Must Now Today Tomorrow Yesterday Monday Tuesday Wednesday Thursday Friday Saturday Sunday January February March April June
July August September October November December Follow Comment Like Share Save Watch Wait Plot Twist Secret Hidden Who's
That's It's Don't Can't Won't Here's Let's""".split())

PROMPT = """You are the voice director of an English anime dub. For each name below (from a Reel about {anime}), write how
an English dub voice actor pronounces it, as a simple phonetic respelling an English text-to-speech voice will read
correctly: syllables separated by hyphens, English letters only, lower case (no stress capitals: the voice spells them out) (e.g. Luffy -> Loo-fee, Asta -> Ah-stah,
Sukuna -> Soo-koo-nah). Skip ordinary English words and names a TTS already reads correctly.
Names: {names}
Return ONLY JSON: {{"respell": {{"Name": "Re-spell-ing"}}}}"""


def log(msg: str) -> None:
    print(f"[voice] {msg}", file=sys.stderr, flush=True)


@lru_cache(maxsize=1)
def english_words() -> frozenset:
    """Webster's Second International word list (1934 copyright lapsed), bundled so CI has it too.
    Empty when the file is missing: then we simply keep the old behaviour rather than failing a render."""
    try:
        with gzip.open(WORDS_FILE, "rt", encoding="utf-8") as fh:
            return frozenset(w.strip() for w in fh if w.strip())
    except Exception as exc:
        log(f"english word list unavailable ({type(exc).__name__}); not filtering common words")
        return frozenset()


def is_ordinary_english(word: str) -> bool:
    """A word the voice already reads correctly, so respelling it can only do harm."""
    w = word.strip().lower()
    if w in NAMES_ANYWAY:
        return False
    words = english_words()
    if not words:
        return False
    if w in words:
        return True
    # plurals and possessives of ordinary words ("Pirates", "Dragon's")
    base = w.rstrip("'s") if w.endswith("'s") else (w[:-1] if w.endswith("s") else w)
    return len(base) > 2 and base in words and base not in NAMES_ANYWAY


RESPELL_SHAPE = re.compile(r"[A-Za-z][A-Za-z\- ]{1,40}")
TEXT_FIELDS = ("narration", "headline", "caption", "hook", "text")


def spoken_form(spoken: str) -> str:
    """"YAH-mee" -> "Yah-mee", "san-der-SOH-nee-uh" -> "San-der-soh-nee-uh".

    Stress capitals look helpful to a person but a text-to-speech voice reads a capitalised syllable as an acronym and
    spells it out: the Black Clover Reel on 9 Dec said "Y-A-H mee" for Yami. Only the first letter stays capitalised.
    """
    words = [w.lower() for w in str(spoken).strip().split()]
    return " ".join(w[:1].upper() + w[1:] for w in words if w)


def _spoken_pattern(spoken: str) -> re.Pattern:
    parts = [re.escape(p) for p in re.split(r"[- ]+", spoken.strip()) if p]
    return re.compile(r"(?<![A-Za-z])" + r"[- ]?".join(parts) + r"(?![A-Za-z])", re.IGNORECASE)


def script_respellings(script: dict) -> Dict[str, str]:
    """The writer's own "pronunciation" map (name -> how to say it), cleaned. Bad entries are dropped."""
    out = {}
    raw = script.get("pronunciation")
    if not isinstance(raw, dict):
        return out
    for name, spoken in raw.items():
        name, spoken = str(name).strip(), spoken_form(spoken)
        if name and RESPELL_SHAPE.fullmatch(spoken) and spoken.lower() != name.lower() and not is_ordinary_english(name):
            out[name] = spoken
    return out


def restore_names(script: dict, respell: Dict[str, str] = None) -> List[str]:
    """Puts real names back wherever a respelling was written into the text people see or the voice reads.

    How a name is SAID belongs in the pronunciation table (audio only); the narration, headlines and captions always
    carry the real spelling. A writer told to "check pronunciation" typed "YAH-mee" into the narration on 9 Dec:
    the caption showed YAH-MEE and the voice spelled out Y-A-H. Returns what was changed.
    """
    if respell is None:
        try:
            respell = json.loads(FILE.read_text(encoding="utf-8")).get("respell") or {}
        except Exception:
            respell = {}
    pairs = dict(respell)
    pairs.update(script_respellings(script))
    # also the raw (uncleaned) map, so "YAH-mee" is caught exactly as it was written
    if isinstance(script.get("pronunciation"), dict):
        for name, spoken in script["pronunciation"].items():
            pairs.setdefault(str(name).strip(), str(spoken))
    changed = []

    def fix(text: str) -> str:
        for name, spoken in pairs.items():
            spoken = str(spoken).strip()
            if not name or not spoken or spoken.lower() == name.lower() or not re.search(r"[- ]", spoken):
                continue  # a one-word "respelling" could be a real word: leave it
            new = _spoken_pattern(spoken).sub(name, text)
            if new != text:
                changed.append(f"{spoken} -> {name}")
                text = new
        return text

    for scene in script.get("scenes") or []:
        for key in TEXT_FIELDS:
            if isinstance(scene.get(key), str):
                scene[key] = fix(scene[key])
    for key in ("title", "hook", "cover_text"):
        if isinstance(script.get(key), str):
            script[key] = fix(script[key])
    return changed


def adopt(script: dict) -> Dict[str, str]:
    """Keeps the writer's pronunciation map for names the table does not know yet (the table wins otherwise)."""
    try:
        new = script_respellings(script)
        if not new:
            return {}
        data = json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else {"respell": {}}
        known = data.setdefault("respell", {})
        lower = {k.lower() for k in known}
        added = {k: v for k, v in new.items() if k.lower() not in lower}
        if added:
            known.update(added)
            FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            log(f"kept the writer's pronunciations: {added}")
        return added
    except Exception as exc:
        log(f"writer pronunciations skipped ({type(exc).__name__})")
        return {}


def candidate_names(script: dict, known: Dict[str, str]) -> List[str]:
    text = " ".join(str(sc.get("narration") or "") for sc in script.get("scenes") or [])
    found = []
    for word in re.findall(r"\b[A-Z][a-z]+(?:-[A-Z]?[a-z]+)?\b", text):
        if word in COMMON or word.lower() in {k.lower() for k in known} or len(word) < 3:
            continue
        if is_ordinary_english(word):
            continue  # the voice says real English words fine; a guessed respelling only breaks them
        if word not in found:
            found.append(word)
    return found[:15]


def prune(data: Dict[str, Dict[str, str]]) -> Dict[str, str]:
    """Drops respellings of ordinary English words; returns what was dropped (used by tools/prune_pronunciations.py)."""
    respell = data.setdefault("respell", {})
    dropped = {name: respell.pop(name) for name in list(respell) if is_ordinary_english(name)}
    return dropped


def pronunciation_qa(script: dict, respell: Dict[str, str] = None) -> List[str]:
    """Pre-publish pronunciation QA: every named word needs a valid, dub-style pronunciation.

    This is intentionally local: it validates the shipped pronunciation table and the names found
    in the script. It never makes a network call or substitutes a guess as "verified".
    """
    if respell is None:
        try:
            data = json.loads(FILE.read_text(encoding="utf-8"))
            respell = data.get("respell") or {}
        except Exception:
            respell = {}

    text = " ".join(str(sc.get("narration") or "") for sc in script.get("scenes") or [])
    known_names = set()
    spoken_spellings = set()
    for value in respell.values():
        spoken_spellings.update(part.lower() for part in re.split(r"[- ]+", str(value).strip()) if part)
    for word in re.findall(r"\b[A-Z][a-z]+(?:-[A-Z]?[a-z]+)?\b", text):
        word_parts = {part.lower() for part in re.split(r"[- ]+", word)}
        if (word in COMMON or is_ordinary_english(word) or len(word) < 3
                or ("-" in word and bool(word_parts & spoken_spellings))):
            continue
        known_names.add(word)

    missing = sorted(name for name in known_names if name.lower() not in {k.lower() for k in respell})
    invalid = []
    for name in known_names:
        spoken = next((v for k, v in respell.items() if k.lower() == name.lower()), None)
        if spoken is None:
            continue
        spoken = str(spoken).strip()
        if not re.fullmatch(r"[A-Za-z][A-Za-z\- ]{1,40}", spoken) or spoken.lower() == name.lower():
            invalid.append(name)

    issues = []
    for name, spoken in respell.items():
        spoken = str(spoken).strip()
        if not (re.search(r"[- ]", spoken) and spoken.lower() != name.lower()):
            continue
        # the pattern makes the separators optional, so "Sae-nal" also matches the real name "Saenal": only text that
        # is NOT the real name is a respelling (10 Dec: a correct "Saenal" held an Overgeared Reel and forced a re-render)
        if any(m.group(0).lower() != name.lower() for m in _spoken_pattern(spoken).finditer(text)):
            issues.append(f"narration says the respelling {spoken!r} instead of the name {name!r}: write the real name")
    if missing:
        issues.append("pronunciation QA missing official-dub respelling: " + ", ".join(missing))
    if invalid:
        issues.append("pronunciation QA invalid phonetic respelling: " + ", ".join(sorted(invalid)))
    return issues


# Descriptive aliases keep this QA easy for callers and tests to find.
official_audio_pronunciation_qa = pronunciation_qa
audio_pronunciation_qa = pronunciation_qa


def learn(script: dict, gemini) -> Dict[str, str]:
    """Adds respellings for new names; returns what was added. Never fails the render."""
    try:
        data = json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else {"respell": {}}
        known = data.setdefault("respell", {})
        names = candidate_names(script, known)
        if not names or gemini is None:
            return {}
        result = gemini.json([{"text": PROMPT.format(anime=script.get("anime", ""), names=", ".join(names))}]) or {}
        added = {}
        for name, spoken in (result.get("respell") or {}).items():
            spoken = spoken_form(spoken)
            if (name in names and not is_ordinary_english(name)
                    and re.fullmatch(r"[A-Za-z][A-Za-z\- ]{1,40}", spoken) and spoken.lower() != name.lower()):
                known[name] = spoken
                added[name] = spoken
        if added:
            FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            log(f"learned pronunciations: {added}")
        return added
    except Exception as exc:
        log(f"pronunciation learning skipped ({type(exc).__name__})")
        return {}
