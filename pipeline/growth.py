"""Growth levers that use Instagram's own features (official APIs only).

- Songs: no trending list any more (owner, 12 Dec: it was mostly regional songs). Each Reel searches Instagram's
  licensed catalogue for the songs edits use (pipeline/songs.py licensed).
- Audience hours: followers online by hour -> Agent_Playbook__c "audience_online_hours" for the Strategist.
- Audience: followers by country / city / age -> Agent_Playbook__c "audience_demographics" (needs 100+ followers).
- First comment: a question under every new Reel (early comments are a strong ranking signal).
- Search captions: the first caption line carries the show name (Instagram search matches caption keywords).

  python -m pipeline.growth daily     # audience hours + demographics (run by metrics.yml, once a day)
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys
from datetime import datetime, timezone
from typing import Dict, List, Optional

def log(msg: str) -> None:
    print(f"[growth] {msg}", file=sys.stderr, flush=True)


def _put(sf, key: str, value) -> None:
    sf.upsert("Agent_Playbook__c", "Key__c", key, {"Name": key, "Value__c": json.dumps(value, ensure_ascii=False)[:32000],
                                                     "Explanation__c": "Data written by GitHub (not a tunable setting)."})


def _get(sf, key: str):
    try:
        rows = sf.query(f"SELECT Value__c FROM Agent_Playbook__c WHERE Key__c = '{key}' LIMIT 1") or []
        return json.loads(rows[0]["Value__c"]) if rows and rows[0].get("Value__c") else None
    except Exception:
        return None


# ------------------------------------------------------------------ daily sync

def sync_audience_hours(ig, sf) -> Dict[str, int]:
    try:
        hours = ig.online_followers()
    except Exception as exc:  # under 100 followers Instagram returns no data
        log(f"audience hours unavailable ({exc})")
        return {}
    if hours:
        _put(sf, "audience_online_hours", {"fetched_at": datetime.now(timezone.utc).isoformat(),
                                           "timezone": "US Pacific time (Meta does not state it; inferred: as IST the quiet hours would fall in the evening). IST = Pacific + 13h30 in winter, + 12h30 in summer", "followers_online_by_hour": hours})
        log(f"audience hours stored (peak hour {max(hours, key=hours.get)})")
    else:
        log("audience hours: Instagram returned no online_followers data")
    return hours


def _shares(counts: Dict[str, int], top: int) -> List[dict]:
    total = sum(counts.values()) or 1
    rows = sorted(counts.items(), key=lambda kv: -kv[1])[:top]
    return [{"name": k, "followers": v, "share": round(v / total, 3)} for k, v in rows]


def sync_audience_demographics(ig, sf) -> dict:
    """Who follows us (Meta follower_demographics): the Planner and Strategist pick topics and times for them."""
    out: dict = {"fetched_at": datetime.now(timezone.utc).isoformat(), "source": "Instagram follower_demographics",
                 "note": "top 45 values per breakdown (Meta); data can be up to 48 h old"}
    for breakdown, top in (("country", 10), ("city", 10), ("age", 8), ("gender", 3)):
        counts: Dict[str, int] = {}
        for timeframe in ("this_month", "last_30_days"):
            try:
                counts = ig.follower_demographics(breakdown, timeframe)
            except Exception as exc:
                log(f"follower {breakdown} ({timeframe}) unavailable ({str(exc)[:120]})")
                counts = {}
            if counts:
                break
        if counts:
            out[breakdown] = _shares(counts, top)
    if not any(k in out for k in ("country", "city", "age")):
        log("audience demographics: Instagram returned no data")
        return {}
    _put(sf, "audience_demographics", out)
    log("audience stored: " + ", ".join(f"{r['name']} {r['share']:.0%}" for r in out.get("country", [])[:4]))
    return out


def _age_hours(value: Optional[dict]) -> Optional[float]:
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(value["fetched_at"])).total_seconds() / 3600
    except (KeyError, TypeError, ValueError):
        return None


# ------------------------------------------------------------------ per Reel

def first_comment(script: dict, fmt: str) -> str:
    """The comment we pin under our own Reel.

    The writer writes it, because it has to be about THIS Reel. Until 8 Dec this was a table of eight lines of mine,
    one per format, so every Quiz we ever posted was followed by the same sentence in our own voice - the sort of thing
    that makes a feed read as mass-produced. What is left below is only what to do when the writer said nothing.
    """
    written = str(script.get("first_comment") or "").strip()
    if 12 <= len(written) <= 200:
        return written
    outro = " ".join(sc.get("narration", "") for sc in script.get("scenes", []) if sc.get("role") == "outro")
    questions = re.findall(r"[^.!?]*\?", outro)
    if questions and 12 <= len(questions[-1].strip()) <= 120:
        return questions[-1].strip() + " 👇"
    return f"What's your favourite {script.get('anime', 'anime')} moment? 👇"


def search_caption(caption: str, anime: str) -> str:
    """Make sure the first line (what search and the feed show) names the show."""
    first, _, rest = caption.partition("\n")
    if anime and anime.lower() not in first.lower():
        first = f"{first.rstrip()} | {anime}" if len(first) + len(anime) < 120 else f"{anime}: {first}"
    return first + ("\n" + rest if rest else "")


def story_teaser_cut(video: str, out: str, seconds: float = 8.0) -> bool:
    """First seconds of the Reel (the hook) as a Story teaser, with a 'NEW REEL' banner."""
    import subprocess

    from PIL import Image, ImageDraw, ImageFont

    font = Path(__file__).resolve().parent.parent / "assets" / "fonts" / "Anton-Regular.ttf"
    banner_png = str(Path(out).with_suffix(".banner.png"))
    try:  # the banner is drawn with PIL (ffmpeg builds without drawtext are common) and overlaid
        img = Image.new("RGBA", (1080, 170), (0, 0, 0, 165))
        d = ImageDraw.Draw(img)
        f = ImageFont.truetype(str(font), 76) if font.exists() else ImageFont.load_default()
        d.text((540, 85), "NEW REEL  •  TAP OUR PROFILE", font=f, fill=(255, 255, 255), anchor="mm")
        img.save(banner_png)
        subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", video, "-i", banner_png, "-t", f"{seconds:.1f}",
                        "-filter_complex", "[0:v]scale=1080:1920[m];[m][1:v]overlay=0:1500[v]",
                        "-map", "[v]", "-map", "0:a?", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                        "-c:a", "aac", "-b:a", "128k", out], check=True, timeout=180)
        return True
    except Exception as exc:
        log(f"story teaser cut failed ({exc})")
        return False


def post_story_teaser(video_url: Optional[str]) -> Optional[str]:
    """Never fails the Reel."""
    if not video_url:
        return None
    try:
        from integrations.instagram import client_from_env

        story_id = client_from_env().publish_story(video_url)
        log(f"story teaser posted ({story_id})")
        return story_id
    except Exception as exc:
        log(f"story teaser skipped ({type(exc).__name__}: {str(exc)[:160]})")
        return None


def main(argv=None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if argv[:1] != ["daily"]:
        print(__doc__)
        return 0
    from integrations.instagram import client_from_env
    from integrations.salesforce import SalesforceClient

    sf = SalesforceClient.from_env()
    if sf is None:
        log("Salesforce not configured")
        return 0
    force = "--force" in argv
    audience_age = _age_hours(_get(sf, "audience_demographics"))
    if not force and audience_age is not None and audience_age < 20:
        log(f"audience ({audience_age:.0f} h) is fresh; no refresh needed")
        return 0
    ig = client_from_env()
    sync_audience_hours(ig, sf)
    sync_audience_demographics(ig, sf)
    return 0


if __name__ == "__main__":
    sys.exit(main())
