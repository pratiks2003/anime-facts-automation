"""More free picture sources for a show, beyond AniList and the fan wiki (10 Dec 2026).

New and small shows (The World's Strongest Witch, Overgeared) had ~5 official pictures between AniList and Fandom, all
rejected, so on a day nothing could be drawn their Reels were captions on an empty background. Google's image search
API is closed to new customers (developers.google.com/custom-search/v1/overview) and scraping Google is against its
terms, so these are public APIs that allow this use:

- MyAnimeList via Jikan (no key): show pictures and character pictures.
    GET https://api.jikan.moe/v4/anime/{id}/pictures       -> data[].images.jpg.image_url / large_image_url
    GET https://api.jikan.moe/v4/anime/{id}/characters     -> data[].character.{mal_id, name, images}
    GET https://api.jikan.moe/v4/characters/{id}/pictures  -> data[].image_url / large_image_url
  Spec: https://docs.api.jikan.moe (OpenAPI: github.com/jikan-me/jikan-rest storage/api-docs/api-docs.json).
  Rate limit 3 requests/second, 60/minute: calls are spaced and cached per show for the run.
- Kitsu (no key): cover image and episode thumbnails.
    GET https://kitsu.io/api/edge/anime?filter[text]=...    -> data[].attributes.{coverImage, posterImage}
    GET https://kitsu.io/api/edge/anime/{id}/episodes       -> data[].attributes.thumbnail.original
  Docs: https://kitsu.docs.apiary.io
- TMDB, only when TMDB_API_KEY is set (a free v4 read-access token; free for non-commercial use with attribution:
  developer.themoviedb.org/docs/faq): series backdrops and episode stills.
    GET https://api.themoviedb.org/3/search/tv?query=...                        (developer.themoviedb.org/reference/search-tv)
    GET https://api.themoviedb.org/3/tv/{id}/images                             -> backdrops[].file_path (tv-series-images)
    GET https://api.themoviedb.org/3/tv/{id}/season/{s}/episode/{e}/images      -> stills[].file_path (tv-episode-images)
    image URL: https://image.tmdb.org/t/p/original{file_path}                   (docs/image-basics)
  Attribution the channel must show: "This product uses the TMDB API but is not endorsed or certified by TMDB."

- Shikimori (episode screenshots) and Bangumi (official character art), both free and keyless: video/shikimori_bangumi.py.
  They come before the keyed Google Images chain (video/image_search.py), which stays the last resort.

Every picture still goes through the same gates as any other: image inspector, picture ranker (a different character
than the one named scores 0-2), our house art style, rejection memory and the after-render check. Show pictures and
episode stills are scene / mood shots; only MyAnimeList's per-character pictures are offered for a named character.
"""

from __future__ import annotations

import json
import os
import time
import urllib.parse
import urllib.request
from typing import Callable, Dict, List, Optional

JIKAN = "https://api.jikan.moe/v4"
KITSU = "https://kitsu.io/api/edge"
TMDB = "https://api.themoviedb.org/3"
TMDB_IMAGE = "https://image.tmdb.org/t/p/original"
UA = "anime-facts-automation/0.1 (+https://github.com/pratiks2003/anime-facts-automation)"
JIKAN_GAP = 0.4  # seconds between Jikan calls: under its 3/s and 60/min limits

_CACHE: Dict[str, dict] = {}
_last_jikan = [0.0]


def log(msg: str) -> None:
    print(f"[art] {msg}", flush=True)


def _json(url: str, opener: Callable, headers: Optional[dict] = None, timeout: int = 20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json", **(headers or {})})
    with opener(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def _jikan(path: str, opener: Callable):
    wait = JIKAN_GAP - (time.time() - _last_jikan[0])
    if wait > 0:
        time.sleep(wait)
    _last_jikan[0] = time.time()
    return _json(f"{JIKAN}{path}", opener)


def _big(images: dict) -> Optional[str]:
    jpg = (images or {}).get("jpg") or images or {}
    return jpg.get("large_image_url") or jpg.get("image_url")


def jikan_pictures(mal_id: int, opener: Callable) -> List[str]:
    data = _jikan(f"/anime/{int(mal_id)}/pictures", opener).get("data") or []
    return [u for u in (_big(p.get("images")) for p in data) if u]


def jikan_characters(mal_id: int, opener: Callable) -> List[dict]:
    """[{name, mal_id, image}] for the show's cast, main roles first."""
    data = _jikan(f"/anime/{int(mal_id)}/characters", opener).get("data") or []
    data.sort(key=lambda c: 0 if (c.get("role") or "").lower() == "main" else 1)
    out = []
    for c in data[:25]:
        ch = c.get("character") or {}
        if ch.get("mal_id") and ch.get("name"):
            out.append({"name": ch["name"], "mal_id": ch["mal_id"], "image": _big(ch.get("images"))})
    return out


def jikan_character_pictures(character_id: int, opener: Callable) -> List[str]:
    data = _jikan(f"/characters/{int(character_id)}/pictures", opener).get("data") or []
    return [u for u in (p.get("large_image_url") or p.get("image_url") for p in data) if u]


def kitsu_pictures(title: str, opener: Callable) -> List[str]:
    found = _json(f"{KITSU}/anime?{urllib.parse.urlencode({'filter[text]': title, 'page[limit]': 1})}", opener,
                  {"Accept": "application/vnd.api+json"}).get("data") or []
    if not found:
        return []
    attrs, kid = found[0].get("attributes") or {}, found[0].get("id")
    urls = [((attrs.get("coverImage") or {}).get("original"))]
    eps = _json(f"{KITSU}/anime/{kid}/episodes?{urllib.parse.urlencode({'page[limit]': 20})}", opener,
                {"Accept": "application/vnd.api+json"}).get("data") or []
    urls += [((e.get("attributes") or {}).get("thumbnail") or {}).get("original") for e in eps]
    return [u for u in urls if u]


def tmdb_pictures(title: str, opener: Callable, token: str, episodes: int = 8) -> List[str]:
    auth = {"Authorization": f"Bearer {token}"}
    found = _json(f"{TMDB}/search/tv?{urllib.parse.urlencode({'query': title})}", opener, auth).get("results") or []
    anime = [r for r in found if 16 in (r.get("genre_ids") or [])] or found  # 16 = Animation
    if not anime:
        return []
    tv = anime[0]["id"]
    urls = [TMDB_IMAGE + b["file_path"] for b in (_json(f"{TMDB}/tv/{tv}/images", opener, auth).get("backdrops") or [])
            if b.get("file_path")][:15]
    for e in range(1, episodes + 1):
        try:
            stills = _json(f"{TMDB}/tv/{tv}/season/1/episode/{e}/images", opener, auth).get("stills") or []
        except Exception:
            break  # past the last aired episode
        urls += [TMDB_IMAGE + s["file_path"] for s in stills[:2] if s.get("file_path")]
    return urls


def more_gallery(title: str, mal_id: Optional[int] = None, opener: Callable = urllib.request.urlopen,
                 anilist: Optional[dict] = None) -> dict:
    """{"scenes": [url], "characters": [{name, mal_id, image}], "mal_id": int|None, "bangumi": [...]}, cached per show
    for the run. Each source is optional: one being down never costs the others. `anilist` is anilist_gallery()'s
    answer (idMal, Japanese title, year, native character names), used to find the show on Shikimori and Bangumi."""
    if title in _CACHE:
        return _CACHE[title]
    from . import shikimori_bangumi as sb

    mal_id = mal_id or (anilist or {}).get("idMal")
    out: dict = {"scenes": [], "characters": [], "mal_id": mal_id, "counts": {}, "bangumi": []}
    if not mal_id:
        try:
            hits = _jikan(f"/anime?{urllib.parse.urlencode({'q': title, 'limit': 1, 'sfw': 'true'})}", opener).get("data") or []
            out["mal_id"] = hits[0]["mal_id"] if hits else None
        except Exception as exc:
            log(f"MyAnimeList search unavailable for {title!r} ({type(exc).__name__})")
    memory = sb.Memory()
    info = sb.show_info(title, anilist, out["mal_id"])
    out["info"] = info
    sources = []
    if out["mal_id"]:
        sources += [("MyAnimeList", lambda: jikan_pictures(out["mal_id"], opener))]
    sources += [("Shikimori", lambda: sb.shikimori_pictures(info, opener, memory))]  # real episode screenshots
    sources += [("Kitsu", lambda: kitsu_pictures(title, opener))]
    token = os.environ.get("TMDB_API_KEY", "").strip()
    if token:
        sources += [("TMDB", lambda: tmdb_pictures(title, opener, token))]
    for label, fetch in sources:
        try:
            urls = fetch()
        except Exception as exc:
            log(f"{label} pictures unavailable for {title!r} ({type(exc).__name__})")
            urls = []
        out["counts"][label] = len(urls)
        out["scenes"] += [u for u in urls if u not in out["scenes"]]
    if out["mal_id"]:
        try:
            out["characters"] = jikan_characters(out["mal_id"], opener)
        except Exception as exc:
            log(f"MyAnimeList cast pictures unavailable ({type(exc).__name__})")
    try:
        out["bangumi"] = sb.bangumi_cast(info, opener, memory)
    except Exception as exc:
        log(f"Bangumi cast pictures unavailable for {title!r} ({type(exc).__name__})")
    # Bangumi's art is offered for a named character only on a confident name match (character_pictures); here, at
    # the end of the list, it is a generic show shot like any other cast portrait.
    out["counts"]["Bangumi"] = len(out["bangumi"])
    out["scenes"] += [ch["image"] for ch in out["bangumi"] if ch["image"] not in out["scenes"]]
    out["_memory"] = memory
    log(f"more pictures for {title}: " + ", ".join(f"{k} {v}" for k, v in out["counts"].items())
        + f"; {len(out['characters'])} MyAnimeList characters")
    _CACHE[title] = out
    return out


def _words(text: str) -> set:
    import re

    return {w for w in re.findall(r"[a-z0-9]+", (text or "").casefold()) if len(w) > 2}


def character_pictures(gallery: dict, subject: str, opener: Callable = urllib.request.urlopen, limit: int = 6) -> List[str]:
    """MyAnimeList pictures of the one character `subject` names: the cast member sharing the most name words with it
    (MyAnimeList writes "Hermit, Lorna"; a tie on one shared word is too loose to trust, so it is skipped), then
    Bangumi's official art of that character when its Japanese name is matched confidently."""
    key = f"_pics::{subject}"
    if key in gallery:
        return gallery[key]
    want = _words(subject)
    scored = sorted(((len(want & _words(ch["name"])), ch) for ch in gallery.get("characters") or []),
                    key=lambda t: -t[0])
    urls: List[str] = []
    if want and scored and scored[0][0] and not (len(scored) > 1 and scored[1][0] == scored[0][0] and scored[0][0] < 2):
        ch = scored[0][1]
        try:
            urls = jikan_character_pictures(ch["mal_id"], opener)[:limit]
        except Exception:
            urls = []
        if ch.get("image") and ch["image"] not in urls:
            urls.insert(0, ch["image"])
    if gallery.get("bangumi") and gallery.get("info"):
        from . import shikimori_bangumi as sb

        try:
            match = sb.match_character(subject, gallery["info"], gallery["bangumi"], opener, gallery.get("_memory"))
        except Exception:
            match = None
        if match and match["image"] not in urls:
            urls.append(match["image"])
    gallery[key] = urls
    return urls
