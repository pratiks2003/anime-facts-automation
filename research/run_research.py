"""Daily trend research (research.yml): collect signals, let the Trend Analyst agent write the brief.

Signals (all free):
- watchlist: public anime pages via Instagram business_discovery -> breakout posts (engagement vs the page's median)
- anilist: trending shows right now
- youtube: the most-viewed new anime Shorts (YT_API_KEY or our YouTube sign-in; search.list has its own 100-a-day allowance)
- ours: our recent Reels with metrics
The brief lands in Trend_Brief__c; winning topics go to the Topic_Idea__c backlog.

  python -m research.run_research [--dry-run]
"""

from __future__ import annotations

import argparse
import re
import json
import os
import statistics
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import List, Optional

DEFAULT_WATCHLIST = ["crunchyroll"]


def log(msg: str) -> None:
    print(f"[research] {msg}", file=sys.stderr, flush=True)


def watchlist(sf, brief: Optional[dict] = None) -> List[str]:
    """Who we study. The agents' own list (playbook "watchlist") wins; the owner's setting is the fallback."""
    names: List[str] = []
    try:
        config = brief if brief is not None else (sf.request("GET", "insta/research/brief", base="apexrest") or {})
        chosen = (config.get("playbook") or {}).get("watchlist") or []
        names = [str(n).strip().lstrip("@").lower() for n in (chosen or config.get("watchlist") or []) if str(n).strip()]
    except Exception as exc:
        log(f"watchlist unavailable ({exc}); using defaults")
    return list(dict.fromkeys(names or DEFAULT_WATCHLIST))[:20]


def breakouts(page: dict, days: int = 14) -> dict:
    """Score each recent post vs the page's own median (ratio >= 3 = breaking out).

    Views decide when Meta gives them (business discovery returns view_count for Reels): we grow on views, and a
    page's likes say more about its follower base than about how far a post travelled. Engagement is the fallback.
    """
    posts = page.get("posts") or []
    views = [p.get("views") for p in posts if isinstance(p.get("views"), (int, float)) and p.get("views") > 0]
    on_views = len(views) >= max(3, len(posts) // 2)  # most posts must report views, or the median is meaningless
    if on_views:
        scores = [p.get("views") or 0 for p in posts]
    else:
        scores = [p["likes"] + 3 * p["comments"] for p in posts]
    median = statistics.median([s for s in scores if s] or [0]) if scores else 0
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    out = []
    for p, score in zip(posts, scores):
        try:
            at = datetime.strptime(p["at"], "%Y-%m-%dT%H:%M:%S%z")
        except (TypeError, ValueError):
            at = None
        if at and at < cutoff:
            continue
        out.append({**p, "ratio": round(score / median, 2) if median else None})
    out.sort(key=lambda p: p["ratio"] or 0, reverse=True)
    return {"username": page.get("username"), "followers": page.get("followers"), "median_engagement": median,
            "measured_on": "views" if on_views else "likes+comments", "top_posts": out[:5]}


def watchlist_signals(ig, names: List[str]) -> tuple:
    pages, problems = [], []
    for name in names:
        try:
            pages.append(breakouts(ig.discover(name, 25)))
        except Exception as exc:
            problems.append(f"{name}: {str(exc)[:120]}")
    return pages, problems


def competitor_top_posts(pages: List[dict], limit: int = 12) -> List[dict]:
    """Breakout posts across the watched pages (engagement >= 1.5x the page's median), best first, compact."""
    rows = []
    for page in pages or []:
        for p in page.get("top_posts") or []:
            if (p.get("ratio") or 0) < 1.5:
                continue
            caption = re.sub(r"\s+", " ", str(p.get("caption") or "")).strip()
            rows.append({"page": page.get("username"), "type": p.get("type"), "times_normal": p.get("ratio"),
                         "measured_on": page.get("measured_on"), "views": p.get("views"), "audio": p.get("audio"),
                         "likes": p.get("likes"), "comments": p.get("comments"), "at": p.get("at"),
                         "hook": caption.split(". ")[0][:140], "permalink": p.get("permalink")})
    rows.sort(key=lambda r: r["times_normal"] or 0, reverse=True)
    return rows[:limit]


def anilist_signals() -> List[dict]:
    from trends.anilist import fetch_trending

    return [{"title": t.title, "trending": t.trending, "popularity": t.popularity, "score": t.average_score,
             "status": t.status, "genres": t.genres[:4]} for t in fetch_trending(limit=15)]


YT_QUERIES = ["anime #shorts", "anime edit #shorts", "anime theory #shorts"]


def youtube_signals(api_key: Optional[str] = None, opener=urllib.request.urlopen, token: Optional[str] = None,
                    queries: List[str] = YT_QUERIES) -> List[dict]:
    """Most-viewed anime Shorts of the last 4 days. One search.list call per query (YouTube gives search.list its own
    allowance of 100 calls a day) + one videos.list call. Uses YT_API_KEY, else our YouTube sign-in (youtube.readonly)."""
    if not api_key and token is None:
        from integrations.youtube import access_token

        token = access_token(opener)
    if not (api_key or token):
        return []

    def get(url: str, params: dict) -> dict:
        if api_key:
            params = {**params, "key": api_key}
        req = urllib.request.Request(f"{url}?{urllib.parse.urlencode(params)}")
        if not api_key:
            req.add_header("Authorization", f"Bearer {token}")
        with opener(req, timeout=30) as resp:
            return json.loads(resp.read().decode())

    after = (datetime.now(timezone.utc) - timedelta(days=4)).strftime("%Y-%m-%dT%H:%M:%SZ")
    ids: List[str] = []
    for query in queries:
        items = get("https://www.googleapis.com/youtube/v3/search", {"part": "snippet", "q": query, "type": "video",
                    "videoDuration": "short", "order": "viewCount", "publishedAfter": after, "maxResults": 25}).get("items", [])
        ids += [i["id"]["videoId"] for i in items if i.get("id", {}).get("videoId")]
    ids = list(dict.fromkeys(ids))[:50]
    if not ids:
        return []
    videos = get("https://www.googleapis.com/youtube/v3/videos", {"part": "statistics,snippet", "id": ",".join(ids)}).get("items", [])
    out = [{"title": v["snippet"]["title"][:140], "channel": v["snippet"].get("channelTitle"),
            "tags": (v["snippet"].get("tags") or [])[:10],
            "views": int(v.get("statistics", {}).get("viewCount", 0))} for v in videos]
    return sorted(out, key=lambda v: v["views"], reverse=True)[:30]


def our_signals(sf) -> List[dict]:
    rows = sf.query(
        "SELECT Format__c, Anime__r.Name, Hook__c, Style__r.Name, Duration_Seconds__c, "
        "(SELECT Views__c, Avg_Watch_Time_Ms__c, Shares__c, Saves__c, Likes__c FROM Social_Posts__r LIMIT 1) "
        "FROM Anime_Content__c WHERE Status__c = 'Published' ORDER BY CreatedDate DESC LIMIT 10") or []
    out = []
    for r in rows:
        post = ((r.get("Social_Posts__r") or {}).get("records") or [{}])[0]
        out.append({"format": r.get("Format__c"), "anime": (r.get("Anime__r") or {}).get("Name"), "hook": r.get("Hook__c"),
                    "style": (r.get("Style__r") or {}).get("Name"), "seconds": r.get("Duration_Seconds__c"),
                    "views": post.get("Views__c"), "avg_watch_ms": post.get("Avg_Watch_Time_Ms__c"),
                    "shares": post.get("Shares__c"), "saves": post.get("Saves__c"), "likes": post.get("Likes__c")})
    return out


def collect(sf, ig, yt_key: Optional[str]) -> dict:
    signals: dict = {"collected_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "problems": []}
    if ig is not None:
        signals["watchlist"], problems = watchlist_signals(ig, watchlist(sf))
        signals["problems"] += problems
        try:  # the Planner studies what is breaking out on competitor pages this week (angles, hooks - never content)
            from pipeline.growth import _put

            top = competitor_top_posts(signals["watchlist"])
            if top:
                _put(sf, "competitor_top_posts", {"collected_at": signals["collected_at"], "posts": top})
        except Exception as exc:
            signals["problems"].append(f"competitor top posts: {str(exc)[:120]}")
    try:  # what fans are discussing right now: forum threads, news headlines, Bluesky buzz
        from research.conversation import collect as conversation

        trending = [t["title"] for t in anilist_signals()][:8]
        talk = conversation(trending)
        signals["problems"] += talk.pop("problems", [])
        signals["conversation"] = talk
    except Exception as exc:
        signals["problems"].append(f"conversation: {str(exc)[:160]}")
    for key, fn in (("anilist", anilist_signals), ("ours", lambda: our_signals(sf)),
                    ("youtube", lambda: youtube_signals(yt_key))):
        if fn is None:
            continue
        try:
            signals[key] = fn()
        except Exception as exc:
            signals["problems"].append(f"{key}: {str(exc)[:160]}")
            signals[key] = []
    try:  # compare all sources per show: hot only when >= 2 agree; main shows weighted up
        from collections import Counter

        from rag.knowledge import load_knowledge
        from research.fusion import fuse

        counts = Counter(r["anime"] for r in load_knowledge())
        signals["show_ranking"] = fuse(signals, dict(counts), extra_shows=list(counts))
    except Exception as exc:
        signals["problems"].append(f"fusion: {str(exc)[:160]}")
    return signals


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="collect and print signals; no agent call")
    parser.add_argument("--light", action="store_true",
                        help="pre-slot refresh: news, AniList and fan buzz only - no Instagram calls (watchlist once a day)")
    args = parser.parse_args(argv)
    from pipeline.run_reel import salesforce

    sf = salesforce()
    ig = None
    if args.light:
        log("light refresh: no Instagram calls (competitor pages are read once a day)")
    else:
        try:
            from integrations.instagram import client_from_env

            ig = client_from_env()
        except Exception as exc:
            log(f"Instagram unavailable ({exc}); skipping the watchlist")
    signals = collect(sf, ig, os.environ.get("YT_API_KEY"))
    talk = signals.get("conversation") or {}
    log(f"conversation: {len(talk.get('forum', []))} threads, {len(talk.get('news', []))} headlines, "
        f"{len(talk.get('bluesky', []))} shows on Bluesky")
    log(f"signals: {len(signals.get('watchlist', []))} pages, {len(signals.get('anilist', []))} trending shows, "
        f"{len(signals.get('youtube', []))} shorts, {len(signals.get('ours', []))} of ours; problems: {signals['problems']}")
    if args.dry_run:
        print(json.dumps(signals, indent=2, ensure_ascii=False))
        return 0
    result = sf.apex_post("insta/research/brief", signals)
    if not result or result.get("error"):
        log(f"Trend Analyst failed: {result}")
        return 1
    log(f"brief: {str(result.get('summary'))[:400]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
