"""Names the voice would mispronounce: learned per script, saved to assets/pronunciations.json (committed back).

The narrator speaks a phonetic respelling ("Luffy" -> "Loo-fee") while captions keep the real spelling. New names in a
script (capitalised words not in the list and not common English) are sent to Gemini once, which answers how an
English anime dub says them. One small call per Reel, only when there are new names.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Dict, List

FILE = Path(__file__).resolve().parent.parent / "assets" / "pronunciations.json"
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
correctly: syllables separated by hyphens, English letters only (e.g. Luffy -> Loo-fee, Asta -> Ah-stah,
Sukuna -> Soo-koo-nah). Skip ordinary English words and names a TTS already reads correctly.
Names: {names}
Return ONLY JSON: {{"respell": {{"Name": "Re-spell-ing"}}}}"""


def log(msg: str) -> None:
    print(f"[voice] {msg}", file=sys.stderr, flush=True)


def candidate_names(script: dict, known: Dict[str, str]) -> List[str]:
    text = " ".join(str(sc.get("narration") or "") for sc in script.get("scenes") or [])
    found = []
    for word in re.findall(r"\b[A-Z][a-z]+(?:-[A-Z]?[a-z]+)?\b", text):
        if word in COMMON or word.lower() in {k.lower() for k in known} or len(word) < 3:
            continue
        if word not in found:
            found.append(word)
    return found[:15]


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
            spoken = str(spoken).strip()
            if name in names and re.fullmatch(r"[A-Za-z][A-Za-z\- ]{1,40}", spoken) and spoken.lower() != name.lower():
                known[name] = spoken
                added[name] = spoken
        if added:
            FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            log(f"learned pronunciations: {added}")
        return added
    except Exception as exc:
        log(f"pronunciation learning skipped ({type(exc).__name__})")
        return {}
