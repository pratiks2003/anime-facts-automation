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
from typing import Dict, List, Optional, Set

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


class BankDuplicate(RuntimeError):
    """The pipeline's own topic pick landed on an anime already in the bank."""


def soql_str(value: str) -> str:
    return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"


def learning_inputs(sf, format_name: str) -> tuple:
    """(analyst hook lessons, best backlog idea for this format) from Salesforce."""
    if isinstance(sf, NullSalesforce):
        return [], None
    lessons: List[str] = []
    idea = None
    try:
        rows = sf.query("SELECT Hook_Lessons__c FROM Performance_Review__c ORDER BY CreatedDate DESC LIMIT 1")
        if rows and rows[0].get("Hook_Lessons__c"):
            lessons = [l.strip() for l in rows[0]["Hook_Lessons__c"].splitlines() if l.strip()][:5]
        agent = sf.query("SELECT Lesson__c FROM Agent_Lesson__c WHERE Active__c = true AND Library__c = null AND Area__c IN "
                         "('planning', 'writing', 'visuals') ORDER BY CreatedDate DESC LIMIT 8") or []
        lessons = [r["Lesson__c"] for r in agent if r.get("Lesson__c")] + lessons
        ideas = sf.query("SELECT Id, Name, Anime__c FROM Topic_Idea__c WHERE Status__c = 'New' AND "
                         f"(Format__c = {soql_str(format_name)} OR Format__c = null) ORDER BY Votes__c DESC NULLS LAST, CreatedDate ASC LIMIT 1")
        idea = ideas[0] if ideas else None
    except Exception as exc:
        log(f"warning: could not read learning inputs ({exc})")
    return lessons, idea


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


def covered_ledger(path: Path = COVERED_FILE) -> List[dict]:
    """Every Reel we ever published, from the repo: {id, date, show, topic, facts}."""
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows


class RepeatTopic(RuntimeError):
    """The script stands on the same facts as a Reel we posted recently: a repeat under a new title. Raised before
    any picture is drawn (9 Dec: Yami's origin went out a third time in two weeks on BC-012/016/018)."""


class ProcessTalk(RuntimeError):
    """The script tells the viewer about our own workshop - fact ids, the fact pack, what is or is not verified -
    instead of a story. Raised before any picture is drawn (10 Dec: "We checked the fact pack. This Usopp scene isn't
    verified here. OP-038 confirms... Send the exact episode and timestamp.")."""


LIBRARY_ID = re.compile(r"\b[A-Z]{2,5}-\d{3}\b")  # OP-038, NEWS-006; never EVA-01 or Unit-01
PROCESS_PHRASES = re.compile(r"\b(fact[- ]?pack|source[- ]?pack|fact[- ]?ids?|knowledge[_ ]ids?|our (?:facts|sources)"
                             r"|(?:isn'?t|is not|not|un)[- ]?verified|we(?:'ll| will) verify|we checked the)\b", re.I)


def process_talk(script: dict) -> List[str]:
    """What the viewer would hear or read about our process: title, caption and every narration line."""
    cited = set(script_fact_ids(script))
    places = [("title", script.get("title")), ("caption", script.get("caption"))]
    places += [(f"scene {i + 1}", sc.get("narration")) for i, sc in enumerate(script.get("scenes") or [])]
    found: List[str] = []
    for where, text in places:
        text = str(text or "")
        hits = [m.group(0) for m in PROCESS_PHRASES.finditer(text)]
        hits += [m.group(0) for m in LIBRARY_ID.finditer(text)] + [k for k in cited if k and k in text]
        if hits:
            found.append(f"{where}: {', '.join(dict.fromkeys(hits))}")
    return found


def spoiler_label(script: dict, format_name: str, facts: List[dict]) -> Optional[str]:
    """Episode Reels say so before anything is given away: a small tag on the first scene and the caption's first line.
    Fans who have not watched yet scroll on; fans who have stay (owner, 11 Dec: spoiler warning on screen + caption)."""
    from pipeline.planner import SPOILER_FORMATS, _episode_no

    from pipeline.writer import FORMAT_GUIDE

    invented = format_name not in FORMAT_GUIDE  # a format the team made up for this episode's material
    if (format_name not in SPOILER_FORMATS and not invented) or not script.get("scenes"):
        return None
    eps = sorted({_episode_no(f) for f in facts if {"episode", "adaptation"} & set(f.get("tags") or [])} - {0})
    if not eps:
        return None
    label = f"EP {eps[-1]} SPOILERS" if format_name != "Week In Anime" else "THIS WEEK'S SPOILERS"
    first = script["scenes"][0].setdefault("fx", [])
    if not any(isinstance(f, dict) and f.get("fx") == "label" for f in first):
        first.append({"fx": "label", "text": label})
    caption = str(script.get("caption") or "")
    if "spoiler" not in caption[:80].lower():
        show = script.get("anime") or ""
        head = (f"⚠️ Spoilers: {show} Episode {eps[-1]}" if format_name != "Week In Anime"
                else "⚠️ Spoilers for this week's episodes")
        script["caption"] = f"{head}\n{caption}".strip()
    return label


# Capitalised words that are not names: they say nothing about which story a topic is.
NOT_NAMES = {"the", "this", "that", "these", "those", "why", "how", "what", "when", "who", "where", "his", "her", "their",
             "one", "two", "three", "four", "five", "first", "last", "final", "episode", "season", "chapter", "part",
             "arc", "anime", "manga", "fact", "facts", "secret", "secrets", "and", "but", "for", "with", "after", "before",
             "she", "he", "they", "it", "its", "was", "is", "are", "real", "true", "hidden", "behind", "scenes", "official"}


def story_changed(script: dict, directive: dict) -> bool:
    """True when the writer told a different story from the one planned: none of the names in the plan's topic or
    spoken hook appears in the title or narration. The writer does this, rightly, when no verified fact carries the
    planned story (10 Dec: planned Sakura vs Sasori, written as Naruto and the Nine-Tails). The plan's brief, hook
    picture and hook text then describe a Reel that does not exist."""
    hooks = directive.get("hooks") if isinstance(directive.get("hooks"), dict) else {}
    asked = " ".join(str(x or "") for x in (directive.get("topic"), hooks.get("spoken")))
    show = {w.lower() for w in re.findall(r"[A-Za-z]+", str(script.get("anime") or ""))}
    names = {w for w in re.findall(r"\b[A-Z][a-zA-Z]{2,}", asked) if w.lower() not in NOT_NAMES | show}
    if not names:
        return False
    told = " ".join([str(script.get("title") or "")] + [str(sc.get("narration") or "") for sc in script.get("scenes") or []])
    return not any(re.search(r"\b" + re.escape(n), told, re.I) for n in names)


# News facts are numbered NEWS-001, NEWS-002... afresh on every fetch, for every show: the same id means a different
# fact each time. On 10 Dec they made an Apothecary Diaries script a "repeat" of a One Piece Reel and blocked ten builds
# in a row. Only stable library ids (OP-012, BC-016...) say two Reels told the same thing.
UNSTABLE_FACT_PREFIXES = ("NEWS-",)


def stable_facts(ids) -> Set[str]:
    return {str(k).strip() for k in ids or [] if str(k).strip() and not str(k).strip().upper().startswith(UNSTABLE_FACT_PREFIXES)}


def same_series(a: str, b: str) -> bool:
    a, b = (a or "").strip().lower(), (b or "").strip().lower()
    return not a or not b or a == b or a.startswith(b) or b.startswith(a)


def covered_before(sf, cid: str, knowledge_ids, days: int = REPEAT_DAYS, ledger_path: Path = COVERED_FILE,
                   show: str = "") -> Optional[dict]:
    """The posted Reel of the same show this script would repeat (two or more of the same stable facts) within `days`.

    Reads Salesforce (live, newest) and the repo ledger (every Reel ever published, long after the org let it go)."""
    ids = stable_facts(knowledge_ids)
    if len(ids) < 2:
        return None
    candidates: List[dict] = []
    if not isinstance(sf, NullSalesforce):
        try:
            for r in sf.query("SELECT External_Id__c, Topic__c, Knowledge_Ids__c, Anime__r.Name, CreatedDate FROM Anime_Content__c "
                              f"WHERE Status__c = 'Published' AND CreatedDate = LAST_N_DAYS:{int(days)} "
                              f"AND External_Id__c != {soql_str(cid)} AND Knowledge_Ids__c != null "
                              "ORDER BY CreatedDate DESC LIMIT 500") or []:
                candidates.append({"id": r.get("External_Id__c"), "topic": r.get("Topic__c"),
                                   "show": (r.get("Anime__r") or {}).get("Name") or "",
                                   "date": str(r.get("CreatedDate") or "")[:10], "facts": r.get("Knowledge_Ids__c") or ""})
        except Exception as exc:
            log(f"warning: repeat check could not read Salesforce ({exc}); using the repo ledger")
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
    seen = {c["id"] for c in candidates}
    for r in reversed(covered_ledger(ledger_path)):
        if r.get("id") not in seen and r.get("id") != cid and str(r.get("date") or "") >= since:
            candidates.append(r)
    for r in candidates:
        if not same_series(show, r.get("show") or ""):
            continue
        facts = r.get("facts") or ""
        shared = ids & stable_facts(facts.split(",") if isinstance(facts, str) else facts)
        if len(shared) >= 2:
            return {"id": r.get("id"), "topic": r.get("topic"), "date": r.get("date"), "shared": sorted(shared)}
    return None


def script_fact_ids(script: dict) -> List[str]:
    out: List[str] = []
    for sc in script.get("scenes") or []:
        for k in sc.get("knowledge_ids") or []:
            if k not in out:
                out.append(k)
    return out


class FactCheckRefused(RuntimeError):
    """The fact checker will not clear this script, so there is nothing worth rendering.

    Raised before any video is made. The slot is then rescued onto another topic within a minute, instead of spending
    three renders and 50 minutes arriving at the same refusal.
    """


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


def voice_only_cut(manifest: dict) -> Optional[Path]:
    """The same video with voice + SFX only (no library music), for a licensed Instagram track on top."""
    from video.render import mix_audio, run

    out = Path(manifest["video"]).parent
    voice, sfx = out / "voice.wav", out / "sfx.wav"
    if not voice.exists() or not sfx.exists():
        return None
    duration = float((manifest.get("validation") or {}).get("summary", {}).get("duration") or 0)
    try:
        mix_audio(voice, sfx, None, duration, out / "mix_voice.wav")
        dst = out / "video_voice.mp4"
        run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(manifest["video"]), "-i", str(out / "mix_voice.wav"),
             "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", str(dst)])
        return dst
    except Exception as exc:
        log(f"voice-only cut failed ({exc}); this Reel keeps library music")
        return None


UNCHECKED = "quality checker (Gemini) unavailable: held for review instead of posting unchecked"
# A Reel held ONLY because the checker was down is sent back by Salesforce (ReelRecheck, on the bank heartbeat) with
# directive mode "recheck": same script and shots, rendered again so the checker can look. Never posted unchecked.
RECHECK = "recheck"


def checker_available() -> bool:
    """One tiny Gemini request. True when there is no key (then nothing is held as unchecked anyway)."""
    from video.visual_qa import Gemini

    gemini = Gemini.from_env()
    return gemini is None or gemini.ping()


def checker_still_down(sf, cid: str, job: str, directive: dict) -> int:
    """The checker is still unavailable: put the Reel back exactly as it was (held, same video) without rendering, so a
    re-check costs one request instead of a whole render. Salesforce tries again later."""
    hold = str(directive.get("held_reason") or ("QA issues: " + UNCHECKED))[:1000]
    sf.reel_update(cid, Status__c="Rendered", Approval_Status__c="Pending", Hold_Reason__c=hold)
    sf.job_update(job, Status__c="Succeeded", Stage__c="Checker still unavailable: Salesforce will try again later",
                  Completed_At__c=now_iso())
    log("re-check: the quality checker is still unavailable; the Reel stays held as it was (no render)")
    return 0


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


def repair_after_qa(sf, cid: str, format_name: str, plan, script: dict, manifest: dict, issues: List[str]):
    """QA found problems: hand them to the team. Returns (fixed script, new quality) or None if nothing to do.

    - official images missing -> those scenes switch to AI art (no LLM needed)
    - length / fact problems  -> Creative Director + Fact Checker revise the script (/insta/studio/revise)
    """
    from pipeline.writer import check_script, normalise

    fixed = json.loads(json.dumps(script))
    changed = False
    images = manifest.get("images") or []
    for scene, img in zip(fixed["scenes"], images):
        if scene.get("image_source") == "official" and not img:
            scene["image_source"] = "ai"
            changed = True
    script_issues = [i for i in issues if "official images" not in i and not i.startswith("visual QA")
                     and i != UNCHECKED]  # pictures are fixed by re-picking, never by rewriting the narration
    new_quality = None
    if script_issues and not isinstance(sf, NullSalesforce):
        facts = [{k: f.get(k) for k in ("id", "anime", "title", "content", "characters", "spoiler_level")} for f in plan.facts]
        try:
            result = sf.apex_post("insta/studio/revise", {"content_id": cid, "format": format_name, "anime": plan.anime,
                                                          "facts": facts, "script": fixed, "issues": script_issues})
        except Exception as exc:
            log(f"revise unavailable ({exc})")
            result = None
        if isinstance(result, dict) and isinstance(result.get("script"), dict):
            candidate = normalise(result["script"], cid, plan.anime, format_name)
            for key in ("voice", "speed", "mood", "music_keywords", "music_energy"):
                if key in fixed and key not in candidate:
                    candidate[key] = fixed[key]
            if not check_script(candidate, {f["id"] for f in plan.facts}):
                fixed, changed, new_quality = candidate, True, result
                log(f"team revised the script: score {result.get('quality', {}).get('overall')}, facts pass={result.get('fact_check', {}).get('pass')}")
    return (fixed, new_quality) if changed else None


SCRIPT_BAR = 8.0
DIRECTOR_NOTES_CHARS = 2400  # all of the Director's notes reach the rewrite
FACT_TRIES = 3  # a revision costs seconds; a render costs about 15 minutes, so keep trying on the words


def say_key(sentence: str) -> str:
    """What a viewer actually hears, for comparison: words only, lowercase, no punctuation."""
    return " ".join(re.findall(r"[a-z0-9]+", sentence.lower()))


def drop_repeated_sentences(script: dict) -> List[str]:
    """Remove a sentence the Reel already said. Returns what was dropped.

    Nothing checked this anywhere, and it needs no model - two sentences either read the same or they do
    not. On 9 Dec the Hancock Reel said, in one breath: "Her Love-Love Fruit lets her turn anyone charmed
    by her into stone. Her Love-Love Fruit lets her turn those charmed by her into stone." Making a minor
    fact-check note non-blocking was right, but it also retired the full rewrite that used to sweep this
    kind of thing up, and the Director scored the script above the bar with the repeat still in it.

    Only whole sentences, only exact word-for-word repeats, and never the last one a scene has left.
    """
    from video.tts import split_sentences

    said: List[tuple] = []
    dropped: List[str] = []
    for scene in script.get("scenes") or []:
        sentences = split_sentences(str(scene.get("narration") or ""))
        kept = []
        for sentence in sentences:
            words = say_key(sentence).split()
            if len(words) >= MIN_WORDS and any(same_line(words, sentence, *earlier) for earlier in said):
                dropped.append(sentence)
                continue
            if words:
                said.append((words, sentence))
            kept.append(sentence)
        if kept and len(kept) != len(sentences):
            scene["narration"] = " ".join(kept)
    return dropped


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


def is_question(sentence: str) -> bool:
    return bool(WH_QUESTION.match(sentence) or AUX_QUESTION.match(sentence))


CONTRACTIONS = [  # (said, written): only forms that are never wrong mid-sentence
    (r"\bdo not\b", "don't"), (r"\bdoes not\b", "doesn't"), (r"\bdid not\b", "didn't"), (r"\bis not\b", "isn't"),
    (r"\bare not\b", "aren't"), (r"\bwas not\b", "wasn't"), (r"\bwere not\b", "weren't"), (r"\bcannot\b", "can't"),
    (r"\bcould not\b", "couldn't"), (r"\bwould not\b", "wouldn't"), (r"\bshould not\b", "shouldn't"),
    (r"\bwill not\b", "won't"), (r"\bhas not\b", "hasn't"), (r"\bhave not\b", "haven't"),
    (r"\b(that|it|there|here|what|who) is (?=[a-z])", r"\1's "),
]


SIGN_OFF = re.compile(r"^\s*(thanks|thank you)\s+(for\s+)?(reading|watching|listening)\b.*$|"
                      r"^\s*(that's all|that is all|see you next time|stay tuned|in this video)\b.*$", re.IGNORECASE)


def drop_sign_offs(script: dict) -> List[str]:
    """Caption sentences a fan would never post. The caption writer is told so, yet the 10 Dec Shikamaru Reel still
    ended 'Thanks for reading. Was that promotion fair?'. Removes the sentence, keeps the rest of the line."""
    dropped: List[str] = []
    lines = []
    for line in str(script.get("caption") or "").split("\n"):
        parts = re.split(r"(?<=[.!?])\s+", line)
        kept = [p for p in parts if not SIGN_OFF.match(p)]
        dropped += [p for p in parts if SIGN_OFF.match(p)]
        if kept or not line.strip():
            lines.append(" ".join(kept))
    if dropped:
        script["caption"] = "\n".join(lines).strip()
    return dropped


def speakable(script: dict) -> List[str]:
    """Punctuation the narrator can act on, and contractions people actually say. Returns what changed.

    The voice reads the narration exactly as written: a question that ends in a full stop is read flat as a
    statement, and "Rukia does not rush" sounds like a robot. Both were in every Reel of 9-10 Dec ("Which Black
    Bull do you think Yami understood most."). Captions show the narration too, so they get the same fix.
    Emphasis does not need a 'not': "does not" -> "doesn't" never changes a fact.
    """
    from video.tts import split_sentences

    changes: List[str] = []
    for scene in script.get("scenes") or []:
        before = str(scene.get("narration") or "")
        out = []
        for sentence in split_sentences(before):
            fixed = sentence
            for pattern, written in CONTRACTIONS:
                fixed = re.sub(pattern, lambda m, w=written: m.expand(w) if m.group(0)[:1].islower()
                               else m.expand(w)[:1].upper() + m.expand(w)[1:], fixed, flags=re.IGNORECASE)
            if fixed.endswith(".") and not fixed.endswith("..") and is_question(fixed):
                fixed = fixed[:-1] + "?"
            out.append(fixed)
        after = " ".join(out)
        if after != before:
            scene["narration"] = after
            changes.append(after)
    return changes


MIN_WORDS = 4  # "Portgas D." is a fragment our sentence splitter made, not a line anyone said twice


def same_line(a: List[str], a_text: str, b: List[str], b_text: str) -> bool:
    """Would a viewer hear these as the same sentence?

    Word-for-word repeats count. A single swapped word counts only when the swapped words are both
    lowercase in the original: "...lets her turn ANYONE charmed by her into stone" against the same line
    with "THOSE" is one line said twice, but "Portgas D. ACE died at Marineford" against the same line with
    "SABO" is two different facts and the swapped word is the entire point. Dropping a repeat is a tidy-up;
    dropping a fact is a lie, so anything carrying a name or a number is left alone.
    """
    if a == b:
        return True
    if len(a) != len(b):
        return False
    swaps = [(x, y) for x, y in zip(a, b) if x != y]
    if len(swaps) != 1:
        return False
    x, y = swaps[0]
    if x.isdigit() or y.isdigit():
        return False
    # Capitalised in the original means a name, a place or a title. Sentence-initial counts too: our splitter
    # breaks "Portgas D. Ace died..." at the abbreviation, so a name can end up first in its own fragment, and
    # being too careful here only keeps a line we could have tidied.
    return not (is_name(x, a_text) or is_name(y, b_text))


def is_name(word: str, text: str) -> bool:
    """Does this word appear capitalised in the sentence as written?"""
    return bool(re.search(rf"\b{re.escape(word.capitalize())}\b", text))


def facts_pass(result) -> bool:
    """Whether the fact checker found anything that makes this script WRONG.

    Not "whether it found anything". The checker grades its own findings: "major" is a wrong or invented
    name, number, date, event or cause; "minor" is wording drift, and it hands back a corrected sentence
    that ScriptStudio.applyMinorFixes drops straight in. Refusing a Reel over a minor was throwing away a
    quarter of an hour of render to avoid a sentence we had already fixed - and it never converged,
    because a checker asked to be precise finds a fresh nit in each corrected sentence. On 9 Dec it cost
    10 of 24 runs, on objections like "'her own family' broadens the claim beyond siblings" and "the cited
    material only supports that this is the provided fact", which no rewrite can ever satisfy.

    A missing fact_check means nobody checked: treat as clear, as before.
    """
    check = (result or {}).get("fact_check") or {}
    if not check:
        return True
    issues = check.get("issues") or []
    if major_fact_problems(issues):
        return False
    if any(isinstance(i, dict) and i.get("severity") for i in issues):
        return True  # it graded its findings and none is major: the corrected sentences are already in
    return bool(check.get("pass", True))  # ungraded, or no findings at all: its own verdict stands


def major_fact_problems(issues) -> List[dict]:
    """The findings that mean the script says something untrue. Anything ungraded counts as major."""
    out = []
    for i in issues:
        if not isinstance(i, dict):
            continue
        severity = str(i.get("severity") or "").strip().lower()
        if severity and severity != "minor":
            out.append(i)
    return out


def fact_problems(result) -> str:
    issues = ((result or {}).get("fact_check") or {}).get("issues") or []
    issues = major_fact_problems(issues) or issues
    return "; ".join(str(i.get("problem", i)) if isinstance(i, dict) else str(i) for i in issues)[:400]


def fact_feedback(result: dict, script: dict, facts: List[dict]) -> List[dict]:
    """Keep each blocker attached to the exact sentence and evidence its scene cited."""
    issues = ((result or {}).get("fact_check") or {}).get("issues") or []
    issues = major_fact_problems(issues) or issues
    scenes = script.get("scenes") or []
    by_id = {str(f.get("id")): f for f in facts if f.get("id")}
    feedback = []
    for issue in issues:
        if not isinstance(issue, dict):
            feedback.append({"problem": str(issue)})
            continue
        scene_number = issue.get("scene")
        try:
            scene_index = int(scene_number) - 1
        except (TypeError, ValueError):
            scene_index = -1
        scene = scenes[scene_index] if 0 <= scene_index < len(scenes) else None
        if scene is None and issue.get("sentence"):
            scene = next((s for s in scenes if issue["sentence"] in str(s.get("narration") or "")), None)
        ids = scene.get("knowledge_ids") or [] if scene else []
        cited_facts = []
        for fact_id in ids:
            fact = by_id.get(str(fact_id))
            if fact:
                cited_facts.append({k: fact[k] for k in ("id", "title", "content", "source_url") if fact.get(k)})
        feedback.append({
            "scene": scene_number,
            "sentence": issue.get("sentence"),
            "problem": issue.get("problem"),
            "severity": issue.get("severity"),
            "fix": issue.get("fix"),
            "fact_id": issue.get("fact_id"),
            "evidence": issue.get("evidence"),
            "cited_facts": cited_facts,
        })
    return feedback


def record_fact_refusal(sf, cid: str, script: dict, quality: dict, plan) -> None:
    """Replace stale report/script fields with the exact script and evidence that failed this run."""
    feedback = fact_feedback(quality, script, plan.facts)
    problem = fact_problems(quality)
    report = {
        "run_status": "fact_check_refused",
        "stage": "pre-render",
        "script_title": script.get("title"),
        "fact_check": quality.get("fact_check"),
        "fact_feedback": feedback,
        "director": {"score": (quality.get("quality") or {}).get("overall"),
                     "notes": (quality.get("quality") or {}).get("notes")},
        "rewrite_attempts": FACT_TRIES,
        "qa_issues": [f"fact check refused before render: {problem}"],
    }
    sf.reel_update(
        cid,
        Name=str(script.get("title") or cid)[:80],
        Topic__c=str(script.get("title") or "")[:255],
        Hook__c=str(((script.get("scenes") or [{}])[0]).get("narration") or "")[:250],
        Script_JSON__c=json.dumps(script, ensure_ascii=False)[:131000],
        Render_Report__c=json.dumps(report, ensure_ascii=False)[:131000],
        QA_Issues__c=report["qa_issues"][0][:2000],
    )


def script_gate(sf, cid: str, format_name: str, plan, script: dict, result: dict):
    """Fix a weak script BEFORE rendering instead of rendering a Reel we already know is wrong.

    A fact problem gets up to FACT_TRIES revisions, because rewriting a sentence is seconds and rendering is a quarter of
    an hour. On 8 Dec the Midday slot was lost doing the opposite: one revision, then three full renders of a script the
    fact checker had already flagged, 50 minutes to arrive at "skipped".
    Returns (script, quality) when a revision is better, else None (the best version is kept).
    """
    # Owner, 9 Dec: before anything is drawn or rendered, the script must already be the one we would post - facts
    # clear AND the Director's score at the same bar the quality gate holds a finished Reel to. A revision that does
    # not help is simply tried again from the best version so far; a rewrite costs seconds, a held render 15 minutes.
    current, changed = (script, result), False
    for _ in range(FACT_TRIES):
        if script_ready(current[1]):
            break
        nxt = _revise_once(sf, cid, format_name, plan, current[0], current[1])
        if nxt is not None:
            current, changed = nxt, True
    if not script_ready(current[1]):
        log(f"script gate: still short after {FACT_TRIES} revisions (score {script_score(current[1])}, "
            f"facts pass={facts_pass(current[1])})")
    return current if changed else None


def script_score(result: dict) -> Optional[float]:
    try:
        score = (result.get("quality") or {}).get("overall")
        return float(score) if score is not None else None
    except (TypeError, ValueError):
        return None


def script_ready(result: dict) -> bool:
    """Facts clear and the Director at or above the bar (an unscored script counts as ready: nobody judged it)."""
    score = script_score(result)
    return facts_pass(result) and (score is None or score >= SCRIPT_BAR)


def _revise_once(sf, cid: str, format_name: str, plan, script: dict, result: dict):
    from pipeline.writer import check_script, normalise

    score = (result.get("quality") or {}).get("overall")
    facts_ok = facts_pass(result)
    try:
        score = float(score) if score is not None else None
    except (TypeError, ValueError):
        score = None
    if facts_ok and (score is None or score >= SCRIPT_BAR):
        return None
    issues = []
    if not facts_ok:
        issues.append({
            "kind": "fact_check",
            "instruction": "Review each finding against the exact cited fact and source below. Fix only unsupported wording; "
                           "preserve a sentence when the cited evidence supports it. If the requested claim is unsupported, "
                           "replace it with what the evidence does support.",
            "findings": fact_feedback(result, script, plan.facts),
        })
    if score is not None and score < SCRIPT_BAR:
        # every note, not the first 400 characters: on 10 Dec the cut-off dropped "the hook gives away the loss and the
        # promotion in one breath", so three rewrites never fixed the hook (Shikamaru Reel, Q-20261210-152505)
        notes = [str(n) for n in ((result.get("quality") or {}).get("notes") or [])]
        issues.append(f"director score {score}/10 is below {SCRIPT_BAR}. Fix every note: "
                      + " ".join(f"({k}) {n}" for k, n in enumerate(notes, 1))[:DIRECTOR_NOTES_CHARS])
    log("script gate (before render): " + json.dumps(issues, ensure_ascii=False)[:300])
    facts = [{k: f.get(k) for k in ("id", "anime", "title", "content", "source_url", "characters", "spoiler_level")}
             for f in plan.facts]
    try:
        revised = sf.apex_post("insta/studio/revise", {"content_id": cid, "format": format_name, "anime": plan.anime,
                                                       "facts": facts, "script": script, "issues": issues})
    except Exception as exc:
        log(f"script gate: revise unavailable ({exc}); keeping the current script")
        return None
    if not isinstance(revised, dict) or not isinstance(revised.get("script"), dict):
        return None
    candidate = normalise(revised["script"], cid, plan.anime, format_name)
    for key in ("voice", "speed", "mood", "music_keywords", "music_energy", "style"):
        if key in script and key not in candidate:
            candidate[key] = script[key]
    if check_script(candidate, {f["id"] for f in plan.facts}):
        return None
    new_score = (revised.get("quality") or {}).get("overall")
    new_facts_ok = facts_pass(revised)
    try:
        new_score = float(new_score) if new_score is not None else None
    except (TypeError, ValueError):
        new_score = None
    improved = (new_facts_ok and not facts_ok) or (new_facts_ok and (new_score or 0) > (score or 0))
    # a script with a fact problem is not postable at any score, so a revision that still fails the facts is still the
    # better thing to keep working on - the caller decides whether to try again
    keep = improved or (not facts_ok and not new_facts_ok)
    log(f"script gate: revision scored {new_score}, facts pass={new_facts_ok} -> {'using it' if improved else ('still flagged' if keep else 'keeping the original')}")
    return (candidate, revised) if keep else None


def previous_script(sf, cid: str, keep_shots: bool = False) -> Optional[dict]:
    """The script this Reel was last rendered with (for a reshoot, or unchanged for a re-check)."""
    try:
        rows = sf.query(f"SELECT Script_JSON__c FROM Anime_Content__c WHERE External_Id__c = {soql_str(cid)} LIMIT 1") or []
        script = json.loads(rows[0]["Script_JSON__c"]) if rows and rows[0].get("Script_JSON__c") else None
    except Exception:
        return None
    if not isinstance(script, dict) or not script.get("scenes"):
        return None
    if keep_shots:
        return script
    for scene in script["scenes"]:  # the old shot choices are exactly what the Editor wants replaced
        scene.pop("shots", None)
    script.pop("picture_hashes", None)
    return script


def playbook_value(sf, key: str):
    """A playbook value (JSON) the Strategist tunes; None when unset or unreachable."""
    if isinstance(sf, NullSalesforce):
        return None
    try:
        rows = sf.query(f"SELECT Value__c FROM Agent_Playbook__c WHERE Key__c = {soql_str(key)} LIMIT 1") or []
        return json.loads(rows[0]["Value__c"]) if rows and rows[0].get("Value__c") else None
    except Exception:
        return None


def active_tests(sf) -> List[str]:
    """The Strategist's running experiments (playbook active_tests, max 2); default: hashtags + voice."""
    value = playbook_value(sf, "active_tests")
    return [str(v) for v in value][:2] if isinstance(value, list) else ["hashtags", "voice"]


def declared_experiment(sf, name: str) -> Optional[dict]:
    """The team's own declared test by feature name (playbook experiments), or None when they are not running it."""
    value = playbook_value(sf, "experiments")
    if not isinstance(value, list):
        return None
    for item in value:
        if isinstance(item, dict) and str(item.get("name") or "").strip().lower() == name:
            return item
    return None


def cover_style_for(sf, cid: str, directive: dict) -> str:
    """Which cover layout this Reel gets.

    The Planner's own choice wins. Otherwise: only while the team has declared a "cover" experiment do we vary it -
    then the arm is picked deterministically from the Reel id, so the arms fill evenly without anyone having to
    remember whose turn it is. No declared test means our usual look, unchanged.
    """
    from video.cover import COVER_STYLES, normalise_style

    asked = str(directive.get("cover_style") or "").strip().lower()
    if asked in COVER_STYLES:
        return asked
    test = declared_experiment(sf, "cover")
    if not test:
        return COVER_STYLES[0]
    arms = [normalise_style(a) for a in test.get("arms") or []] if isinstance(test.get("arms"), list) else []
    arms = sorted(set(arms)) or list(COVER_STYLES)
    return arms[int(hashlib.sha1(f"cover|{cid}".encode()).hexdigest(), 16) % len(arms)]


def hashtags_on(sf, cid: str, default: float = 0.5) -> bool:
    """Deterministic per Reel: about hashtag_share of posts keep hashtags, the rest go without (a test).
    Only while "hashtags" is an active test; otherwise hashtag_share decides alone (1 = always, 0 = never)."""
    if "hashtags" not in active_tests(sf) and playbook_value(sf, "hashtag_share") is None:
        return True
    try:
        share = float(playbook_value(sf, "hashtag_share") if playbook_value(sf, "hashtag_share") is not None else default)
    except (TypeError, ValueError):
        share = default
    return int(hashlib.sha1(f"tags|{cid}".encode()).hexdigest(), 16) % 100 < round(share * 100)


def strip_hashtags(caption: str) -> str:
    import re

    lines = [re.sub(r"(^|\s)#\w+", "", line).rstrip() for line in caption.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


HOOK_SHOCK = ("secret", "nobody", "never", "hidden", "truth", "real reason", "missed", "didn't know", "shocking",
              "actually", "lied", "dark")


def hook_type(script: dict) -> str:
    """question | number | shock | you | statement - from the first spoken sentence."""
    import re

    first = re.split(r"(?<=[.!?])\s", str(((script.get("scenes") or [{}])[0]).get("narration") or "").strip())[0].lower()
    return phrase_type(first)


def phrase_type(text: str) -> str:
    """question | number | shock | you | statement - the shape of a line, used for hooks and YouTube titles."""
    import re

    first = str(text or "").strip().lower()
    if not first:
        return ""
    if "?" in first:
        return "question"
    if re.search(r"\b\d+\b|\b(two|three|four|five|seven|ten)\b", first):
        return "number"
    if any(w in first for w in HOOK_SHOCK):
        return "shock"
    if re.search(r"\byou(r)?\b", first):
        return "you"
    return "statement"


def reel_features(script: dict, directive: dict, duration: Optional[float], tags_on: bool, style: dict,
                  cover: str = "", engine: str = "") -> str:
    """Compact "why it won" tags for the scoreboard (Features__c): hook, length, share reason, voice, hashtags."""
    secs = float(duration or 0)
    length = "short" if secs and secs < 30 else ("medium" if secs <= 42 else "long")
    parts = {"hook": hook_type(script), "len": length,
             "share": "yes" if directive.get("share_reason") else "no",
             "voice": str((style or {}).get("voice_gender") or "male"), "tags": "on" if tags_on else "off",
             "hooks3": "yes" if isinstance(directive.get("hooks"), dict) and directive["hooks"] else "no"}
    if cover:  # the cover layout people saw before they tapped (an arm of the "cover" test)
        parts["cover"] = cover
    if engine:  # which text-to-speech engine voiced it (qwen / pocket / chatterbox / kokoro / edge / aura)
        parts["engine"] = engine
    yt_title = ((directive.get("youtube") or {}) if isinstance(directive.get("youtube"), dict) else {}).get("title")
    if yt_title:  # the shape of the title YouTube search and the Shorts shelf show (an arm of the "yttitle" test)
        parts["yttitle"] = phrase_type(yt_title)
    return ";".join(f"{k}={v}" for k, v in parts.items())[:255]


def directive_lessons(directive: dict) -> List[str]:
    """The Planner's direction as must-follow notes for the writers (brief, three hooks, share reason)."""
    out = [f"SHOWRUNNER (must follow): {directive.get('notes')}"]
    hooks = directive.get("hooks") if isinstance(directive.get("hooks"), dict) else {}
    if hooks:
        out.append("THREE HOOKS in the first 2 seconds (must follow): open the narration with this exact spoken line: "
                   f"\"{hooks.get('spoken') or '-'}\"; on-screen text: \"{hooks.get('text') or '-'}\"; first shot: "
                   f"{hooks.get('visual') or '-'}.")
    if directive.get("share_reason"):
        out.append(f"SHARE REASON (must follow): the outro must give viewers this reason to send the Reel to a friend: "
                   f"{directive['share_reason']}")
    if directive.get("fix_notes"):
        out.append(f"EDITOR FIX (must follow): {directive['fix_notes']}")
    return out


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


TOPIC_STOP = {"anime", "about", "their", "there", "which", "could", "would", "every", "after", "before", "season",
              "episode", "chapter", "new", "the", "and", "with", "from", "that", "this", "what", "when", "fans"}


def topic_words(text: str, anime: str = "") -> set:
    import re

    skip = {w for w in re.findall(r"[a-z0-9]+", (anime or "").lower())}
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) > 3 and w not in TOPIC_STOP and w not in skip}


def recent_reels(sf, exclude: str = "", hours: int = 24) -> List[dict]:
    """Reels posted / rendered recently (newest first): anime, format, text for topic matching, age in hours."""
    try:
        rows = sf.query("SELECT External_Id__c, Anime__r.Name, Format__c, Topic__c, Hook__c, Strategy__c, CreatedDate "
                        "FROM Anime_Content__c WHERE Status__c IN ('Published', 'Rendered', 'Approved', 'Publishing') "
                        "AND CreatedDate = LAST_N_DAYS:2 ORDER BY CreatedDate DESC LIMIT 15") or []
    except Exception:
        return []
    now = datetime.now(timezone.utc)
    out = []
    for r in rows:
        if r.get("External_Id__c") == exclude:
            continue
        try:
            age = (now - datetime.fromisoformat(str(r["CreatedDate"]).replace("+0000", "+00:00"))).total_seconds() / 3600
        except (KeyError, ValueError):
            age = 0.0
        out.append({"anime": (r.get("Anime__r") or {}).get("Name") or "", "format": r.get("Format__c") or "", "age_h": age,
                    "text": " ".join(str(r.get(k) or "") for k in ("Topic__c", "Hook__c", "Strategy__c"))})
    return [r for r in out if r["age_h"] <= hours or r is out[0]]


def recent_topics(sf, hours: int = 24) -> List[str]:
    return [r["text"] for r in recent_reels(sf, hours=hours)]


def same_show(a: str, b: str) -> bool:
    wa, wb = topic_words(a), topic_words(b)
    return bool(a and b) and (a.casefold() == b.casefold() or (bool(wa) and wa == wb) or
                              (bool(wa & wb) and min(len(wa), len(wb)) == len(wa & wb)))


def choose_hot_topic(sf, hot: Optional[dict], recent: List[dict], breaking: bool = False,
                     avoid: Optional[List[str]] = None) -> Optional[dict]:
    """Pick a topic when NOBODY DECIDED THIS REEL - no Planner directive and no Strategist answer.

    This is the last thing standing between an unplanned slot and an empty one, so it has to choose something, and
    these are the crude rules it chooses by: skip a topic already covered in the last 24 h, let a booming show
    (heat >= 8) come round again from a new angle but never three times in a day, otherwise prefer a different show.
    They are not channel strategy and nothing else in the pipeline consults them - when an agent has decided, its
    decision stands untouched. Falls through the brief's hot topics, then the cross-checked show ranking.
    """
    last_show = recent[0]["anime"] if recent else ""
    shows_24h = [r["anime"] for r in recent if r["age_h"] <= 24]
    covered = [r["text"] for r in recent if r["age_h"] <= 24]

    def topic_covered(t: dict) -> bool:
        words = topic_words(f"{t.get('topic', '')} {t.get('headline') or ''}", t.get("anime", ""))
        return bool(words) and any(len(words & topic_words(text)) >= min(2, len(words)) for text in covered)

    def ok(t: dict, strict: bool = True) -> bool:
        anime = str(t.get("anime") or "")
        if not anime or topic_covered(t):
            return False
        if any(same_show(anime, s) for s in avoid or []):
            return False  # already in the bank (owner: one Reel per anime)
        if (t.get("heat") or 0) >= 8 and sum(same_show(anime, s) for s in shows_24h) < 2:
            return True  # booming right now: views beat variety (but never a third Reel on one show in 24 h)
        if same_show(anime, last_show) or any(same_show(anime, s) for s in shows_24h):
            return breaking and (t.get("heat") or 0) >= 9 and not strict
        return True

    if hot and ok(hot, strict=False):
        return hot
    candidates: List[dict] = []
    try:
        rows = sf.query("SELECT Brief_JSON__c FROM Trend_Brief__c ORDER BY CreatedDate DESC LIMIT 1") or []
        brief = json.loads(rows[0]["Brief_JSON__c"]) if rows else {}
    except Exception:
        brief = {}
    candidates += sorted([t for t in brief.get("hot_topics") or [] if isinstance(t, dict)], key=lambda t: -(t.get("heat") or 0))
    for r in brief.get("show_ranking") or []:  # cross-checked shows (2+ sources) as topics
        if isinstance(r, dict) and r.get("hot"):
            head = r.get("headline") or {}
            candidates.append({"topic": head.get("title") or f"why fans are talking about {r['anime']}",
                               "anime": r["anime"], "heat": min(10, round(r.get("score", 0))), "headline": head.get("title"),
                               "source_url": head.get("url"), "evidence": "; ".join(r.get("evidence") or [])[:300]})
    for t in candidates:
        if ok(t):
            if hot:
                log(f"hot topic '{hot.get('topic')}' ({hot.get('anime')}) skipped for variety; "
                    f"next: '{t.get('topic')}' ({t.get('anime')}, heat {t.get('heat')})")
            return t
    log("no hot topic passes the variety rules; planning a regular Reel")
    return None


def uncovered_hot_topic(sf, hot: dict, covered: List[str]) -> Optional[dict]:
    """Back-compat wrapper: topic-only check (used by tests)."""
    recent = [{"anime": "", "format": "", "age_h": 1.0, "text": c} for c in covered]
    return choose_hot_topic(sf, hot, recent)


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


def report_feature_requests(sf, cid: str, requests: List[str]) -> None:
    """Editor requests the renderer cannot do yet: logged for the agents and the developers (never blocks the Reel)."""
    log(f"editor feature requests: {requests}")
    try:
        sf.request("POST", "sobjects/Agent_Activity__c", {
            "Agent__c": "Editor", "Action__c": "Feature request", "Reel__c": cid, "Needs_Owner__c": False,
            "Severity__c": "info", "Details__c": ("The agents asked the video editor for things it cannot do yet:\n- "
                                                  + "\n- ".join(requests))[:5000]})
    except Exception as exc:
        log(f"could not log feature requests ({type(exc).__name__})")


def edit_score(manifest: dict) -> Optional[float]:
    """The visual checker's score for the finished edit, for the quality gate to read.

    None when the checker did not run (it must not then look like a zero and hold a Reel
    nobody judged). A checker that ran and said "not up to mark" without a number is
    treated as a fail, because that verdict is the whole point of asking it.
    """
    visual = (manifest.get("visual_qa") or {}) if isinstance(manifest.get("visual_qa"), dict) else {}
    score = visual.get("edit_score")
    if score is None:
        return 0.0 if visual.get("up_to_mark") is False else None
    try:
        return float(score)
    except (TypeError, ValueError):
        return None


def render_report(manifest: dict, quality: dict, qa_issues: List[str], assets: dict = None) -> dict:
    """What happened in this render, for the Showrunner agents (stored on the Reel)."""
    visual = dict(manifest.get("visual_qa") or {})
    visual.pop("renderer", None)
    quality = quality or {}
    return {
        "visual_qa": {k: visual.get(k) for k in ("status", "edit_score", "up_to_mark", "issues", "fixed_issues", "edit_notes",
                                                  "direction_score", "direction_notes",
                                                  "summary", "rounds", "checker")},
        "fact_check": quality.get("fact_check"),
        "director": {"score": (quality.get("quality") or {}).get("overall"), "notes": (quality.get("quality") or {}).get("notes")},
        "qa_issues": qa_issues,
        "duration_seconds": (manifest.get("validation") or {}).get("summary", {}).get("duration"),
        "shots_per_scene": manifest.get("shots"),
        "gemini_calls": manifest.get("gemini_calls"),
        "final_shots": manifest.get("final_shots") or [],
        "frames_drawn": manifest.get("frames_drawn"),
        "could_not_draw": manifest.get("could_not_draw"),
        "pictures_rejected": len(manifest.get("image_rejections") or []),
        "shots_boxed": manifest.get("shots_boxed"),
        "scenes_short_of_pictures": manifest.get("scenes_short_of_pictures"),
        "rejection_examples": (manifest.get("image_rejections") or [])[:5],
        "cover": manifest.get("designed_cover"),
        "video_asset": manifest.get("video"),
        "cover_asset": manifest.get("cover"),
        "manifest_asset": manifest.get("manifest"),
        "final_assets": dict(manifest.get("final_assets") or {}, **({"public": dict(assets)} if assets else {})),
        "effects_used": manifest.get("effects_used"),
        # built scenes: which scenes the Edit Director built (idea, fix rounds), which fell back to the classic edit and why
        "edit_director": {k: (manifest.get("edit_director") or {}).get(k)
                          for k in ("built", "fallback", "note", "skipped", "error", "senpai", "calls")
                          if (manifest.get("edit_director") or {}).get(k) not in (None, [], "")},
        "music": (manifest.get("music") or {}).get("title") if isinstance(manifest.get("music"), dict) else manifest.get("music"),
        "voice_engine": manifest.get("voice_engine"),
        "voice_credit": manifest.get("voice_credit") or "",  # read back at posting time for the YouTube description
    }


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


def music_picker_for(sf, script: dict, duration_hint: float = 40.0):
    """Music Supervisor agent (Salesforce) choosing among licensed candidates."""
    if isinstance(sf, NullSalesforce):
        return None
    state = {}

    def pick(candidates):
        # No music_direction any more: that was a genre per format, written by us, and the supervisor was told to match
        # it before anything else - so a Quiz got "playful suspense" whatever the Quiz was about. What is left is what
        # this Reel's own team decided: the Director's mood, keywords and energy.
        brief = {"music_mood": script.get("mood"), "music_keywords": script.get("music_keywords", ""),
                 "music_energy": script.get("music_energy", ""), "format": script.get("format"), "video_seconds": duration_hint}
        result = sf.apex_post("insta/studio/music", {"brief": brief, "candidates": candidates})
        if not isinstance(result, dict) or "error" in result:
            raise RuntimeError(f"music supervisor unavailable: {result}")
        state["reason"] = result.get("reason")
        return result.get("pick")  # None = nothing fits

    pick.state = state
    return pick


def generate(args, sf) -> int:
    if args.slot == "Carousel":  # the daily image carousel: same team and guardrails, slides instead of a video
        from pipeline.carousel import generate as generate_carousel

        return generate_carousel(args, sf)
    from pipeline.github_release import ReleaseStore
    from pipeline.llm import LLM
    from pipeline.planner import BRIDGE_FORMAT, EPISODE_FORMATS, plan_reel
    from pipeline.writer import write_script
    from video.render import render

    cid, job = args.content_id, args.job_id
    os.environ["REEL_ID"] = job or cid  # this run's file in the permanent picture reject list
    from pipeline.live_log import install

    live = install(sf, job)  # streams the pipeline's key moments to the admin site's Live view

    def stage(name):
        sf.job_update(job, Stage__c=name)
        if live:
            live.add("stage", name)

    sf.job_update(job, Status__c="Running", Started_At__c=now_iso(), Run_URL__c=run_url(),
                  GitHub_Run_Id__c=os.environ.get("GITHUB_RUN_ID"), Stage__c="Planning")
    if live:
        live.add("stage", "Planning", "Reading the Showrunner's plan, trends and verified facts")
    sf.reel_update(cid, Status__c="Generating")

    from pipeline.llm import AgentforceLLM, ChainLLM

    try:
        cloudflare = LLM.from_env()
    except ValueError:
        cloudflare = None
    llm = ChainLLM([None if isinstance(sf, NullSalesforce) else AgentforceLLM(sf), cloudflare])
    recent_ids, recent_anime = recent_usage(sf, exclude=cid)
    anime_hint, topic = args.anime or "", args.topic or ""
    in_bank = bank_shows(sf, exclude=cid) if args.slot == QUEUE_SLOT else []
    if in_bank:
        log(f"already in the bank (one Reel per anime): {', '.join(in_bank)}")

    directive = showrunner_directive(sf, cid)
    if directive.get("mode") == RECHECK and not checker_available():
        return checker_still_down(sf, cid, job, directive)
    if directive:  # a remake ordered by the Showrunner agent: its instructions win over the usual planning
        args.anime = directive.get("show") or args.anime
        args.topic = directive.get("topic") or args.topic
        args.format = directive.get("format") or args.format
        anime_hint, topic = args.anime or "", args.topic or ""
        log(f"Showrunner directive: show={args.anime or '-'} topic={args.topic or '-'} format={args.format} "
            f"notes={str(directive.get('notes'))[:200]}")
    # Creative Strategist: what to make and how it should look (format, angle, length, style)
    decision = {}
    if directive:  # the Planner already decided: no second planner with a random explore/test/invent style roll
        log("Planner directive present: skipping the Creative Strategist")
    elif not isinstance(sf, NullSalesforce):
        try:
            from pipeline.studio import strategy

            decision = strategy(sf, cid, args.format, args.slot, anime_hint, topic)
            log(f"strategist ({decision.get('mode')}): {decision['format']} / style '{decision['style']['name']}' / "
                f"{decision['length_seconds']}s / angle: {decision.get('angle')}")
            if args.anime and (args.format in EPISODE_FORMATS or args.format == BRIDGE_FORMAT) \
                    and decision["format"] != args.format:
                # the caller named the show and an episode format: the Strategist styles it, it does not replace it
                log(f"keeping {args.format} for {args.anime} (named by the caller); the strategist styles it")
            else:
                args.format = decision["format"]
            if args.anime and decision.get("anime") and not same_show(str(decision["anime"]), args.anime):
                # 11 Dec test: Black Clover was named, the Strategist's One Piece hot topic became the Reel
                log(f"strategist suggested {decision['anime']}, but the caller named {args.anime}; keeping {args.anime}")
                decision = {k: v for k, v in decision.items() if k not in ("anime", "topic", "angle", "hot_topic")}
        except Exception as exc:
            log(f"strategist unavailable ({type(exc).__name__}: {str(exc)[:200]}); using the default style")
    from video.style import resolve_style

    style = decision.get("style") or resolve_style(None)
    editor_requests: List[str] = []  # what the agents asked the editor for but it cannot do yet (feature requests)
    defaults = playbook_value(sf, "style_defaults")
    if isinstance(defaults, dict) and defaults:  # the Strategist's default look (playbook), under the Planner's style
        from video.editing import style_overrides

        style, _ = style_overrides(style, defaults)
        log(f"playbook style_defaults applied: {defaults}")
    if directive.get("style"):
        from video.editing import style_overrides

        style, unknown = style_overrides(style, directive["style"])
        editor_requests += unknown
        log(f"Showrunner style overrides applied: {directive['style']}")
    angle = str(decision.get("angle") or "")
    lessons, idea = learning_inputs(sf, args.format)
    if directive:
        lessons = directive_lessons(directive) + lessons
    hot_topic = decision.get("hot_topic") if isinstance(decision.get("hot_topic"), dict) else None
    history = recent_reels(sf, exclude=cid)
    if not decision and not directive:
        # Nobody decided this Reel (no Planner directive, no Strategist answer). Only then does code pick a topic,
        # from the research brief. It used to run over the Strategist's topic too, on a variety rule of ours, and
        # on every "Morning" slot because of what the slot was called.
        hot_topic = choose_hot_topic(sf, None, history, avoid=in_bank)
        angle = ""
        if decision.get("anime") and any(same_show(str(decision["anime"]), s) for s in in_bank):
            log(f"strategist picked {decision['anime']}, already in the bank; choosing another anime")
            decision = {k: v for k, v in decision.items() if k not in ("anime", "topic", "angle", "hot_topic")}
    if directive:  # the Showrunner's remake instructions are final
        hot_topic, angle = None, ""
        show = directive.get("show") or args.anime  # a remake that keeps the show may not repeat its name
        if show:  # news formats must cover the show the Showrunner chose, never a generic "Anime" roundup
            hot_topic = {"anime": show, "topic": directive.get("topic") or show,
                         "headline": directive.get("topic"), "heat": 0}
        args.format = directive.get("format") or args.format
        anime_hint, topic = directive.get("show") or anime_hint, directive.get("topic") or topic
    last = history[0] if history else {}
    # A show or a format repeated on purpose is a decision, not a mistake: the agents see recent_reels and the
    # scoreboard, so covering a hot show twice can be exactly right. Code only breaks a repeat it chose itself.
    if not decision and not directive:
        pick = current_season_pick(in_bank) if not args.anime and not args.topic else None
        if pick:  # nobody decided: the owner's direction (11 Dec) - the newest episode of an airing show
            log(f"nobody planned this Reel: the newest told episode of an airing show, {pick} (owner's current-season direction)")
            args.format, anime_hint, hot_topic = "Episode Breakdown", pick, None
        else:
            new_format = vary_format(args.format, last.get("format", ""), cid)
            if new_format != args.format:
                log(f"nobody planned this Reel and the placeholder format repeats the last one; using {new_format}")
                args.format = new_format
    if hot_topic and not args.anime and not args.topic and hot_topic.get("anime"):
        anime_hint, topic = str(hot_topic["anime"]), str(hot_topic.get("topic") or "")
        log(f"hot topic (heat {hot_topic.get('heat')}{', breaking' if decision.get('breaking') else ''}): "
            f"{topic} - {anime_hint}")
    elif not anime_hint and not topic and decision.get("anime"):
        anime_hint, topic = str(decision["anime"]), str(decision.get("topic") or "")
    # a Planner directive is the plan even when it leaves the show open (10 Dec: "Keep One Piece..." with no show
    # field became an old backlog idea about Black Clover, and the script could not deliver the brief: 6.0)
    if idea and not directive and not hot_topic and not anime_hint and not topic and args.format not in ("This Week's Drops", "Why It's Trending", "Hype Check", "Season Preview", "Just Announced"):
        anime_hint, topic = idea.get("Anime__c") or "", idea["Name"]
        log(f"using backlog idea: {idea['Name']} ({anime_hint})")
    else:
        idea = None
    from pipeline.planner import named_fact_ids

    wanted_ids = named_fact_ids(" ".join(str(directive.get(k) or "") for k in ("topic", "notes", "fix_notes"))) \
        if directive else set()
    if wanted_ids:
        log(f"facts named in the plan go to the writer: {', '.join(sorted(wanted_ids))}")
    from pipeline.episodes import URL_RE

    # links the agents found with their own search (plan notes): the pipeline reads them and keeps only quoted facts
    found_urls = list(dict.fromkeys(u.rstrip(".,;") for u in URL_RE.findall(
        " ".join(str(directive.get(k) or "") for k in ("topic", "notes", "fix_notes", "sources"))))) if directive else []
    if directive:  # pages the agents named by title (their links arrive as "URL_Redacted"): look them up
        from pipeline.episodes import SOURCE_RE, find_page, search_available

        named = SOURCE_RE.findall(" ".join(str(directive.get(k) or "") for k in ("topic", "notes", "fix_notes", "sources")))
        if named and search_available():
            for described in named[:3]:
                url = find_page(described)
                if url and url not in found_urls:
                    found_urls.append(url)
    if found_urls:
        log(f"links from the plan to read: {', '.join(found_urls[:4])}")
    plan = plan_reel(llm, args.format, anime_hint=anime_hint, topic=topic, wanted_ids=wanted_ids,
                     recent_ids=recent_ids, recent_anime=recent_anime, slot_seed=cid, strict_anime=bool(args.anime),
                     hot_topic=hot_topic, avoid_anime=None if directive else in_bank, urls=found_urls[:4])
    if not directive and any(same_show(plan.anime, s) for s in in_bank):
        # Fails in seconds, before anything is drawn or rendered; the bank drops it and starts another.
        raise BankDuplicate(f"nobody planned this Reel and the pipeline's pick, {plan.anime}, is already in the bank")
    if plan.format != args.format:
        log(f"format changed by the planner: {args.format} -> {plan.format}")
        args.format = plan.format
    strategist_anime = str(decision.get("anime") or "")
    if angle and strategist_anime and strategist_anime.casefold() not in plan.anime.casefold() \
            and plan.anime.casefold() not in strategist_anime.casefold():
        log(f"strategist angle was about {strategist_anime}, but this Reel is about {plan.anime}; the writer picks its own angle")
        angle = ""
    if anime_hint and plan.anime.casefold() != anime_hint.casefold() and not args.anime:
        log(f"{anime_hint} lacked verified facts; the team switched to {plan.anime}")
        idea, topic, angle = None, "", ""  # the idea stays in the backlog for when we know more about it
    log(f"plan: {plan.format} about {plan.anime} with {len(plan.facts)} facts (ingested {plan.ingested})")

    stage("Writing script (agents)")
    script, source, quality = None, None, {}
    if directive.get("mode") == RECHECK:  # held only because the checker was down: same script and shots, check again
        script = previous_script(sf, cid, keep_shots=True)
        if script:
            source = "Template"
            log("re-check: same script and shots as before; rendering again so the quality checker can look at it")
    if directive.get("mode") == "reshoot":  # Editor's targeted fix: same script and voice, new pictures only
        script = previous_script(sf, cid)
        if script:
            source = "Template"  # picklist has no "reshoot"; the log and directive say what happened
            log("reshoot: keeping the approved script; only the pictures are picked again (used ones are avoided)")
    if script is None and not isinstance(sf, NullSalesforce):
        try:
            from pipeline.studio import agent_script

            result = agent_script(sf, cid, args.format, plan.anime, plan.facts, plan.context, topic, lessons,
                                  angle=angle, length_seconds=decision.get("length_seconds") or style.get("target_seconds"),
                                  style=style,  # the Planner's length lives in style.target_seconds
                                  brief=str(directive.get("notes") or "")[:900])
            script, source, quality = result["script"], "Agentforce", result
            log(f"agents: score {result['quality'].get('overall')} in {result.get('calls')} calls; facts pass={result['fact_check'].get('pass')}")
            better = script_gate(sf, cid, args.format, plan, script, result)
            if better is not None:
                script, quality = better
        except Exception as exc:
            log(f"Agentforce studio unavailable ({type(exc).__name__}: {str(exc)[:200]})")
            # Say so where the team can see it. Falling back to the single-pass writer means this Reel had no
            # Creative Director score, no brief check and no Visual Director shot list - so it is assembled from
            # fetched pictures rather than drawn ones. It used to be one line in a log nobody reads.
            try:
                sf.request("POST", "sobjects/Agent_Activity__c", {
                    "Agent__c": "Ops", "Action__c": "Craft problem", "Reel__c": cid, "Needs_Owner__c": False,
                    "Severity__c": "warning",
                    "Details__c": ("The agent studio could not be reached for this Reel, so it was written by the "
                                   "fallback writer alone: no Director score, no brief check, no shot list, and the "
                                   "frames were fetched rather than drawn. "
                                   f"Cause: {type(exc).__name__}: {str(exc)[:1200]}")[:5000]})
            except Exception:
                pass
    if script is not None and not facts_pass(quality):
        # Outside the try above on purpose: this must not fall through to another writer and render anyway.
        # Failing here costs a minute and the slot is rescued at once on another topic; rendering it costs 15 and ends
        # in the same refusal, because a flagged Reel is never posted.
        try:
            record_fact_refusal(sf, cid, script, quality, plan)
        except Exception as exc:
            log(f"warning: could not persist current fact-check report ({type(exc).__name__}: {exc})")
        raise FactCheckRefused("the fact checker still flags this script after "
                               f"{FACT_TRIES} rewrites, so it was not rendered: {fact_problems(quality)}")
    if script is None:
        try:
            script = write_script(llm, cid, args.format, plan.anime, plan.facts, topic_hint=args.topic or angle, context=plan.context)
            source = "Cloudflare LLM"  # single-pass writer via the LLM chain (Agentforce task or Cloudflare)
        except Exception as exc:
            from pipeline.templates import template_script
            from pipeline.writer import check_script

            log(f"LLM writer unavailable ({type(exc).__name__}: {str(exc)[:160]}); using template writer")
            script, source = template_script(cid, args.format, plan.anime, plan.facts, plan.media, plan.context), "Template"
            problems = check_script(script, {f["id"] for f in plan.facts})
            if problems:
                raise RuntimeError("template script invalid: " + "; ".join(problems))
    log(f"script source: {source}")
    talk = process_talk(script)
    if talk:
        raise ProcessTalk("the script talks to viewers about our facts instead of telling a story ("
                          + "; ".join(talk)[:400] + "), so it was not rendered. Plan a story the verified facts carry.")
    script["style"] = style
    changed = bool(directive) and story_changed(script, directive)
    if changed:  # the plan's brief, hook picture and hook words describe a Reel the writer did not make
        log(f"the writer told another story than the plan ({directive.get('topic')!r} -> {script.get('title')!r}): "
            "the plan's brief, hook text and on-screen words are dropped; pictures follow the narration")
        old_hooks = directive.get("hooks") if isinstance(directive.get("hooks"), dict) else {}
        stale = str(old_hooks.get("text") or "").strip().lower()
        for sc in (script.get("scenes") or []) if stale else []:
            sc["fx"] = [f for f in sc.get("fx") or []
                        if not (isinstance(f, dict) and str(f.get("text") or "").strip().lower() == stale)]
        directive = {**directive, "notes": "The writer changed the story because the verified facts did not carry the "
                     "planned one. " + str(script.get("topic_note") or ""), "topic": script.get("title"), "hooks": None,
                     "share_reason": None}
    if directive.get("edits"):
        from video.editing import apply_edits, normalize_edits

        edits, unsupported = normalize_edits(directive["edits"], playbook_value(sf, "edit_aliases"))
        if changed:  # words written for the planned story would land on the wrong one
            edits = {role: [fx for fx in items if not fx.get("text")] for role, items in edits.items()}
        editor_requests += unsupported
        log(f"Showrunner edits: {apply_edits(script, edits)} effect(s) placed; not supported yet: {unsupported or '-'}")
    if args.format == "Quiz":  # Guess Who: clues hide the character, the answer scene reveals it
        from pipeline.writer import hide_quiz_answer
        from video.editing import apply_edits
        placed = apply_edits(script, {"fact": [{"fx": "hide"}], "twist": [{"fx": "flash"}, {"fx": "zoom_punch"}]})
        log(f"Guess Who: {placed} hide / reveal effect(s) placed")
    hooks = directive.get("hooks") if isinstance(directive.get("hooks"), dict) else {}
    if hooks.get("text") and script.get("scenes"):  # the on-screen hook text lands on the first scene
        first = script["scenes"][0].setdefault("fx", [])
        if not any((f.get("fx") if isinstance(f, dict) else f) == "impact_text" for f in first):
            first.insert(0, {"fx": "impact_text", "text": str(hooks["text"])[:40]})
    spoiler_label(script, args.format, plan.facts)
    if getattr(plan, "episode", None):  # the picture library starts from that episode's own fan wiki page
        script["episode"] = plan.episode
    if getattr(plan, "fresh_until", None):  # the bank drops it once the next episode airs, and posts it first till then
        script["fresh_until_utc"] = datetime.fromtimestamp(plan.fresh_until, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    script["quality_bar"] = SCRIPT_BAR  # the picture check works to the same bar the gate holds the finished Reel to
    if directive:  # the quality checker (Gemini) judges the Reel against this direction too
        script["direction"] = {"brief": str(directive.get("notes") or "")[:900], "topic": directive.get("topic"),
                               "hooks": hooks or None, "share_reason": directive.get("share_reason"),
                               "effects": {str(i + 1) + ":" + str(sc.get("role")): sc.get("fx")
                                           for i, sc in enumerate(script.get("scenes") or []) if sc.get("fx")},
                               "style": directive.get("style")}
    if args.format == "Quiz":
        from pipeline.writer import hide_quiz_answer
        # Apply after Showrunner hooks so every published title/on-screen surface is corrected.
        hidden = hide_quiz_answer(script)
        if hidden:
            log(f"Guess Who: the answer was given away in {len(hidden)} place(s), now hidden - {'; '.join(hidden)}")
    from pipeline import neuron_ledger
    from video import neuron_meter

    left = neuron_ledger.left_today(sf)
    if left is not None:
        script["neurons_left"] = left
        neuron_ledger.publish(sf, left)
    drawn = playbook_value(sf, "ai_images_per_reel")
    if isinstance(drawn, (int, float)) and drawn >= 0:
        script["ai_images_per_reel"] = int(drawn)
        log(f"drawing up to {int(drawn)} frames for this Reel (playbook ai_images_per_reel)")
    try:  # official Instagram accounts the agents added as clip sources (playbook clip_accounts)
        rows = sf.query("SELECT Value__c FROM Agent_Playbook__c WHERE Key__c = 'clip_accounts' LIMIT 1") or []
        script["clip_accounts_extra"] = [str(h).lstrip("@") for h in json.loads(rows[0]["Value__c"])][:10] if rows else []
    except Exception:
        script["clip_accounts_extra"] = []
    if editor_requests:
        report_feature_requests(sf, cid, editor_requests)
    trending_sound = False  # the owner wants zero manual steps: always render with library music
    repeat = covered_before(sf, cid, script_fact_ids(script), show=script.get("anime") or "")  # before any picture is drawn or second is rendered
    if repeat:
        raise RepeatTopic(f"this script repeats {repeat['id']} \"{repeat['topic']}\" (posted {repeat['date']}, same facts "
                          f"{', '.join(repeat['shared'])}), so it was not rendered. Choose another story.")
    dropped = drop_repeated_sentences(script)
    for line in dropped:
        log(f"dropped a repeated line before rendering: {line!r}")
    for line in speakable(script):
        log(f"made a line easier to say: {line!r}")
    for line in drop_sign_offs(script):
        log(f"removed a sign-off from the caption: {line!r}")
    try:  # real names in everything seen or read aloud; how to SAY them lives in the pronunciation table
        from video.pronounce import adopt, restore_names

        adopt(script)
        for change in restore_names(script):
            log(f"put the real name back in the script: {change}")
    except Exception as exc:
        log(f"name check skipped ({type(exc).__name__})")
    OUTPUT.mkdir(exist_ok=True)
    script_path = OUTPUT / f"{cid}.script.json"
    script_path.write_text(json.dumps(script, indent=2, ensure_ascii=False), encoding="utf-8")
    try:  # names the voice would mispronounce -> dub-style respellings (captions keep the real spelling)
        from video.pronounce import learn
        from video.visual_qa import Gemini

        learn(script, Gemini.from_env())
    except Exception as exc:
        log(f"pronunciation step skipped ({type(exc).__name__})")

    stage("Rendering")
    picker = music_picker_for(sf, script)
    cover_style = cover_style_for(sf, cid, directive)
    manifest, qa_issues = None, []
    for attempt in range(2):  # render -> QA -> (team repairs -> re-render) at most once
        # a trending sound is added by hand in the Instagram app, so the export carries voice + SFX only
        manifest = render(str(script_path), str(OUTPUT), extra_records=plan.extra_records, music_picker=picker,
                          music=not trending_sound, recent_music=recent_music(sf),
                          avoid_pictures=recent_pictures(sf, exclude=cid if directive.get("mode") == RECHECK else ""), cover_style=cover_style)
        # Everything Cloudflare charged us this attempt - drawn frames, the voice, every
        # vision check and every LLM call - not just the pictures. Metering only the
        # pictures is what told the agents they had 7,000 Neurons left on 9 Dec when the
        # day was already spent, and left three shots silently fetched instead of drawn.
        neurons_spent = neuron_meter.drain()
        if neurons_spent:
            # bank it now: a render that fails validation still spent the neurons
            neuron_ledger.record(sf, neurons_spent)
        if manifest.get("could_not_draw"):
            # Cloudflare refused on the grounds that today's allocation is gone. Whatever our own sum says,
            # nothing more can be drawn today, and the team must be told that rather than a number.
            neuron_ledger.mark_exhausted(sf)
        if script.get("neurons_left") is not None:
            # a re-render draws from what is left after the first one
            script["neurons_left"] = max(0, script["neurons_left"] - neurons_spent)
            script_path.write_text(json.dumps(script, indent=2, ensure_ascii=False), encoding="utf-8")
        errors = manifest["validation"]["errors"]
        if errors:
            raise RuntimeError("video failed validation: " + "; ".join(errors))
        qa_issues = qa_review(manifest, script, quality)
        if not qa_issues:
            break
        log("QA issues: " + "; ".join(qa_issues))
        if qa_issues == [UNCHECKED]:
            break  # nothing to repair in the script: hold until a check is possible
        if attempt == 1:
            break
        stage("Team fixing QA issues")
        repaired = repair_after_qa(sf, cid, args.format, plan, script, manifest, qa_issues)
        if repaired is None:
            break
        script, extra_quality = repaired
        script["style"] = style  # the look stays the Strategist's decision through repairs
        quality = extra_quality or quality
        script_path.write_text(json.dumps(script, indent=2, ensure_ascii=False), encoding="utf-8")
        log("re-rendering with the team's fixes")
    music = manifest.get("music")
    music_choice = None
    if isinstance(music, dict):
        reason = (picker.state.get("reason") if picker else None) or "stable pick"
        music_choice = f"{music.get('title')} by {music.get('creator')} - {reason}"[:255]
        log(f"music: {music_choice}")
    out_dir = Path(manifest["video"]).parent

    trending = None  # a licensed Instagram catalog track (Audio API), attached by Instagram at publish time
    try:
        from pipeline.growth import choose_trending, search_caption
        from video.audio_library import FORMAT_MOODS

        manifest["caption"] = search_caption(manifest["caption"], plan.anime)
        tags_on = hashtags_on(sf, cid)
        if not tags_on:  # the agents' hashtag test (playbook hashtag_share; scoreboard by_hashtags)
            manifest["caption"] = strip_hashtags(manifest["caption"])
            script["hashtags"] = []
            log("hashtag test: this Reel posts without hashtags")
        trending = choose_trending(sf, FORMAT_MOODS.get(args.format) or ["epic"], recent_music(sf), cid)
    except Exception as exc:
        log(f"trending audio unavailable ({type(exc).__name__}: {str(exc)[:120]})")
    voice_cut = voice_only_cut(manifest) if trending else None
    if trending and voice_cut is None:
        trending = None

    stage("Uploading preview")
    urls = {}
    store = ReleaseStore.from_env()
    if store:
        try:
            assets = {f"{cid}.mp4": Path(manifest["video"]), f"{cid}.jpg": Path(manifest["cover"])}
            if voice_cut:
                assets[f"{cid}-voice.mp4"] = voice_cut
            from pipeline.growth import story_teaser_cut

            teaser = Path(manifest["video"]).parent / "story.mp4"
            if story_teaser_cut(manifest["video"], str(teaser)):
                assets[f"{cid}-story.mp4"] = teaser
            urls = store.upload(assets)
            store.prune()
        except Exception as exc:  # no preview link: Instagram still gets the file by direct upload
            log(f"warning: preview upload failed ({type(exc).__name__}: {str(exc)[:160]}); continuing without it")
    if idea:
        try:
            sf.request("PATCH", f"sobjects/Topic_Idea__c/{idea['Id']}", {"Status__c": "Used"})  # Topic_Idea__c has no Used_By field: the old patch failed every time
        except Exception as exc:
            log(f"warning: could not mark idea used ({exc})")
    used = [f for f in plan.facts if f["id"] in set(manifest["knowledge_ids"])]
    linked = ensure_anime(sf, plan.anime, plan.anilist_id)
    sync_facts(sf, used, plan.anilist_id if linked else None)
    try:  # how many good pictures each character really has: the Planner avoids angles we can't show
        from pipeline.growth import _put
        from video.picture_ranker import inventory

        inv = inventory()
        if inv and not isinstance(sf, NullSalesforce):
            _put(sf, "picture_inventory", {"updated_at": now_iso(), "known_pictures": inv})
    except Exception as exc:
        log(f"picture inventory not updated ({type(exc).__name__})")

    script["picture_hashes"] = manifest.get("picture_hashes") or []  # the next Reels won't reuse these pictures
    hook = script["scenes"][0]["narration"].split(". ")[0][:250]
    fields = {
        "Name": script["title"][:80], "Topic__c": script["title"][:255], "Hook__c": hook, "Format__c": args.format,
        "Script_JSON__c": json.dumps(script, ensure_ascii=False)[:131000],
        "Caption__c": manifest["caption"][:5000], "Hashtags__c": " ".join(script["hashtags"])[:255],
        "Features__c": reel_features(script, directive, manifest["validation"]["summary"].get("duration"),
                                     bool(script.get("hashtags")), script.get("style") or {},
                                     (manifest.get("designed_cover") or {}).get("style") or "",
                                     manifest.get("voice_engine") or ""),
        "Knowledge_Ids__c": ",".join(manifest["knowledge_ids"])[:255], "Sources__c": (manifest.get("sources") or "")[:2000],
        "Cover_URL__c": urls.get(f"{cid}.jpg"), "Video_URL__c": urls.get(f"{cid}.mp4"),
        "Duration_Seconds__c": manifest["validation"]["summary"].get("duration"), "Status__c": "Rendered",
        "Error_Message__c": None, "Script_Source__c": source, "Music_Choice__c": music_choice, "QA_Issues__c": "\n".join(qa_issues)[:2000] or None,
        # The visual checker's verdict as a FIELD, not only inside the report. Until 9 Dec it
        # lived in Render_Report__c alone - a LongTextArea the quality gate cannot read - so a
        # Reel the checker scored 5.0 and marked up_to_mark false was auto-approved and posted.
        "Edit_Score__c": edit_score(manifest),
        # The score of the script this Reel actually uses. Each studio revision records its own score on the Reel,
        # including a revision the gate then threw away - so a Reel shipped its 8.2 script carrying the rejected
        # rewrite's 7.2, and the quality gate held it for a score it never had.
        **({"Quality_Score__c": script_score(quality)} if script_score(quality) is not None else {}),
        "Render_Report__c": json.dumps(dict(render_report(manifest, quality, qa_issues,
                                                           {"video": urls.get(f"{cid}.mp4"),
                                                            "cover": urls.get(f"{cid}.jpg"),
                                                            "voice": urls.get(f"{cid}-voice.mp4")}),
                                            trending_audio=dict(trending, video_url=urls.get(f"{cid}-voice.mp4")) if trending else None),
                                       ensure_ascii=False)[:131000],
    }
    if trending:
        log(f"Instagram trending audio planned: {trending.get('title')} - {trending.get('artist')} ({trending.get('mood')})")
    if linked:
        fields["Anime__r"] = {"AniList_Id__c": plan.anilist_id}
    if not manifest["publishable"]:
        reasons = []
        if not manifest.get("knowledge_ids"):
            reasons.append("the script cites NO verified facts (every Reel must be grounded in at least one; a theory/What If "
                           "angle still needs real facts to build on) - remake citing facts, the show is not necessarily exhausted")
        if manifest.get("unverified_knowledge_ids"):
            reasons.append(f"cites unverified facts {manifest['unverified_knowledge_ids']}")
        if manifest.get("missing_knowledge_ids"):
            reasons.append(f"cites unknown fact ids {manifest['missing_knowledge_ids']}")
        errors = (manifest.get("validation") or {}).get("errors") or []
        if errors:
            reasons.append(f"video validation errors: {errors[:3]}")
        raise RuntimeError("not publishable: " + ("; ".join(reasons) or "unknown reason"))

    if trending_sound:
        fields.update(Approval_Status__c="Pending", Needs_Trending_Sound__c=True,
                      Hold_Reason__c="Post manually with a trending sound: download the video from the admin site, "
                                     "add the sound in the Instagram app (rendered without music).")
        sf.reel_update(cid, **fields)
        sf.job_update(job, Status__c="Succeeded", Stage__c="Waiting: post with a trending sound", Completed_At__c=now_iso())
        log("rendered without music; waiting for a manual post with a trending sound")
        return 0

    if not truthy(args.auto_approve):
        fields["Approval_Status__c"] = "Pending"
        sf.reel_update(cid, **fields)
        sf.job_update(job, Status__c="Succeeded", Stage__c="Waiting for approval", Completed_At__c=now_iso())
        log("rendered; waiting for manual approval in Salesforce")
        return 0

    fields["Approval_Status__c"] = "Auto-Approved"
    if truthy(args.dry_run):
        fields["Error_Message__c"] = "Dry run: rendered, not posted to Instagram."
    sf.reel_update(cid, **fields)
    hold, trial = gate_decision(sf, cid)  # the gate runs in dry runs too: a hold wakes the Showrunner
    if hold:
        sf.job_update(job, Status__c="Succeeded", Stage__c="Held for review by the quality gate", Completed_At__c=now_iso())
        log("held for review by the Salesforce quality gate (the Showrunner agent takes it from here)")
        return 0
    if args.slot == QUEUE_SLOT:
        return bank_in_queue(sf, cid, job)

    if truthy(args.dry_run):
        sf.job_update(job, Status__c="Succeeded", Stage__c="Dry run complete", Completed_At__c=now_iso())
        log("dry run: passed the gate, not publishing")
        return 0
    try:
        wait_for_posting_window(sf)
    except SpacingHold as exc:
        reason = f"Posting limit: {exc}. Posts automatically when the window opens."
        sf.reel_update(cid, Status__c="Rendered", Approval_Status__c="Pending", Hold_Reason__c=reason)
        sf.job_update(job, Status__c="Succeeded", Stage__c="Waiting: post spacing", Completed_At__c=now_iso())
        log(reason)
        return 0
    stage("Publishing to Instagram" + (" as a Trial Reel" if trial else ""))
    sf.reel_update(cid, Status__c="Publishing")
    try:
        media_id, permalink, audio_used = publish_to_instagram(
            Path(manifest["video"]), manifest["caption"], manifest["thumb_offset_ms"], urls.get(f"{cid}.mp4"), trial=trial,
            cover_url=urls.get(f"{cid}.jpg") if manifest.get("designed_cover") else None,
            audio=trending, audio_video_url=urls.get(f"{cid}-voice.mp4"))
    except TrialNotAvailable as exc:  # no hold: post it as a normal Reel
        log(f"Trial Reels not available ({exc}); posting as a normal Reel")
        trial = False
        sf.reel_update(cid, Publish_As_Trial__c=False)
        media_id, permalink, audio_used = publish_to_instagram(
            Path(manifest["video"]), manifest["caption"], manifest["thumb_offset_ms"], urls.get(f"{cid}.mp4"), trial=False,
            cover_url=urls.get(f"{cid}.jpg") if manifest.get("designed_cover") else None,
            audio=trending, audio_video_url=urls.get(f"{cid}-voice.mp4"))
    sf.record_post(cid, media_id, permalink, trial=trial)
    sf.reel_update(cid, Status__c="Published", **({"Music_Choice__c": (f"Instagram trending audio: {trending.get('title')} - "
                                                                       f"{trending.get('artist')} [{trending['audio_id']}]")[:255]}
                                                    if audio_used else {}))
    from pipeline.growth import first_comment, post_story_teaser
    post_first_comment(media_id, first_comment(script, args.format))
    post_story_teaser(urls.get(f"{cid}-story.mp4"))
    from integrations.facebook import cross_post_reel

    cross_post_reel(urls.get(f"{cid}.mp4"), manifest["caption"])  # off unless FB_PAGE_ID is configured
    from integrations.youtube import set_thumbnail, upload_short

    video_id = upload_short(Path(manifest["video"]), manifest["caption"], plan.anime,
                            youtube=showrunner_directive(sf, cid).get("youtube"),  # off unless YT_REFRESH_TOKEN is set
                            credit=manifest.get("voice_credit") or "")
    sf.record_youtube(cid, video_id)
    if video_id and manifest.get("cover"):
        # our designed cover, not a frame YouTube picked: it is what people see on the channel page and in search
        # printed, not written: the live-log tee turns our stdout into Video_Job__c events
        from pipeline.youtube_covers import mark as mark_cover

        log(f"YouTube cover {mark_cover(sf, cid, set_thumbnail(video_id, Path(manifest['cover'])))}")
    sf.job_update(job, Status__c="Succeeded", Stage__c="Published", Completed_At__c=now_iso())
    log(f"published: {permalink}")
    return 0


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
        f"SELECT Caption__c, Video_URL__c, Cover_URL__c, Render_Report__c, Script_JSON__c, Format__c, Slot__c FROM Anime_Content__c "
        f"WHERE External_Id__c = {soql_str(cid)} LIMIT 1")
    if not rows:
        raise RuntimeError(f"Reel {cid} not found in Salesforce")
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

        video_id = upload_short(video, rows[0]["Caption__c"] or "",
                                youtube=showrunner_directive(sf, cid).get("youtube"),  # off unless YT_REFRESH_TOKEN is configured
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


if __name__ == "__main__":
    sys.exit(main())
