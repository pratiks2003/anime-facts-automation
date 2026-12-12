"""Mission progress: where the channel stands, for the agents and the owner (Agent_Playbook__c data row "mission_progress").

  python -m pipeline.mission

Measures only - no goals, thresholds or rules live here (the agents' instructions carry the mission and the platform facts).

YouTube (OAuth token of our own channel, scopes youtube.readonly + yt-analytics.readonly):
- channels.list part=statistics mine=true (https://developers.google.com/youtube/v3/docs/channels/list)
- Analytics reports.query ids=channel==MINE (https://developers.google.com/youtube/analytics/reference/reports/query):
  90-day totals (all content and Shorts only, via the creatorContentType dimension), a daily series, and per-video
  retention (averageViewPercentage / averageViewDuration = where viewers swipe away). Recent days can be missing
  (the API returns data "up until the last day for which all metrics in the query are available").
Instagram: ONE call (followers_count, media_count of our own account); Reel views per day come from Salesforce.
Every part is optional: a failure is recorded in "errors" and the rest still syncs.
"""

from __future__ import annotations

import json
import sys
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Dict, List, Optional

ANALYTICS_URL = "https://youtubeanalytics.googleapis.com/v2/reports"
CHANNELS_URL = "https://www.googleapis.com/youtube/v3/channels"
KEY = "mission_progress"
HISTORY_DAYS = 120
TOTAL_METRICS = "views,engagedViews,estimatedMinutesWatched,subscribersGained,subscribersLost,likes,comments,shares"
VIDEO_METRICS = "views,engagedViews,averageViewDuration,averageViewPercentage,likes,comments,shares,subscribersGained"


def log(msg: str) -> None:
    print(f"[mission] {msg}", file=sys.stderr, flush=True)


def _get_json(url: str, token: str, opener) -> dict:
    req = urllib.request.Request(url)
    req.add_header("Authorization", f"Bearer {token}")
    with opener(req, timeout=30) as r:
        return json.loads(r.read().decode())


def report(token: str, metrics: str, start: date, end: date, opener=urllib.request.urlopen, **extra) -> List[dict]:
    """One Analytics query -> list of {column: value} rows."""
    params = {"ids": "channel==MINE", "startDate": start.isoformat(), "endDate": end.isoformat(), "metrics": metrics}
    params.update({k: str(v) for k, v in extra.items() if v is not None})
    data = _get_json(f"{ANALYTICS_URL}?{urllib.parse.urlencode(params)}", token, opener)
    cols = [h.get("name") for h in data.get("columnHeaders") or []]
    return [dict(zip(cols, row)) for row in data.get("rows") or []]


def _num(v) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return int(f) if f.is_integer() else round(f, 2)


MAX_CHARS = 30000  # Agent_Playbook__c.Value__c holds 32,768; a cut-off JSON would be unreadable


def fit(value: dict) -> dict:
    """Shrink the oldest / least useful parts until the JSON fits the field."""
    while len(json.dumps(value, ensure_ascii=False)) > MAX_CHARS:
        if len(value.get("history") or []) > 30:
            value["history"] = value["history"][1:]
        elif len((value.get("youtube") or {}).get("videos_30d") or {}) > 10:
            vids = value["youtube"]["videos_30d"]
            vids.pop(list(vids)[-1])
        elif value.get("instagram_daily"):
            value["instagram_daily"] = value["instagram_daily"][1:]
        else:
            break
    return value


def youtube_progress(token: str, today: date, opener=urllib.request.urlopen) -> dict:
    out: Dict[str, object] = {}
    errors: Dict[str, str] = {}

    def attempt(name: str, fn: Callable[[], object]) -> None:
        try:
            out[name] = fn()
        except Exception as exc:
            errors[name] = f"{type(exc).__name__}: {str(exc)[:160]}"

    def channel():
        items = _get_json(f"{CHANNELS_URL}?part=statistics&mine=true", token, opener).get("items") or [{}]
        st = items[0].get("statistics") or {}
        return {k: int(st[k]) for k in ("subscriberCount", "viewCount", "videoCount") if str(st.get(k, "")).isdigit()}

    def by_type(days: int):
        rows = report(token, TOTAL_METRICS, today - timedelta(days=days), today, opener, dimensions="creatorContentType")
        # the API returns camelCase values ("shorts", "videoOnDemand", "creatorContentTypeUnspecified"): store lower case
        return {str(r.pop("creatorContentType")).lower(): {k: _num(v) for k, v in r.items()} for r in rows}

    def daily():
        rows = report(token, "views,engagedViews,subscribersGained,subscribersLost,estimatedMinutesWatched",
                      today - timedelta(days=28), today, opener, dimensions="day", sort="day")
        return [{"day": r.pop("day"), **{k: _num(v) for k, v in r.items()}} for r in rows]

    def videos():
        rows = report(token, VIDEO_METRICS, today - timedelta(days=30), today, opener,
                      dimensions="video", sort="-views", maxResults=50)
        return {str(r.pop("video")): {k: _num(v) for k, v in r.items()} for r in rows}

    attempt("channel", channel)
    attempt("last_90_days", lambda: by_type(90))
    attempt("last_365_days", lambda: by_type(365))
    attempt("daily", daily)
    attempt("videos_30d", videos)
    if errors:
        out["errors"] = errors
    return out


def instagram_progress(ig) -> dict:
    data = ig._request("GET", ig.user_id, {"fields": "followers_count,media_count"})
    return {k: data.get(k) for k in ("followers_count", "media_count") if data.get(k) is not None}


def instagram_daily(sf, today: date) -> List[dict]:
    """Instagram views / reach / shares / saves per publish day (IST) from Salesforce - no Instagram call."""
    since = (today - timedelta(days=28)).isoformat()
    rows = sf.query("SELECT Published_At__c, Views__c, Reach__c, Shares__c, Saves__c, Comments__c, Likes__c, Content__r.Slot__c "
                    f"FROM Social_Post__c WHERE Status__c = 'Published' AND Published_At__c >= {since}T00:00:00Z")
    days: Dict[str, dict] = {}
    for r in rows:
        when = datetime.fromisoformat(str(r["Published_At__c"]).replace("Z", "+00:00").replace("+0000", "+00:00"))
        d = (when + timedelta(hours=5, minutes=30)).date().isoformat()
        kind = "carousels" if ((r.get("Content__r") or {}).get("Slot__c") == "Carousel") else "reels"
        row = days.setdefault(d, {"day": d, "reels": 0, "carousels": 0, "views": 0, "reach": 0, "shares": 0,
                                  "saves": 0, "comments": 0, "likes": 0})
        row[kind] += 1
        for k, f in (("views", "Views__c"), ("reach", "Reach__c"), ("shares", "Shares__c"), ("saves", "Saves__c"),
                     ("comments", "Comments__c"), ("likes", "Likes__c")):
            row[k] += int(r.get(f) or 0)
    return [days[k] for k in sorted(days)]


def youtube_reels(sf, reel_id: Optional[str] = None) -> Dict[str, dict]:
    """Map YouTube video IDs to Reels. With reel_id, use an exact ID lookup instead of the recent 200-row cap."""
    if reel_id:
        safe_id = str(reel_id).replace("'", "\\'")
        rows = sf.query(
            "SELECT Id, External_Id__c, YouTube_Video_Id__c, YouTube_Shares__c, YouTube_Shares_24h__c, "
            "YouTube_Avg_View_Pct__c, YouTube_Avg_View_Seconds__c "
            f"FROM Anime_Content__c WHERE External_Id__c = '{safe_id}' "
            "AND YouTube_Video_Id__c != null LIMIT 1"
        )
    else:
        rows = sf.query("SELECT Id, External_Id__c, YouTube_Video_Id__c, YouTube_Shares__c, YouTube_Shares_24h__c, "
                        "YouTube_Avg_View_Pct__c, YouTube_Avg_View_Seconds__c "
                        "FROM Anime_Content__c WHERE YouTube_Video_Id__c != null ORDER BY CreatedDate DESC LIMIT 200")
    return {r["YouTube_Video_Id__c"]: r for r in rows}


def write_retention(sf, videos: dict, reels: Dict[str, dict]) -> int:
    """Per-Short retention from YouTube Analytics -> Anime_Content__c (the scoreboard's YouTube index uses it)."""
    records = []
    for vid, m in (videos or {}).items():
        reel = reels.get(vid)
        pct, secs = m.get("averageViewPercentage"), m.get("averageViewDuration")
        if not reel or (pct is None and secs is None):
            continue
        shares = m.get("shares")
        if (pct == reel.get("YouTube_Avg_View_Pct__c") and secs == reel.get("YouTube_Avg_View_Seconds__c")
                and shares == reel.get("YouTube_Shares__c")):
            continue
        record = {"attributes": {"type": "Anime_Content__c"}, "id": reel["Id"],
                  "YouTube_Avg_View_Pct__c": pct, "YouTube_Avg_View_Seconds__c": secs}
        if shares is not None:
            record["YouTube_Shares__c"] = shares
        records.append(record)
    for i in range(0, len(records), 200):
        sf.request("PATCH", "composite/sobjects", {"allOrNone": False, "records": records[i:i + 200]})
    return len(records)


def build(previous: Optional[dict], youtube: dict, instagram: dict, ig_daily: List[dict], reel_ids: Dict[str, str],
          now: datetime) -> dict:
    """Merge today's measurements into the stored row, keeping one history point per day (latest wins)."""
    for vid, row in (youtube.get("videos_30d") or {}).items():
        if vid in reel_ids:
            row["reel"] = reel_ids[vid]
    shorts90 = ((youtube.get("last_90_days") or {}).get("shorts") or {})
    point = {"day": now.date().isoformat(),
             "yt_subscribers": (youtube.get("channel") or {}).get("subscriberCount"),
             "yt_shorts_views_90d": shorts90.get("views"), "yt_shorts_engaged_views_90d": shorts90.get("engagedViews"),
             "ig_followers": instagram.get("followers_count")}
    history = [h for h in ((previous or {}).get("history") or []) if h.get("day") != point["day"]]
    history = (history + [point])[-HISTORY_DAYS:]
    return fit({"updated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "youtube": youtube, "instagram": instagram,
                "instagram_daily": ig_daily, "history": history})


def sync(sf, ig=None, token: Optional[str] = None, opener=urllib.request.urlopen, now: Optional[datetime] = None) -> dict:
    from pipeline.growth import _get, _put
    now = now or datetime.now(timezone.utc)
    today = now.date()
    youtube: dict = {}
    if token:
        youtube = youtube_progress(token, today, opener)
    instagram: dict = {}
    if ig is not None:
        try:
            instagram = instagram_progress(ig)
        except Exception as exc:
            instagram = {"error": f"{type(exc).__name__}: {str(exc)[:160]}"}
    try:
        ig_daily = instagram_daily(sf, today)
    except Exception as exc:
        log(f"instagram daily skipped: {exc}")
        ig_daily = []
    try:
        reels = youtube_reels(sf)
    except Exception:
        reels = {}
    retention = 0
    try:
        retention = write_retention(sf, youtube.get("videos_30d"), reels)
    except Exception as exc:
        log(f"retention write skipped: {exc}")
    value = build(_get(sf, KEY), youtube, instagram, ig_daily, {v: r["External_Id__c"] for v, r in reels.items()}, now)
    _put(sf, KEY, value)
    return {"youtube_parts": sorted(k for k in youtube if k != "errors"), "youtube_errors": youtube.get("errors"),
            "instagram": instagram, "days": len(ig_daily), "retention_updated": retention}


def main(argv=None) -> int:
    from integrations.instagram import client_from_env
    from integrations.salesforce import SalesforceClient
    from integrations.youtube import access_token
    sf = SalesforceClient.from_env()
    if sf is None:
        raise SystemExit("Salesforce is not configured")
    try:
        token = access_token()
    except Exception as exc:
        log(f"YouTube token unavailable: {exc}")
        token = None
    try:
        ig = client_from_env()
    except Exception as exc:
        log(f"Instagram client unavailable: {exc}")
        ig = None
    print(f"[mission] {sync(sf, ig, token)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
