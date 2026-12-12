"""Songs that edits use right now, found on the web every week, attached on Instagram by their exact name.

Owner, 12 Dec 2026: "An agent searches the web for trending anime songs. Not just anime songs: normal songs that go
with anime and are frequently used in edits."

1. scout(): a few web searches (Tavily / Exa, free tiers, keys already used for episode recaps) for pages about the
   songs edits use this month. The Song Scout agent (Salesforce, Insta_Song_Scout) reads the pages and lists the
   songs they name. A song is kept only if its title really appears in the page the agent cites: never from memory.
   Stored in Agent_Playbook__c "edit_songs" (small: at most 60 songs), refreshed when older than 6 days.
2. The Letter Writer picks up to 3 of them for its letter, best first (it sees the list in its request).
3. licensed(): at publish time, on GitHub Actions, Instagram's own licensed catalogue is searched for each pick by
   title, artist and both, then the scout's other songs of the letter's mood (never the trending list); the first
   exact match is attached with audio_configuration. None of the writer's songs licensed -> a licensed cover of one
   (piano / instrumental by another artist), then a fan upload of one of
   them ("original_sound", 30 s or longer: owner, 12 Dec). No match -> the Reel keeps its free library music.
   YouTube and Facebook always get the free-music cut.
"""

from __future__ import annotations

import json
import re
import sys
import unicodedata
from datetime import date, datetime, timedelta, timezone
from typing import List, Optional

KEY = "edit_songs"
MAX_SONGS = 60
MAX_AGE_DAYS = 6
PAGE_CHARS = 5000
MOODS = ["emotional", "bittersweet", "nostalgic", "hopeful", "romantic", "dark", "epic", "hype", "calm"]
QUERIES = [
    "most used songs in anime edits this month",
    "trending songs for anime edits TikTok Instagram",
    "sad songs used in anime edits trending",
    "viral edit audios this week songs",
]


def log(msg: str) -> None:
    print(f"[songs] {msg}", file=sys.stderr, flush=True)


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode().casefold()
    text = re.sub(r"\((?:feat|ft|with|slowed|sped|remix|reverb)[^)]*\)", " ", text)
    return " ".join(re.findall(r"[a-z0-9]+", text))


def stored(sf) -> dict:
    from pipeline.growth import _get

    value = _get(sf, KEY)
    return value if isinstance(value, dict) else {}


def fresh(value: dict, now: Optional[datetime] = None) -> bool:
    try:
        age = (now or datetime.now(timezone.utc)) - datetime.fromisoformat(value["fetched_at"])
        return age < timedelta(days=MAX_AGE_DAYS) and bool(value.get("songs"))
    except (KeyError, TypeError, ValueError):
        return False


def search_pages(engines=None, since: Optional[date] = None) -> List[dict]:
    from pipeline.episodes import SEARCH_ENGINES

    engines = engines or SEARCH_ENGINES
    since = since or (datetime.now(timezone.utc) - timedelta(days=45)).date()
    pages, seen = [], set()
    for query in QUERIES:
        for engine in engines:
            try:
                hits = engine(query, since)
            except Exception as exc:
                log(f"{getattr(engine, '__name__', 'search')} failed for {query!r}: {type(exc).__name__}")
                continue
            for h in hits:
                url = h.get("url") or ""
                if url and url not in seen and len(h.get("text") or "") > 200:
                    seen.add(url)
                    pages.append({"n": len(pages) + 1, "url": url, "title": h.get("title") or "",
                                  "text": re.sub(r"\s+", " ", h["text"])[:PAGE_CHARS]})
            if hits:
                break  # one engine per query is enough; the second is the fallback
    return pages


def verified(rows: List[dict], pages: List[dict]) -> List[dict]:
    """Only songs whose title (and artist, when given) appear in the page the agent cited."""
    by_n = {p["n"]: norm(p["title"] + " " + p["text"]) for p in pages}
    out, seen = [], set()
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        title, artist = str(r.get("title") or "").strip(), str(r.get("artist") or "").strip()
        try:
            text = by_n.get(int(r.get("page")), "")
        except (TypeError, ValueError):
            text = ""
        nt, na = norm(title), norm(artist)
        if len(nt) < 2 or nt not in text or (na and na.split()[0] not in text):
            continue
        key = (nt, na)
        if key in seen:
            continue
        seen.add(key)
        moods = [m for m in (r.get("moods") or []) if m in MOODS][:3]
        out.append({"title": title[:80], "artist": artist[:80], "moods": moods or ["emotional"],
                    "energy": str(r.get("energy") or "")[:10], "evidence": str(r.get("evidence") or "")[:140]})
    return out[:MAX_SONGS]


def scout(sf, force: bool = False, engines=None) -> List[dict]:
    """Refresh the list when it is old (or force). Returns the songs now stored."""
    current = stored(sf)
    if fresh(current) and not force:
        return current["songs"]
    pages = search_pages(engines)
    if not pages:
        log("no pages found (search keys missing or engines down); keeping the old list")
        return current.get("songs") or []
    known = [f"{s['title']} - {s['artist']}" for s in current.get("songs") or []]
    reply = sf.apex_post("insta/studio/letter", {"task": "songs", "pages": pages[:10], "moods": MOODS, "known": known[:40]})
    rows = parse_json((reply or {}).get("text") if isinstance(reply, dict) else None).get("songs")
    songs = verified(rows, pages)
    if not songs:
        log("the scout found no song it could prove from the pages; keeping the old list")
        return current.get("songs") or []
    from pipeline.growth import _put

    _put(sf, KEY, {"fetched_at": datetime.now(timezone.utc).isoformat(), "songs": songs,
                   "sources": [p["url"] for p in pages[:10]]})
    log(f"{len(songs)} songs used in edits now: " + ", ".join(f"{s['title']} ({s['artist']})" for s in songs[:6]))
    return songs


def parse_json(text) -> dict:
    if isinstance(text, dict):
        return text
    s = str(text or "")
    a, b = s.find("{"), s.rfind("}")
    if a < 0 or b <= a:
        return {}
    try:
        value = json.loads(s[a:b + 1])
        return value if isinstance(value, dict) else {}
    except ValueError:
        return {}


# ------------------------------------------------------------------ publish time (GitHub Actions only)

def exact(row: dict, title: str, artist: str) -> bool:
    nt, na = norm(title), norm(artist)
    rt, ra = norm(row.get("title")), norm(row.get("display_artist") or row.get("artist"))
    if not nt or not rt:
        return False
    same_title = rt == nt or rt.startswith(nt + " ") and len(rt) - len(nt) < 12
    same_artist = not na or (ra and (na in ra or ra in na or na.split()[0] == ra.split()[0]))
    return bool(same_title and same_artist)


def catalogue(ig, picks: List[dict], more: Optional[List[dict]] = None, max_searches: int = 12,
              covers: Optional[list] = None) -> Optional[dict]:
    """The first song Instagram can license, as {audio_id, title, artist}. Owner, 12 Dec: never the trending list;
    search the whole catalogue. The writer's 5-6 picks are looked up by title + artist and by title, then by artist
    alone (Instagram's keyword search has no paging), then the scout's other songs (`more`); every row that comes
    back is checked against ALL wanted songs.
    At most `max_searches` light read calls. None = the library cut."""
    wanted: List[dict] = []
    for song in list(picks or []) + list(more or []):
        title, artist = str(song.get("title") or "").strip(), str(song.get("artist") or "").strip()
        if title and (title.lower(), artist.lower()) not in {(w["title"].lower(), w["artist"].lower()) for w in wanted}:
            wanted.append({"title": title, "artist": artist})
    # the writer's 5-6 picks first (owner, 12 Dec: "let agent pass on 5-6 names ... if present on insta we add those"):
    # each by title + artist, then by title; artist-only searches and the scout's songs only with searches left over
    queries: List[str] = []
    def add(q):
        if q and norm(q) not in {norm(x) for x in queries}:
            queries.append(q)
    own = wanted[:len(picks or [])]
    for song in own:
        add(f"{song['title']} {song['artist']}".strip())
        add(song["title"])
    for song in own:
        add(song["artist"])
    for song in wanted[len(own):]:
        add(f"{song['title']} {song['artist']}".strip())
        add(song["title"])
    best, calls = None, 0
    for query in queries[:max_searches]:
        calls += 1
        try:
            rows = ig.search_audio(query) or []
        except Exception as exc:
            log(f"Instagram audio search failed for {query!r} ({str(exc)[:120]})")
            if "blocked" in str(exc).lower():
                raise Blocked(str(exc)) from exc
            continue
        log(f"Instagram search {query!r}: {len(rows)} results"
            + (": " + "; ".join(f"{r.get('title')} - {r.get('display_artist') or r.get('artist')}" for r in rows[:3])[:200] if rows else ""))
        for row in rows:
            if not row.get("audio_id") or (row.get("duration_in_ms") or 30000) < 15000:
                continue
            for rank, song in enumerate(wanted):
                if exact(row, song["title"], song["artist"]) and (best is None or rank < best[0]):
                    best = (rank, row)
                elif covers is not None and is_cover(row, song["title"], song["artist"]):
                    covers.append((rank, row, song))
        if best and best[0] < len(picks or []):
            break   # one of the writer's own songs: nothing later can beat it
    if not best:
        log(f"none of {len(wanted)} songs is in Instagram's licensed catalogue ({calls} searches)")
        return None
    row = best[1]
    shown = row.get("display_artist") or row.get("artist")
    log(f"licensed on Instagram: {row.get('title')} - {shown} [{row['audio_id']}]")
    return {"audio_id": str(row["audio_id"]), "title": row.get("title"), "artist": shown, "mood": "song", "picked": True}


COVER_WORDS = {"piano", "cover", "instrumental", "acoustic", "version", "lofi", "orchestral", "orchestra",
               "music", "box", "strings", "guitar", "violin", "karaoke", "remake", "arrangement"}


def is_cover(row: dict, title: str, artist: str) -> bool:
    """A licensed recording of the song by another artist: "Shinunoga E-Wa (Piano Version)". Its title holds the
    song's whole title plus a cover word or the original artist's name, so a different song that only shares a short
    title ("Iris" by a stock artist) does not count. At least 30 s long."""
    nt, rt = norm(title), norm(row.get("title"))
    if len(nt) < 3 or f" {nt} " not in f" {rt} " or rt == nt or (row.get("duration_in_ms") or 0) < 30000:
        return False
    extra = set(f" {rt} ".replace(f" {nt} ", " ").split())
    na = norm(artist)
    return bool(extra & COVER_WORDS) or bool(na and na.split()[0] in extra)


FAN_MIN_MS = 30000   # owner, 12 Dec: a fan upload only when it is 30 s or longer


# uploads named after the song that are not the song as fans know it (test Reels 12 Dec: "washing machine heart without
# Music", "IRIS in ITALIANO")
NOT_THE_SONG = re.compile(r"\b(without (the )?music|no music|a ?cappella|acapella|vocals? only|voice only|only vocals?|"
                          r"isolated vocals?|tutorial|reaction|voice ?over|in (italiano|espa[nñ]ol|fran[cç]ais|deutsch|"
                          r"portugu[eê]s|hindi|tagalog|bahasa|indonesia))\b", re.I)


def is_fan_clip(row: dict, title: str, artist: str) -> bool:
    """A user's upload of this song: its title starts with the song's title ("Iris (slowed)", "Shinunoga E-Wa | Fujii
    Kaze | lyrics"), or holds the whole title and the artist. Test Reel, 12 Dec: "KING CHVSE - Nebula and Iris" was taken
    for "Iris" by The Goo Goo Dolls."""
    if NOT_THE_SONG.search(str(row.get("title") or "")):
        return False
    nt, rt, na = norm(title), norm(row.get("title")), norm(artist)
    if len(nt) < 3 or f" {nt} " not in f" {rt} ":
        return False
    if rt == nt or rt.startswith(nt + " "):
        return True
    words = [w for w in na.split() if w not in ("the", "a", "an")]
    return bool(words) and words[0] in rt.split()


class Blocked(Exception):
    pass


def fan_upload(ig, picks: List[dict], max_searches: int = 6) -> Optional[dict]:
    """A clip of one of the writer's songs that an Instagram user uploaded as their own audio ("original_sound"),
    30 s or longer. Owner, 12 Dec: "use fan uploads if 30s+, else licensed ... out of 6 if any are 30s or longer".
    Instagram's licensed library has few hit songs (Shinunoga E-Wa: none), its users' uploads often do.
    Searched by title (fan clips rarely name the artist); a clip counts when its title contains the song's title."""
    calls = 0
    for song in (picks or [])[:6]:
        title = str(song.get("title") or "").strip()
        if len(norm(title)) < 3 or calls >= max_searches:
            continue
        calls += 1
        try:
            rows = ig.search_audio(title, "original_sound") or []
        except Exception as exc:
            log(f"Instagram fan-audio search failed for {title!r} ({str(exc)[:120]})")
            if "blocked" in str(exc).lower():
                raise Blocked(str(exc)) from exc
            continue
        nt = norm(title)
        fits = [r for r in rows if r.get("audio_id") and (r.get("duration_in_ms") or 0) >= FAN_MIN_MS
                and is_fan_clip(r, title, str(song.get("artist") or ""))]
        log(f"fan uploads of {title!r}: {len(rows)} found, {len(fits)} of 30 s or longer")
        if fits:
            row = max(fits, key=lambda r: r.get("duration_in_ms") or 0)
            log(f"fan upload on Instagram: {row.get('title')} by @{row.get('ig_username')} "
                f"({(row.get('duration_in_ms') or 0) // 1000} s) [{row['audio_id']}]")
            return {"audio_id": str(row["audio_id"]), "title": title, "artist": str(song.get("artist") or ""),
                    "mood": "song", "picked": True, "fan_upload": row.get("ig_username") or ""}
    return None


def licensed(ig, picks: List[dict], more: Optional[List[dict]] = None, max_searches: int = 12) -> Optional[dict]:
    """The song attached on Instagram, in this order (owner, 12 Dec):
    1. one of the writer's 5-6 songs in Instagram's licensed library (the real recording, no risk);
    2. else a licensed cover of one of them (piano, instrumental... by another artist; owner, 12 Dec: "yes");
    3. else a fan upload of one of them, 30 s or longer;
    4. else the scout's songs in the licensed library.  None = the Reel keeps its free library music.
    Covers come from the same searches as step 1: no extra calls. At most max_searches + 6 + 6 light read calls."""
    try:
        covers: list = []
        hit = catalogue(ig, picks, None, max_searches, covers) if picks else None
        if hit:
            return hit
        if covers:
            rank, row, song = min(covers, key=lambda c: c[0])
            shown = row.get("display_artist") or row.get("artist")
            log(f"licensed cover on Instagram: {row.get('title')} - {shown} [{row['audio_id']}] "
                f"(for {song['title']} - {song['artist']})")
            return {"audio_id": str(row["audio_id"]), "title": row.get("title"), "artist": shown, "mood": "song",
                    "picked": True, "cover_of": song["title"]}
        hit = fan_upload(ig, picks)
        if hit:
            return hit
        return catalogue(ig, list(more or []), None, max(4, max_searches // 2)) if more else None
    except Blocked:
        return None
