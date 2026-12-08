"""Tell the HQ page that a merged Salesforce change is waiting to be deployed.

Pull requests merge themselves (owner, 8 Dec). CI can run our Python tests, but it has no org credentials, so it cannot
deploy Apex or check it compiles. Rather than guess, the guard records one owner item: what merged, and that the org is
still running the old version. It shows up in HQ -> Needs you and disappears when the item is resolved after the deploy.

  python -m pipeline.ci_note <file-with-changed-paths> <commit-sha>
"""

from __future__ import annotations

import os
import sys
from typing import List

ACTION = "Salesforce change merged"
REPO = "pratiks2003/anime-facts-automation"


def log(msg: str) -> None:
    print(f"[ci-note] {msg}", file=sys.stderr, flush=True)


def summary(files: List[str], sha: str, repo: str) -> str:
    kinds = {
        "classes": "Apex", "triggers": "Apex triggers", "aiAuthoringBundles": "the agent", "objects": "fields",
        "genAiPromptTemplates": "prompt templates", "lwc": "the HQ page", "permissionsets": "permissions",
        "staticresources": "editor capabilities",
    }
    touched = sorted({label for path in files for folder, label in kinds.items() if f"/{folder}/" in path})
    lines = [f"A merged change touches Salesforce ({', '.join(touched) or 'metadata'}), and the org is still running the "
             "old version until someone deploys it. Our Python tests passed; Apex is only compiled by a real deploy.",
             f"https://github.com/{repo}/commit/{sha}", ""]
    lines += [f"- {f}" for f in files[:20]]
    if len(files) > 20:
        lines.append(f"- ... and {len(files) - 20} more")
    lines.append("")
    lines.append("Deploy: sf project deploy start -o InstaAgent -d <paths> --test-level RunSpecifiedTests -t <TestClasses>")
    return "\n".join(lines)


def main(argv=None) -> int:
    from integrations.salesforce import SalesforceClient

    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        log("no file list given")
        return 0
    try:
        files = [line.strip() for line in open(argv[0], encoding="utf-8").read().splitlines() if line.strip()]
    except OSError as exc:
        log(f"cannot read the file list: {exc}")
        return 0
    if not files:
        log("no Salesforce files in this push")
        return 0
    sha = (argv[1] if len(argv) > 1 else "")[:40]
    sf = SalesforceClient.from_env()
    if sf is None:
        log("no Salesforce credentials; skipped")
        return 0
    try:
        sf.request("POST", "sobjects/Agent_Activity__c", {
            "Name": f"Deploy waiting: {sha[:7] or 'merged change'}"[:80],
            "Agent__c": "Ops",
            "Action__c": ACTION,
            "Details__c": summary(files, sha, os.environ.get("GITHUB_REPOSITORY") or REPO)[:30000],
            "Needs_Owner__c": True,
            "Severity__c": "warning",
        })
        log(f"HQ told: {len(files)} Salesforce file(s) waiting for a deploy")
    except Exception as exc:  # never fail the guard over a note
        log(f"could not write the note: {type(exc).__name__}: {str(exc)[:200]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
