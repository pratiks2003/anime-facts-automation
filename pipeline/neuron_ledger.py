"""The day's Cloudflare Neuron spend, shared across GitHub runs.

Cloudflare gives the account 10,000 Neurons a day and resets at 00:00 UTC; past that, requests fail rather than
bill us. Every Reel runs on a fresh ephemeral runner, so the only place the day's running total can live is
Salesforce. It is kept in AI_Usage__c under the key "<UTC date>|neurons", with Calls__c holding Neurons.

Why it exists: without it, code had to choose the image model, because letting the agents pick the 1,364-Neuron
model could have spent the whole day on seven frames and left later Reels with nothing. A budget they can see
turns that from a rule of ours into a decision of theirs (owner, 8 Dec).
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from typing import Optional

from video.imagegen import FREE_NEURONS_PER_DAY

CATEGORY = "neurons"


def log(msg: str) -> None:
    print(f"[neurons] {msg}", file=sys.stderr, flush=True)


def utc_day() -> str:
    """Cloudflare's reset is 00:00 UTC, not the channel's IST day."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def key(day: str = "") -> str:
    return f"{day or utc_day()}|{CATEGORY}"


def spent_today(sf) -> Optional[int]:
    """Neurons used so far today, or None when we cannot tell (then we simply try, and Cloudflare stops us)."""
    try:
        rows = sf.query("SELECT Calls__c FROM AI_Usage__c WHERE Key__c = '%s' LIMIT 1" % key()) or []
    except Exception as exc:
        log(f"ledger unreadable ({type(exc).__name__}); drawing without a budget")
        return None
    if not rows:
        return 0
    used = rows[0].get("Calls__c")
    return int(used) if used is not None else 0


def left_today(sf) -> Optional[int]:
    used = spent_today(sf)
    if used is None:
        return None
    left = max(0, FREE_NEURONS_PER_DAY - used)
    log(f"{used} of {FREE_NEURONS_PER_DAY} Neurons used today; {left} left")
    return left


def record(sf, neurons: int) -> None:
    """Add this run's spend. Never raises: a Reel must not fail because we could not write the ledger."""
    if neurons <= 0:
        return
    try:
        before = spent_today(sf) or 0
        # Key__c is the external id in the URL: Salesforce rejects the upsert if it is in the body as well
        # ("The Key__c field should not be specified in the sobject data"), which is what silently lost the
        # whole of 8 Dec's spend. Everything else goes in the body.
        sf.upsert("AI_Usage__c", "Key__c", key(), {"Day__c": utc_day(), "Category__c": CATEGORY,
                                                   "Calls__c": before + int(neurons)})
        log(f"recorded {neurons} Neurons ({before + int(neurons)} today)")
    except Exception as exc:
        log(f"could not record {neurons} Neurons ({type(exc).__name__}: {str(exc)[:200]}); "
            f"the ledger will undercount today")


def publish(sf, left: Optional[int]) -> None:
    """Show the team what is left, so the model choice is theirs to make with real numbers, not a guess."""
    if left is None:
        return
    try:
        from pipeline.growth import _put
        from video.imagegen import NEURONS

        _put(sf, "image_budget_today",
             {"utc_day": utc_day(), "neurons_left": left, "free_per_day": FREE_NEURONS_PER_DAY,
              "portraits_left": {m: left // n for m, n in sorted(NEURONS.items())}})
    except Exception as exc:
        log(f"could not publish the budget ({type(exc).__name__})")
