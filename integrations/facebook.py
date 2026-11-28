"""Facebook Reels cross-posting (Meta Graph API, Page "video_reels" flow). Off unless FB_PAGE_ID is set.

Flow (Meta docs "Reels Publishing API"):
  1. POST /{page-id}/video_reels upload_phase=start             -> video_id
  2. POST rupload.facebook.com/video-upload/{ver}/{video_id}    header file_url: <public video URL>
  3. POST /{page-id}/video_reels upload_phase=finish video_state=PUBLISHED description=...
Needs a Page access token: derived from FB_ACCESS_TOKEN (a system-user token for the Page; falls back to IG_ACCESS_TOKEN) (GET /{page-id}?fields=access_token), which requires
the permissions pages_show_list, pages_read_engagement and pages_manage_posts on the token.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.parse
import urllib.request
from typing import Optional

GRAPH = "https://graph.facebook.com"


def log(msg: str) -> None:
    print(f"[facebook] {msg}", file=sys.stderr, flush=True)


def _call(method: str, url: str, params: Optional[dict] = None, headers: Optional[dict] = None, opener=urllib.request.urlopen) -> dict:
    data = urllib.parse.urlencode(params or {}).encode() if method == "POST" else None
    if method == "GET" and params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, data=data, method=method)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    with opener(req, timeout=120) as r:
        return json.loads(r.read().decode() or "{}")


def report_status(video_id: str, page_token: str, version: str, opener=urllib.request.urlopen, polls: int = 6,
                  wait: float = 15.0, sleep=None) -> Optional[str]:
    """Ask Facebook what really happened (GET /{video-id}?fields=status): processing / ready / published / draft."""
    import time

    sleep = sleep or time.sleep
    publish = None
    for i in range(polls):
        try:
            st = _call("GET", f"{GRAPH}/{version}/{video_id}", {"fields": "status", "access_token": page_token}, opener=opener)
        except Exception as exc:
            log(f"status check failed ({type(exc).__name__}: {str(exc)[:120]})")
            return None
        status = st.get("status") or {}
        video = status.get("video_status")
        publish = (status.get("publishing_phase") or {}).get("publish_status")
        if publish in ("published", "draft", "scheduled", "error") or video in ("error", "upload_failed", "expired"):
            break
        if i < polls - 1:
            sleep(wait)
    note = {"published": "public on the Page", "draft": "saved as a DRAFT - not public yet (the app is in Development mode: "
            "only app-role users can see it until the app is switched to Live)"}.get(publish, "still processing")
    log(f"Facebook status: video={video} publish={publish} - {note}")
    return publish


def cross_post_reel(video_url: str, description: str, opener=urllib.request.urlopen) -> Optional[str]:
    """Publish the same Reel on the Facebook Page. Returns the video id, or None (off / failed - never raises)."""
    page = os.environ.get("FB_PAGE_ID", "").strip()
    token = (os.environ.get("FB_ACCESS_TOKEN") or os.environ.get("IG_ACCESS_TOKEN") or "").strip()  # own token preferred
    version = os.environ.get("IG_API_VERSION") or "v27.0"
    if not page or not token or not video_url:
        return None
    try:
        page_token = _call("GET", f"{GRAPH}/{version}/{page}", {"fields": "access_token", "access_token": token}, opener=opener)["access_token"]
        start = _call("POST", f"{GRAPH}/{version}/{page}/video_reels", {"upload_phase": "start", "access_token": page_token}, opener=opener)
        video_id = start["video_id"]
        _call("POST", f"https://rupload.facebook.com/video-upload/{version}/{video_id}",
              headers={"Authorization": f"OAuth {page_token}", "file_url": video_url}, opener=opener)
        _call("POST", f"{GRAPH}/{version}/{page}/video_reels", {"upload_phase": "finish", "video_id": video_id,
              "video_state": "PUBLISHED", "description": description[:2000], "access_token": page_token}, opener=opener)
        log(f"cross-posted to Facebook Reels ({video_id})")
        report_status(video_id, page_token, version, opener)
        return str(video_id)
    except Exception as exc:
        log(f"Facebook cross-post skipped ({type(exc).__name__}: {str(exc)[:200]})")
        return None
