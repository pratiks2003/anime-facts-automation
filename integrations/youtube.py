"""YouTube Shorts cross-posting (YouTube Data API v3, resumable upload). Off unless YT_REFRESH_TOKEN is set.

Uploads are public (privacyStatus "public"); no API audit is needed for that (confirmed by the YouTube API Services
team, Nov 2026). Quota: videos.insert costs 1 unit per upload from a separate bucket of 100 uploads a day.

Stats read-back (video_stats): videos.list part=statistics, 1 unit per call (https://developers.google.com/youtube/v3/docs/videos/list);
ids are sent in batches of 50 (the docs give no id cap; 50 = the API's usual page size). Google's docs say to use
an API key for requests that only read public data (https://developers.google.com/youtube/v3/guides/authentication), so it
uses YT_API_KEY when set. Without it, it tries the existing OAuth token; that token only has the upload scope only until 7 Dec (now also youtube.readonly), and the
docs don't say that scope can read stats - if it gets HTTP 403, add the YT_API_KEY secret.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Optional

TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status"
VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"
MAX_IDS_PER_CALL = 50


def log(msg: str) -> None:
    print(f"[youtube] {msg}", file=sys.stderr, flush=True)


def access_token(opener=urllib.request.urlopen) -> Optional[str]:
    cid, secret, refresh = (os.environ.get(k, "").strip() for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN"))
    if not (cid and secret and refresh):
        return None
    body = urllib.parse.urlencode({"client_id": cid, "client_secret": secret, "refresh_token": refresh,
                                   "grant_type": "refresh_token"}).encode()
    with opener(urllib.request.Request(TOKEN_URL, data=body), timeout=30) as r:
        return json.loads(r.read().decode())["access_token"]


def shorts_metadata(caption: str, anime: str) -> dict:
    first = caption.strip().split("\n")[0]
    title = re.sub(r"\s+", " ", re.sub(r"#\w+", "", first)).strip()[:85] or f"{anime} secret"
    tags = [t.lstrip("#") for t in re.findall(r"#\w+", caption)][:12]
    return {"snippet": {"title": f"{title} #Shorts", "description": caption[:4800], "tags": tags, "categoryId": "1"},
            "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}}


def upload_short(video: Path, caption: str, anime: str = "", opener=urllib.request.urlopen) -> Optional[str]:
    """Upload the Reel as a YouTube Short. Returns the video id, or None (off / failed - never raises)."""
    try:
        token = access_token(opener)
        if not token or not video or not Path(video).is_file():
            return None
        meta = json.dumps(shorts_metadata(caption, anime)).encode()
        size = Path(video).stat().st_size
        start = urllib.request.Request(UPLOAD_URL, data=meta, method="POST")
        for k, v in {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8",
                     "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)}.items():
            start.add_header(k, v)
        with opener(start, timeout=60) as r:
            session = r.headers["Location"]
        put = urllib.request.Request(session, data=Path(video).read_bytes(), method="PUT")
        put.add_header("Authorization", f"Bearer {token}")
        put.add_header("Content-Type", "video/mp4")
        with opener(put, timeout=600) as r:
            video_id = json.loads(r.read().decode()).get("id")
        log(f"uploaded YouTube Short https://youtube.com/shorts/{video_id}")
        return video_id
    except Exception as exc:
        log(f"YouTube upload skipped ({type(exc).__name__}: {str(exc)[:200]})")
        return None


def video_stats(video_ids, opener=urllib.request.urlopen) -> dict:
    """{video_id: {"views", "likes", "comments"}} for our public Shorts. 1 quota unit per 50 ids. Raises on HTTP errors."""
    ids = [v for v in dict.fromkeys(str(i).strip() for i in video_ids or []) if v]
    if not ids:
        return {}
    key = os.environ.get("YT_API_KEY", "").strip()
    token = None if key else access_token(opener)
    if not (key or token):
        return {}
    out = {}
    for i in range(0, len(ids), MAX_IDS_PER_CALL):
        params = {"part": "statistics", "id": ",".join(ids[i:i + MAX_IDS_PER_CALL])}  # maxResults is not supported with id
        if key:
            params["key"] = key
        req = urllib.request.Request(f"{VIDEOS_URL}?{urllib.parse.urlencode(params)}")
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        with opener(req, timeout=30) as r:
            data = json.loads(r.read().decode())
        for item in data.get("items") or []:
            st = item.get("statistics") or {}
            out[item.get("id")] = {k: int(st[f]) for k, f in (("views", "viewCount"), ("likes", "likeCount"),
                                                                ("comments", "commentCount")) if str(st.get(f, "")).isdigit()}
    return out
