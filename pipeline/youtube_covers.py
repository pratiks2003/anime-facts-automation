"""Put our designed cover on Shorts that still show a frame YouTube picked.

Every Reel is published with a cover we design (headline text, clean crop) - but until 8 Dec we never called
thumbnails.set, so older Shorts show whatever frame YouTube chose. The channel page and search are the shelf that turns a
browser into a subscriber, so this fixes them a few at a time from the metrics run (which already holds the YouTube token).

Conservative on purpose: newest first, a handful per run, stops at the first sign of the channel's daily thumbnail limit,
and marks each Reel so no Short is ever touched twice.

  python -m pipeline.youtube_covers [--limit 5]
"""

from __future__ import annotations

import argparse
import sys
from typing import Callable, List, Optional

PER_RUN = 5


def log(msg: str) -> None:
    print(f"[covers] {msg}", file=sys.stderr, flush=True)


def pending(sf, limit: int = PER_RUN) -> List[dict]:
    """Published Shorts with a cover of ours that has never been applied, newest first."""
    return sf.query(
        "SELECT Id, External_Id__c, YouTube_Video_Id__c, Cover_URL__c FROM Anime_Content__c "
        "WHERE YouTube_Video_Id__c != null AND Cover_URL__c != null AND YouTube_Cover_Set__c = false "
        f"ORDER BY CreatedDate DESC LIMIT {int(limit)}"
    )


def mark(sf, content_id: str, outcome: str) -> str:
    """Record a publish-time cover so the backfill never spends quota on the same Short twice."""
    if outcome == "set":
        try:
            sf.reel_update(content_id, YouTube_Cover_Set__c=True)
        except Exception as exc:
            log(f"{content_id}: cover set but not recorded ({exc})")
    return outcome


def run(sf, limit: int = PER_RUN, setter: Optional[Callable] = None) -> dict:
    if setter is None:
        from integrations.youtube import set_thumbnail_from_url as setter  # noqa: N806
    out = {"tried": 0, "set": 0, "stopped": None}
    for row in pending(sf, limit):
        video_id, cover = row.get("YouTube_Video_Id__c"), row.get("Cover_URL__c")
        out["tried"] += 1
        outcome = setter(video_id, cover)
        if mark(sf, row["External_Id__c"], outcome) == "set":
            out["set"] += 1
        else:
            log(f"{row['External_Id__c']}: {outcome}")
            if "429" in outcome or "403" in outcome:
                out["stopped"] = outcome  # the channel's daily limit or a permission problem: stop asking today
                break
    log(f"{out['set']} of {out['tried']} covers applied" + (f"; stopped: {out['stopped']}" if out["stopped"] else ""))
    return out


def main(argv=None) -> int:
    from integrations.salesforce import SalesforceClient

    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=PER_RUN)
    args = parser.parse_args(argv)
    sf = SalesforceClient.from_env()
    if sf is None:
        log("no Salesforce credentials; skipped")
        return 0
    try:
        run(sf, args.limit)
    except Exception as exc:  # never fail the job that hosts this step
        log(f"skipped ({type(exc).__name__}: {str(exc)[:200]})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
