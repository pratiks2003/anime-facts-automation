"""Official episode stills: the frames each anime's own website posts for every new episode (its "Story" page).

Owner, 11 Dec 2026: "I don't want repeated shots". A brand-new episode has almost no pictures on fan wikis yet, so the
same art repeated. Japanese official sites post 4-8 stills from each episode on its story page, usually the day it airs:
studio-released promotion, the same frames fans see. One general reader instead of one per site:

1. the official site from AniList (all 40 airing shows had one on 11 Dec), else from the season snapshot;
2. its story index (a link whose address or text says story / ストーリー / あらすじ / episode);
3. the page for episode N (a link naming 第N話, #N, EP N, or N as the last part of its address), else the index itself;
4. the pictures on that page shaped like TV frames (wide, 16:9 or close) and at least 640 px wide.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable, List, Optional

ANILIST = "https://graphql.anilist.co"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
MIN_WIDTH = 640
FRAME_RATIO = (1.55, 1.95)  # TV frames are 16:9 (1.78); posters, logos and banners are not
MAX_STILLS = 10
SKIP = re.compile(r"(logo|icon|btn|button|banner|sns|ogp|twitter|x_|share|title|bg_|header|footer|nav|menu|arrow|"
                  r"close|loading|spacer|dummy|blank|chara|character|cast|staff|bd|dvd|goods|music|cd_|jacket)", re.I)
STORY_WORDS = re.compile(r"(story|ストーリー|あらすじ|episode|introduction)", re.I)


def log(msg: str) -> None:
    print(f"[official] {msg}", file=sys.stderr, flush=True)


def _get(url: str, opener: Callable, limit: int = 3_000_000) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ja,en;q=0.8"})
    with opener(req, timeout=25) as resp:
        return resp.read(limit)


def _page(url: str, opener: Callable) -> str:
    raw = _get(url, opener)
    for enc in ("utf-8", "shift_jis", "euc-jp"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def official_site(anilist_id: Optional[int], opener: Callable = urllib.request.urlopen) -> Optional[str]:
    if not anilist_id:
        return None
    body = json.dumps({"query": "query($id:Int){Media(id:$id){externalLinks{site url}}}", "variables": {"id": anilist_id}})
    req = urllib.request.Request(ANILIST, body.encode(), {"Content-Type": "application/json", "Accept": "application/json",
                                                          "User-Agent": UA})
    with opener(req, timeout=20) as resp:
        links = json.loads(resp.read().decode())["data"]["Media"]["externalLinks"] or []
    for link in links:
        if "official" in (link.get("site") or "").lower() and link.get("url"):
            return link["url"]
    return None


def _links(page: str, base: str) -> List[tuple]:
    out = []
    for href, text in re.findall(r'(?is)<a\b[^>]*href=["\']([^"\'#][^"\']*|#[^"\']+)["\'][^>]*>(.*?)</a>', page):
        text = html.unescape(re.sub(r"<[^>]+>", " ", text))
        alt = " ".join(re.findall(r'alt=["\']([^"\']*)', text)) if "alt=" in text else ""
        out.append((urllib.parse.urljoin(base, html.unescape(href)), re.sub(r"\s+", " ", f"{text} {alt}").strip()))
    return out


def _same_site(url: str, site: str) -> bool:
    a, b = urllib.parse.urlparse(url).netloc, urllib.parse.urlparse(site).netloc
    return bool(a) and (a == b or a.endswith("." + b.split(".", 1)[-1]))


def _names_episode(url: str, text: str, n: int) -> bool:
    if re.search(rf"(第\s*{n}\s*話|#\s*0*{n}\b|\bEP(ISODE)?\.?\s*0*{n}\b|\b0*{n}\s*話)", text, re.I):
        return True
    path = urllib.parse.urlparse(url)
    last = (path.path.rstrip("/").rsplit("/", 1)[-1] + "?" + path.query).lower()
    return bool(re.fullmatch(rf"(ep|episode|story|no|vol|s)?[_-]?0*{n}(\.html?|\.php)?\?(.*(ep|id|no|story)=0*{n}\b.*)?", last)
                or re.search(rf"(^|&)(ep|id|no|story|episode)=(ep)?0*{n}\b", path.query))


def episode_page(site: str, n: int, opener: Callable = urllib.request.urlopen) -> Optional[str]:
    """The official page for episode n (its own page, or the story index when it lists every episode on one page)."""
    home = _page(site, opener)
    candidates = [u for u, t in _links(home, site) if _same_site(u, site) and _names_episode(u, t, n)
                  and STORY_WORDS.search(u)]  # a news post that mentions 第10話 is not the episode's page (Black Clover)
    if candidates:
        return candidates[0]
    indexes = list(dict.fromkeys(u.split("#")[0] for u, t in _links(home, site)
                                 if _same_site(u, site) and STORY_WORDS.search(u + " " + t)
                                 and u.split("#")[0].rstrip("/") != site.rstrip("/")))
    fallback = None
    for index in indexes[:3]:
        try:
            page = _page(index, opener)
        except Exception:
            continue
        links = [(u, t) for u, t in _links(page, index) if _same_site(u, site)]
        found = [u for u, t in links if _names_episode(u, t, n)]
        numbers = sorted({int(m) for u, t in links for m in re.findall(r"(?:#|第)\s*(\d{1,4})", t)})
        if numbers and numbers[0] > n:
            # numbered across seasons (Apothecary Diaries S3 ep 10 = "#58"; this season's list starts at #49)
            overall = numbers[0] + n - 1
            found = [u for u, t in links if _names_episode(u, t, overall)] + found
        story = [u for u in found if STORY_WORDS.search(u)]
        if story:
            return story[0]
        if re.search(rf"第\s*{n}\s*話", page) and STORY_WORDS.search(index):
            return index
        fallback = fallback or (found[0] if found else None)
    return fallback


def _images(page: str, base: str) -> List[str]:
    urls = re.findall(r'(?i)(?:src|data-src|data-original|data-lazy|href)=["\']([^"\']+\.(?:jpe?g|png|webp))(?:\?[^"\']*)?["\']',
                      page)
    urls += re.findall(r'(?i)url\(["\']?([^"\')]+\.(?:jpe?g|png|webp))', page)
    out = []
    for u in urls:
        full = urllib.parse.urljoin(base, html.unescape(u))
        if not SKIP.search(full.rsplit("/", 1)[-1]) and full not in out:
            out.append(full)
    return out


def stills(site: str, n: int, cache: Path, opener: Callable = urllib.request.urlopen,
           limit: int = MAX_STILLS) -> List[str]:
    """Downloaded TV-frame pictures from the official page for episode n."""
    from PIL import Image

    page_url = episode_page(site, n, opener)
    if not page_url:
        log(f"{site}: no page for episode {n}")
        return []
    page = _page(page_url, opener)
    cache.mkdir(parents=True, exist_ok=True)
    out: List[str] = []
    for url in _images(page, page_url):
        if len(out) >= limit:
            break
        path = cache / ("official_" + hashlib.sha1(url.encode()).hexdigest()[:16] + Path(urllib.parse.urlparse(url).path).suffix.lower())
        try:
            if not path.exists():
                path.write_bytes(_get(url, opener, 8_000_000))
            with Image.open(path) as im:
                w, h = im.size
            if w >= MIN_WIDTH and FRAME_RATIO[0] <= w / max(h, 1) <= FRAME_RATIO[1]:
                from .picture_catalogue import remember_source

                remember_source(str(path), url, "Official anime site")
                out.append(str(path))
            else:
                path.unlink(missing_ok=True)
        except Exception:
            path.unlink(missing_ok=True)
    log(f"{page_url}: {len(out)} episode {n} stills")
    return out


def episode_stills(show: str, n: int, cache: Path, anilist_id: Optional[int] = None,
                   opener: Callable = urllib.request.urlopen) -> List[str]:
    """Official stills of episode n of a show (never raises: pictures are an improvement, not a new way to fail)."""
    try:
        if not anilist_id:
            from pipeline.episodes import load_state
            from pipeline.planner import _season_show

            anilist_id = (_season_show(load_state(), show) or {}).get("anilist_id")
        site = official_site(anilist_id, opener)
        if not site:
            log(f"{show}: no official site known")
            return []
        return stills(site, n, cache, opener)
    except Exception as exc:
        log(f"{show} episode {n}: official stills unavailable ({type(exc).__name__}: {str(exc)[:120]})")
        return []
