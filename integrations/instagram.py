"""Instagram Reels publishing (Meta Graph API v27.0, docs checked 2026-11-24).

Two login setups are supported (env IG_LOGIN):
  unified    (default) Instagram API with Unified Login. Business Integration System User
             token ("EAA..."), host graph.facebook.com, IG account found via
             /me/assigned_instagram_accounts. Supports resumable (direct file) upload.
  instagram  Instagram API with Instagram Login. Instagram User token ("IGAA..."),
             host graph.instagram.com, account via /me. Video must be at a public URL.

Flow:
  1. POST /{ig_id}/media  media_type=REELS + (video_url | upload_type=resumable)  -> container id
  1b. (resumable) POST rupload.facebook.com/ig-api-upload/{ver}/{container}  file bytes
  2. GET  /{container}?fields=status_code   until FINISHED (Meta: poll ~1/min)
  3. POST /{ig_id}/media_publish  creation_id=<container>  -> media id
  4. GET  /{media_id}?fields=permalink

CLI (token from env IG_ACCESS_TOKEN or local .env; never printed):
  python -m integrations.instagram check
  python -m integrations.instagram container --video-file output/x.mp4 --caption "..."   # dry run
  python -m integrations.instagram publish   --video-file output/x.mp4 --caption "..." --confirm
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import List, Callable, Dict, Optional, Tuple

HOSTS = {"unified": "https://graph.facebook.com", "instagram": "https://graph.instagram.com"}
RUPLOAD_HOST = "https://rupload.facebook.com/ig-api-upload"
DEFAULT_API_VERSION = "v27.0"
# Its release date (Meta changelog). Meta keeps a version at least two years and then quietly moves calls to the
# next one; pipeline.upkeep asks for a bump when the pin is 18 months old. Update both together.
API_VERSION_RELEASED = "2026-11-04"
USER_AGENT = "anime-facts-automation/0.1"
CAPTION_MAX = 2200
MAX_VIDEO_BYTES = 300 * 1024 * 1024

TRANSIENT_ERROR_CODES = {1, 2, 4, 17, 341}  # Meta: temporary / throttling errors


class InstagramAPIError(RuntimeError):
    def __init__(self, message: str, status: Optional[int] = None, code: Optional[int] = None,
                 subcode: Optional[int] = None, fbtrace_id: Optional[str] = None):
        self.status, self.code, self.subcode, self.fbtrace_id = status, code, subcode, fbtrace_id
        details = ", ".join(
            f"{k}={v}" for k, v in (("http", status), ("code", code), ("subcode", subcode), ("trace", fbtrace_id)) if v
        )
        super().__init__(f"{message} ({details})" if details else message)

    @property
    def transient(self) -> bool:
        return (self.status is not None and self.status >= 500) or self.status == 429 or self.code in TRANSIENT_ERROR_CODES


class ContainerError(RuntimeError):
    pass


@dataclass
class PublishResult:
    container_id: str
    status_code: str
    published: bool
    media_id: Optional[str] = None
    permalink: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)


class InstagramClient:
    def __init__(
        self,
        access_token: str,
        user_id: Optional[str] = None,
        login: str = "unified",
        api_version: str = DEFAULT_API_VERSION,
        opener: Callable = urllib.request.urlopen,
        sleep: Callable[[float], None] = time.sleep,
        timeout: float = 120.0,
        max_attempts: int = 3,
    ):
        if not access_token:
            raise ValueError("access_token is required")
        if login not in HOSTS:
            raise ValueError(f"login must be one of {list(HOSTS)}")
        self._token = access_token
        self._user_id = user_id or None
        self._username: Optional[str] = None
        self.login = login
        self.host = HOSTS[login]
        self.api_version = api_version
        self._opener = opener
        self._sleep = sleep
        self.timeout = timeout
        self.max_attempts = max_attempts

    # ---------- low-level ----------

    def _send(self, request: urllib.request.Request, what: str) -> dict:
        for attempt in range(1, self.max_attempts + 1):
            try:
                with self._opener(request, timeout=self.timeout) as response:
                    return json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                error = self._parse_error(exc)
            except (urllib.error.URLError, TimeoutError) as exc:
                # Never include the URL or headers: they contain the access token.
                error = InstagramAPIError(f"network error calling {what}: {type(exc).__name__}", status=599)
            if error.transient and attempt < self.max_attempts:
                self._sleep(min(2.0 ** attempt * 5, 60.0))
                continue
            raise error
        raise AssertionError("unreachable")

    def _request(self, method: str, path: str, params: Optional[Dict[str, str]] = None, versioned: bool = True) -> dict:
        params = {k: v for k, v in (params or {}).items() if v is not None}
        params["access_token"] = self._token
        base = f"{self.host}/{self.api_version}" if versioned else self.host
        url = f"{base}/{path.lstrip('/')}"
        encoded = urllib.parse.urlencode(params)
        if method == "GET":
            request = urllib.request.Request(f"{url}?{encoded}", method="GET")
        else:
            request = urllib.request.Request(url, data=encoded.encode(), method=method)
            request.add_header("Content-Type", "application/x-www-form-urlencoded")
        request.add_header("User-Agent", USER_AGENT)
        return self._send(request, f"{method} /{path.split('?')[0]}")

    @staticmethod
    def _parse_error(exc: urllib.error.HTTPError) -> InstagramAPIError:
        try:
            body = json.loads(exc.read().decode("utf-8"))
            err = body.get("error", body.get("debug_info", {}))
            return InstagramAPIError(
                err.get("message", "Instagram API error"),
                status=exc.code,
                code=err.get("code"),
                subcode=err.get("error_subcode"),
                fbtrace_id=err.get("fbtrace_id"),
            )
        except Exception:  # body not JSON
            return InstagramAPIError("Instagram API error (non-JSON response)", status=exc.code)

    # ---------- account ----------

    def account(self) -> dict:
        """Return {"user_id", "username"} of the Instagram professional account."""
        if self.login == "instagram":
            data = self._request("GET", "me", {"fields": "user_id,username"})
            return {"user_id": str(data["user_id"]), "username": data.get("username")}

        data = self._request("GET", "me/assigned_instagram_accounts", {"fields": "id,username"}).get("data", [])
        if not data:
            raise InstagramAPIError("token has no Instagram accounts assigned; reconnect the account")
        if self._user_id:
            match = [a for a in data if str(a["id"]) == str(self._user_id)]
            if not match:
                raise InstagramAPIError("IG_USER_ID is not among the accounts this token can access")
            data = match
        elif len(data) > 1:
            raise InstagramAPIError("token can access several Instagram accounts; set IG_USER_ID to choose one")
        return {"user_id": str(data[0]["id"]), "username": data[0].get("username")}

    @property
    def user_id(self) -> str:
        if not self._user_id:
            self._user_id = self.account()["user_id"]
        return self._user_id

    def publishing_limit(self) -> dict:
        data = self._request("GET", f"{self.user_id}/content_publishing_limit", {"fields": "quota_usage,config"})
        rows = data.get("data") or [{}]
        return rows[0]

    def refresh_token(self) -> dict:
        """Instagram Login only. Returns {"access_token", "token_type", "expires_in"}; token must be >= 24h old."""
        if self.login != "instagram":
            raise ValueError(
                "Unified Login tokens are not refreshed this way; their expiry is set by the login "
                "configuration (see the configuration preview in the App Dashboard)"
            )
        return self._request("GET", "refresh_access_token", {"grant_type": "ig_refresh_token"}, versioned=False)

    # ---------- publishing ----------

    @staticmethod
    def _check_caption(caption: str) -> None:
        if len(caption) > CAPTION_MAX:
            raise ValueError(f"caption is {len(caption)} chars; Instagram max is {CAPTION_MAX}")
        if caption.count("#") > 30:
            raise ValueError("caption has more than 30 hashtags")

    def _container_params(self, caption: str, share_to_feed: bool, cover_url: Optional[str],
                          thumb_offset_ms: Optional[int], trial_strategy: Optional[str] = None,
                          audio: Optional[dict] = None) -> Dict[str, Optional[str]]:
        self._check_caption(caption)
        if trial_strategy not in (None, "MANUAL", "SS_PERFORMANCE"):
            raise ValueError("trial_strategy must be MANUAL or SS_PERFORMANCE")
        return {
            "trial_params": json.dumps({"graduation_strategy": trial_strategy}) if trial_strategy else None,
            "media_type": "REELS",
            "caption": caption,
            "share_to_feed": "true" if share_to_feed else "false",
            "cover_url": cover_url,
            "thumb_offset": str(thumb_offset_ms) if thumb_offset_ms is not None else None,
            # Instagram Audio API: licensed catalog audio mixed in by Instagram (video_url publishing only)
            "audio_configuration": json.dumps({"audio_id": str(audio["audio_id"]),
                                               "audio_volume": int(audio.get("audio_volume", 30)),
                                               "video_volume": int(audio.get("video_volume", 100))}) if audio else None,
        }

    def create_reel_container(self, video_url: str, caption: str = "", share_to_feed: bool = True,
                              cover_url: Optional[str] = None, thumb_offset_ms: Optional[int] = None,
                              trial_strategy: Optional[str] = None, audio: Optional[dict] = None) -> str:
        """Container from a public video URL (Meta downloads it). audio: {"audio_id", "audio_volume", "video_volume"}."""
        if not video_url.startswith("https://"):
            raise ValueError("video_url must be a public https:// URL")
        params = self._container_params(caption, share_to_feed, cover_url, thumb_offset_ms, trial_strategy, audio)
        params["video_url"] = video_url
        data = self._request("POST", f"{self.user_id}/media", params)
        if "id" not in data:
            raise InstagramAPIError(f"container creation returned no id: {data}")
        return str(data["id"])

    def upload_reel_file(self, video_path: str, caption: str = "", share_to_feed: bool = True,
                         cover_url: Optional[str] = None, thumb_offset_ms: Optional[int] = None,
                         trial_strategy: Optional[str] = None) -> str:
        """Container via resumable upload of a local file (Unified / Facebook Login only)."""
        if self.login == "instagram":
            raise ValueError("resumable upload is not available with Instagram Login; use a public video_url")
        path = Path(video_path)
        if not path.is_file():
            raise ValueError(f"video file not found: {path}")
        size = path.stat().st_size
        if not 0 < size <= MAX_VIDEO_BYTES:
            raise ValueError(f"video is {size} bytes; must be between 1 byte and 300 MB")

        params = self._container_params(caption, share_to_feed, cover_url, thumb_offset_ms, trial_strategy)
        params["upload_type"] = "resumable"
        try:
            data = self._request("POST", f"{self.user_id}/media", params)
        except InstagramAPIError as exc:
            raise InstagramAPIError(f"create container: {exc}", exc.status, exc.code, exc.subcode, exc.fbtrace_id) from None
        if "id" not in data:
            raise InstagramAPIError(f"resumable container creation returned no id: {data}")
        container_id = str(data["id"])
        upload_uri = data.get("uri") or f"{RUPLOAD_HOST}/{self.api_version}/{container_id}"
        if not upload_uri.startswith("https://rupload.facebook.com/"):
            raise InstagramAPIError("unexpected upload URI host returned by Meta")

        request = urllib.request.Request(upload_uri, data=path.read_bytes(), method="POST")
        request.add_header("Authorization", f"OAuth {self._token}")
        request.add_header("offset", "0")
        request.add_header("file_size", str(size))
        request.add_header("User-Agent", USER_AGENT)
        try:
            result = self._send(request, "POST rupload")
        except InstagramAPIError as exc:
            raise InstagramAPIError(f"upload video: {exc}", exc.status, exc.code, exc.subcode, exc.fbtrace_id) from None
        if not result.get("success"):
            raise InstagramAPIError(f"video upload was not accepted: {result}")
        return container_id

    def container_status(self, container_id: str) -> dict:
        return self._request("GET", container_id, {"fields": "status_code,status"})

    def wait_for_container(self, container_id: str, interval: float = 30.0, timeout: float = 600.0) -> str:
        """Poll until FINISHED. Raises ContainerError on ERROR/EXPIRED/timeout."""
        waited = 0.0
        while True:
            info = self.container_status(container_id)
            status = info.get("status_code")
            if status in ("FINISHED", "PUBLISHED"):
                return status
            if status in ("ERROR", "EXPIRED"):
                raise ContainerError(f"container {container_id} is {status}: {info.get('status', 'no detail')}")
            if waited >= timeout:
                raise ContainerError(f"container {container_id} still {status} after {int(waited)}s")
            self._sleep(interval)
            waited += interval

    def publish_container(self, container_id: str) -> str:
        try:
            data = self._request("POST", f"{self.user_id}/media_publish", {"creation_id": container_id})
        except InstagramAPIError as exc:
            raise InstagramAPIError(f"publish: {exc}", exc.status, exc.code, exc.subcode, exc.fbtrace_id) from None
        if "id" not in data:
            raise InstagramAPIError(f"media_publish returned no media id: {data}")
        return str(data["id"])

    def permalink(self, media_id: str) -> Optional[str]:
        return self._request("GET", media_id, {"fields": "permalink"}).get("permalink")

    def _prepare_container(self, caption: str, video_url: Optional[str], video_path: Optional[str],
                           attempts: int = 3, **container_kwargs) -> Tuple[str, str]:
        """Create + upload + wait, retrying the whole sequence on Meta's intermittent failures
        ("Request processing failed", container ERROR). Returns (container_id, status)."""
        last: Optional[Exception] = None
        for attempt in range(1, attempts + 1):
            try:
                if video_path:
                    container_id = self.upload_reel_file(video_path, caption, **container_kwargs)
                else:
                    container_id = self.create_reel_container(video_url, caption, **container_kwargs)
                return container_id, self.wait_for_container(container_id)
            except (InstagramAPIError, ContainerError) as exc:
                last = exc
                retryable = isinstance(exc, ContainerError) or exc.transient or "processing failed" in str(exc).lower()
                if not retryable or attempt == attempts:
                    raise
                self._sleep(20 * attempt)
        raise last  # pragma: no cover

    # ---------- carousels ----------

    MAX_CAROUSEL_ITEMS = 20  # Meta: "Carousels are limited to 20 images, videos, or a mix of the two."

    def create_carousel_item(self, image_url: str) -> str:
        """Child container for one carousel slide (a public JPEG; Meta downloads it)."""
        if not image_url.startswith("https://"):
            raise ValueError("image_url must be a public https:// URL")
        data = self._request("POST", f"{self.user_id}/media", {"image_url": image_url, "is_carousel_item": "true"})
        if "id" not in data:
            raise InstagramAPIError(f"carousel item container returned no id: {data}")
        return str(data["id"])

    def publish_carousel(self, image_urls: List[str], caption: str = "") -> PublishResult:
        """Content publishing for a carousel: one child container per image -> a CAROUSEL container -> media_publish.
        Counts as one post against Instagram's publishing limit."""
        if not 2 <= len(image_urls) <= self.MAX_CAROUSEL_ITEMS:
            raise ValueError(f"a carousel needs 2-{self.MAX_CAROUSEL_ITEMS} images, got {len(image_urls)}")
        self._check_caption(caption)
        children = []
        for url in image_urls:
            child = self.create_carousel_item(url)
            self.wait_for_container(child, interval=5.0, timeout=180.0)
            children.append(child)
        data = self._request("POST", f"{self.user_id}/media",
                             {"media_type": "CAROUSEL", "children": ",".join(children), "caption": caption})
        if "id" not in data:
            raise InstagramAPIError(f"carousel container returned no id: {data}")
        container = str(data["id"])
        self.wait_for_container(container, interval=10.0, timeout=300.0)
        media_id = self.publish_container(container)
        return PublishResult(container, "PUBLISHED", True, media_id, self.permalink(media_id))

    # ---------- growth ----------

    def search_audio(self, query: Optional[str] = None, audio_type: str = "music") -> List[dict]:
        """Instagram Audio API: licensed catalog audio. No query = trending (Facebook / Unified Login only)."""
        params = {"audio_type": audio_type, "user_id": self.user_id}
        if query:
            params["search_query"] = query
        return list(self._request("GET", "ig_audio", params).get("audio") or [])

    def audio(self, audio_id: str) -> dict:
        """One Instagram audio by its id (GET /{ig_audio_id}, Audio API): the id in an app link like
        instagram.com/reels/audio/<id>. Raises when Instagram does not serve it to the API."""
        return dict(self._request("GET", str(int(audio_id)), {}) or {})

    def publish_story(self, video_url: str) -> str:
        """A Story from a public video (e.g. the Reel's hook as a teaser). Returns the story media id."""
        if not video_url.startswith("https://"):
            raise ValueError("video_url must be a public https:// URL")
        data = self._request("POST", f"{self.user_id}/media", {"media_type": "STORIES", "video_url": video_url})
        container = str(data.get("id") or "")
        if not container:
            raise InstagramAPIError(f"story container returned no id: {data}")
        self.wait_for_container(container, interval=15.0, timeout=300.0)
        return self.publish_container(container)

    def comment(self, media_id: str, message: str) -> str:
        """Post a comment on our own media (first-comment question)."""
        return str(self._request("POST", f"{media_id}/comments", {"message": message[:2200]}).get("id") or "")

    def online_followers(self) -> Dict[str, int]:
        """Followers online by hour (0-23, account time zone), averaged over the days Instagram has data for.
        Needs 100+ followers. Meta returns several days; the newest is often still empty (data lags up to 48 h),
        so every day with data counts, not just the last one."""
        data = self._request("GET", f"{self.user_id}/insights", {"metric": "online_followers", "period": "lifetime"})
        days = [v.get("value") for row in data.get("data") or [] for v in row.get("values") or []]
        days = [d for d in days if isinstance(d, dict) and d]
        if not days:
            return {}
        total: Dict[str, float] = {}
        for d in days:
            for k, v in d.items():
                total[str(k)] = total.get(str(k), 0) + float(v or 0)
        return {k: round(v / len(days)) for k, v in sorted(total.items(), key=lambda kv: int(kv[0]))}

    def follower_demographics(self, breakdown: str, timeframe: str = "this_month") -> Dict[str, int]:
        """Followers by country / city / age / gender (top 45 per Meta; needs 100+ followers; data up to 48 h late).
        Returns {dimension value: followers}, empty when Instagram has no data."""
        if breakdown not in ("country", "city", "age", "gender"):
            raise ValueError("breakdown must be country, city, age or gender")
        data = self._request("GET", f"{self.user_id}/insights", {
            "metric": "follower_demographics", "period": "lifetime", "timeframe": timeframe,
            "breakdown": breakdown, "metric_type": "total_value"})
        out: Dict[str, int] = {}
        for row in data.get("data") or []:
            for b in (row.get("total_value") or {}).get("breakdowns") or []:
                for r in b.get("results") or []:
                    key = "|".join(str(v) for v in r.get("dimension_values") or [])
                    if key:
                        out[key] = int(r.get("value") or 0)
        return out

    INSIGHT_METRICS = {"views": "views", "reach": "reach", "shares": "shares", "saved": "saves",
                       "total_interactions": "interactions", "ig_reels_avg_watch_time": "avg_watch_ms"}
    REELS_ONLY_METRICS = {"ig_reels_avg_watch_time"}  # Meta's insights table lists it for REELS only

    def media_metrics(self, media_id: str) -> Dict[str, object]:
        """Basic counts (always available) + Insights (needs instagram_manage_insights)."""
        base = self._request("GET", media_id, {"fields": "like_count,comments_count,permalink,thumbnail_url,timestamp,media_type"})
        out: Dict[str, object] = {"likes": base.get("like_count"), "comments": base.get("comments_count"),
                                  "permalink": base.get("permalink"), "thumbnail_url": base.get("thumbnail_url"),
                                  "media_type": base.get("media_type"), "insights_available": False}
        metrics = [m for m in self.INSIGHT_METRICS
                   if base.get("media_type") != "CAROUSEL_ALBUM" or m not in self.REELS_ONLY_METRICS]
        try:
            data = self._request("GET", f"{media_id}/insights", {"metric": ",".join(metrics)})
            for row in data.get("data", []):
                key = self.INSIGHT_METRICS.get(row.get("name"))
                values = row.get("values") or [{}]
                if key:
                    out[key] = values[0].get("value")
            out["insights_available"] = True
        except InstagramAPIError as exc:
            if exc.code != 10:  # 10 = permission missing; anything else is a real problem
                raise
        return out

    def recent_comments(self, media_id: str, limit: int = 50, own_username: Optional[str] = None) -> list:
        """Top-level comments (id, text, likes) for the Community Manager. Usernames are only used to skip our
        own comments and are not returned or stored."""
        data = self._request("GET", f"{media_id}/comments", {"fields": "id,text,like_count,timestamp,username", "limit": str(limit)})
        out = []
        for c in data.get("data", []):
            if own_username and (c.get("username") or "").lower() == own_username.lower():
                continue
            out.append({"id": c.get("id"), "text": c.get("text", ""), "likes": c.get("like_count", 0), "at": c.get("timestamp")})
        return out

    # view_count is documented as "Available for Business Discovery API only" (IG Media reference). media_audio_type
    # tells original audio from licensed. Both are dropped if Meta rejects them, so competitor research never dies for a field.
    DISCOVERY_MEDIA = ["caption", "like_count", "comments_count", "timestamp", "media_product_type", "permalink",
                       "view_count", "media_audio_type"]
    DISCOVERY_MEDIA_MINIMAL = DISCOVERY_MEDIA[:6]

    def discover(self, username: str, posts: int = 25) -> dict:
        """business_discovery: public profile + recent posts of another Business/Creator account (no video URLs).

        Views and audio type are asked for first; if Meta refuses those fields the call is retried without them
        (the owner can hide likes and views, and field availability has changed before).
        """
        data, used = {}, self.DISCOVERY_MEDIA
        for media_fields in (self.DISCOVERY_MEDIA, self.DISCOVERY_MEDIA_MINIMAL):
            fields = (f"business_discovery.username({username}){{username,followers_count,media_count,"
                      f"media.limit({posts}){{{','.join(media_fields)}}}}}")
            try:
                data = self._request("GET", self.user_id, {"fields": fields}).get("business_discovery") or {}
                used = media_fields
                break
            except InstagramAPIError:
                if media_fields is self.DISCOVERY_MEDIA_MINIMAL:
                    raise
        return {"username": data.get("username", username), "followers": data.get("followers_count"),
                "has_views": "view_count" in used,
                "posts": [{"caption": (m.get("caption") or "")[:400], "likes": m.get("like_count") or 0,
                           "comments": m.get("comments_count") or 0, "at": m.get("timestamp"),
                           "type": m.get("media_product_type"), "permalink": m.get("permalink"),
                           "views": m.get("view_count"), "audio": m.get("media_audio_type")}
                          for m in (data.get("media") or {}).get("data", [])]}

    def reply_to_comment(self, comment_id: str, message: str) -> str:
        """POST /{comment-id}/replies -> id of the new reply."""
        if not message.strip():
            raise ValueError("empty reply")
        data = self._request("POST", f"{comment_id}/replies", {"message": message[:2200]})
        if "id" not in data:
            raise InstagramAPIError(f"reply returned no id: {data}")
        return str(data["id"])

    def publish_reel(self, caption: str, video_url: Optional[str] = None, video_path: Optional[str] = None,
                     publish: bool = False, **container_kwargs) -> PublishResult:
        """Full flow. With publish=False (default) it stops once the container is FINISHED."""
        if bool(video_url) == bool(video_path):
            raise ValueError("pass exactly one of video_url or video_path")
        container_id, status = self._prepare_container(caption, video_url, video_path, **container_kwargs)
        if not publish or status == "PUBLISHED":
            return PublishResult(container_id, status, published=status == "PUBLISHED")
        media_id = self.publish_container(container_id)
        # Only report published once Meta has returned a media id.
        return PublishResult(container_id, "PUBLISHED", True, media_id, self.permalink(media_id))


# ---------- config & CLI ----------

def load_env_file(path: Path) -> None:
    """Minimal .env loader (KEY=VALUE lines). Existing env vars win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip().strip('"').strip("'")
        if value:
            os.environ.setdefault(key.strip(), value)


class NoInstagramToken(RuntimeError):
    """No IG_ACCESS_TOKEN. A plain error, not SystemExit.

    It used to be `raise SystemExit`, which reads fine at a command line and is a trap everywhere else:
    SystemExit inherits from BaseException, not Exception, so every `except Exception` written to make
    Instagram optional let it straight through and killed the process. video/clips.py has exactly that
    guard around the clip search, so a render that only wanted to look for official clips died instead
    of carrying on without them - which is what a render would do the first time the token expired.
    """


def client_from_env() -> InstagramClient:
    load_env_file(Path(__file__).resolve().parent.parent / ".env")
    token = os.environ.get("IG_ACCESS_TOKEN", "")
    if not token:
        raise NoInstagramToken("IG_ACCESS_TOKEN is not set (add it to .env locally or GitHub Secrets in CI)")
    return InstagramClient(
        token,
        user_id=os.environ.get("IG_USER_ID") or None,
        login=os.environ.get("IG_LOGIN") or "unified",
        api_version=os.environ.get("IG_API_VERSION") or DEFAULT_API_VERSION,
    )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Instagram Reels publishing")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="verify token, show account and publishing quota")
    for name in ("container", "publish"):
        p = sub.add_parser(name)
        source = p.add_mutually_exclusive_group(required=True)
        source.add_argument("--video-file", help="local MP4, uploaded directly (Unified Login)")
        source.add_argument("--video-url", help="public https URL Meta downloads")
        p.add_argument("--caption", default="")
        p.add_argument("--no-feed", action="store_true", help="Reels tab only, not main feed")
        if name == "publish":
            p.add_argument("--confirm", action="store_true", help="required: actually publish")
    r = sub.add_parser("refresh-token", help="Instagram Login only; writes new token to a file, never stdout")
    r.add_argument("--out", default=".ig_token.new")
    args = parser.parse_args(argv)

    try:  # at a command line a missing token is still a clean one-line exit, not a traceback
        client = client_from_env()
    except NoInstagramToken as exc:
        print(str(exc), file=sys.stderr)
        return 2
    try:
        if args.command == "check":
            account = client.account()
            client._user_id = account["user_id"]
            print(json.dumps({"login": client.login, **account, "publishing_limit": client.publishing_limit()}, indent=2))
        elif args.command in ("container", "publish"):
            if args.command == "publish" and not args.confirm:
                print("refusing to publish without --confirm", file=sys.stderr)
                return 2
            result = client.publish_reel(
                args.caption, video_url=args.video_url, video_path=args.video_file,
                publish=args.command == "publish", share_to_feed=not args.no_feed,
            )
            print(json.dumps(result.to_dict(), indent=2))
        elif args.command == "refresh-token":
            data = client.refresh_token()
            out = Path(args.out)
            out.write_text(data["access_token"], encoding="utf-8")
            out.chmod(0o600)
            print(json.dumps({"written_to": str(out), "expires_in_days": round(data.get("expires_in", 0) / 86400, 1)}))
    except (InstagramAPIError, ContainerError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
