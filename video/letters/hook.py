"""One moving clip of the show on the first screen (owner, 12 Dec 2026: "at least one clip of the anime at the start to
hook the users ... just bring one").

Only from official accounts (CLAUDE.md rule 6): the show's own Instagram (AniList external links), then the
distributors in channel.json clip_accounts, whose caption must name the show. Their Reels are found with Instagram's
business_discovery (GitHub Actions only, rule 3), downloaded without login (video.clips.download), cut inside one shot
(1-2.4 s, original audio dropped) and the source deleted. Never YouTube (rule 6), never fan pages.
At most 2 account lookups and 2 downloads per Reel. No clip -> the first screen keeps the still picture.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path
from typing import List, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
MAX_LOOKUPS = 2


def log(msg: str) -> None:
    print(f"[hook clip] {msg}", file=sys.stderr, flush=True)


def show_accounts(anilist_id: Optional[int], opener=urllib.request.urlopen) -> List[str]:
    if not anilist_id:
        return []
    from pipeline.ingest import USER_AGENT
    from video.official_art import official_instagram

    body = json.dumps({"query": "query($id:Int){Media(id:$id){externalLinks{site url}}}", "variables": {"id": int(anilist_id)}})
    req = urllib.request.Request("https://graphql.anilist.co", data=body.encode(),
                                 headers={"Content-Type": "application/json", "User-Agent": USER_AGENT})
    try:
        with opener(req, timeout=20) as resp:
            links = json.loads(resp.read().decode())["data"]["Media"]["externalLinks"] or []
    except Exception as exc:
        log(f"AniList links unavailable ({type(exc).__name__})")
        return []
    return official_instagram(links)


def distributors() -> List[str]:
    try:
        return list(json.loads((ROOT / "channel.json").read_text()).get("clip_accounts") or [])
    except (OSError, ValueError):
        return []


def find(anime: str, anilist_id: Optional[int], names: Sequence[str], cache: Path) -> List[str]:
    """Frame files (30 fps, 1080x1920) of one clip, or [] (then the still stays)."""
    if not os.environ.get("GITHUB_ACTIONS"):
        log("not on GitHub Actions: no Instagram calls from here (rule 3); the first screen keeps its still")
        return []
    from video.clips import clip_frames, collect_clips, instagram_sources

    own = show_accounts(anilist_id)
    urls: List[str] = []
    if own:
        urls = instagram_sources([anime, *names], own[:MAX_LOOKUPS], limit=2, require_mention=False)
        log(f"the show's own accounts {own[:MAX_LOOKUPS]}: {len(urls)} Reels")
    if not urls:
        left = MAX_LOOKUPS - min(len(own), MAX_LOOKUPS)
        if left > 0:
            urls = instagram_sources([anime, *names], distributors()[:left], limit=2)
            log(f"distributors {distributors()[:left]}: {len(urls)} Reels naming {anime}")
    if not urls:
        log("no official clip found; the first screen keeps its still")
        return []
    clips = collect_clips(urls[:2], Path(cache), "none", None, max_clips=1, per_video=3, fit=True)
    if not clips:
        return []
    frames = [str(p) for p in clip_frames(clips[0])]
    log(f"hook clip: {len(frames)} frames ({len(frames) / 30:.1f} s)")
    return frames
