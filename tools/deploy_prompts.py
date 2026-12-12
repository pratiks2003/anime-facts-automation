"""Deploy the Prompt Builder agent templates and activate their latest versions.

Published template versions are immutable: redeploying an existing versionIdentifier keeps
the OLD text. So for every template whose local <content> differs from the org's active
version we drop the versionIdentifier (Salesforce then creates a new version), deploy,
retrieve to learn the new ids, set activeVersionIdentifier to the newest, and deploy again.

  python tools/deploy_prompts.py [--org InstaAgent]
"""

from __future__ import annotations

import argparse
import html
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "force-app" / "main" / "default" / "genAiPromptTemplates"
TMP = ROOT / "output" / "prompt_retrieve"


def sf(*args: str) -> str:
    env = dict(os.environ, SF_SKIP_NEW_VERSION_CHECK="true")
    result = subprocess.run(["sf", *args], capture_output=True, text=True, env=env, cwd=ROOT)
    if result.returncode != 0:
        raise SystemExit(f"sf {' '.join(args[:3])} failed:\n{result.stdout[-1500:]}\n{result.stderr[-1500:]}")
    return result.stdout


def retrieve(org: str, names) -> dict:
    """{name: xml} for templates that exist in the org."""
    shutil.rmtree(TMP, ignore_errors=True)
    env = dict(os.environ, SF_SKIP_NEW_VERSION_CHECK="true")
    subprocess.run(["sf", "project", "retrieve", "start", "--target-org", org, "--output-dir", str(TMP.relative_to(ROOT)),
                    "--wait", "10", *sum((["--metadata", f"GenAiPromptTemplate:{n}"] for n in names), [])],
                   capture_output=True, text=True, env=env, cwd=ROOT)
    found = {}
    for name in names:
        hit = next(TMP.rglob(f"{name}.genAiPromptTemplate-meta.xml"), None)
        if hit:
            found[name] = hit.read_text()
    return found


def versions(xml: str):
    """[(versionIdentifier, content + model)] in file order. The model counts as content: changing only
    <primaryModel> must also create a new version."""
    out = []
    for block in re.findall(r"<templateVersions>(.*?)</templateVersions>", xml, re.S):
        vid = re.search(r"<versionIdentifier>([^<]+)</versionIdentifier>", block)
        content = re.search(r"<content>(.*?)</content>", block, re.S)
        model = re.search(r"<primaryModel>([^<]+)</primaryModel>", block)
        text = (html.unescape(content.group(1)) if content else "").strip()
        out.append((vid.group(1) if vid else None, text + "\n#model=" + (model.group(1) if model else "")))
    return out


def active_content(xml: str) -> str:
    """The active version's text, or "" when none is active (a deploy that stopped halfway leaves the
    new version published but inactive, and the writer then fails with "No active template version")."""
    active = re.search(r"<activeVersionIdentifier>([^<]+)</activeVersionIdentifier>", xml)
    for vid, content in versions(xml):
        if active and vid == active.group(1):
            return content
    return ""


def local_content(xml: str) -> str:
    vs = versions(xml)
    return vs[-1][1] if vs else ""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--org", default="InstaAgent")
    args = parser.parse_args()
    files = {p.name.split(".")[0]: p for p in SRC.glob("*.genAiPromptTemplate-meta.xml")}
    org = retrieve(args.org, list(files))

    changed, inactive = [], []
    for name, path in files.items():
        xml = path.read_text()
        if name in org and local_content(xml).strip() == active_content(org[name]).strip():
            continue  # identical to what's live
        if name in org and any(local_content(xml).strip() == c.strip() for _, c in versions(org[name])):
            inactive.append(name)  # the text is already a version in the org, just not the active one
            continue
        # keep only the newest local version block, without an identifier -> Salesforce creates a new version
        blocks = re.findall(r"\s*<templateVersions>.*?</templateVersions>", xml, re.S)
        newest = re.sub(r"\s*<versionIdentifier>[^<]*</versionIdentifier>", "", blocks[-1])
        xml = re.sub(r"\s*<templateVersions>.*?</templateVersions>", "", xml, flags=re.S)
        xml = re.sub(r"\s*<activeVersionIdentifier>[^<]*</activeVersionIdentifier>", "", xml)
        xml = xml.replace("    <type>", newest.lstrip("\n") + "\n    <type>", 1)
        path.write_text(xml)
        changed.append(name)
    if not changed and not inactive:
        print("all templates already live")
        return 0
    if changed:
        print("new versions for:", ", ".join(changed))
        sf("project", "deploy", "start", "--target-org", args.org, "--source-dir", str(SRC), "--wait", "20")
        org.update(retrieve(args.org, changed))
    for name in changed + inactive:
        xml = org[name]
        wanted = local_content(files[name].read_text()).strip()
        latest = [vid for vid, c in versions(xml) if c.strip() == wanted][-1:] or [versions(xml)[-1][0]]
        latest = latest[0]
        xml = re.sub(r"\s*<activeVersionIdentifier>[^<]*</activeVersionIdentifier>", "", xml)
        xml = xml.replace("    <description>", f"    <activeVersionIdentifier>{latest}</activeVersionIdentifier>\n    <description>", 1)
        files[name].write_text(xml)
        print(f"  {name}: activating {latest[-12:]} ({len(versions(xml))} versions)")
    sf("project", "deploy", "start", "--target-org", args.org, "--source-dir", str(SRC), "--wait", "20")
    left = [n for n, x in retrieve(args.org, changed + inactive).items() if not active_content(x)]
    if left:
        raise SystemExit(f"still no active version for: {', '.join(left)} - run this again")
    shutil.rmtree(TMP, ignore_errors=True)
    print("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
