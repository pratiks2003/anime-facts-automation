"""Character research before a letter is written: who these two characters really are.

Owner, 12 Dec 2026: "if we select a topic to post we are just using the episode summary ... from that we don't get the
character's essence. We should do proper research on that reel topic to get the essence of that anime or its
character, then write the script." Episode facts say what a character did; a letter needs how they talk, what they
want, what they would never say aloud, and what the two of them share.

1. gather(): the pages (Python fetches, the agent thinks): each character's fan-wiki page (Personality,
   Relationships, History, Quotes... sections), their AniList description (spoiler blocks removed) and one web
   search about the two of them (Tavily, then Exa).
2. The Character Researcher agent (Salesforce, Insta_Character_Researcher) writes the character file from the pages
   only: voice, core, unsaid, real quotes, shared moments. Every point quotes its page; spoilers past the Reel's
   episode are left out.
3. verified(): a point is kept only when its quote really is on the page it names (never from memory).
4. as_facts(): the kept points become facts (CHR-1...) the writer cites and the critic checks.
Files are kept in knowledge/characters/ (committed by reel.yml) and reused for 30 days while they cannot spoil:
a file researched up to episode 8 serves a Reel about episode 8 or later, never an earlier one.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "knowledge" / "characters"
MAX_AGE_DAYS = 30
PAGE_CHARS = 7000
WANTED_SECTIONS = re.compile(r"(?i)personality|relationship|history|background|quote|trivia|character|biography|"
                             r"overview|synopsis|plot|story|diary|anime appearance")
# the manga runs ahead of the anime: its sections are spoilers for a Reel about an episode
SKIP_SECTIONS = re.compile(r"(?i)gallery|navigation|reference|external|appearances in|voice actor|merchandise|"
                           r"see also|video game|abilities|powers|equipment|stats|battles|manga|light novel")
KINDS = ("voice", "core", "unsaid", "quotes")


def log(msg: str) -> None:
    print(f"[characters] {msg}", file=sys.stderr, flush=True)


def norm(text: str) -> str:
    text = str(text or "").replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", text).strip().casefold()


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text or "").casefold()).strip("-")[:60] or "x"


# ------------------------------------------------------------------ 1. the pages
def wiki_sections(wikitext: str) -> str:
    """The parts of a character page that say who they are, in page order, as plain text."""
    from pipeline.episodes import clean_wikitext

    parts = re.split(r"\n(={2,4})\s*(.*?)\s*\1[ \t]*\n", "\n" + str(wikitext or ""))
    out = [clean_wikitext(parts[0])[:1500]]                         # the lead: who they are in one paragraph
    for i in range(1, len(parts) - 2, 3):
        head, body = parts[i + 1], parts[i + 2]
        if SKIP_SECTIONS.search(head) or not WANTED_SECTIONS.search(head):
            continue
        text = clean_wikitext(body)
        if len(text) > 80:
            out.append(f"{head}: {text}")
    return "\n".join(t for t in out if t)[:PAGE_CHARS]


def wiki_pages(anime: str, names: List[str], opener: Callable = urllib.request.urlopen) -> List[dict]:
    from video.wiki_art import FandomWiki

    try:
        wiki = FandomWiki.for_anime(anime, opener=opener)
    except Exception as exc:
        log(f"fan wiki unavailable for {anime} ({type(exc).__name__})")
        return []
    if not wiki:
        log(f"no fan wiki found for {anime}")
        return []
    pages = []
    for name in names:
        try:
            title = wiki.find_page(name)
            if not title:
                continue
            data = wiki._q(action="parse", page=title, prop="wikitext", redirects=1)
            text = wiki_sections(((data.get("parse") or {}).get("wikitext") or {}).get("*") or "")
        except Exception as exc:
            log(f"fan wiki page for {name} unavailable ({type(exc).__name__})")
            continue
        if len(text) > 200:
            pages.append({"url": f"https://{wiki.subdomain}.fandom.com/wiki/" + urllib.parse.quote(title.replace(" ", "_")),
                          "title": f"{title} (fan wiki)", "text": text})
    return pages


ANILIST = "https://graphql.anilist.co"
ANILIST_QUERY = "query ($s: String) { Character(search: $s) { name { full } description(asHtml: false) } }"


def strip_spoilers(text: str) -> str:
    """AniList marks spoilers ~!like this!~: they are cut, never shown to the agent."""
    text = re.sub(r"~!.*?!~", " ", str(text or ""), flags=re.S)
    text = re.sub(r"__|\*\*|<br\s*/?>|\[([^\]]*)\]\([^)]*\)", lambda m: m.group(1) or " ", text)
    return re.sub(r"\s+", " ", text).strip()


def anilist_pages(names: List[str], opener: Callable = urllib.request.urlopen) -> List[dict]:
    pages = []
    for name in names:
        body = json.dumps({"query": ANILIST_QUERY, "variables": {"s": name}}).encode()
        from pipeline.ingest import USER_AGENT

        req = urllib.request.Request(ANILIST, data=body, headers={"Content-Type": "application/json",
                                                                 "Accept": "application/json", "User-Agent": USER_AGENT})
        try:
            with opener(req, timeout=20) as resp:
                ch = (json.loads(resp.read().decode()).get("data") or {}).get("Character") or {}
        except Exception as exc:
            log(f"AniList unavailable for {name} ({type(exc).__name__})")
            continue
        text = strip_spoilers(ch.get("description"))[:PAGE_CHARS]
        if len(text) > 120:
            full = (ch.get("name") or {}).get("full") or name
            pages.append({"url": f"https://anilist.co/search/characters?search={urllib.parse.quote(name)}",
                          "title": f"{full} (AniList)", "text": text})
    return pages


def search_pages(anime: str, a: str, b: str, engines=None) -> List[dict]:
    from pipeline.episodes import SEARCH_ENGINES

    query = f"{a} and {b} relationship {anime} anime"
    for engine in engines or SEARCH_ENGINES:
        try:
            hits = engine(query, date(2000, 1, 1))
        except Exception as exc:
            log(f"{getattr(engine, '__name__', 'search')} failed ({type(exc).__name__})")
            continue
        good = [h for h in hits if len(h.get("text") or "") > 400 and "fandom.com" not in (h.get("url") or "")][:2]
        if good:
            return [{"url": h["url"], "title": h.get("title") or h["url"],
                     "text": re.sub(r"\s+", " ", h["text"])[:PAGE_CHARS]} for h in good]
    return []


def gather(anime: str, a: str, b: str, opener: Callable = urllib.request.urlopen, engines=None) -> List[dict]:
    names = [n for n in dict.fromkeys([a, b]) if n]
    pages = wiki_pages(anime, names, opener) + anilist_pages(names, opener) + search_pages(anime, a, b, engines)
    for i, p in enumerate(pages, start=1):
        p["n"] = i
    log(f"{len(pages)} pages about {' and '.join(names)}: " + ", ".join(p["title"] for p in pages)[:300])
    return pages


# ------------------------------------------------------------------ 3. only what the pages say
def verified(reply: dict, pages: List[dict]) -> dict:
    """The agent's file with every point whose quote is not on its page removed."""
    text = {p["n"]: norm(p["text"]) for p in pages}
    kept = dropped = 0

    def ok(p) -> Optional[dict]:
        nonlocal kept, dropped
        if not isinstance(p, dict):
            return None
        point, ev = " ".join(str(p.get("point") or "").split())[:200], " ".join(str(p.get("evidence") or "").split())
        try:
            page = int(p.get("page"))
        except (TypeError, ValueError):
            page = 0
        if len(point) < 3 or len(ev) < 12 or norm(ev) not in text.get(page, ""):
            dropped += 1
            return None
        kept += 1
        return {"point": point, "evidence": ev[:240], "page": page}

    chars = []
    for c in (reply or {}).get("characters") or []:
        if not isinstance(c, dict) or not str(c.get("name") or "").strip():
            continue
        entry = {"name": str(c["name"]).strip()[:60]}
        for kind in KINDS:
            entry[kind] = [q for q in (ok(p) for p in (c.get(kind) or [])[:6]) if q]
        chars.append(entry)
    pair = (reply or {}).get("pair") or {}
    out = {"characters": chars,
           "pair": {k: [q for q in (ok(p) for p in (pair.get(k) or [])[:8]) if q] for k in ("moments", "views")},
           "cut_for_spoilers": str((reply or {}).get("cut_for_spoilers") or "")[:300]}
    log(f"character file: {kept} points quoted from the pages, {dropped} dropped (no matching quote)")
    return out


def points(file: dict) -> int:
    return sum(len(c.get(k) or []) for c in file.get("characters") or [] for k in KINDS) + \
        sum(len(v) for v in (file.get("pair") or {}).values())


def as_facts(file: dict, pages: List[dict]) -> List[dict]:
    """The file's points as facts the writer cites (CHR-n) and the critic checks."""
    url = {p["n"]: p["url"] for p in pages}
    facts, n = [], 0
    label = {"voice": "how they speak", "core": "who they are", "unsaid": "what they never say", "quotes": "said"}
    for c in file.get("characters") or []:
        for kind in KINDS:
            for p in c.get(kind) or []:
                n += 1
                facts.append({"id": f"CHR-{n}", "title": f"{c['name']}: {label[kind]}", "text": p["point"],
                              "evidence": p["evidence"], "source": url.get(p["page"], ""), "characters": [c["name"]]})
    for kind, title in (("moments", "shared moment"), ("views", "how they see each other")):
        for p in (file.get("pair") or {}).get(kind) or []:
            n += 1
            facts.append({"id": f"CHR-{n}", "title": title, "text": p["point"], "evidence": p["evidence"],
                          "source": url.get(p["page"], ""),
                          "characters": [c["name"] for c in file.get("characters") or []]})
    return facts


# ------------------------------------------------------------------ cache (spoiler-safe)
def cache_path(anime: str, a: str, b: str, root: Path = CACHE_DIR) -> Path:
    return root / slug(anime) / f"{slug(a)}__{slug(b)}.json"


def cached(anime: str, a: str, b: str, episode: Optional[int], root: Path = CACHE_DIR,
           now: Optional[datetime] = None) -> Optional[dict]:
    path = cache_path(anime, a, b, root)
    try:
        entry = json.loads(path.read_text())
        age = (now or datetime.now(timezone.utc)) - datetime.fromisoformat(entry["fetched_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if age > timedelta(days=MAX_AGE_DAYS):
        return None
    was = entry.get("episode")
    # researched up to episode `was`: safe for a Reel about that episode or a later one (or an older story)
    if was is not None and episode is not None and was > episode:
        return None
    if was is None and episode is not None:
        return None   # researched without an episode limit: may know more than this Reel may tell
    return entry


def store(anime: str, a: str, b: str, episode: Optional[int], file: dict, pages: List[dict],
          root: Path = CACHE_DIR) -> None:
    path = cache_path(anime, a, b, root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"anime": anime, "from": a, "to": b, "episode": episode,
                                "fetched_at": datetime.now(timezone.utc).isoformat(), "file": file,
                                "pages": [{"n": p["n"], "url": p["url"], "title": p["title"]} for p in pages]},
                               ensure_ascii=False, indent=1))


# ------------------------------------------------------------------ the whole step
def research(sf, anime: str, a: str, b: str, episode: Optional[int], opener: Callable = urllib.request.urlopen,
             engines=None, root: Path = CACHE_DIR) -> Optional[dict]:
    """{"file", "facts"} for the pair, or None when nothing could be found (the letter is written as before)."""
    hit = cached(anime, a, b, episode, root)
    if hit:
        pages = hit.get("pages") or []
        log(f"character file for {a} and {b} from {hit['fetched_at'][:10]} (up to episode {hit.get('episode')})")
        return {"file": hit["file"], "facts": as_facts(hit["file"], pages)}
    pages = gather(anime, a, b, opener, engines)
    if not pages:
        return None
    reply = sf.apex_post("insta/studio/letter", {"task": "research", "anime": anime, "episode": episode,
                                                 "from": a, "to": b, "pages": pages})
    from pipeline.songs import parse_json

    raw = parse_json((reply or {}).get("text") if isinstance(reply, dict) else None)
    file = verified(raw, pages)
    if points(file) < 3:
        log("the character file has too few quoted points; writing from the episode facts alone")
        return None
    store(anime, a, b, episode, file, pages, root)
    return {"file": file, "facts": as_facts(file, pages)}
