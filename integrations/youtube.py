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
import time
import urllib.error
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


def shorts_metadata(caption: str, anime: str, youtube: Optional[dict] = None, credit: str = "") -> dict:
    """Title / description / tags for the Short. The Planner can write its own for YouTube (directive "youtube");
    otherwise they come from the Instagram caption. credit is a licence line (e.g. the narration engine's CC BY 4.0
    credit) added at the end of the YouTube description only: the video and the Instagram caption stay clean."""
    first = caption.strip().split("\n")[0]
    title = re.sub(r"\s+", " ", re.sub(r"#\w+", "", first)).strip()[:85] or f"{anime} secret"
    tags = [t.lstrip("#") for t in re.findall(r"#\w+", caption)][:12]
    description = caption[:4800]
    yt = youtube if isinstance(youtube, dict) else {}
    if str(yt.get("title") or "").strip():
        title = re.sub(r"\s+", " ", str(yt["title"])).strip()[:90]
    if str(yt.get("description") or "").strip():
        description = str(yt["description"]).strip()[:4800]
    credit = str(credit or "").strip()
    if credit and credit not in description:
        description = f"{description[:4800 - len(credit) - 2].rstrip()}\n\n{credit}"
    if isinstance(yt.get("tags"), list) and yt["tags"]:
        tags = [str(t).lstrip("#").strip()[:30] for t in yt["tags"] if str(t).strip()][:15]
    full = title if "#shorts" in title.lower() else f"{title} #Shorts"
    return {"snippet": {"title": full[:100], "description": description, "tags": tags, "categoryId": "1"},
            "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}}


def upload_short(video: Path, caption: str, anime: str = "", opener=urllib.request.urlopen, youtube: Optional[dict] = None,
                 credit: str = "") -> Optional[str]:
    """Upload the Reel as a YouTube Short. Returns the video id, or None (off / failed - never raises)."""
    try:
        token = access_token(opener)
        if not token or not video or not Path(video).is_file():
            return None
        meta = json.dumps(shorts_metadata(caption, anime, youtube, credit)).encode()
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


# thumbnails.set (docs checked 8 Dec 2026): POST the image as the raw body, videoId in the query, no JSON body.
# "Uploads a custom video thumbnail to YouTube and sets it for a video, including YouTube Shorts." For a Short it must be
# called only after processing finishes (processingDetails.processingStatus == "succeeded"), or it may not be applied.
# Scopes accepted: youtube, youtubepartner, youtube.force-ssl, youtube.upload (we upload with youtube.upload).
# A custom thumbnail is an INTERMEDIATE channel feature (support.google.com/youtube/answer/9890437), unlocked by phone
# verification; without it the API answers 403. There is also a daily per-channel limit (429), lower on intermediate access.
THUMBNAIL_URL = "https://youtube.googleapis.com/upload/youtube/v3/thumbnails/set"
VERIFY_HINT = ("YouTube refused the cover (403). Custom thumbnails need a verified channel: open youtube.com/verify once "
               "on the channel. Nothing else is affected - the Short is live with YouTube's own frame.")


def processing_status(token: str, video_id: str, opener=urllib.request.urlopen) -> Optional[str]:
    """"uploaded" / "processing" / "succeeded" / "failed" / "terminated", or None when it cannot be read."""
    try:
        data = _api(token, "videos", {"part": "processingDetails", "id": video_id}, opener)
        items = data.get("items") or []
        return ((items[0].get("processingDetails") or {}).get("processingStatus")) if items else None
    except Exception:
        return None


def set_thumbnail(video_id: str, image=None, opener=urllib.request.urlopen, sleeper=time.sleep,
                  tries: int = 6, wait: int = 20, image_bytes: Optional[bytes] = None) -> str:
    """Set our designed cover as the Short's thumbnail. Returns "set", "skipped: ..." or "failed: ..." - never raises."""
    try:
        if image_bytes is None:
            image = Path(image) if image else None
            if not video_id or image is None or not image.is_file():
                return "skipped: no cover"
            image_bytes = image.read_bytes()
        elif not video_id:
            return "skipped: no cover"
        token = access_token(opener)
        if not token:
            return "skipped: no YouTube token"
        for attempt in range(tries):
            status = processing_status(token, video_id, opener)
            if status == "succeeded":
                break
            if status in ("failed", "terminated"):
                return f"skipped: YouTube {status} processing the Short"
            if attempt == tries - 1:
                return f"failed: still {status or 'processing'} after {tries * wait}s - the cover was not applied"
            sleeper(wait)
        req = urllib.request.Request(f"{THUMBNAIL_URL}?videoId={urllib.parse.quote(video_id)}",
                                     data=image_bytes, method="POST")
        req.add_header("Authorization", f"Bearer {token}")
        req.add_header("Content-Type", "image/jpeg")
        with opener(req, timeout=120) as r:
            r.read()
        log(f"cover set on https://youtube.com/shorts/{video_id}")
        return "set"
    except urllib.error.HTTPError as exc:
        if exc.code == 403:
            log(VERIFY_HINT)
            return "failed: not verified (403) - youtube.com/verify"
        if exc.code == 429:
            # "There's a limit to how many custom thumbnails a channel can upload each day" (support.google.com/youtube/answer/72431).
            # Intermediate access has the lower limit; it resets in 24 h. The Short keeps YouTube's own frame.
            log("YouTube's daily custom-thumbnail limit is reached; this Short keeps YouTube's frame.")
            return "failed: daily thumbnail limit reached (429) - resets in 24 h"
        return f"failed: HTTP {exc.code}"
    except Exception as exc:
        return f"failed: {type(exc).__name__}: {str(exc)[:120]}"


def set_thumbnail_from_url(video_id: str, cover_url: str, opener=urllib.request.urlopen, sleeper=time.sleep) -> str:
    """Same, for the publish-an-approved-Reel path, where the cover only exists as a public URL (release asset)."""
    try:
        if not cover_url:
            return "skipped: no cover"
        with opener(urllib.request.Request(cover_url, headers={"User-Agent": "senpai-secrets"}), timeout=60) as r:
            data = r.read()
    except Exception as exc:
        return f"failed: cover download {type(exc).__name__}"
    return set_thumbnail(video_id, opener=opener, sleeper=sleeper, image_bytes=data)


def video_stats(video_ids, opener=urllib.request.urlopen) -> dict:
    """{video_id: {"views", "likes", "comments", "shares"}} for our public Shorts. 1 quota unit per 50 ids. Raises on HTTP errors."""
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
                                                                ("comments", "commentCount"), ("shares", "shareCount"))
                                   if str(st.get(f, "")).isdigit()}
    return out


# ------------------------------------------------------------------ comments (scope youtube.force-ssl)
# Docs (checked 7 Dec 2026): commentThreads.list part=snippet,replies videoId, maxResults 1-100, textFormat plainText,
# 1 unit; the replies part holds at most 5 replies - comments.list parentId returns all (1 unit); comments.insert
# with snippet.parentId + snippet.textOriginal posts a reply (50 units). Default quota 10,000 units a day.
API = "https://www.googleapis.com/youtube/v3"


def _api(token: str, path: str, params: dict, opener, body: Optional[dict] = None) -> dict:
    url = f"{API}/{path}?{urllib.parse.urlencode(params)}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if body is not None else "GET")
    req.add_header("Authorization", f"Bearer {token}")
    if body is not None:
        req.add_header("Content-Type", "application/json; charset=UTF-8")
    try:
        with opener(req, timeout=30) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8", errors="replace"))
        except json.JSONDecodeError:
            payload = {}
        error = payload.get("error") if isinstance(payload, dict) else {}
        error = error if isinstance(error, dict) else {}
        errors = error.get("errors")
        errors = errors if isinstance(errors, list) else []
        reason = errors[0].get("reason") if errors and isinstance(errors[0], dict) else error.get("status")
        message = error.get("message") or exc.reason
        detail = f"{reason}: {message}" if reason and reason != message else str(message)
        raise RuntimeError(f"YouTube API HTTP {exc.code}: {detail}") from exc


def my_channel_id(token: str, opener=urllib.request.urlopen) -> Optional[str]:
    items = _api(token, "channels", {"part": "id", "mine": "true"}, opener).get("items") or []
    return items[0].get("id") if items else None


def _comment(c: dict) -> dict:
    sn = c.get("snippet") or {}
    return {"id": c.get("id"), "text": sn.get("textDisplay") or sn.get("textOriginal") or "", "likes": sn.get("likeCount") or 0,
            "at": sn.get("publishedAt") or "", "author_channel": (sn.get("authorChannelId") or {}).get("value")}


def comment_threads(token: str, video_id: str, opener=urllib.request.urlopen, max_results: int = 50) -> list:
    """Newest threads on one video: [{top-level comment..., "replies": [...], "total_replies": n}]."""
    data = _api(token, "commentThreads", {"part": "snippet,replies", "videoId": video_id, "maxResults": str(max_results),
                                          "order": "time", "textFormat": "plainText"}, opener)
    out = []
    for t in data.get("items") or []:
        sn = t.get("snippet") or {}
        top = _comment(sn.get("topLevelComment") or {})
        top["replies"] = [_comment(r) for r in (t.get("replies") or {}).get("comments") or []]
        top["total_replies"] = int(sn.get("totalReplyCount") or 0)
        out.append(top)
    return out


def comment_replies(token: str, parent_id: str, opener=urllib.request.urlopen) -> list:
    data = _api(token, "comments", {"part": "snippet", "parentId": parent_id, "maxResults": "100", "textFormat": "plainText"}, opener)
    return [_comment(c) for c in data.get("items") or []]


def reply_comment(token: str, parent_id: str, text: str, opener=urllib.request.urlopen) -> str:
    """Reply under a top-level comment (YouTube has one level of replies). Returns the new comment id."""
    if not text.strip():
        raise ValueError("empty reply")
    data = _api(token, "comments", {"part": "snippet"}, opener,
                body={"snippet": {"parentId": parent_id, "textOriginal": text[:9000]}})
    if not data.get("id"):
        raise RuntimeError(f"reply returned no id: {str(data)[:200]}")
    return str(data["id"])
