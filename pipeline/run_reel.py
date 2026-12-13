"""End-to-end Reel job, run by GitHub Actions (reel.yml / publish.yml).

  python -m pipeline.run_reel generate --content-id R-20261125-AM --job-id ... --format Quiz \
         [--anime "One Piece"] [--topic "..."] [--auto-approve true] [--dry-run true]
  python -m pipeline.run_reel publish --content-id R-20261125-AM --job-id ... [--dry-run false]

Every stage reports to Salesforce (Video_Job__c / Anime_Content__c / Social_Post__c).
A Reel is only published if Meta returns a media id AND all cited facts are verified.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timedelta, timezone
import time
import os
import re
import sys
import traceback
from pathlib import Path
from typing import List, Optional, Set

from integrations.salesforce import NullSalesforce, SalesforceClient, now_iso

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUT = PROJECT_ROOT / "output"


def log(msg: str) -> None:
    print(f"[reel] {msg}", flush=True)


def truthy(value: Optional[str]) -> bool:
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def run_url() -> Optional[str]:
    server, repo, run_id = (os.environ.get(k) for k in ("GITHUB_SERVER_URL", "GITHUB_REPOSITORY", "GITHUB_RUN_ID"))
    return f"{server}/{repo}/actions/runs/{run_id}" if server and repo and run_id else None


def salesforce():
    try:
        client = SalesforceClient.from_env()
    except ValueError:
        client = None
    if client is None:
        log("Salesforce not configured; callbacks are logged only")
        return NullSalesforce()
    return client


def recent_usage(sf, exclude: str = "") -> tuple:
    """(knowledge ids and anime names from the last 30 days) from Salesforce, leaving out `exclude` - a Reel's own
    earlier builds are not "another Reel" whose facts it must avoid."""
    if isinstance(sf, NullSalesforce):
        return set(), []
    try:
        rows = sf.query("SELECT Knowledge_Ids__c, Anime__r.Name FROM Anime_Content__c "
                        "WHERE Status__c IN ('Rendered','Approved','Publishing','Published') "
                        "AND CreatedDate = LAST_N_DAYS:30 "
                        f"AND External_Id__c != {soql_str(exclude)} "
                        "ORDER BY CreatedDate DESC LIMIT 500")
    except Exception as exc:
        raise RuntimeError(f"cannot check 30-day fact coverage before writing: {exc}") from exc
    ids: Set[str] = set()
    anime: List[str] = []
    for r in rows:
        ids.update(k.strip() for k in (r.get("Knowledge_Ids__c") or "").split(",") if k.strip())
        if r.get("Anime__r"):
            anime.append(r["Anime__r"]["Name"])
    return ids, anime


def bank_shows(sf, exclude: str = "") -> List[str]:
    """The anime already in the bank, other than `exclude` (owner, 9 Dec: one Reel per anime in the bank)."""
    if isinstance(sf, NullSalesforce):
        return []
    try:
        rows = sf.query("SELECT External_Id__c, Anime__r.Name, Showrunner_Directive__c FROM Anime_Content__c "
                        "WHERE Slot__c = 'Queue' AND Approval_Status__c = 'Pending' AND Status__c != 'Failed' "
                        "AND CreatedDate = LAST_N_DAYS:3 LIMIT 50") or []
    except Exception as exc:
        log(f"warning: could not read the bank ({exc})")
        return []
    out: List[str] = []
    for r in rows:
        if r.get("External_Id__c") == exclude:
            continue
        name = (r.get("Anime__r") or {}).get("Name") or ""
        if not name:
            try:
                name = str((json.loads(r.get("Showrunner_Directive__c") or "{}") or {}).get("show") or "")
            except ValueError:
                name = ""
        if name and name not in out:
            out.append(name)
    return out


def soql_str(value: str) -> str:
    return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"


def ensure_anime(sf, name: str, anilist_id: Optional[int]) -> bool:
    """Upsert the Anime__c record (keyed by AniList id) so Reels/facts can reference it."""
    if isinstance(sf, NullSalesforce) or not anilist_id:
        return False
    try:
        sf.upsert("Anime__c", "AniList_Id__c", str(anilist_id), {"Name": name[:80], "Active__c": True})
        return True
    except Exception as exc:
        log(f"warning: could not upsert Anime__c {name} ({exc})")
        return False


def sync_facts(sf, facts: List[dict], anilist_id: Optional[int]) -> None:
    """Mirror the facts a Reel used into Anime_Knowledge__c (small: only what's used)."""
    if isinstance(sf, NullSalesforce):
        return
    for f in facts:
        if f["id"].startswith("NEWS-"):
            continue
        fields = {
            "Name": f["title"][:80], "Content__c": f["content"][:2000], "Characters__c": ", ".join(f["characters"])[:255],
            "Category__c": f["category"], "Canon_Status__c": f["canon_status"], "Spoiler_Level__c": f["spoiler_level"],
            "Source_URL__c": f["source_url"], "Verified__c": f["verified"],
            "Verification_Method__c": "Automatic" if "auto-verified" in (f.get("notes") or "") else "Manual",
            "Last_Verified_Date__c": f.get("last_reviewed"),
        }
        if anilist_id:
            fields["Anime__r"] = {"AniList_Id__c": anilist_id}
        try:
            sf.upsert("Anime_Knowledge__c", "Knowledge_Id__c", f["id"], fields)
        except Exception as exc:
            log(f"warning: fact sync failed for {f['id']} ({exc})")


class TrialNotAvailable(RuntimeError):
    pass


# A year: the owner wants no story told twice (10 Dec). Salesforce keeps Reels ~120 days, so the long memory is the
# repo ledger knowledge/ledger/covered.jsonl, which the daily knowledge job fills from every published Reel.
REPEAT_DAYS = 365
COVERED_FILE = Path(__file__).resolve().parent.parent / "knowledge" / "ledger" / "covered.jsonl"


LIBRARY_ID = re.compile(r"\b[A-Z]{2,5}-\d{3}\b")  # OP-038, NEWS-006; never EVA-01 or Unit-01
PROCESS_PHRASES = re.compile(r"\b(fact[- ]?pack|source[- ]?pack|fact[- ]?ids?|knowledge[_ ]ids?|our (?:facts|sources)"
                             r"|(?:isn'?t|is not|not|un)[- ]?verified|we(?:'ll| will) verify|we checked the)\b", re.I)


# Capitalised words that are not names: they say nothing about which story a topic is.
NOT_NAMES = {"the", "this", "that", "these", "those", "why", "how", "what", "when", "who", "where", "his", "her", "their",
             "one", "two", "three", "four", "five", "first", "last", "final", "episode", "season", "chapter", "part",
             "arc", "anime", "manga", "fact", "facts", "secret", "secrets", "and", "but", "for", "with", "after", "before",
             "she", "he", "they", "it", "its", "was", "is", "are", "real", "true", "hidden", "behind", "scenes", "official"}


# News facts are numbered NEWS-001, NEWS-002... afresh on every fetch, for every show: the same id means a different
# fact each time. On 10 Dec they made an Apothecary Diaries script a "repeat" of a One Piece Reel and blocked ten builds
# in a row. Only stable library ids (OP-012, BC-016...) say two Reels told the same thing.
UNSTABLE_FACT_PREFIXES = ("NEWS-",)


MIN_GAP_MINUTES = 90      # never two posts closer than this (bursts look like "unusual activity" to Meta)
MAX_POSTS_PER_DAY = 6     # rolling 24 h (3 scheduled + room for breaking news / approvals)
MAX_WAIT_MINUTES = 35     # how long a job may wait for the gap before handing over


class SpacingHold(RuntimeError):
    pass


def posting_policy(sf) -> dict:
    """Admin-site Settings: post limit on/off, max per 24 h, minimum gap (defaults if unreachable)."""
    policy = {"enabled": True, "max_per_day": MAX_POSTS_PER_DAY, "min_gap_minutes": MIN_GAP_MINUTES}
    try:
        policy.update((sf.request("GET", "insta/research/brief", base="apexrest") or {}).get("posting") or {})
    except Exception as exc:
        log(f"warning: posting policy unavailable ({exc}); using defaults")
    return policy


def platforms_on(policy: dict) -> dict:
    """The owner's posting switches on the HQ page (missing = on)."""
    return {p: policy.get(p) is not False for p in ("instagram", "youtube", "facebook")}


def back_to_bank(sf, cid: str, job: str, slot: Optional[str]) -> int:
    """Posting was switched off after this Reel was given its slot: nothing is posted. A bank Reel goes back in the bank."""
    if slot == "Carousel":
        sf.reel_update(cid, Status__c="Rendered", Approval_Status__c="Pending",
                       Hold_Reason__c="Not posted: Instagram posting is off (owner's switch on the HQ page).")
    else:
        sf.reel_update(cid, Status__c="Rendered", Approval_Status__c="Pending", Slot__c=QUEUE_SLOT,
                       Scheduled_For__c=None, Hold_Reason__c=None)
    sf.job_update(job, Status__c="Succeeded", Stage__c="Not posted: posting is off", Completed_At__c=now_iso())
    log("posting is off (owner's switch on the HQ page): nothing posted")
    return 0


def wait_for_posting_window(sf, sleep=time.sleep, policy: Optional[dict] = None) -> None:
    """Enforce post spacing (from Social_Post__c). Waits briefly if needed, else raises SpacingHold."""
    if isinstance(sf, NullSalesforce):
        return
    policy = policy or posting_policy(sf)
    if not policy.get("enabled", True):
        return
    max_per_day = int(policy.get("max_per_day") or MAX_POSTS_PER_DAY)
    min_gap = int(policy.get("min_gap_minutes") if policy.get("min_gap_minutes") is not None else MIN_GAP_MINUTES)
    rows = sf.query("SELECT Published_At__c FROM Social_Post__c WHERE Status__c = 'Published' AND "
                    "Published_At__c = LAST_N_DAYS:1 ORDER BY Published_At__c DESC LIMIT 30") or []
    now = datetime.now(timezone.utc)
    times = []
    for r in rows:
        try:
            times.append(datetime.fromisoformat(str(r["Published_At__c"]).replace("Z", "+00:00").replace("+0000", "+00:00")))
        except (KeyError, ValueError):
            continue
    recent = [t for t in times if (now - t).total_seconds() < 86400]
    if len(recent) >= max_per_day:
        frees = min(recent) + timedelta(hours=24)
        raise SpacingHold(f"{len(recent)} posts in the last 24 h (limit {max_per_day}); next free slot about "
                          f"{frees.astimezone(timezone(timedelta(hours=5, minutes=30))).strftime('%H:%M')} IST")
    if recent and min_gap:
        wait = min_gap * 60 - (now - max(recent)).total_seconds()
        if wait > MAX_WAIT_MINUTES * 60:
            raise SpacingHold(f"last post was {int((now - max(recent)).total_seconds() // 60)} min ago (minimum gap {min_gap} min)")
        if wait > 0:
            log(f"spacing: waiting {int(wait // 60) + 1} min after the previous post")
            sleep(wait + 5)


def without_music_credit(caption: str) -> str:
    """The caption minus our "Music: <track> by <artist> (CC BY ...)" line.

    9 Dec: the Black Clover Reel went out on Instagram with the trending track "Moments Emotional" attached by
    Instagram, under a caption crediting our library track "Everyone" - which was not in that cut at all.
    """
    lines = [ln for ln in (caption or "").split("\n") if not ln.strip().startswith("Music:")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def publish_to_instagram(video: Path, caption: str, thumb_offset_ms: int, video_url: Optional[str] = None,
                         trial: bool = False, cover_url: Optional[str] = None, audio: Optional[dict] = None,
                         audio_video_url: Optional[str] = None) -> tuple:
    """Prefer handing Meta the public preview URL (reliable); fall back to direct upload,
    whose endpoint intermittently answers 'Request processing failed'.
    audio + audio_video_url: publish the narration-only cut with a licensed Instagram catalog track attached by
    Instagram (Audio API); if Instagram refuses, the normal cut with library music is posted instead.
    Returns (media_id, permalink, audio_used)."""
    from integrations.instagram import ContainerError, InstagramAPIError, client_from_env

    ig = client_from_env()
    extra = {"trial_strategy": "SS_PERFORMANCE"} if trial else {}
    # a designed cover (public JPEG) beats a frame offset; Meta ignores thumb_offset when cover_url is set
    extra.update({"cover_url": cover_url} if cover_url else {"thumb_offset_ms": thumb_offset_ms})
    result = None
    def blocked(exc) -> bool:  # Meta "API access blocked" (code 200): never retry - it worsens the account flag
        return getattr(exc, "code", None) == 200 or "access blocked" in str(exc).lower()

    if audio and audio_video_url:
        try:  # this cut carries Instagram's track, not our library music: its credit line would be false
            result = ig.publish_reel(without_music_credit(caption), video_url=audio_video_url, publish=True, audio=audio, **extra)
            if result.published and result.media_id:
                return result.media_id, result.permalink, True
        except (InstagramAPIError, ContainerError) as exc:
            if "publish:" in str(exc) or blocked(exc):
                raise  # duplicate-post risk, or Meta blocked the app: stop here, no fallbacks
            log(f"Instagram audio publish failed ({exc}); posting the library-music cut instead")
        result = None
    if video_url:
        try:
            result = ig.publish_reel(caption, video_url=video_url, publish=True, **extra)
        except (InstagramAPIError, ContainerError) as exc:
            if trial and isinstance(exc, InstagramAPIError) and exc.code == 10:
                raise TrialNotAvailable(str(exc)) from None  # account not eligible for Trial Reels yet
            if "publish:" in str(exc) or blocked(exc):
                raise  # duplicate-post risk, or Meta blocked the app: stop here, no fallbacks
            log(f"video_url publish failed ({exc}); trying direct upload")
    if result is None:
        result = ig.publish_reel(caption, video_path=str(video), publish=True, **extra)
    if not result.published or not result.media_id:
        raise RuntimeError("Instagram did not confirm publication")
    return result.media_id, result.permalink, False


def post_first_comment(media_id: str, text: str) -> None:
    """A question under the new Reel: early comments are a ranking signal. Never fails the publish."""
    try:
        from integrations.instagram import client_from_env

        client_from_env().comment(media_id, text)
        log(f"first comment: {text}")
    except Exception as exc:
        log(f"first comment skipped ({type(exc).__name__}: {str(exc)[:120]})")


UNCHECKED = "quality checker (Gemini) unavailable: held for review instead of posting unchecked"
# A Reel held ONLY because the checker was down is sent back by Salesforce (ReelRecheck, on the bank heartbeat) with
# directive mode "recheck": same script and shots, rendered again so the checker can look. Never posted unchecked.
RECHECK = "recheck"


def qa_review(manifest: dict, script: dict, quality: dict) -> List[str]:
    """Post-render QA Editor (code checks). Any issue makes the quality gate hold the Reel."""
    issues: List[str] = []
    duration = manifest["validation"]["summary"].get("duration") or 0
    if duration > 50:
        issues.append(f"too long ({duration:.0f}s; target 28-45s)")
    if duration < 12:  # 10 Dec: length follows the material; a tight 15-20 s Reel is right when the facts are thin
        issues.append(f"too short ({duration:.0f}s)")
    images = manifest.get("images") or []
    planned = [sc for sc in script["scenes"] if sc.get("image_source") == "official"]
    # Only a scene that also ended up SHORT of pictures counts: the picture library (video/picture_catalogue.py) fills
    # scenes from every source, so "no official image" alone is not a problem. 10 Dec: an edit the checker scored 9 was
    # re-rendered for "3 of 4 official images missing" and came back at 5.
    short_scenes = set(manifest.get("scenes_short_of_pictures") or [])
    missing = sum(1 for k, (sc, img) in enumerate(zip(script["scenes"], images), 1)
                  if sc.get("image_source") == "official" and not img and k in short_scenes)
    if planned and missing > len(planned) / 2:
        issues.append(f"{missing} of {len(planned)} official images missing")
    visual = manifest.get("visual_qa") or {}
    if os.environ.get("GEMINI_API_KEY") and visual.get("status") not in ("checked", "fixed (re-check unavailable)"):
        # owner's rule: every Reel passes the quality checker; never post unchecked
        issues.append(UNCHECKED)
    if visual.get("status") == "checked" and visual.get("issues"):
        issues.append("visual QA: " + "; ".join(visual["issues"])[:400])
    # The edit score is advisory (kept in the render report): cheap shots are swapped during the render, and on this
    # account the score did not predict views (a 5/10 Reel scored 4.1x). Only hard problems hold a Reel.
    fact_check = (quality or {}).get("fact_check") or {}
    if fact_check and not fact_check.get("pass", True):
        issues.append("fact checker flagged: " + "; ".join(str(i.get("problem", i)) for i in fact_check.get("issues", []))[:300])
    short = manifest.get("scenes_short_of_pictures") or []
    if short and manifest.get("could_not_draw"):
        # 9 Dec Black Clover: nothing could be drawn (the day's budget was gone) and two scenes had too few fitting
        # pictures, so earlier shots came back and a wrong character opened the Reel. Hold it for the Editor.
        issues.append(f"pictures: scene(s) {', '.join(str(n) for n in short)} had too few fitting pictures and nothing "
                      "could be drawn today, so shots repeat or miss the line (reshoot tomorrow or let it go)")
    try:
        from video.pronounce import pronunciation_qa
        issues.extend(pronunciation_qa(script))
    except Exception as exc:
        issues.append(f"pronunciation QA unavailable ({type(exc).__name__})")
    return issues


SCRIPT_BAR = 8.0
DIRECTOR_NOTES_CHARS = 2400  # all of the Director's notes reach the rewrite
FACT_TRIES = 3  # a revision costs seconds; a render costs about 15 minutes, so keep trying on the words


AUX = r"(?:do|does|did|is|are|was|were|would|could|should|can|will|have|has|had)(?:n't)?"
SUBJECT = r"(?:you|he|she|they|it|we|i|this|that|these|those|the|a|an|anyone|anybody|someone|your|his|her|their|our)"
# "Which Black Bull do you think...", "Why does it...", "Who would win...": a wh-word, at most three words that are not a
# subject, then a helper verb - the order of a question. "How he did it is unknown." and "When Ichigo arrived,
# everything changed." are statements and do not match.
# "So was that fair...", "And who would win...": a spoken lead-in word before the question (10 Dec Shikamaru outro was read flat)
LEAD_IN = r"(?:(?:so|and|but|then|well|now|okay|ok|honestly|seriously|tell me)\b,?\s+)?"
WH_QUESTION = re.compile(rf"^{LEAD_IN}(?:which|what|who|whose|why|how|where|when)\b(?:\s+(?!{SUBJECT}\b)[\w'-]+){{0,3}}?\s+{AUX}\b",
                         re.IGNORECASE)
AUX_QUESTION = re.compile(rf"^{LEAD_IN}{AUX}\s+{SUBJECT}\b", re.IGNORECASE)  # "Do you...", "Would he...", "Is this..."


CONTRACTIONS = [  # (said, written): only forms that are never wrong mid-sentence
    (r"\bdo not\b", "don't"), (r"\bdoes not\b", "doesn't"), (r"\bdid not\b", "didn't"), (r"\bis not\b", "isn't"),
    (r"\bare not\b", "aren't"), (r"\bwas not\b", "wasn't"), (r"\bwere not\b", "weren't"), (r"\bcannot\b", "can't"),
    (r"\bcould not\b", "couldn't"), (r"\bwould not\b", "wouldn't"), (r"\bshould not\b", "shouldn't"),
    (r"\bwill not\b", "won't"), (r"\bhas not\b", "hasn't"), (r"\bhave not\b", "haven't"),
    (r"\b(that|it|there|here|what|who) is (?=[a-z])", r"\1's "),
]


SIGN_OFF = re.compile(r"^\s*(thanks|thank you)\s+(for\s+)?(reading|watching|listening)\b.*$|"
                      r"^\s*(that's all|that is all|see you next time|stay tuned|in this video)\b.*$", re.IGNORECASE)


MIN_WORDS = 4  # "Portgas D." is a fragment our sentence splitter made, not a line anyone said twice


def playbook_value(sf, key: str):
    """A playbook value (JSON) the Strategist tunes; None when unset or unreachable."""
    if isinstance(sf, NullSalesforce):
        return None
    try:
        rows = sf.query(f"SELECT Value__c FROM Agent_Playbook__c WHERE Key__c = {soql_str(key)} LIMIT 1") or []
        return json.loads(rows[0]["Value__c"]) if rows and rows[0].get("Value__c") else None
    except Exception:
        return None


HOOK_SHOCK = ("secret", "nobody", "never", "hidden", "truth", "real reason", "missed", "didn't know", "shocking",
              "actually", "lied", "dark")


#: The slot name of a Reel made ahead of time: it renders and is banked, never posted (ReelQueue.cls).
QUEUE_SLOT = "Queue"
OWNER_PICK_SLOT = "Manual"  # a bank Reel the owner tapped "Post now" on (HQ page): posts at once, no posting limit


def bank_in_queue(sf, content_id: str, job_id: str) -> int:
    """Put a finished Reel in the queue instead of publishing it.

    It has been through the same quality gate as any slot Reel (a gate hold leaves Hold_Reason__c set
    and returns earlier, which is what keeps a held Reel out of the pool). Rendered + Pending + no
    hold is what ReelQueue reads as ready; the slot that draws it is what approves and publishes it.
    """
    sf.reel_update(content_id, Status__c="Rendered", Approval_Status__c="Pending", Hold_Reason__c=None)
    sf.job_update(job_id, Status__c="Succeeded", Stage__c="Banked in the queue", Completed_At__c=now_iso())
    log("banked: passed the gate and is waiting in the queue for a slot")
    return 0


def gate_decision(sf, content_id: str) -> tuple:
    """(hold, trial) read back after the Reel Quality Gate flow ran on our update."""
    if isinstance(sf, NullSalesforce):
        return False, False
    rows = sf.query("SELECT Approval_Status__c, Hold_Reason__c, Publish_As_Trial__c FROM Anime_Content__c "
                    f"WHERE External_Id__c = {soql_str(content_id)} LIMIT 1")
    if not rows:
        return False, False
    if rows[0].get("Hold_Reason__c"):
        log(f"quality gate: {rows[0].get('Hold_Reason__c')}")
    return rows[0].get("Approval_Status__c") != "Auto-Approved", bool(rows[0].get("Publish_As_Trial__c"))


def require_approved(sf, content_id: str, job_id: str, row: Optional[dict] = None) -> bool:
    """Publish workflows may start only for a Reel that Salesforce currently approves."""
    if isinstance(sf, NullSalesforce):
        return False
    if row is None:
        rows = sf.query("SELECT Status__c, Approval_Status__c, Hold_Reason__c FROM Anime_Content__c "
                        f"WHERE External_Id__c = {soql_str(content_id)} LIMIT 1")
        if not rows:
            return False
        row = rows[0]
    if row is None:
        return False
    approved = row.get("Approval_Status__c") == "Approved"
    held = bool(row.get("Hold_Reason__c"))
    rendered = row.get("Status__c") in ("Rendered", "Approved", "Publishing")
    if approved and not held and rendered:
        return True
    reason = "Blocked: publish workflow received an unapproved or held Reel."
    sf.reel_update(content_id, Status__c="Rendered", Approval_Status__c="Pending",
                   Hold_Reason__c=reason)
    sf.job_update(job_id, Status__c="Succeeded", Stage__c="Blocked: approval required",
                  Completed_At__c=now_iso())
    log(reason)
    return False


TOPIC_STOP = {"anime", "about", "their", "there", "which", "could", "would", "every", "after", "before", "season",
              "episode", "chapter", "new", "the", "and", "with", "from", "that", "this", "what", "when", "fans"}


def topic_words(text: str, anime: str = "") -> set:
    import re

    skip = {w for w in re.findall(r"[a-z0-9]+", (anime or "").lower())}
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) > 3 and w not in TOPIC_STOP and w not in skip}


def same_show(a: str, b: str) -> bool:
    wa, wb = topic_words(a), topic_words(b)
    return bool(a and b) and (a.casefold() == b.casefold() or (bool(wa) and wa == wb) or
                              (bool(wa & wb) and min(len(wa), len(wb)) == len(wa & wb)))


ALT_FORMATS = {  # a nearby format, for the headless fallback only (see vary_format)
    "Why It's Trending": ["Just Announced", "Hype Check"], "Just Announced": ["Why It's Trending", "Hype Check"],
    "Hype Check": ["Why It's Trending", "Just Announced"], "This Week's Drops": ["Why It's Trending", "Season Preview"],
    "Season Preview": ["Just Announced", "This Week's Drops"],
}
EVERGREEN_ORDER = ["Hidden Details", "Backstory", "Fact", "Fan Theory", "Who Would Win", "Ranking", "What If", "Quiz",
                   "Behind the Scenes"]


def current_season_pick(in_bank) -> Optional[str]:
    """An airing show whose newest episode the desk has told (verified facts ready), not already in the bank: the
    most recently aired first. None when the desk has nothing - the old fallback then decides."""
    try:
        from pipeline.episodes import load_state

        shows = [s for s in load_state().get("shows") or [] if s.get("latest_facts", 0) >= 3
                 and not any(same_show(s["name"], b) for b in in_bank or [])]
    except Exception:
        return None
    shows.sort(key=lambda s: (-(s.get("last_aired_at") or 0) if s.get("told_episode") == s.get("last_episode")
                              else 0, -(s.get("popularity") or 0)))
    return shows[0]["name"] if shows else None


def vary_format(fmt: str, last_format: str, seed: str = "") -> str:
    """A different format from the last Reel's.

    This is the FALLBACK's own choice and nothing else: it runs only when no agent decided this Reel - no Planner
    directive and no Strategist answer - and the placeholder on the empty slot row would otherwise repeat yesterday.
    It is never applied over a decision. Whether repeating a format helps or bores the feed depends on how that format
    is performing and how hot the topic is, and the agents can see both; this code cannot.
    """
    if not last_format or fmt != last_format:
        return fmt
    options = ALT_FORMATS.get(fmt) or [f for f in EVERGREEN_ORDER if f != fmt]
    return options[int(hashlib.sha1(seed.encode()).hexdigest(), 16) % len(options)] if seed else options[0]


def showrunner_directive(sf, cid: str) -> dict:
    """Instructions from the Showrunner agent when it ordered a remake of this Reel."""
    try:
        rows = sf.query(f"SELECT Showrunner_Directive__c FROM Anime_Content__c WHERE External_Id__c = {soql_str(cid)} LIMIT 1") or []
        return json.loads(rows[0]["Showrunner_Directive__c"]) if rows and rows[0].get("Showrunner_Directive__c") else {}
    except Exception:
        return {}


def stored_voice_credit(row: dict) -> str:
    """The narration engine's licence credit saved in the Reel's render report ('' when none or unreadable)."""
    try:
        return str((json.loads(row.get("Render_Report__c") or "{}") or {}).get("voice_credit") or "")
    except (ValueError, AttributeError):
        return ""


def recent_pictures(sf, limit: int = 10, exclude: str = "") -> List[str]:
    """Picture fingerprints used by the last Reels (stored in their Script_JSON__c). `exclude`: a Reel whose own pictures
    may come back (a re-check renders the same Reel again; it must not avoid its own pictures)."""
    try:
        skip = f"AND External_Id__c != {soql_str(exclude)} " if exclude else ""
        rows = sf.query("SELECT Script_JSON__c FROM Anime_Content__c WHERE Script_JSON__c != null AND Status__c IN "
                        f"('Published', 'Rendered', 'Approved') {skip}ORDER BY CreatedDate DESC LIMIT {int(limit)}") or []
    except Exception:
        return []
    out: List[str] = []
    for r in rows:
        try:
            out += json.loads(r["Script_JSON__c"]).get("picture_hashes") or []
        except (ValueError, TypeError, KeyError):
            continue
    return out


def recent_music(sf, limit: int = 20) -> List[str]:
    """Music_Choice__c of the last Reels ("title by creator - reason"): those tracks are not reused."""
    try:
        rows = sf.query("SELECT Music_Choice__c FROM Anime_Content__c WHERE Music_Choice__c != null "
                        f"ORDER BY CreatedDate DESC LIMIT {int(limit)}") or []
        return [r["Music_Choice__c"] for r in rows]
    except Exception as exc:
        log(f"warning: recent music unavailable ({exc})")
        return []


def generate(args, sf) -> int:
    if args.slot == "Carousel":  # the daily image carousel: same team and guardrails, slides instead of a video
        from pipeline.carousel import generate as generate_carousel

        return generate_carousel(args, sf)
    # Since 12 Dec 2026 every video Reel is an Unsent letter (pipeline/letter_reel.py)
    from pipeline.letter_reel import generate as generate_letter

    return generate_letter(args, sf)


def publish(args, sf) -> int:
    """Manual-approval path: download the rendered preview and publish it."""
    from pipeline.github_release import ReleaseStore

    cid, job = args.content_id, args.job_id
    from pipeline.live_log import install

    live = install(sf, job)
    sf.job_update(job, Status__c="Running", Started_At__c=now_iso(), Run_URL__c=run_url(),
                  GitHub_Run_Id__c=os.environ.get("GITHUB_RUN_ID"), Stage__c="Downloading")
    if live:
        live.add("stage", "Publishing", "Approved by the Editor agent - posting to Instagram")
    rows = [] if isinstance(sf, NullSalesforce) else sf.query(
        f"SELECT Caption__c, Video_URL__c, Cover_URL__c, Render_Report__c, Script_JSON__c, Format__c, Slot__c, "
        f"Status__c, Approval_Status__c, Hold_Reason__c FROM Anime_Content__c "
        f"WHERE External_Id__c = {soql_str(cid)} LIMIT 1")
    if not rows:
        raise RuntimeError(f"Reel {cid} not found in Salesforce")
    if not require_approved(sf, cid, job, rows[0]):
        return 0
    policy = posting_policy(sf)
    on = platforms_on(policy)
    if not any(on.values()) or (rows[0].get("Slot__c") == "Carousel" and not on["instagram"]):
        return back_to_bank(sf, cid, job, rows[0].get("Slot__c"))
    if rows[0].get("Slot__c") == "Carousel":
        from pipeline.carousel import publish as publish_carousel

        return publish_carousel(args, sf, rows[0])
    store = ReleaseStore.from_env()
    if not store:
        raise RuntimeError("GITHUB_TOKEN/GITHUB_REPOSITORY needed to fetch the preview")
    video = store.download(f"{cid}.mp4", OUTPUT / cid / "video.mp4")
    if truthy(args.dry_run):
        sf.reel_update(cid, Status__c="Rendered", Error_Message__c="Dry run: approved but not posted.")
        sf.job_update(job, Status__c="Succeeded", Stage__c="Dry run complete", Completed_At__c=now_iso())
        return 0
    try:  # the posting limit holds (not fails) every post - except the owner's own "Post now" (owner, 10 Dec)
        if rows[0].get("Slot__c") == OWNER_PICK_SLOT:
            log("the owner's Post now: posting at once, outside the 90-minute gap and the daily limit")
        else:
            wait_for_posting_window(sf, policy=policy)
    except SpacingHold as exc:
        reason = f"Posting limit: {exc}. Posts automatically when the window opens."
        sf.reel_update(cid, Status__c="Rendered", Approval_Status__c="Pending", Hold_Reason__c=reason)
        sf.job_update(job, Status__c="Succeeded", Stage__c="Held: posting limit", Completed_At__c=now_iso())
        log(reason)
        return 0
    main_url = rows[0].get("Video_URL__c") or ""
    if on["instagram"]:
        sf.job_update(job, Stage__c="Publishing to Instagram")
        try:
            trending = (json.loads(rows[0].get("Render_Report__c") or "{}") or {}).get("trending_audio")
        except ValueError:
            trending = None
        media_id, permalink, audio_used = publish_to_instagram(
            video, rows[0]["Caption__c"] or "", 900, rows[0].get("Video_URL__c"), cover_url=rows[0].get("Cover_URL__c"),
            audio=trending, audio_video_url=(trending or {}).get("video_url"))
        sf.record_post(cid, media_id, permalink)
        sf.reel_update(cid, Status__c="Published", Error_Message__c=None,
                       **({"Music_Choice__c": f"Instagram trending audio: {trending.get('title')} - {trending.get('artist')} "
                                              f"[{trending['audio_id']}]"[:255]} if audio_used else {}))
        try:
            from pipeline.growth import first_comment

            post_first_comment(media_id, first_comment(json.loads(rows[0].get("Script_JSON__c") or "{}"), rows[0].get("Format__c") or ""))
        except ValueError:
            pass
        from pipeline.growth import post_story_teaser

        post_story_teaser(main_url.replace(f"{cid}.mp4", f"{cid}-story.mp4") if main_url.endswith(f"{cid}.mp4") else None)
    else:
        log("Instagram posting is off (owner's switch on the HQ page): skipped")
        sf.reel_update(cid, Status__c="Published", Error_Message__c="Not posted to Instagram: the owner's switch was off.")
    if on["facebook"]:
        from integrations.facebook import cross_post_reel

        cross_post_reel(main_url, rows[0]["Caption__c"] or "")  # off unless FB_PAGE_ID is configured
    else:
        log("Facebook posting is off (owner's switch on the HQ page): skipped")
    video_id = None
    if on["youtube"]:
        from integrations.youtube import upload_short

        try:  # a letter carries its writer's own YouTube title; otherwise the Showrunner's, if it wrote one
            own_youtube = (json.loads(rows[0].get("Script_JSON__c") or "{}") or {}).get("youtube")
        except ValueError:
            own_youtube = None
        video_id = upload_short(video, rows[0]["Caption__c"] or "",
                                youtube=own_youtube or showrunner_directive(sf, cid).get("youtube"),  # off unless YT_REFRESH_TOKEN is configured
                                credit=stored_voice_credit(rows[0]))
        sf.record_youtube(cid, video_id)
    else:
        log("YouTube posting is off (owner's switch on the HQ page): skipped")
    cover = rows[0].get("Cover_URL__c")
    if video_id and cover:
        from integrations.youtube import set_thumbnail_from_url

        from pipeline.youtube_covers import mark as mark_cover

        log(f"YouTube cover {mark_cover(sf, cid, set_thumbnail_from_url(video_id, cover))}")
    sf.job_update(job, Status__c="Succeeded", Stage__c="Published", Completed_At__c=now_iso())
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run a Reel job")
    parser.add_argument("command", choices=["generate", "publish"])
    parser.add_argument("--content-id", required=True)
    parser.add_argument("--job-id", required=True)
    parser.add_argument("--format", default="Fact")
    parser.add_argument("--anime", default="")
    parser.add_argument("--topic", default="")
    parser.add_argument("--slot", default="")
    parser.add_argument("--auto-approve", default="true")
    parser.add_argument("--dry-run", default="true")
    args = parser.parse_args(argv)

    sf = salesforce()
    try:
        return generate(args, sf) if args.command == "generate" else publish(args, sf)
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"[:4000]
        log("FAILED " + message)
        traceback.print_exc()
        try:
            sf.job_update(args.job_id, Status__c="Failed", Error_Message__c=message, Completed_At__c=now_iso())
            sf.reel_update(args.content_id, Status__c="Failed", Error_Message__c=message)
        except Exception as cb_exc:  # never hide the original failure
            log(f"warning: failure callback also failed ({cb_exc})")
            return 1
        if type(exc).__name__ in QUALITY_STOPS:
            # the critic would not confirm the facts of any draft: the Reel is marked Failed above and the bank makes
            # another. That is the quality check working, not a broken run, so the GitHub run stays green (13 Dec).
            log("quality stop, not a breakage: the Reel is marked Failed and the bank makes another")
            return 0
        return 1


QUALITY_STOPS = ("LetterReviewError",)


if __name__ == "__main__":
    sys.exit(main())
