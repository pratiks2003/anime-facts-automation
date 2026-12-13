"""The picture shelf: every show's pictures, found and looked at BEFORE its letter is written (owner, 13 Dec 2026: "we
have too many picture sources, we have the scripts and we can't find pictures beforehand").

Before: the writer invented a moment for each line ("Conan and Ran walking home after her confession"), then the render
hunted ten sources for it. Most of those moments had no picture anywhere, so the Reel showed someone else or another
scene, and the visual check held it (17 of the last 46 letter Reels scored 5 or less, mostly "wrong character").

Now:
1. stock() fills the show's shelf from four sources, once per show and topped up per new episode or new character:
   the anime's official site (stills of the newest episode), the fan wiki (each character's gallery, the episode page),
   AniList (character art, episode thumbnails, the official trailer's YouTube stills) and Shikimori (episode
   screenshots). Dropped for letters: MyAnimeList (Jikan gave 0 pictures on every run checked, 13 Dec), Kitsu, TMDB,
   Bangumi, AniBG backdrops and the keyed Google image searches (SerpKite / SerpApi): posters, cast cards, random web
   results and fan art.
2. Every picture keeps WHO it is from its source (a picture from Ran Mouri's gallery is Ran Mouri) and is described once
   by Gemini (what happens, shot, mood, focus, problems), with the source and the cast as hints.
3. menu() hands the writer the shelf: the writer picks one picture id per line and writes the line about what that
   picture shows. pick() then just downloads those pictures: nothing is searched at render time.

The shelf is assets/picture_shelf/<show>.json (URLs and descriptions, no images), committed after each run like the
picture memory, so the second Reel about a show costs no searching at all.
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Dict, Iterable, List, Optional

ROOT = Path(__file__).resolve().parents[2]
SHELF_DIR = ROOT / "assets" / "picture_shelf"
SOURCES = ("Official site", "Fan wiki", "AniList", "Shikimori")
PER_PERSON = 8          # gallery pictures per character (fan wiki), plus AniList art
SCREENSHOTS = 40        # Shikimori episode screenshots per show
MENU_SIZE = 60          # pictures offered to the writer
MIN_SIDE = 400


def log(msg: str) -> None:
    print(f"[shelf] {msg}", file=sys.stderr, flush=True)


def slug(anime: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (anime or "").casefold()).strip("-")[:80] or "anime"


def path_for(anime: str, folder: Path = SHELF_DIR) -> Path:
    return Path(folder) / f"{slug(anime)}.json"


def load(anime: str, folder: Path = SHELF_DIR) -> dict:
    try:
        data = json.loads(path_for(anime, folder).read_text())
        if isinstance(data, dict) and isinstance(data.get("pictures"), list):
            for x in data["pictures"]:
                recheck(x)
            return data
    except (OSError, ValueError):
        pass
    return {"anime": anime, "pictures": [], "people": [], "episodes": [], "general": False, "next": 1}


def recheck(x: dict) -> None:
    """A picture described before the reference portraits (13 Dec) may carry a guessed name: keep only the name its
    source gives (a character's gallery) and describe it again (redo)."""
    if x.get("named") or not x.get("described"):
        return
    x["who"] = [x["label"]] if x.get("label") else []
    x["what"], x["described"] = "", False


def save(shelf: dict, folder: Path = SHELF_DIR) -> None:
    Path(folder).mkdir(parents=True, exist_ok=True)
    shelf["updated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    path_for(shelf["anime"], folder).write_text(json.dumps(shelf, ensure_ascii=False, indent=0) + "\n")


def _key(name: str) -> str:
    return " ".join(str(name or "").casefold().split())


def same_name(a: str, b: str) -> bool:
    from .pictures import same_person

    return bool(a and b) and (_key(a) == _key(b) or same_person(a, b))


# ------------------------------------------------------------------ sources (each yields (url, label))

def _anilist(anime: str) -> dict:
    try:
        from video.official_art import anilist_gallery

        return anilist_gallery(anime) or {}
    except Exception as exc:
        log(f"AniList unavailable ({type(exc).__name__})")
        return {}


def _wiki(anime: str):
    try:
        from video.shots import anime_entry
        from video.wiki_art import FandomWiki

        entry = anime_entry(anime)
        return FandomWiki.for_anime(anime, entry.get("aliases", []), entry.get("fandom", ""))
    except Exception as exc:
        log(f"fan wiki unavailable ({type(exc).__name__})")
        return None


class Fetcher:
    """Downloads and remembers each picture's source URL (picture_catalogue.source_for)."""

    def __init__(self, anime: str, cache: Path):
        self.anime, self.cache = anime, Path(cache)
        self.cache.mkdir(parents=True, exist_ok=True)
        self._anilist: Optional[dict] = None
        self._wiki = None
        self._wiki_done = False

    @property
    def anilist(self) -> dict:
        if self._anilist is None:
            self._anilist = _anilist(self.anime)
        return self._anilist

    @property
    def wiki(self):
        if not self._wiki_done:
            self._wiki, self._wiki_done = _wiki(self.anime), True
        return self._wiki

    def download(self, url: str) -> Optional[str]:
        from video.official_art import download_art

        path = download_art(url, self.cache)
        return str(path) if path else None

    def url_of(self, path: str) -> Optional[str]:
        from video.picture_catalogue import source_for

        return (source_for(path) or {}).get("url")

    def references(self, people: Iterable[str] = (), limit: int = 12) -> Dict[str, str]:
        """name -> a downloaded portrait from AniList's character art (the show's leads first, then the named people),
        so Gemini names a character only when the picture matches them."""
        from video.shots import name_matches

        chars = list(self.anilist.get("characters") or [])
        wanted = [c for c in chars if any(name_matches(p, c[0], c[1]) for p in people if p)]
        out: Dict[str, str] = {}
        for cname, _aliases, url in wanted + [c for c in chars if c not in wanted]:
            if len(out) >= limit:
                break
            if cname in out or not url:
                continue
            p = self.download(url)
            if p:
                out[cname] = p
        return out

    def person(self, name: str) -> List[tuple]:
        """(path, source) pictures of one character: fan wiki gallery, AniList art."""
        out: List[tuple] = []
        if self.wiki:
            try:
                out += [(str(p), "Fan wiki") for p in self.wiki.images(name, self.cache, limit=PER_PERSON)]
            except Exception as exc:
                log(f"fan wiki gallery of {name} unavailable ({type(exc).__name__})")
        from video.shots import name_matches

        for cname, aliases, url in self.anilist.get("characters") or []:
            if name_matches(name, cname, aliases):
                p = self.download(url)
                if p:
                    out.append((p, "AniList"))
        return out

    def episode(self, ep: dict) -> List[tuple]:
        """(path, source) stills of one episode: the official site, then the fan wiki's episode page."""
        from video import picture_catalogue as cat

        out: List[tuple] = []
        try:
            from video.official_stills import episode_stills

            out += [(str(p), "Official site") for p in episode_stills(ep["show"], int(ep["number"]), self.cache / "official")]
        except Exception as exc:
            log(f"official stills unavailable ({type(exc).__name__})")
        out += [(p, "Fan wiki") for p in cat._fan_wiki_pictures(ep, SimpleNamespace(cache=self.cache))]
        return out

    def general(self) -> List[tuple]:
        """(path, source) pictures of the show: AniList episode shots and trailer stills, Shikimori episode screenshots."""
        g = self.anilist
        urls: List[tuple] = []
        if g.get("trailer_id"):   # YouTube's own published thumbnails of the official trailer (no download of video)
            urls += [(f"https://i.ytimg.com/vi/{g['trailer_id']}/{n}.jpg", "AniList") for n in ("maxres1", "maxres2", "maxres3")]
        urls += [(u, "AniList") for u in ([g["trailer"]] if g.get("trailer") else []) + list(g.get("episodes") or [])]
        mal_id = g.get("idMal")
        try:
            from video import shikimori_bangumi as sb

            info = sb.show_info(self.anime, g, mal_id)
            urls += [(u, "Shikimori") for u in sb.shikimori_pictures(info, _opener(), sb.Memory())[:SCREENSHOTS]]
        except Exception as exc:
            log(f"Shikimori unavailable ({type(exc).__name__})")
        out = []
        for url, source in urls:
            p = self.download(url)
            if p:
                out.append((p, source))
        return out


def _opener():
    import urllib.request

    return urllib.request.urlopen


# ------------------------------------------------------------------ stock

def usable_file(path: str) -> bool:
    from PIL import Image

    from video.clips import is_clip
    from video.image_check import technical

    if is_clip(path):
        return False
    try:
        with Image.open(path) as im:
            im = im.convert("RGB")
            return min(im.size) >= MIN_SIDE and not technical(im)
    except Exception:
        return False


def stock(anime: str, cache: Path, gemini=None, people: Iterable[str] = (), episode: Optional[dict] = None,
          fetcher: Optional[Fetcher] = None, folder: Path = SHELF_DIR) -> dict:
    """Fill the shelf with what it does not have yet: the show's own pictures (once), each named character's pictures
    (once per character) and the stills of `episode` (once per episode). Every new picture is described once."""
    from video import picture_catalogue as cat
    from video.reject_list import MATCH_BITS, hamming

    shelf = load(anime, folder)
    f = fetcher or Fetcher(anime, cache)
    known_people = {_key(p) for p in shelf["people"]}
    found: List[tuple] = []     # (path, source, label, episode)
    if not shelf.get("general"):
        found += [(p, s, "", None) for p, s in f.general()]
        shelf["general"] = True
    for name in dict.fromkeys(" ".join(str(n or "").split()) for n in people):
        if name and _key(name) not in known_people and _key(name) != _key(anime):
            found += [(p, s, name, None) for p, s in f.person(name)]
            shelf["people"].append(name)
            known_people.add(_key(name))
    if episode and episode.get("number") and int(episode["number"]) not in shelf["episodes"]:
        n = int(episode["number"])
        found += [(p, s, "", n) for p, s in f.episode(episode)]
        shelf["episodes"].append(n)
    redo(shelf, f, gemini, anime)
    seen = [int(x["h"], 16) for x in shelf["pictures"] if x.get("h")]
    new: List[dict] = []
    for path, source, label, ep in found:
        url = f.url_of(path)
        if not url or not usable_file(path):
            continue
        h = cat.fingerprint(path)
        if h is None or any(hamming(h, k) <= MATCH_BITS for k in seen):
            continue
        seen.append(h)
        new.append({"path": path, "url": url, "source": source, "label": label, "episode": ep, "h": format(h, "016x")})
    if new:
        cast = list(shelf["people"]) + [c for c, _, _ in f.anilist.get("characters") or []]
        hints = {x["path"]: (f"from {x['label']}'s gallery" if x["label"] else
                             f"a still of episode {x['episode']}" if x["episode"] else "") for x in new}
        cat.describe([x["path"] for x in new], gemini, anime, hints=hints, cast=cast,
                     refs=f.references(shelf["people"]) if gemini is not None else None, fresh=True)
        from .pictures import colourful, size_of

        for x in new:
            w, h = size_of(x["path"])
            item = {"id": f"p{shelf['next']}", "url": x["url"], "source": x["source"], "h": x["h"],
                    "label": x["label"], "episode": x["episode"], "size": [w, h], "colour": colourful(x["path"])}
            _apply(item, (cat.info(x["path"]) or {}) if x["path"] in cat.FRESH else {})
            shelf["pictures"].append(item)
            shelf["next"] += 1
        log(f"{anime}: {len(new)} new pictures on the shelf ({len(shelf['pictures'])} in all) from "
            + ", ".join(f"{s} {sum(1 for x in new if x['source'] == s)}" for s in SOURCES if any(x['source'] == s for x in new)))
    save(shelf, folder)
    return shelf


def _apply(x: dict, d: dict) -> None:
    x["who"] = (([x["label"]] if x.get("label") else [])
                + [c for c in d.get("characters") or [] if not same_name(c, x.get("label") or "")])[:5]
    for k in ("what", "shot", "mood", "period", "quality"):
        x[k] = d.get(k) or ""
    x["focus"] = d.get("focus") or [.5, .4]
    x["described"] = bool(d.get("what"))
    x["named"] = x["described"]   # named with the reference portraits (see recheck)


def redo(shelf: dict, f: Fetcher, gemini, anime: str, limit: int = 144) -> int:
    """Describe pictures a busy Gemini left undescribed on an earlier run (they were stocked by source only), and the
    ones described before the reference portraits (recheck)."""
    from video import picture_catalogue as cat

    todo = [x for x in shelf["pictures"] if not x.get("described")][:limit]
    if not todo or gemini is None:
        return 0
    paths = {}
    for x in todo:
        p = fetch(x, f.cache)
        if p:
            paths[x["id"]] = p
    if not paths:
        return 0
    cast = list(shelf["people"]) + [c for c, _, _ in f.anilist.get("characters") or []]
    hints = {paths[x["id"]]: f"from {x['label']}'s gallery" if x.get("label") else "" for x in todo if x["id"] in paths}
    cat.describe(list(paths.values()), gemini, anime, max_calls=2, hints=hints, cast=cast,
                 refs=f.references(shelf["people"]), fresh=True)
    done = 0
    for x in todo:
        d = cat.info(paths[x["id"]]) if x["id"] in paths and paths[x["id"]] in cat.FRESH else None
        if d:
            _apply(x, d)
            done += 1
    if done:
        log(f"{anime}: {done} pictures described now that Gemini answered")
    return done


# ------------------------------------------------------------------ the writer's menu and the render's pick

def _blocked(item: dict, recent: Iterable[int], bad) -> bool:
    from video.reject_list import hamming

    try:
        h = int(item["h"], 16)
    except (KeyError, ValueError, TypeError):
        return True
    if bad is not None and bad.blocked(h):
        return True
    return any(hamming(h, r) <= 8 for r in recent)


def _recent(recent: Iterable[str]) -> List[int]:
    out = []
    for r in recent or ():
        try:
            out.append(int(str(r), 16))
        except ValueError:
            continue
    return out


def usable(shelf: dict, recent: Iterable[str] = (), bad=None) -> List[dict]:
    """Pictures that may go on screen now: described (or, while Gemini is busy, known from their source: a character's
    gallery, an episode's stills), no quality problem, not used by the last Reels, not rejected."""
    rec = _recent(recent)
    return [x for x in shelf.get("pictures") or [] if (x.get("described") or x.get("label") or x.get("episode"))
            and not x.get("quality") and not _blocked(x, rec, bad)]


def _rank(x: dict, people: List[str], episode: Optional[int]) -> tuple:
    w, h = x.get("size") or [0, 0]
    return (bool(episode) and x.get("episode") == episode,
            any(same_name(a, b) for a in x.get("who") or [] for b in people),
            bool(x.get("colour", True)), min(1.0, min(w, h) / 1080))


def menu(shelf: dict, people: Iterable[str] = (), episode: Optional[int] = None, recent: Iterable[str] = (),
         bad=None, size: int = MENU_SIZE) -> List[dict]:
    """What the writer may picture: [{id, who, what, shot, mood, episode}], this episode's stills and the named
    characters first, colour before black-and-white, sharp before small. At most a few per person so every character
    the facts name gets a turn."""
    people = [p for p in people if p]
    pool = sorted(usable(shelf, recent, bad), key=lambda x: _rank(x, people, episode), reverse=True)
    out, per = [], {}
    for x in pool:
        main = _key((x.get("who") or [""])[0])
        if per.get(main, 0) >= 8:
            continue
        per[main] = per.get(main, 0) + 1
        out.append(x)
        if len(out) >= size:
            break
    return [{"id": x["id"], "who": x.get("who") or [], "what": x.get("what") or "", "shot": x.get("shot") or "",
             "mood": x.get("mood") or "", **({"episode": x["episode"]} if x.get("episode") else {})} for x in out]


def by_id(shelf: dict) -> Dict[str, dict]:
    return {x["id"]: x for x in shelf.get("pictures") or []}


def fetch(item: dict, cache: Path) -> Optional[str]:
    import hashlib

    from video.official_art import download_art

    done = Path(cache) / f"official_{hashlib.sha1(item['url'].encode()).hexdigest()[:16]}.jpg"   # official_art._save's name
    if done.exists():
        return str(done)
    path = download_art(item["url"], Path(cache))
    return str(path) if path else None


def pick(letter: dict, shots: List[dict], shelf: dict, cache: Path, recent: Iterable[str] = (), bad=None) -> tuple:
    """([{path, focus, hash, size}] one per kept shot, the kept shots). A line opens on the picture its writer chose;
    a name spoken mid-line cuts to the best unused picture of that person, and the cut is dropped when the shelf has
    none (never someone else). A line whose chosen picture is missing or used takes the best unused picture of its
    person, then one with nobody named, then any. Raises LookupError when a line has nothing at all."""
    from .pictures import hex_hash, size_of

    items = by_id(shelf)
    pool = usable(shelf, recent, bad)
    taken: set = set()
    out_pics: List[dict] = []
    out_shots: List[dict] = []

    def first(cands: List[dict]) -> Optional[dict]:
        for x in cands:
            if x["id"] in taken:
                continue
            path = fetch(x, cache)
            if path and usable_file(path):
                taken.add(x["id"])
                focus = x.get("focus") or [.5, .4]
                out_pics.append({"path": path, "focus": [min(.95, max(.05, float(focus[0]))), min(.95, max(.05, float(focus[1])))],
                                 "hash": hex_hash(path) or x["h"], "size": list(size_of(path)), "shelf_id": x["id"],
                                 "what": x.get("what") or ""})
                return x
            taken.add(x["id"])
        return None

    sharp = lambda xs: sorted(xs, key=lambda x: (bool(x.get("colour", True)), min(x.get("size") or [0, 0])), reverse=True)
    for b in shots:
        line = letter["lines"][b["line"]]
        who = b.get("who") or ""
        theirs = sharp([x for x in pool if any(same_name(w, who) for w in x.get("who") or [])])
        if b.get("word"):
            if first(theirs):
                out_shots.append(b)
            continue
        chosen = items.get(str(line.get("picture") or ""))
        cands = ([chosen] if chosen and chosen in pool else []) + theirs
        cands += sharp([x for x in pool if not x.get("who")]) + sharp(pool)
        got = first(cands)
        if not got:
            raise LookupError(f"line {b['line'] + 1} has no fresh picture on the {shelf.get('anime')} shelf")
        # the line is labelled with whoever its picture shows (the writer may show Ran on a line Conan writes), so the
        # visual check judges the picture against the right person
        out_shots.append(dict(b, who=(got.get("who") or [""])[0]))
    return out_pics, out_shots


# ------------------------------------------------------------------ ahead of time (the episode desk)

def due(season: dict, folder: Path = SHELF_DIR) -> List[dict]:
    """Shows whose newest told episode is not on their shelf yet, newest first, as stock() arguments."""
    out = []
    for s in sorted(season.get("shows") or [], key=lambda s: s.get("last_aired_at") or 0, reverse=True):
        n = s.get("told_episode")
        if not n:
            continue
        shelf = load(s["name"], folder)
        if (int(n) in shelf["episodes"] and shelf.get("general")
                and all(x.get("described") for x in shelf["pictures"])):
            continue
        ep = (season.get("episodes") or {}).get(f"{s.get('anilist_id')}:{n}") or {}
        out.append({"anime": s["name"], "people": [c for c in s.get("characters") or [] if c and c != "Narrator"][:6],
                    "episode": {"show": s["name"], "aliases": s.get("aliases") or [], "number": int(n),
                                "aired_at": int(ep.get("aired_at") or s.get("last_aired_at") or 0)}})
    return out


def main(argv: Optional[List[str]] = None) -> int:
    """Stock the shelves of the shows whose newest episode is not on them yet, so their Reels find pictures waiting."""
    import argparse

    ap = argparse.ArgumentParser(description=main.__doc__)
    ap.add_argument("--season", default=str(ROOT / "knowledge" / "season.json"))
    ap.add_argument("--max-shows", type=int, default=3)
    ap.add_argument("--cache", default=str(ROOT / "output" / "shelf"))
    args = ap.parse_args(argv)
    from video.visual_qa import Gemini

    season = json.loads(Path(args.season).read_text())
    gemini = Gemini.from_env()
    todo = due(season)[:max(0, args.max_shows)]
    log(f"{len(todo)} shelves to stock: " + ", ".join(t["anime"] for t in todo))
    for t in todo:
        try:
            s = stock(t["anime"], Path(args.cache) / slug(t["anime"]), gemini, people=t["people"], episode=t["episode"])
            log(f"{t['anime']}: {len(s['pictures'])} pictures, {len(usable(s))} ready")
        except Exception as exc:   # one show's sources being down never stops the others
            log(f"{t['anime']}: not stocked ({type(exc).__name__}: {str(exc)[:160]})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
