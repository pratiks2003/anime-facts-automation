"""What the editor can build, in words the Letter Writer reads (its request carries this list).

A new form is added here and in forms.js or forms_more.js (FORMS + LAYOUTS); tests/test_letters.py checks the two agree, and the
preview tool (python -m video.letters.preview) shows every layout of it.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List

KIT = Path(__file__).resolve().parent

FORMS: List[Dict] = [
    {"name": "letter", "layouts": 3, "best_for": "the classic: a handwritten paper letter. Mentors, parents, lovers, "
                                                  "anyone writing slowly and carefully.",
     "move": "the ink writes itself word by word as it is read"},
    {"name": "phone", "layouts": 3, "best_for": "modern shows, school life, romance, friends: a text typed and never "
                                                 "sent; ends saved to drafts.",
     "move": "typed with a cursor, the send button never pressed"},
    {"name": "ema", "layouts": 3, "best_for": "a wish for someone: a wooden shrine plaque. Japanese settings, "
                                               "festivals, prayers, promises. Give ema_kanji (one kanji: 願 wish, "
                                               "愛 love, 友 friend, 夢 dream, 約 promise, 心 heart).",
     "move": "the plaque drops on its red cord and sways; marker writing"},
    {"name": "bottle", "layouts": 3, "best_for": "the sea, pirates, voyages, people far away: a message in a bottle.",
     "move": "the bottle floats in, the cork pops, the paper unrolls"},
    {"name": "system", "layouts": 3, "best_for": "game worlds, isekai, hunters, system users (Solo Leveling, "
                                                  "Sword Art Online): a status window. Lines with kind \"system\" pop "
                                                  "up as system messages (e.g. \"Quest failed: tell her.\").",
     "move": "typed in a glowing window; ends MESSAGE NOT SENT / RECIPIENT UNREACHABLE"},
    {"name": "scroll", "layouts": 3, "best_for": "ninja, samurai, demon hunters, old Japan, clans: a hanging scroll.",
     "move": "the scroll unrolls, brush writing, a red seal stamped at the end"},
    {"name": "diary", "layouts": 3, "best_for": "a private feeling written only for oneself: shy, lonely or grieving "
                                                 "characters, school and slice of life.",
     "move": "the diary page opens, ink writes, a pressed flower, one tear dries by the signature"},
    {"name": "sticky", "layouts": 3, "best_for": "small everyday things between roommates, families, co-workers. Each "
                                                  "line is its own sticky note: keep every line short (about 60 "
                                                  "characters).",
     "move": "notes slapped on one by one in marker"},
    {"name": "postcard", "layouts": 3, "best_for": "a journey, someone far away, travel and adventure, a farewell.",
     "move": "the card flips over, handwriting on the back, a postmark stamped UNSENT"},
    {"name": "book", "layouts": 3, "best_for": "readers, librarians, scholars, quiet love, a secret kept for years: "
                                                "a note hidden in a book.",
     "move": "the note slides out from between the pages and unfolds"},
    {"name": "classnote", "layouts": 3, "best_for": "classmates, school crushes, rivals in class, teachers.",
     "move": "a folded note pops open, doodles in the margin"},
    {"name": "plane", "layouts": 3, "best_for": "childhood friends, hope, letting go, dreams, flying and sky shows.",
     "move": "a paper plane flies in and unfolds into the letter"},
    {"name": "crane", "layouts": 3, "best_for": "a wish for someone's health or peace, grief, patience, Japanese "
                                                 "tradition.",
     "move": "an origami crane hovers, then unfolds: the words were inside"},
    {"name": "tanabata", "layouts": 3, "best_for": "a wish under the stars: lovers kept apart, summer festivals, "
                                                    "longing for a reunion.",
     "move": "a paper wish strip drops onto a bamboo branch and sways; brush writing"},
    {"name": "window", "layouts": 3, "best_for": "rain, loneliness, waiting for someone, city nights, melancholy.",
     "move": "written with a finger on a fogged, rainy window; the fog slowly takes it back"},
    {"name": "sand", "layouts": 3, "best_for": "summer, the beach, something that will not last, a last day "
                                                "together.",
     "move": "carved into the sand; one wave comes close at the end and stops"},
    {"name": "voicemail", "layouts": 3, "best_for": "a call never made: modern shows, family, someone who cannot say "
                                                     "it to their face.",
     "move": "a waveform moves while it is said, the transcript appears; ends 'Delete this voicemail?' and Keep"},
    {"name": "search", "layouts": 3, "best_for": "funny or heartbreaking: what a character secretly looked up. Each "
                                                  "line is one search, typed: keep lines short, like real searches "
                                                  "(about 60 characters).",
     "move": "each line typed in a search bar, then kept in the history; ends 'Clear search history?' and Cancel"},
    {"name": "notes", "layouts": 3, "best_for": "a modern character's thoughts kept to themselves; awkward love, "
                                                 "apologies, lists.",
     "move": "typed into a phone note; ends 'Not shared, kept in Notes'"},
    {"name": "chat", "layouts": 3, "best_for": "friends, teammates, gamers (layout 1 is a game's party chat). Each "
                                                "line is one message: keep lines short (about 70 characters).",
     "move": "one bubble per line, typed live; ends 'Not delivered'"},
    {"name": "typewriter", "layouts": 3, "best_for": "detectives, soldiers, reports, the old world, a formal man who "
                                                      "cannot say it plainly.",
     "move": "typed on an old typewriter, the carriage moves, stamped NOT SENT"},
    {"name": "cassette", "layouts": 3, "best_for": "music shows, the 80s and 90s, a mixtape for someone, a recorded "
                                                    "goodbye.",
     "move": "the reels turn while it is said, transcript below; ends STOPPED, never given"},
    {"name": "wanted", "layouts": 3, "best_for": "pirates, bounty hunters, outlaws, rivals, a chase (the picture is "
                                                  "inside the poster, the recipient's name under it).",
     "move": "the poster slaps onto the wall, the message is scribbled on it, stamped UNSENT"},
]

KINDS = ["unsent", "apology", "thank you", "warning", "goodbye", "future self", "confession", "last night", "complaint",
         "to you", "recommendation", "lore"]
# what each kind is (sent to the writer with the kinds). More shapes of letter, so a row of Reels does not feel like one
# template (owner, 12 Dec plan; YouTube inauthentic-content policy, knowledge/libraries/Senpai_Platforms/youtube-originality.txt)
KIND_NOTES = {
    "unsent": "the thing they never said to someone in their story",
    "apology": "sorry for one specific thing they did, without excuses (or with the excuse that shows who they are)",
    "thank you": "thanks for something small the other one never knew mattered",
    "warning": "a warning to someone walking into what the writer already knows is coming (careful with spoilers)",
    "goodbye": "written before leaving, losing or letting go of someone",
    "future self": "to themselves years from now, or from their older self to who they were",
    "confession": "a secret about themselves, not only a feeling for the other",
    "last night": "right after this week's episode, about what just happened",
    "complaint": "a funny or furious complaint about the other's habits, with love under it",
    "to you": "to the viewer, from a character",
    "recommendation": "a character telling the viewer why their story is worth watching",
    "lore": "explaining one thing about their world only they would know",
}

# seconds each form shows before its first word (kept in step with forms.js "intro")
INTRO = {"letter": .45, "phone": .4, "ema": .55, "bottle": .95, "system": .5, "scroll": .8,
         "diary": .5, "sticky": .4, "postcard": .55, "book": .9, "classnote": .7, "plane": .95, "crane": .95,
         "tanabata": .6, "window": .5, "sand": .45, "voicemail": .45, "search": .4, "notes": .35, "chat": .4,
         "typewriter": .5, "cassette": .6, "wanted": .55}


# Forms resting until they are redesigned: still built by the page (tests check every layout), never offered to the
# writer, and a draft that picks one anyway is moved to its stand-in. 13 Dec: every sticky Reel scored 2-4 on the visual
# check ("previous notes stay piled up and cover the face").
RESTING = {"sticky": "notes"}


def offered() -> List[Dict]:
    """The forms the writer may choose from."""
    return [f for f in FORMS if f["name"] not in RESTING]


def names() -> List[str]:
    return [f["name"] for f in FORMS]


def layouts(form: str) -> int:
    return next((f["layouts"] for f in FORMS if f["name"] == form), 0)


def page_layouts() -> Dict[str, int]:
    """{form: layouts} as the page itself declares them (forms.js LAYOUTS + forms_more.js Object.assign)."""
    out: Dict[str, int] = {}
    for name, pat in (("forms.js", r"const LAYOUTS = \{([^}]*)\}"), ("forms_more.js", r"Object\.assign\(LAYOUTS, \{([^}]*)\}")):
        m = re.search(pat, (KIT / name).read_text())
        if m:
            out.update((k, int(v)) for k, v in re.findall(r"(\w+): (\d+)", m.group(1)))
    return out
