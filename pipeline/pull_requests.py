"""Open pull requests -> Agent_Playbook__c data row "open_prs", so the Owner HQ page can show what waits for the owner.

Read-only on GitHub (one API call). The HQ page is public with no login, so it only links to each pull request:
approving and merging happen on GitHub, where the owner is logged in.

  python -m pipeline.pull_requests
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from datetime import datetime, timezone
from typing import Callable, List, Optional

API = "https://api.github.com"
KEY = "open_prs"


def log(msg: str) -> None:
    print(f"[prs] {msg}", file=sys.stderr, flush=True)


def fetch(repo: str, token: Optional[str] = None, opener: Callable = urllib.request.urlopen) -> List[dict]:
    """Open pull requests, newest first, in the shape HQ shows."""
    req = urllib.request.Request(f"{API}/repos/{repo}/pulls?state=open&per_page=20&sort=created&direction=desc")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("User-Agent", "senpai-hq")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with opener(req, timeout=30) as resp:
        items = json.loads(resp.read().decode())
    out = []
    for pr in items:
        review = reviews(repo, pr.get("number"), token, opener)
        body = pr.get("body") or ""
        out.append({
            "number": pr.get("number"),
            "title": str(pr.get("title") or "")[:140],
            "url": pr.get("html_url"),
            "opened": pr.get("created_at"),
            "draft": bool(pr.get("draft")),
            "by": ((pr.get("user") or {}).get("login") or ""),
            # Copilot fixes that touch Salesforce never merge themselves and still need a deploy after merging
            "salesforce": "Salesforce change" in body,
            "review": review,  # "approved", "changes" or None: HQ says "Approved - merge it"
        })
    return out


def reviews(repo: str, number, token: Optional[str] = None, opener: Callable = urllib.request.urlopen) -> Optional[str]:
    """Latest review per reviewer -> "changes" if anyone asked for changes, else "approved" if anyone approved."""
    try:
        req = urllib.request.Request(f"{API}/repos/{repo}/pulls/{number}/reviews?per_page=100")
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("User-Agent", "senpai-hq")
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        with opener(req, timeout=30) as resp:
            items = json.loads(resp.read().decode())
    except Exception:
        return None
    latest = {}
    for r in items if isinstance(items, list) else []:
        state = str(r.get("state") or "").upper()
        if state in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            latest[(r.get("user") or {}).get("login")] = state
    states = set(latest.values())
    return "changes" if "CHANGES_REQUESTED" in states else "approved" if "APPROVED" in states else None


def run(sf, repo: str, token: Optional[str] = None, opener: Callable = urllib.request.urlopen,
        now: Optional[datetime] = None) -> dict:
    value = {"updated_at": (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
             "repo": repo, "open": fetch(repo, token, opener)}
    sf.upsert("Agent_Playbook__c", "Key__c", KEY, {"Name": KEY, "Value__c": json.dumps(value, ensure_ascii=False)[:32000],
                                                   "Explanation__c": "Data written by GitHub (not a tunable setting)."})
    return value


def main(argv=None) -> int:
    from integrations.salesforce import SalesforceClient

    repo = os.environ.get("GITHUB_REPOSITORY") or "pratiks2003/anime-facts-automation"
    sf = SalesforceClient.from_env()
    if sf is None:
        log("no Salesforce credentials; skipped")
        return 0
    try:
        value = run(sf, repo, os.environ.get("GITHUB_TOKEN"))
        log(f"{len(value['open'])} open pull request(s) synced")
    except Exception as exc:  # never fail the job that hosts this step
        log(f"sync failed: {type(exc).__name__}: {str(exc)[:200]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
