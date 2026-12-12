"""Daily Instagram metrics sync -> Salesforce Social_Post__c, plus YouTube Shorts views -> Anime_Content__c (metrics.yml).

  python -m pipeline.metrics [--days 30]
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone

from integrations.instagram import InstagramAPIError, client_from_env
from integrations.salesforce import SalesforceClient, now_iso


def _published_at(value):
    if not value:
        return None
    try:
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00").replace("+0000", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def review_comments(sf, ig, media_id: str, row: dict, stats: dict) -> None:
    """New comments -> Community Manager agent (reply drafts + topic ideas)."""
    try:
        comments = ig.recent_comments(media_id)
        if not comments:
            return
        content = row.get("Content__r") or {}
        reel = {"format": content.get("Format__c"), "anime": (content.get("Anime__r") or {}).get("Name"), "hook": content.get("Hook__c")}
        result = sf.apex_post("insta/studio/comments", {"media_id": media_id, "reel": reel, "comments": comments})
        stats["comment_reviews"] = stats.get("comment_reviews", 0) + 1
        stats["ideas_from_comments"] = stats.get("ideas_from_comments", 0) + int((result or {}).get("ideas_added") or 0)
    except Exception as exc:
        print(f"[metrics] comment review skipped for {media_id}: {exc}")


#: A "24 h" number is only taken between 24 and this many hours after the post. Metrics runs three times a day (the
#: longest gap is 13 h), so every post gets one chance. Before 9 Dec there was no upper limit, and the first run of the
#: feature stamped every post from the last five days with its lifetime total, labelled "24 h".
SNAPSHOT_MAX_HOURS = 38


def snapshot_due(published, now, already_taken: bool) -> bool:
    """True when this run should take the post's 24-hour snapshot."""
    if already_taken or published is None:
        return False
    age = now - published
    return timedelta(hours=24) <= age <= timedelta(hours=SNAPSHOT_MAX_HOURS)


def complete_insights(m: dict) -> bool:
    """Instagram sometimes answers with views 0 and reach 0 next to a real watch time; that is not a number to freeze."""
    if (m.get("avg_watch_ms") or 0) > 0 and not m.get("views") and not m.get("reach"):
        return False
    return True


def sync(days: int = 30) -> dict:
    sf = SalesforceClient.from_env()
    if sf is None:
        raise SystemExit("Salesforce is not configured (SF_DOMAIN / SF_CLIENT_ID / SF_CLIENT_SECRET)")
    ig = client_from_env()
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    posts = sf.query("SELECT Instagram_Media_Id__c, Comments__c, Comments_Reviewed_At__c, Published_At__c, "
                     "Views_24h__c, Reach_24h__c, Shares_24h__c, Saves_24h__c, Avg_Watch_Time_24h_Ms__c, Metrics_24h_At__c, "
                     "Content__r.Format__c, "
                     "Content__r.Anime__r.Name, Content__r.Hook__c FROM Social_Post__c WHERE Status__c = 'Published' "
                     f"AND Published_At__c >= {since} ORDER BY Published_At__c DESC LIMIT 60")
    stats = {"posts": len(posts), "updated": 0, "insights": False, "errors": 0}
    for row in posts:
        media_id = row["Instagram_Media_Id__c"]
        try:
            m = ig.media_metrics(media_id)
        except InstagramAPIError as exc:
            stats["errors"] += 1
            print(f"[metrics] {media_id}: {exc}")
            continue
        fields = {"Likes__c": m.get("likes"), "Comments__c": m.get("comments"), "Metrics_Updated_At__c": now_iso()}
        if m.get("insights_available"):
            stats["insights"] = True
            fields.update({"Views__c": m.get("views"), "Reach__c": m.get("reach"), "Shares__c": m.get("shares"),
                           "Saves__c": m.get("saves"), "Avg_Watch_Time_Ms__c": m.get("avg_watch_ms")})
            published = _published_at(row.get("Published_At__c"))
            if snapshot_due(published, datetime.now(timezone.utc), row.get("Metrics_24h_At__c") is not None) \
                    and complete_insights(m):
                fields.update({
                    "Views_24h__c": m.get("views"), "Reach_24h__c": m.get("reach"), "Shares_24h__c": m.get("shares"),
                    "Saves_24h__c": m.get("saves"), "Avg_Watch_Time_24h_Ms__c": m.get("avg_watch_ms"),
                    "Metrics_24h_At__c": now_iso(),
                })
        sf.upsert("Social_Post__c", "Instagram_Media_Id__c", media_id, {k: v for k, v in fields.items() if v is not None})
        stats["updated"] += 1
        # comment replies are handled every 2 hours by pipeline.comments (comments.yml)
    return stats


def sync_youtube(sf, days: int = 30, stats_fn=None) -> dict:
    """YouTube Shorts views for recent Reels -> Anime_Content__c.YouTube_Views__c. One videos.list call (1 quota unit) per 50
    Reels and one Salesforce call per 200. Never raises: YouTube must not break the Instagram sync."""
    out = {"youtube_reels": 0, "youtube_updated": 0}
    try:
        if stats_fn is None:
            from integrations.youtube import video_stats as stats_fn
        since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        rows = sf.query("SELECT Id, YouTube_Video_Id__c, YouTube_Views__c, YouTube_Shares__c, "
                        "YouTube_Likes__c, YouTube_Comments__c, YouTube_Views_24h__c, YouTube_Shares_24h__c, "
                        "YouTube_Metrics_Updated_At__c, YouTube_Metrics_24h_At__c, Scheduled_For__c, CreatedDate "
                        "FROM Anime_Content__c WHERE YouTube_Video_Id__c != null "
                        f"AND CreatedDate >= {since} ORDER BY CreatedDate DESC LIMIT 200")
        out["youtube_reels"] = len(rows)
        if not rows:
            return out
        found = stats_fn([r["YouTube_Video_Id__c"] for r in rows])
        records = []
        now = datetime.now(timezone.utc)
        for r in rows:
            m = found.get(r["YouTube_Video_Id__c"]) or {}
            record = {"attributes": {"type": "Anime_Content__c"}, "id": r["Id"]}
            changed = False
            for api_key, sf_field in (("views", "YouTube_Views__c"), ("shares", "YouTube_Shares__c"),
                                      ("likes", "YouTube_Likes__c"), ("comments", "YouTube_Comments__c")):
                if api_key in m and m[api_key] != r.get(sf_field):
                    record[sf_field] = m[api_key]
                    changed = True
            if m and "YouTube_Metrics_Updated_At__c" in r:
                record["YouTube_Metrics_Updated_At__c"] = now_iso()
                changed = True
            published = _published_at(r.get("Scheduled_For__c") or r.get("CreatedDate"))
            if snapshot_due(published, now, r.get("YouTube_Views_24h__c") is not None):
                if "views" in m:
                    record["YouTube_Views_24h__c"] = m["views"]
                    changed = True
                if "shares" in m:
                    record["YouTube_Shares_24h__c"] = m["shares"]
                    changed = True
                if "YouTube_Metrics_24h_At__c" in r:
                    record["YouTube_Metrics_24h_At__c"] = now_iso()
                    changed = True
            if changed:
                records.append(record)
        for i in range(0, len(records), 200):
            sf.request("PATCH", "composite/sobjects", {"allOrNone": False, "records": records[i:i + 200]})
        out["youtube_updated"] = len(records)
    except Exception as exc:
        out["youtube_error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
        if "403" in str(exc):
            print("[metrics] YouTube refused the stats read (HTTP 403): the token needs youtube.readonly - re-run tools/youtube_auth.py")
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=30)
    args = parser.parse_args(argv)
    sf = SalesforceClient.from_env()
    if sf is not None:  # first, so an Instagram failure can't skip it
        print(f"[metrics] {sync_youtube(sf, args.days)}")
    stats = sync(args.days)
    print(f"[metrics] {stats}")
    try:  # when the audience watches (no extra API calls: compares this run's view counts with the last run's)
        from pipeline.audience_hours import run as audience_hours

        print(f"[metrics] audience hours: {audience_hours(sf or SalesforceClient.from_env())}")
    except Exception as exc:
        print(f"[metrics] audience hours skipped: {type(exc).__name__}: {str(exc)[:160]}")
    if not stats["insights"] and stats["posts"]:
        print("[metrics] Insights unavailable: add the instagram_manage_insights permission to the Meta login configuration")
    return 1 if stats["errors"] and not stats["updated"] else 0


if __name__ == "__main__":
    sys.exit(main())
