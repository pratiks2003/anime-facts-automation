"""When does our audience actually watch? (metrics.yml, after the views sync - no extra Instagram or YouTube calls.)

Every metrics run reads each post's total views. This keeps the previous reading per post and spreads the views gained
since then evenly over the IST hours in between. Divided by how many post-hours we observed in each hour, that gives a
"views per post per hour" rate for every hour of the day, per platform:

- all:     every post. Biased toward the hours right after our own posting times (new posts get views fast).
- settled: only posts older than 24 h at the earlier reading - closer to "when people are scrolling".

Readings are a few hours apart, so hours inside one gap share its views evenly; the picture sharpens as run times vary.
Old evidence fades (DECAY per run) so it follows the audience as it changes. Result -> Agent_Playbook__c "audience_hours"
(data row, read by the agents via get_playbook data). Measurement only: when to post stays the agents' call.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

IST = timezone(timedelta(hours=5, minutes=30))
KEY = "audience_hours"
DECAY = 0.98          # per run (~3 runs a day -> evidence halves in about 11 days)
MAX_GAP_HOURS = 30    # longer gaps say too little about the hour of day
SETTLED_HOURS = 24
PLATFORMS = ("instagram", "youtube")


def _dt(value) -> Optional[datetime]:
    if not value:
        return None
    try:
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00").replace("+0000", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _empty_hours() -> Dict[str, List[float]]:
    return {str(h): [0.0, 0.0] for h in range(24)}  # hour -> [views gained, post-hours observed]


def spread(start: datetime, end: datetime) -> Dict[int, float]:
    """IST hour -> hours of [start, end) that fall in it."""
    out: Dict[int, float] = {}
    t = start
    while t < end:
        local = t.astimezone(IST)
        nxt = min(end, (local + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0).astimezone(timezone.utc))
        h = local.hour
        out[h] = out.get(h, 0.0) + (nxt - t).total_seconds() / 3600
        t = nxt
    return out


def update(state: Optional[dict], readings: Dict[str, Dict[str, dict]], now: datetime) -> dict:
    """readings: platform -> post id -> {"views": int, "published": iso}. Returns the new state."""
    state = state if isinstance(state, dict) else {}
    snaps = state.get("snapshots") or {}
    hours = state.get("hours") or {}
    intervals = state.get("intervals") or {}
    for platform in PLATFORMS:
        prev = snaps.get(platform) or {}
        acc = hours.get(platform) or {"all": _empty_hours(), "settled": _empty_hours()}
        for kind in acc.values():
            for cell in kind.values():
                cell[0] *= DECAY
                cell[1] *= DECAY
        new_snaps = {}
        for pid, r in (readings.get(platform) or {}).items():
            views = r.get("views")
            if views is None:
                continue
            new_snaps[pid] = [now.isoformat(timespec="seconds"), int(views), r.get("published")]
            old = prev.get(pid)
            if not old:
                continue
            t0, v0 = _dt(old[0]), old[1]
            if not t0 or v0 is None or views < v0:
                continue
            gap = (now - t0).total_seconds() / 3600
            if gap <= 0 or gap > MAX_GAP_HOURS:
                continue
            pub = _dt(r.get("published"))
            per_hour = (views - v0) / gap
            parts = spread(t0, now)
            settled = pub is not None and (t0 - pub).total_seconds() / 3600 >= SETTLED_HOURS
            for h, share in parts.items():
                for kind in (("all", "settled") if settled else ("all",)):
                    acc[kind][str(h)][0] += per_hour * share
                    acc[kind][str(h)][1] += share
            intervals[platform] = intervals.get(platform, 0) + 1
        snaps[platform] = new_snaps
        hours[platform] = acc
    return {"updated_at": now.isoformat(timespec="seconds"), "snapshots": snaps, "hours": hours, "intervals": intervals}


def summary(state: dict) -> dict:
    """What the agents read: per platform and kind, an index per IST hour (1.0 = that platform's average hour)."""
    out = {"what_this_is": "Views per post per hour of day (IST), from the view growth between metrics runs. 1.0 = an average hour. "
                           "'all' leans toward our own posting times (new posts get views fast); 'settled' (posts over a day old) is "
                           "closer to when people are scrolling. Hours inside one gap between readings share its views evenly.",
           "updated_at": state.get("updated_at"), "intervals_measured": state.get("intervals") or {}}
    for platform, kinds in (state.get("hours") or {}).items():
        out[platform] = {}
        for kind, cells in kinds.items():
            rates = {int(h): (v / e if e > 0.05 else None) for h, (v, e) in cells.items()}
            known = [r for r in rates.values() if r is not None]
            mean = sum(known) / len(known) if known else 0
            index = {f"{h:02d}": (round(r / mean, 2) if r is not None and mean > 0 else None) for h, r in sorted(rates.items())}
            peaks = sorted((h for h in index if index[h] is not None), key=lambda h: -index[h])[:3]
            out[platform][kind] = {"index_by_hour_ist": index, "peak_hours_ist": peaks,
                                   "post_hours_observed": round(sum(e for _, e in cells.values()), 1)}
    return out


def readings_from_salesforce(sf, days: int = 30) -> Dict[str, Dict[str, dict]]:
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    ig = sf.query("SELECT Instagram_Media_Id__c, Views__c, Published_At__c FROM Social_Post__c WHERE Status__c = 'Published' "
                  f"AND Published_At__c >= {since} AND Views__c != null LIMIT 200") or []
    yt = sf.query("SELECT YouTube_Video_Id__c, YouTube_Views__c, Scheduled_For__c, CreatedDate FROM Anime_Content__c "
                  f"WHERE YouTube_Video_Id__c != null AND YouTube_Views__c != null AND CreatedDate >= {since} LIMIT 200") or []
    return {"instagram": {r["Instagram_Media_Id__c"]: {"views": r["Views__c"], "published": r.get("Published_At__c")} for r in ig},
            "youtube": {r["YouTube_Video_Id__c"]: {"views": r["YouTube_Views__c"],
                                                   "published": r.get("Scheduled_For__c") or r.get("CreatedDate")} for r in yt}}


def run(sf, now: Optional[datetime] = None) -> dict:
    from pipeline.growth import _get, _put

    now = now or datetime.now(timezone.utc)
    stored = _get(sf, KEY) or {}
    state = update(stored.get("state"), readings_from_salesforce(sf), now)
    result = summary(state)
    _put(sf, KEY, {**result, "state": state})
    return {p: result.get(p, {}).get("settled", {}).get("peak_hours_ist") for p in PLATFORMS} | {"intervals": state["intervals"]}
