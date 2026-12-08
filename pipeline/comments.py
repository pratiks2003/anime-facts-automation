"""Auto-reply to Instagram comments (run every 2 hours by comments.yml).

For each Reel from the last N days: fetch comments -> Salesforce Community Manager agent writes a
reply for every NEW comment (spam/unsafe are skipped and logged) -> post replies with pacing ->
mark each Comment_Reply__c Posted / Failed.

  python -m pipeline.comments [--days 14] [--max-replies 30]
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

from integrations.instagram import InstagramAPIError, client_from_env
from integrations.salesforce import SalesforceClient, now_iso


def run(days: int = 14, max_replies: int = 30, pause: float = 4.0, sleep=time.sleep, hours: float = 0) -> dict:
    """hours > 0: first-hour mode - only Reels published in the last `hours` (no Instagram call when there are none)."""
    sf = SalesforceClient.from_env()
    if sf is None:
        raise SystemExit("Salesforce is not configured")
    window = timedelta(hours=hours) if hours else timedelta(days=days)
    since = (datetime.now(timezone.utc) - window).strftime("%Y-%m-%dT%H:%M:%SZ")
    posts = sf.query("SELECT Instagram_Media_Id__c, Content__r.Format__c, Content__r.Anime__r.Name, Content__r.Hook__c "
                     f"FROM Social_Post__c WHERE Status__c = 'Published' AND Published_At__c >= {since} "
                     "ORDER BY Published_At__c DESC LIMIT 30")
    if not posts:
        return {"posts": 0, "comments_seen": 0, "replied": 0, "failed": 0, "ideas": 0, "auto_reply": None}
    ig = client_from_env()
    own = ig.account().get("username")
    stats = {"posts": len(posts), "comments_seen": 0, "replied": 0, "failed": 0, "ideas": 0, "craft_problems": 0,
             "auto_reply": None}
    for post in posts:
        if stats["replied"] >= max_replies:
            break
        media_id = post["Instagram_Media_Id__c"]
        try:
            comments = ig.recent_comments(media_id, own_username=own)
        except InstagramAPIError as exc:
            print(f"[comments] {media_id}: cannot read comments ({exc})")
            continue
        stats["comments_seen"] += len(comments)
        if not comments:
            continue
        content = post.get("Content__r") or {}
        reel = {"format": content.get("Format__c"), "anime": (content.get("Anime__r") or {}).get("Name"), "hook": content.get("Hook__c")}
        # questions and liked comments first: they matter most when the daily AI budget is tight
        comments = sorted(comments, key=lambda c: ("?" not in (c.get("text") or ""), -(c.get("likes") or 0)))
        result = sf.apex_post("insta/studio/comments", {"media_id": media_id, "reel": reel,
                                                        "comments": [{k: c[k] for k in ("id", "text", "likes")} for c in comments]}) or {}
        if result.get("budget_exhausted"):
            print(f"[comments] {result.get('message') or 'daily comment AI budget used up'}; stopping (Reels are not affected)")
            stats["budget_exhausted"] = True
            break
        if "error" in result:
            print(f"[comments] agent error for {media_id}: {result['error']}")
            continue
        stats["auto_reply"] = result.get("auto_reply")
        stats["ideas"] += int(result.get("ideas_added") or 0)
        stats["craft_problems"] += int(result.get("craft_problems_logged") or 0)
        for item in result.get("replies") or []:
            if stats["replied"] >= max_replies:
                break
            try:
                reply_id = ig.reply_to_comment(item["comment_id"], item["reply"])
                record_posted(sf, item["comment_id"], reply_id)
                stats["replied"] += 1
            except (InstagramAPIError, ValueError) as exc:
                sf.upsert("Comment_Reply__c", "Comment_Id__c", item["comment_id"],
                          {"Status__c": "Failed", "Error_Message__c": str(exc)[:255]})
                stats["failed"] += 1
            sleep(pause)  # human-like pacing; avoids looking like a spam bot
    return stats


def record_posted(sf, comment_id: str, reply_id: str) -> None:
    """A reply that is live must never be recorded as Failed.

    It was: YouTube reply ids are ~49 characters and the field held 40, so every YouTube reply posted and was then
    written down as a failure - the team's own audience view said nobody was being answered (found 8 Dec).
    """
    fields = {"Status__c": "Posted", "Instagram_Reply_Id__c": reply_id, "Posted_At__c": now_iso()}
    try:
        sf.upsert("Comment_Reply__c", "Comment_Id__c", comment_id, fields)
    except Exception as exc:
        fields.pop("Instagram_Reply_Id__c")
        fields["Error_Message__c"] = f"posted, but the reply id was not recorded: {exc}"[:255]
        sf.upsert("Comment_Reply__c", "Comment_Id__c", comment_id, fields)


def youtube_conversations(threads: list, own_channel: Optional[str], token=None, replies_fn=None) -> tuple:
    """Comments worth answering on one Short -> (comments for the Community Manager, {comment id: parent id to reply under}).
    Top-level comments by others, plus replies by others that come after one of OUR replies in a thread (they are talking
    back to us; in_reply_to = what we said)."""
    comments, parent = [], {}
    for t in threads:
        if t.get("author_channel") and t.get("author_channel") == own_channel:
            continue  # our own top-level comment
        replies = t.get("replies") or []
        ours = [r for r in replies if own_channel and r.get("author_channel") == own_channel]
        if t.get("id") and not ours:  # already answered by us (even by hand) -> only the follow-ups matter
            comments.append({"id": t["id"], "text": t.get("text", ""), "likes": t.get("likes", 0)})
            parent[t["id"]] = t["id"]
        if ours and replies_fn and t.get("total_replies", 0) > len(replies):
            replies = replies_fn(t["id"])  # only 5 come with the thread
        last_ours = None
        for r in sorted(replies, key=lambda r: r.get("at") or ""):
            if own_channel and r.get("author_channel") == own_channel:
                last_ours = r.get("text", "")
            elif last_ours is not None and r.get("id"):
                comments.append({"id": r["id"], "text": r.get("text", ""), "likes": r.get("likes", 0), "in_reply_to": last_ours})
                parent[r["id"]] = t["id"]
    return comments, parent


def run_youtube(sf, days: int = 14, max_replies: int = 30, pause: float = 4.0, sleep=time.sleep, opener=None) -> dict:
    """YouTube Shorts comments: same Community Manager, replies posted with comments.insert (50 quota units each)."""
    from integrations import youtube
    kw = {"opener": opener} if opener else {}
    stats = {"videos": 0, "comments_seen": 0, "replied": 0, "failed": 0, "ideas": 0, "craft_problems": 0}
    token = youtube.access_token(**kw)
    if not token:
        return {**stats, "skipped": "no YouTube token"}
    own = youtube.my_channel_id(token, **kw)
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    reels = sf.query("SELECT External_Id__c, YouTube_Video_Id__c, Format__c, Anime__r.Name, Hook__c FROM Anime_Content__c "
                     f"WHERE YouTube_Video_Id__c != null AND CreatedDate >= {since} ORDER BY CreatedDate DESC LIMIT 30")
    for reel in reels:
        if stats["replied"] >= max_replies:
            break
        vid = reel["YouTube_Video_Id__c"]
        try:
            threads = youtube.comment_threads(token, vid, **kw)
        except Exception as exc:
            print(f"[comments] YouTube {vid}: cannot read comments ({str(exc)[:160]})")
            continue
        stats["videos"] += 1
        comments, parent = youtube_conversations(threads, own, replies_fn=lambda pid: youtube.comment_replies(token, pid, **kw))
        stats["comments_seen"] += len(comments)
        if not comments:
            continue
        info = {"format": reel.get("Format__c"), "anime": (reel.get("Anime__r") or {}).get("Name"), "hook": reel.get("Hook__c")}
        result = sf.apex_post("insta/studio/comments", {"media_id": vid, "platform": "YouTube", "reel_id": reel.get("External_Id__c"),
                                                        "reel": info, "comments": comments}) or {}
        if result.get("budget_exhausted"):
            stats["budget_exhausted"] = True
            break
        if "error" in result:
            print(f"[comments] agent error for YouTube {vid}: {result['error']}")
            continue
        stats["ideas"] += int(result.get("ideas_added") or 0)
        stats["craft_problems"] += int(result.get("craft_problems_logged") or 0)
        for item in result.get("replies") or []:
            if stats["replied"] >= max_replies:
                break
            cid = item["comment_id"]
            try:
                reply_id = youtube.reply_comment(token, parent.get(cid, cid), item["reply"], **kw)
                record_posted(sf, cid, reply_id)
                stats["replied"] += 1
            except Exception as exc:
                sf.upsert("Comment_Reply__c", "Comment_Id__c", cid, {"Status__c": "Failed", "Error_Message__c": str(exc)[:255]})
                stats["failed"] += 1
            sleep(pause)
    return stats


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=14)
    parser.add_argument("--max-replies", type=int, default=30)
    parser.add_argument("--hours", type=float, default=0, help="first-hour mode: only Reels published in the last N hours")
    args = parser.parse_args(argv)
    stats = run(args.days, args.max_replies, hours=args.hours)
    print(f"[comments] {stats}")
    if not args.hours:  # full runs also answer YouTube (every 2 h; YouTube's quota is per day, not per burst)
        sf = SalesforceClient.from_env()
        try:
            print(f"[comments] YouTube {run_youtube(sf, args.days, args.max_replies)}")
        except Exception as exc:
            print(f"[comments] YouTube skipped: {type(exc).__name__}: {str(exc)[:200]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
