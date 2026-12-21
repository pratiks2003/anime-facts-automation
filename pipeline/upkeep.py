"""Long-term upkeep: notice what is wearing out before it breaks, and route it to whoever can fix it.

Why (21 Dec 2026, owner: "fix it so it works without our intervention for years"): failures come from three places,
and each needs a different answer.
- Our own data or code breaks (20 Dec: duplicate ids stopped every Reel). A workflow then fails run after run.
- The world moves: GitHub deprecates a runtime, Meta retires an API version, a model id is shut down. GitHub and the
  APIs warn months ahead, in places nobody reads.
- A login only a person can renew (a revoked YouTube token).
- GitHub switches off scheduled workflows after 60 quiet days (public repos): turned back on here.

Each check returns Finding(kind, title, details). kind "code" = a code change can fix it: filed as an improvement
request, which the hourly ReelScheduler hands to Copilot (copilot-fix.yml -> tests -> self-merging PR). kind "owner" =
only a person can (a login): an owner note on HQ with exactly what to do. Every check is read-only and never raises:
upkeep must not become a new way to fail.

    python -m pipeline.upkeep          (also runs inside pipeline.health, daily)
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.request
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

STREAK = 3              # this many failed runs in a row of one workflow = broken, not bad luck
LOOKBACK_RUNS = 100     # recent runs read for streaks
WARN_RUNS = 15          # recent runs whose warnings are read
WARN_WORDS = ("deprecat", "will be removed", "no longer supported", "end of life", "will stop working", "retire")


@dataclass
class Finding:
    kind: str        # "code" or "owner"
    title: str       # short and stable: the same problem keeps the same title (it is the dedupe key)
    details: str


def log(msg: str) -> None:
    print(f"[upkeep] {msg}", file=sys.stderr, flush=True)


# ---------- GitHub (read-only, with the run's own GITHUB_TOKEN) ----------

def _gh(path: str, raw: bool = False, opener=urllib.request.urlopen):
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN", "")
    if not repo or not token:
        return None
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/{path}", headers={
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28"})
    with opener(req, timeout=30) as resp:
        body = resp.read()
    return body.decode("utf-8", "replace") if raw else json.loads(body)


def failure_streaks(runs: List[dict], error_of: Callable[[dict], str]) -> List[Finding]:
    """A workflow whose last STREAK finished runs all failed. `runs` newest first, as the API lists them."""
    by_flow: Dict[str, List[dict]] = {}
    for r in runs:
        if r.get("status") == "completed" and r.get("conclusion") in ("success", "failure", "timed_out"):
            by_flow.setdefault(r.get("name") or "?", []).append(r)
    found = []
    for name, rs in by_flow.items():
        last = rs[:STREAK]
        if len(last) == STREAK and all(r["conclusion"] != "success" for r in last):
            error = error_of(last[0]) or "no error line found in the log"
            found.append(Finding("code", f"Workflow failing: {name}"[:80], (
                f"The last {STREAK} runs of the GitHub workflow '{name}' all failed (newest {last[0].get('html_url', '')}).\n"
                f"Error in the newest run:\n{error}\n"
                "Find the cause and fix it at the root so this kind of failure cannot stop the channel again; add a test.")))
    return found


ERROR_LINE = re.compile(r"(FAILED .*|\w+(Error|Exception): .*|##\[error\].*)")


def error_excerpt(log_text: str) -> str:
    lines = [m.group(0).strip() for m in map(ERROR_LINE.search, log_text.splitlines()) if m]
    lines = [ln for ln in lines if "Process completed with exit code" not in ln]
    return "\n".join(lines[:6])[:1500]


def _run_error(run: dict) -> str:
    try:
        jobs = _gh(f"actions/runs/{run['id']}/jobs") or {}
        for job in jobs.get("jobs", []):
            if job.get("conclusion") == "failure":
                return error_excerpt(_gh(f"actions/jobs/{job['id']}/logs", raw=True) or "")
    except Exception as exc:  # noqa: BLE001 - upkeep never fails
        log(f"could not read the log of run {run.get('id')}: {exc}")
    return ""


def deprecation_warnings(annotations: List[dict]) -> List[Finding]:
    """Warnings GitHub (or an action) put on our runs that say something will stop working."""
    seen, found = set(), []
    for a in annotations:
        msg = (a.get("message") or "").strip()
        if a.get("annotation_level") not in ("warning", "failure") or not any(w in msg.lower() for w in WARN_WORDS):
            continue
        key = re.sub(r"\s+", " ", msg)[:120]
        if key in seen:
            continue
        seen.add(key)
        title = "GitHub warns: " + re.sub(r"[^\w .:-]", "", msg.splitlines()[0])[:66]
        found.append(Finding("code", title[:80], (
            "GitHub Actions put this warning on our recent runs; it means something will stop working:\n"
            f"{msg[:1500]}\nUpdate the workflows/code so the warning goes away before the deadline, without changing "
            "what the workflows do; pin any action to a full commit SHA as the other steps are.")))
    return found


def _annotations() -> List[dict]:
    out: List[dict] = []
    runs = (_gh(f"actions/runs?per_page={WARN_RUNS}") or {}).get("workflow_runs", [])
    for run in runs:
        try:
            for job in (_gh(f"actions/runs/{run['id']}/jobs") or {}).get("jobs", []):
                out += _gh(f"check-runs/{job['id']}/annotations") or []
        except Exception as exc:  # noqa: BLE001
            log(f"could not read the warnings of run {run.get('id')}: {exc}")
    return out


# ---------- logins only a person can renew ----------

def youtube_login(get_token: Optional[Callable[[], Optional[str]]] = None) -> List[Finding]:
    if not os.environ.get("YT_REFRESH_TOKEN") and get_token is None:
        return []
    try:
        if get_token is None:
            from integrations.youtube import access_token as get_token
        if get_token():
            return []
        why = "no access token came back"
    except Exception as exc:  # noqa: BLE001
        why = str(exc)[:300]
    if "invalid_grant" not in why and "401" not in why and "no access token" not in why:
        log(f"YouTube login check inconclusive ({why}); not raising an alarm")
        return []
    return [Finding("owner", "YouTube login expired", (
        f"YouTube refused our saved login ({why}), so Shorts cannot be uploaded. On the Mac run "
        "`python tools/youtube_auth.py`, sign in as the channel, and paste the new refresh token into the GitHub secret "
        "YT_REFRESH_TOKEN."))]


def graph_version_age(today=None) -> List[Finding]:
    """Meta guarantees each Graph API version two years, then moves old calls to a newer one without warning."""
    import datetime as dt
    from integrations.instagram import API_VERSION_RELEASED, DEFAULT_API_VERSION

    today = today or dt.date.today()
    age = (today - dt.date.fromisoformat(API_VERSION_RELEASED)).days
    if age < 548:
        return []
    return [Finding("owner", f"Meta API version {DEFAULT_API_VERSION} is getting old", (
        f"Our Instagram/Facebook calls are pinned to Graph API {DEFAULT_API_VERSION}, released {API_VERSION_RELEASED} "
        f"({age // 30} months ago). Meta keeps a version for at least two years, then moves calls to a newer one, which "
        "can change behaviour without warning. Ask Claude to move integrations/instagram.py and facebook.py to the "
        "current version (Meta's changelog lists it) and run the tests."))]


def reenable_workflows(api=None) -> List[str]:
    """GitHub turns off scheduled workflows in a public repo after 60 days without repository activity. Turn back on
    any workflow GitHub disabled that way (never one a person disabled on purpose)."""
    api = api or _gh_call
    turned_on = []
    for wf in (api("GET", "actions/workflows?per_page=100") or {}).get("workflows", []):
        if wf.get("state") == "disabled_inactivity":
            api("PUT", f"actions/workflows/{wf['id']}/enable")
            turned_on.append(wf.get("name") or str(wf["id"]))
    for name in turned_on:
        log(f"turned back on: {name} (GitHub had disabled it for inactivity)")
    return turned_on


def _gh_call(method: str, path: str):
    if method == "GET":
        return _gh(path)
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN", "")
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/{path}", method=method, headers={
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        resp.read()
    return None


# ---------- routing ----------

def check() -> List[Finding]:
    found: List[Finding] = []
    try:
        runs = (_gh(f"actions/runs?per_page={LOOKBACK_RUNS}") or {}).get("workflow_runs", [])
        found += failure_streaks(runs, _run_error)
    except Exception as exc:  # noqa: BLE001
        log(f"failure streak check skipped: {exc}")
    try:
        found += deprecation_warnings(_annotations())
    except Exception as exc:  # noqa: BLE001
        log(f"warning check skipped: {exc}")
    try:
        reenable_workflows()
    except Exception as exc:  # noqa: BLE001
        log(f"workflow re-enable skipped: {exc}")
    found += youtube_login()
    try:
        found += graph_version_age()
    except Exception as exc:  # noqa: BLE001
        log(f"API version check skipped: {exc}")
    return found


IMPROVEMENT = "Improvement request"   # ShowrunnerRequestImprovement.ACTION: ReelScheduler hands these to Copilot


def route(sf, findings: List[Finding]) -> None:
    """File each finding once: a code fix as an improvement request, a login as an owner note. Still-open ones with the
    same title are not filed again (the daily check would otherwise pile up copies)."""
    for f in findings:
        log(f"{f.kind}: {f.title}")
        if sf is None:
            continue
        try:
            action = IMPROVEMENT if f.kind == "code" else "Health check"
            title = f.title.replace("'", "")
            open_ = sf.query("SELECT Id FROM Agent_Activity__c WHERE Action__c = '%s' AND Name = '%s' "
                             "AND Resolved__c = false LIMIT 1" % (action, title))
            if open_:
                continue
            sf.request("POST", "sobjects/Agent_Activity__c", {
                "Name": title, "Agent__c": "Ops", "Action__c": action,
                "Details__c": (title + "\n" + f.details)[:5000],
                "Needs_Owner__c": f.kind == "owner", "Severity__c": "warning" if f.kind == "owner" else "info"})
        except Exception as exc:  # noqa: BLE001
            log(f"could not file '{f.title}': {exc}")


def main(argv=None) -> int:
    from integrations.salesforce import SalesforceClient

    if "--reenable-only" in (argv if argv is not None else sys.argv[1:]):
        try:
            reenable_workflows()
        except Exception as exc:  # noqa: BLE001
            log(f"workflow re-enable skipped: {exc}")
        return 0
    findings = check()
    try:
        sf = SalesforceClient.from_env()
    except Exception as exc:  # noqa: BLE001
        log(f"Salesforce unavailable ({exc}); findings only logged")
        sf = None
    route(sf, findings)
    if not findings:
        log("nothing wearing out")
    return 0


if __name__ == "__main__":
    sys.exit(main())
