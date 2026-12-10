"""AniBG (https://anibg.com): free anime BACKGROUNDS, no characters, no key (owner approved, 10 Dec 2026).

A mood / backdrop picture for a scene that still has nothing after every show source (fan wiki, AniList,
MyAnimeList, Shikimori, Kitsu, TMDB, Bangumi). Better than captions on a plain pattern, but it is never the show's
own art: it is checked as a "setting" picture against the scene's description, never offered as a named character
or as the show.

    GET https://anibg.com/api/v1/search?q=<words>&limit=5     (OpenAPI: https://anibg.com/api/v1/openapi.json)
    -> query.{place, time} (what AniBG understood from q), results[].image.{url, width, height} (1920x1080 JPG)
  Words in q that name a place ("castle", "forest", "classroom") or a time ("night", "sunset") act as filters. A
  result is used only when AniBG recognised a PLACE in our words, so a scene with no setting gets nothing rather than
  a random backdrop. Rate limit 300/min; we make at most MAX_PER_RUN searches per render, each cached.

License (https://anibg.com/api/v1/license, https://anibg.com/license/): commercial use and modification allowed,
no attribution, AI-generated. Not allowed: redistributing the images as they are or as a pack, building an image
library from them, AI training. So a picture is only ever used inside a rendered Reel: files are downloaded to the
render's own media cache (never committed), and only the URLs are remembered in
assets/picture_memory/anibg_cache.json.
"""

from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional

API = "https://anibg.com/api/v1/search"
UA = "SenpaiReels/1.0"
CACHE_FILE = Path(__file__).resolve().parent.parent / "assets" / "picture_memory" / "anibg_cache.json"
REUSE_DAYS = 30
MAX_PER_RUN = 8

_state = {"searches": 0}


def log(msg: str) -> None:
    print(f"[art] {msg}", flush=True)


def setting_query(text: str) -> str:
    """The scene's words, trimmed to what AniBG reads (q is at most 200 characters)."""
    return " ".join(re.sub(r"[^\w\s'-]", " ", str(text or "")).split())[:200]


def _load(path: Path) -> Dict[str, dict]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def backdrops(text: str, opener: Callable = urllib.request.urlopen, cache_file: Optional[Path] = None,
              now: Optional[datetime] = None, limit: int = 3) -> List[str]:
    """Background picture URLs for a scene's setting, [] when AniBG finds no place in the words."""
    query = setting_query(text)
    if not query:
        return []
    cache_file = Path(cache_file or CACHE_FILE)
    now = now or datetime.now(timezone.utc)
    cache = _load(cache_file)
    hit = cache.get(query.casefold())
    try:
        if hit and datetime.fromisoformat(hit["at"]) > now - timedelta(days=REUSE_DAYS):
            return list(hit.get("urls") or [])[:limit]
    except (KeyError, ValueError):
        pass
    if _state["searches"] >= MAX_PER_RUN:
        return []
    _state["searches"] += 1
    req = urllib.request.Request(f"{API}?{urllib.parse.urlencode({'q': query, 'limit': 5})}",
                                 headers={"User-Agent": UA, "Accept": "application/json"})
    try:
        with opener(req, timeout=20) as resp:
            found = json.loads(resp.read().decode("utf-8", "replace"))
    except Exception as exc:
        log(f"AniBG unavailable ({type(exc).__name__})")
        return []
    place = (found.get("query") or {}).get("place")
    urls = []
    if place:
        for r in found.get("results") or []:
            img = r.get("image") or {}
            if img.get("url") and img["url"] not in urls:
                urls.append(img["url"])
    cache[query.casefold()] = {"at": now.isoformat(timespec="seconds"), "place": place, "urls": urls}
    try:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(cache, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    except OSError:
        pass
    log(f"AniBG: {len(urls)} backdrops for place {place!r}" if place else f"AniBG: no setting found in {query[:60]!r}")
    return urls[:limit]
