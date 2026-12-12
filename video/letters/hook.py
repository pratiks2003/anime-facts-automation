"""One moving clip of the show on the first screen (owner, 12 Dec 2026: "at least one clip of the anime at the start to
hook the users ... just bring one").

Only from official accounts (CLAUDE.md rule 6): the show's own Instagram (AniList external links), then the
distributors in channel.json clip_accounts, whose caption must name the show. Their Reels are found with Instagram's
business_discovery (GitHub Actions only, rule 3), downloaded without login (video.clips.download), cut from the middle
(~2.6 s, square, original audio dropped) and the source deleted. Never YouTube (rule 6), never fan pages.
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


HOOK_SECONDS = 2.6


def span(total: float, length: float = HOOK_SECONDS) -> Optional[tuple]:
    """(start, length) from the middle of an official Reel. Test Reel 12 Dec: one shot from near the end was 1.1 s of
    Crunchyroll's title card. The middle is the story; the start (logo) and the end (title card, "watch on") are not.
    Several shots in a row are fine here: it is a moving teaser, cuts included."""
    if total < 2.0:
        return None
    length = min(length, total * .5)
    start = max(.4, min(total * .35, total - length - total * .2))
    return round(start, 2), round(length, 2)


def picture_box(video: Path, start: float, length: float) -> Optional[str]:
    """"w:h:x:y" of the moving picture inside the frame. Distributors post 9:16 Reels with a wide episode clip between
    black bars (test Reel 12 Dec: the "square" hook was a strip with the bars). None when there are no bars."""
    import re
    import subprocess

    out = subprocess.run(["ffmpeg", "-hide_banner", "-ss", str(start), "-t", str(length), "-i", str(video), "-vf",
                          "cropdetect=limit=24:round=2:reset=0", "-an", "-f", "null", "-"], capture_output=True, text=True).stderr
    boxes = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", out)
    if not boxes:
        return None
    w, h, x, y = (int(v) for v in boxes[-1])
    size = re.search(r"Stream.*Video.*?(\d{2,5})x(\d{2,5})", out)
    if size and w * h >= .92 * int(size.group(1)) * int(size.group(2)):
        return None   # no bars worth cutting
    return f"{w}:{h}:{x}:{y}" if w > 80 and h > 80 else None


def middle_cut(url: str, cache: Path) -> Optional[Path]:
    """Download one official Reel, cut the hook from its middle (square, whole width, no sound), delete the source."""
    import shutil
    import tempfile
    from video.clips import cut, download, duration_of

    work = Path(tempfile.mkdtemp(prefix="hooksrc_"))
    try:
        video = download(url, work)
        part = span(duration_of(video)) if video else None
        if not part:
            return None
        return cut(video, part[0], part[1], cache, "none", fit="square", box=picture_box(video, *part))
    finally:
        shutil.rmtree(work, ignore_errors=True)  # source videos are never kept


def find(anime: str, anilist_id: Optional[int], names: Sequence[str], cache: Path) -> List[str]:
    """Frame files (30 fps, 1080x1920) of one clip, or [] (then the still stays)."""
    if not os.environ.get("GITHUB_ACTIONS"):
        log("not on GitHub Actions: no Instagram calls from here (rule 3); the first screen keeps its still")
        return []
    from video.clips import clip_frames, instagram_sources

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
    folder = None
    for url in urls[:2]:
        folder = middle_cut(url, Path(cache))
        if folder:
            break
    if not folder:
        log("the official Reels could not be cut; the first screen keeps its still")
        return []
    frames = [str(p) for p in clip_frames(folder)]
    log(f"hook clip: {len(frames)} frames ({len(frames) / 30:.1f} s)")
    return frames
