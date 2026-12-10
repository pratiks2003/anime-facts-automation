"""Google Images through keyed search APIs: the LAST resort for a scene still short of pictures (owner approved, 10 Dec).

Used only after the free sources (fan wiki, AniList, MyAnimeList, Shikimori, Kitsu, TMDB, Bangumi) left a scene
short, and only for the providers whose key is set. Providers are tried in order: one with no key, out of credits (402 / 429 / quota error)
or returning nothing hands over to the next. Adding one later = a small function returning [Hit] + an entry in
PROVIDERS.

1. SerpKite (SERPKITE_API_KEY) - https://serpkite.com/docs/endpoints/images
   POST https://api.serpkite.com/v1/images, "Authorization: Bearer <key>", JSON {"q", "country", "safe", "num"}
   -> results[].{image_url, image_width, image_height, link, domain}. 1 credit per page of up to 100 images; 2,500
   free credits, then 1,000 a month. Billed responses carry X-Credits-Remaining; at 0 we stop asking it this run.
   402 insufficient_credits, 429 rate_limited.
2. SerpApi (SERPAPI_KEY) - https://serpapi.com/google-images-api
   GET https://serpapi.com/search.json?engine=google_images&q=...&api_key=...&imgsz=l&safe=active
   -> images_results[].{original, original_width, original_height, link}. Free plan 250 searches a month, 50 an hour
   (https://serpapi.com/pricing).

Shared by all providers: every query's results are kept in assets/picture_memory/image_search_cache.json (committed
after each Reel by reel.yml) and never searched again within REUSE_DAYS, and at most MAX_PER_RUN searches happen in
one render. Keys are never logged or stored. Every picture still passes the same gates as any other: size, image
inspector, picture ranker / character check, rejection memory, dedupe, house art style and the after-render check.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, List, NamedTuple, Optional, Tuple

UA = "anime-facts-automation/0.1"
CACHE_FILE = Path(__file__).resolve().parent.parent / "assets" / "picture_memory" / "image_search_cache.json"
REUSE_DAYS = 30
MAX_PER_RUN = 6
MIN_SIDE = 500

_state = {"searches": 0, "spent": set()}  # per run: searches made, providers out of credits


class Hit(NamedTuple):
    url: str
    width: int
    height: int
    page: str


class OutOfCredits(RuntimeError):
    """The provider has no credits (or is rate-limiting us): move on to the next one."""


def log(msg: str) -> None:
    print(f"[art] {msg}", flush=True)


def _int(v) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def _call(req: urllib.request.Request, opener: Callable) -> Tuple[dict, dict]:
    try:
        with opener(req, timeout=40) as resp:
            headers = {k.lower(): v for k, v in (getattr(resp, "headers", None) or {}).items()}
            return json.loads(resp.read().decode("utf-8", "replace")), headers
    except urllib.error.HTTPError as exc:
        if exc.code in (402, 429):
            raise OutOfCredits(f"HTTP {exc.code}") from None
        raise


def serpkite(query: str, key: str, opener: Callable) -> List[Hit]:
    body = json.dumps({"q": query, "country": "us", "safe": "active", "num": 100}).encode()
    req = urllib.request.Request("https://api.serpkite.com/v1/images", data=body, method="POST",
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                          "User-Agent": UA})
    data, headers = _call(req, opener)
    if str(headers.get("x-credits-remaining", "")).strip() in ("0", "0.0"):
        _state["spent"].add("SerpKite")  # this answer was the last one we can afford
    return [Hit(r["image_url"], _int(r.get("image_width")), _int(r.get("image_height")), r.get("link") or "")
            for r in data.get("results") or [] if r.get("image_url")]


def serpapi(query: str, key: str, opener: Callable) -> List[Hit]:
    params = {"engine": "google_images", "q": query, "api_key": key, "imgsz": "l", "safe": "active"}
    req = urllib.request.Request(f"https://serpapi.com/search.json?{urllib.parse.urlencode(params)}",
                                 headers={"User-Agent": UA})
    data, _ = _call(req, opener)
    if data.get("error") and "run out" in str(data["error"]).lower():
        raise OutOfCredits(str(data["error"])[:80])
    return [Hit(r["original"], _int(r.get("original_width")), _int(r.get("original_height")), r.get("link") or "")
            for r in data.get("images_results") or [] if r.get("original")]


# (name, env var with the key, function). Order = preference.
PROVIDERS: List[Tuple[str, str, Callable[[str, str, Callable], List[Hit]]]] = [
    ("SerpKite", "SERPKITE_API_KEY", serpkite),
    ("SerpApi", "SERPAPI_KEY", serpapi),
]


def ranked(hits: List[Hit]) -> List[str]:
    """Big pictures first, portrait (fits a 9:16 Reel) ahead of landscape; small ones dropped."""
    good = [h for h in hits if h.url and min(h.width, h.height) >= MIN_SIDE]
    good.sort(key=lambda h: (h.height < h.width, -(h.width * h.height)))
    return list(dict.fromkeys(h.url for h in good))


def _load(path: Path) -> Dict[str, dict]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def available() -> bool:
    return any(os.environ.get(env, "").strip() for _, env, _ in PROVIDERS)


def search(query: str, opener: Callable = urllib.request.urlopen, cache_file: Path = CACHE_FILE,
           now: Optional[datetime] = None, limit: int = 8) -> List[str]:
    """Picture URLs for a query: from the 30-day cache, else the first provider that answers (within the run cap)."""
    query = " ".join(str(query or "").split())[:120]
    keyed = [(name, os.environ.get(env, "").strip(), fn) for name, env, fn in PROVIDERS]
    keyed = [(n, k, fn) for n, k, fn in keyed if k and n not in _state["spent"]]
    if not query or not any(os.environ.get(env, "").strip() for _, env, _ in PROVIDERS):
        return []
    now = now or datetime.now(timezone.utc)
    cache = _load(cache_file)
    hit = cache.get(query.casefold())
    if hit:
        try:
            fresh = datetime.fromisoformat(hit["at"]) > now - timedelta(days=REUSE_DAYS)
        except (KeyError, ValueError):
            fresh = False
        if fresh:
            return ranked([Hit(*r) for r in hit.get("results") or []])[:limit]
    for name, key, fn in keyed:
        if _state["searches"] >= MAX_PER_RUN:
            log(f"image search: {MAX_PER_RUN} searches this run already; skipped {query!r}")
            return []
        _state["searches"] += 1
        try:
            hits = fn(query, key, opener)
        except OutOfCredits as exc:
            _state["spent"].add(name)
            log(f"image search: {name} out of credits / rate-limited ({exc}); trying the next provider")
            continue
        except Exception as exc:
            log(f"image search: {name} failed ({type(exc).__name__}); trying the next provider")
            continue
        if not hits:
            log(f"image search: {name} found nothing for {query!r}; trying the next provider")
            continue
        cache[query.casefold()] = {"at": now.isoformat(timespec="seconds"), "provider": name,
                                   "results": [list(h) for h in hits[:60]]}
        try:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps(cache, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
        except OSError:
            pass
        urls = ranked(hits)
        log(f"image search: {name} gave {len(urls)} usable pictures for {query!r} "
            f"({_state['searches']}/{MAX_PER_RUN} searches this run)")
        return urls[:limit]
    return []
