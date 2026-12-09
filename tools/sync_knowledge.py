"""Keep the agents' knowledge in sync with knowledge/*.jsonl.

1. Anime_Knowledge__c: the newest 300 facts (the 5 MB org can't hold them all), bulk upserted. The agents' find_facts
   keyword search uses it; facts not refreshed for 30 days are removed by the nightly DataRetention job.
2. The Agentforce Data Library "Senpai_Knowledge" (Data Cloud, search by meaning): one .txt per show, replaced only
   when that show's facts changed. Managing a library needs an Agentforce-licensed user, which the integration
   user is not, so from GitHub this part is skipped quietly. Refresh it from an admin session with --cli.

  python -m tools.sync_knowledge            # GitHub: mirror facts (+ library if the user may manage it)
  python -m tools.sync_knowledge --cli      # laptop: library refresh through the logged-in sf CLI (admin)
  python -m tools.sync_knowledge --dry-run  # only show what would change

3. The agents' own libraries (knowledge/libraries/<Library>/): Senpai_Craft, Senpai_Platforms, Senpai_Learnings and
   Senpai_Audience. Each gets its seed .txt files plus the agents' notes from Agent_Lesson__c (add_knowledge /
   record_lesson), one file per topic. Lessons without a library go to Senpai_Learnings. Retired notes drop out.

4. The notes outlive the org. The 5 MB org cannot keep every note for years, so the daily knowledge job copies them into
   knowledge/libraries/<Library>/notes.jsonl in this repo (--archive-notes), pushes, and only then tells Salesforce
   which notes are safe (--mark-archived). The nightly DataRetention job deletes old notes only up to that point, and
   the libraries are always built from the archive plus the live notes, so a note deleted from the org stays searchable.

  python -m tools.sync_knowledge --archive-notes --stamp-file out.txt   # write the archive, save the safe-up-to time
  python -m tools.sync_knowledge --mark-archived 2026-12-10T08:00:00Z   # after the push: tell Salesforce
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import Callable, Dict, List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from integrations.salesforce import SalesforceClient  # noqa: E402
from rag.knowledge import load_knowledge  # noqa: E402

LIBRARY_ID = os.environ.get("SF_KNOWLEDGE_LIBRARY_ID", "1JDgK000009eCJpWAM")
API = "v67.0"  # data-library file endpoints need v67+


def log(msg: str) -> None:
    print(f"[knowledge-sync] {msg}", file=sys.stderr, flush=True)


def file_name(anime: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in anime).strip("_")[:60] + ".txt"


def build_documents(records: List[dict]) -> Dict[str, bytes]:
    """file name -> document text (same layout the library was created with)."""
    by = defaultdict(list)
    for r in records:
        by[r["anime"]].append(r)
    docs = {}
    for anime, recs in sorted(by.items()):
        lines = [f"# {anime} - verified facts (Senpai Secrets knowledge base)", "",
                 "Every fact below was verified against a quoted source. Canon status tells you whether it is canon, "
                 "a fan theory or non-canon.", ""]
        for r in sorted(recs, key=lambda r: r["id"]):
            lines += [f"## {r['id']}: {r.get('title', '')}", r["content"], "",
                      f"- characters: {', '.join(r.get('characters') or []) or '-'}",
                      f"- category: {r.get('category')} | canon status: {r.get('canon_status')} | spoiler level: {r.get('spoiler_level')}",
                      f"- source: {r.get('source_url')}", ""]
        docs[file_name(anime)] = "\n".join(lines).encode("utf-8")
    return docs


def fact_rows(records: List[dict], anime_ids: Dict[str, str]) -> List[dict]:
    rows = []
    for f in records:
        if str(f["id"]).startswith("NEWS-"):
            continue
        row = {
            "attributes": {"type": "Anime_Knowledge__c"}, "Knowledge_Id__c": f["id"], "Name": f["title"][:80],
            "Content__c": f["content"][:2000], "Characters__c": ", ".join(f.get("characters") or [])[:255],
            "Category__c": f.get("category"), "Canon_Status__c": f.get("canon_status"),
            "Spoiler_Level__c": f.get("spoiler_level"), "Source_URL__c": f.get("source_url"),
            "Verified__c": bool(f.get("verified")),
            "Verification_Method__c": "Automatic" if "auto-verified" in (f.get("notes") or "") else "Manual",
            "Last_Verified_Date__c": f.get("last_reviewed"),
        }
        if str(f.get("anime", "")).lower() in anime_ids:
            row["Anime__c"] = anime_ids[f["anime"].lower()]
        rows.append(row)
    return rows


SALESFORCE_CAP = 300  # the 5 MB org keeps only the newest facts; Data 360 + GitHub hold all of them


def newest(records: List[dict], cap: int = SALESFORCE_CAP) -> List[dict]:
    """Newest facts first: by last review date, then by position in the knowledge files (appended = newer)."""
    ranked = sorted(enumerate(records), key=lambda p: (str(p[1].get("last_reviewed") or ""), p[0]), reverse=True)
    return [r for _, r in ranked[:cap]]


def mirror_facts(sf, records: List[dict]) -> int:
    """The newest facts -> Anime_Knowledge__c (find_facts), 200 per call. Older ones age out (nightly cleanup)."""
    anime_ids = {r["Name"].lower(): r["Id"] for r in sf.query("SELECT Id, Name FROM Anime__c")}
    rows = fact_rows(newest(records), anime_ids)
    done = 0
    for i in range(0, len(rows), 200):
        chunk = rows[i:i + 200]
        result = sf.request("PATCH", "composite/sobjects/Anime_Knowledge__c/Knowledge_Id__c",
                            {"allOrNone": False, "records": chunk}) or []
        for r, row in zip(result, chunk):
            if r.get("success"):
                done += 1
            else:
                log(f"fact {row['Knowledge_Id__c']} not mirrored: {r.get('errors')}")
    return done


class Library:
    def __init__(self, sf, library_id: str = LIBRARY_ID, opener: Callable = urllib.request.urlopen):
        self.sf, self.base, self.opener = sf, f"einstein/data-libraries/{library_id}", opener

    def files(self) -> Dict[str, dict]:
        data = self.sf.request("GET", f"{self.base}/files?pageSize=200", version=API) or {}
        return {f["fileName"]: f for f in data.get("files") or []}

    def delete(self, file_id: str) -> None:
        self.sf.request("DELETE", f"{self.base}/files/{file_id}", version=API)

    def add(self, docs: Dict[str, bytes], first: bool = False) -> None:
        """Upload files. The first upload to an empty library goes to /indexing (that also builds its retriever)."""
        names = list(docs)
        resp = self.sf.request("POST", f"{self.base}/file-upload-urls", {"files": [{"fileName": n} for n in names]},
                               version=API) or {}
        entries = resp.get("uploadUrls") or []
        if len(entries) != len(names):
            raise RuntimeError(f"expected {len(names)} upload URLs, got {len(entries)}")
        uploaded = []
        for name, entry in zip(names, entries):
            req = urllib.request.Request(entry["uploadUrl"], data=docs[name], method="PUT")
            for k, v in (entry.get("headers") or {}).items():
                req.add_header(k, v)
            with self.opener(req, timeout=120) as r:
                if r.status >= 300:
                    raise RuntimeError(f"upload of {name} failed: HTTP {r.status}")
            uploaded.append({"filePath": entry["filePath"], "fileSize": len(docs[name])})
        self.sf.request("POST", f"{self.base}/{'indexing' if first else 'files'}", {"uploadedFiles": uploaded}, version=API)


class CliSalesforce:
    """Salesforce REST through the logged-in sf CLI (admin session on a laptop; the token is never read)."""

    def __init__(self, org: str = "InstaAgent"):
        self.org = org

    def request(self, method, path, payload=None, attempts=1, base="data", version="v64.0"):
        prefix = "/services/apexrest" if base == "apexrest" else f"/services/data/{version}"
        cmd = ["sf", "api", "request", "rest", f"{prefix}/{path}", "--method", method, "-o", self.org]
        body = None
        if payload is not None:
            body = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
            json.dump(payload, body)
            body.close()
            cmd += ["--body", "@" + body.name]
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, check=False).stdout.strip()
        finally:
            if body:
                os.unlink(body.name)
        data = json.loads(out) if out else None
        if isinstance(data, list) and data and isinstance(data[0], dict) and "errorCode" in data[0]:
            raise RuntimeError(f"{method} {path}: {data[0]['errorCode']} {data[0].get('message')}")
        return data

    def query(self, soql: str) -> List[dict]:
        import urllib.parse

        return (self.request("GET", f"query?q={urllib.parse.quote(soql)}") or {}).get("records", [])


def plan(docs: Dict[str, bytes], existing: Dict[str, dict]) -> Dict[str, List[str]]:
    """Changed = new show, or size differs (any added / edited fact changes the size in practice)."""
    new = [n for n in docs if n not in existing]
    changed = [n for n in docs if n in existing and int(existing[n].get("fileSize") or -1) != len(docs[n])]
    return {"new": new, "changed": changed}


LIBRARIES_DIR = ROOT / "knowledge" / "libraries"


def library_ids() -> Dict[str, str]:
    try:
        return json.loads((LIBRARIES_DIR / "libraries.json").read_text())
    except (OSError, ValueError):
        return {}


def slug(text: str) -> str:
    out = "".join(c if c.isalnum() else "-" for c in str(text or "").lower()).strip("-")
    while "--" in out:
        out = out.replace("--", "-")
    return out[:60] or "general"


def library_documents(name: str, notes: List[dict], root: Path = LIBRARIES_DIR) -> Dict[str, bytes]:
    """Seed files of one library + its agent notes (one "agent-notes-<topic>.txt" per topic)."""
    docs = {f.name: f.read_bytes() for f in sorted((root / name).glob("*.txt"))}
    if name == "Senpai_Learnings" and root == LIBRARIES_DIR and COVERED_FILE.exists():
        docs["covered-topics.txt"] = covered_document()
    by_topic = defaultdict(list)
    for n in notes:
        lib = n.get("Library__c") or "Senpai_Learnings"
        if lib == name and (n.get("Lesson__c") or "").strip():
            by_topic[slug(n.get("Topic__c") or n.get("Area__c") or "general")].append(n)
    for topic, rows in sorted(by_topic.items()):
        lines = [f"# {name} / {topic} - notes the agents wrote from their own results", "",
                 "Hypotheses and lessons from our channel. Newer notes can overrule older ones; check the evidence.", ""]
        for r in rows:
            lines += [f"## {str(r.get('CreatedDate') or '')[:10]} by {r.get('Recorded_By__c') or 'agent'}"
                      + (f" (Reel {r['Source_Reel__c']})" if r.get("Source_Reel__c") else ""), r["Lesson__c"].strip(), ""]
        docs[f"agent-notes-{topic}.txt"] = "\n".join(lines).encode("utf-8")
    return docs


NOTE_FIELDS = ["Id", "CreatedDate", "Library__c", "Topic__c", "Area__c", "Lesson__c", "Recorded_By__c", "Source_Reel__c"]
ARCHIVE_FILE = "notes.jsonl"


def agent_notes(sf) -> List[dict]:
    return sf.query(f"SELECT {', '.join(NOTE_FIELDS)} "
                    "FROM Agent_Lesson__c WHERE Active__c = true ORDER BY CreatedDate ASC LIMIT 2000") or []


def retired_note_ids(sf) -> set:
    return {r["Id"] for r in (sf.query("SELECT Id FROM Agent_Lesson__c WHERE Active__c = false LIMIT 2000") or [])}


def note_library(note: dict) -> str:
    return note.get("Library__c") or "Senpai_Learnings"


def archived_notes(root: Path = LIBRARIES_DIR) -> List[dict]:
    """Every note saved in the repo, all libraries, oldest first."""
    rows = []
    for f in sorted(root.glob(f"*/{ARCHIVE_FILE}")):
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
    return sorted(rows, key=lambda r: r.get("CreatedDate") or "")


def all_notes(live: List[dict], root: Path = LIBRARIES_DIR) -> List[dict]:
    """Archive + live notes, one per Id (the live copy wins), oldest first."""
    by_id = {r.get("Id") or f"a{i}": r for i, r in enumerate(archived_notes(root))}
    for r in live:
        by_id[r.get("Id") or f"l{len(by_id)}"] = r
    return sorted(by_id.values(), key=lambda r: r.get("CreatedDate") or "")


COVERED_FILE = ROOT / "knowledge" / "ledger" / "covered.jsonl"


def published_reels(sf) -> List[dict]:
    return sf.query("SELECT External_Id__c, CreatedDate, Anime__r.Name, Topic__c, Knowledge_Ids__c FROM Anime_Content__c "
                    "WHERE Status__c = 'Published' AND Topic__c != null ORDER BY CreatedDate ASC LIMIT 2000") or []


def archive_covered(rows: List[dict], path: Path = COVERED_FILE) -> int:
    """Add every published Reel to the repo ledger knowledge/ledger/covered.jsonl (never removed). Returns how many were new.

    The repeat check and the Planner's memory must outlive the org, which keeps Reels only ~120 days."""
    known = set()
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    for line in lines:
        try:
            known.add(json.loads(line)["id"])
        except (ValueError, KeyError):
            pass
    new = []
    for r in rows:
        rid = r.get("External_Id__c")
        if not rid or rid in known:
            continue
        known.add(rid)
        new.append(json.dumps({"id": rid, "date": str(r.get("CreatedDate") or "")[:10],
                               "show": ((r.get("Anime__r") or {}).get("Name")) or "", "topic": r.get("Topic__c") or "",
                               "facts": [k.strip() for k in (r.get("Knowledge_Ids__c") or "").split(",") if k.strip()]},
                              ensure_ascii=False, sort_keys=True))
    if new:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write("".join(n + "\n" for n in new))
    return len(new)


def covered_document(path: Path = COVERED_FILE) -> bytes:
    """Senpai_Learnings/covered-topics.txt: every story we already told, by show, newest first, so the Planner's
    search finds it long after the 30-day list in its brief."""
    by_show = defaultdict(list)
    for line in (path.read_text(encoding="utf-8").splitlines() if path.exists() else []):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        by_show[r.get("show") or "?"].append(r)
    out = ["# Stories we already told (every published Reel)", "",
           "A new Reel must not retell one of these: not the same story, not the same facts under a new title.", ""]
    for show in sorted(by_show):
        out += [f"## {show} - already covered"]
        for r in sorted(by_show[show], key=lambda r: r.get("date") or "", reverse=True):
            out.append(f"- {r.get('date')}: {r.get('topic')} (facts {', '.join(r.get('facts') or []) or '-'})")
        out.append("")
    return "\n".join(out).encode("utf-8")


def archive_notes(live: List[dict], retired: set, root: Path = LIBRARIES_DIR) -> str:
    """Add the live notes to each library's notes.jsonl and drop retired ones. Returns the newest CreatedDate now saved
    (every live note up to it is in the archive), or "" when there are none."""
    newest = ""
    libraries = {note_library(n) for n in live} | {f.parent.name for f in root.glob(f"*/{ARCHIVE_FILE}")}
    for name in sorted(libraries):
        path = root / name / ARCHIVE_FILE
        rows = {}
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    r = json.loads(line)
                    rows[r["Id"]] = r
        for n in live:
            if note_library(n) == name and n.get("Id") and (n.get("Lesson__c") or "").strip():
                rows[n["Id"]] = {k: n.get(k) for k in NOTE_FIELDS}
        for rid in retired:
            rows.pop(rid, None)
        text = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n"
                       for r in sorted(rows.values(), key=lambda r: (r.get("CreatedDate") or "", r["Id"])))
        if rows or path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.exists() or path.read_text(encoding="utf-8") != text:
                path.write_text(text, encoding="utf-8")
    for n in live:
        newest = max(newest, n.get("CreatedDate") or "")
    return newest


def sync_library(lib: "Library", name: str, docs: Dict[str, bytes], dry_run: bool = False) -> None:
    existing = lib.files()
    todo = plan(docs, existing)
    gone = [n for n in existing if n not in docs]
    log(f"{name}: {len(docs)} files locally, {len(existing)} in the library; new: {todo['new'] or '-'}; "
        f"changed: {todo['changed'] or '-'}; removed: {gone or '-'}")
    if dry_run:
        return
    if todo["new"]:
        lib.add({n: docs[n] for n in todo["new"]}, first=not existing)
    for n in todo["changed"]:
        lib.delete(existing[n]["fileId"])
        lib.add({n: docs[n]})
    for n in gone:
        lib.delete(existing[n]["fileId"])


def sync_agent_libraries(sf, dry_run: bool = False, opener: Callable = urllib.request.urlopen) -> None:
    try:
        notes = agent_notes(sf)
    except Exception as exc:
        log(f"agent notes not readable ({str(exc)[:120]}); syncing seed files only")
        notes = []
    for name, library_id in library_ids().items():
        try:
            sync_library(Library(sf, library_id, opener), name, library_documents(name, all_notes(notes)), dry_run)
        except Exception as exc:
            log(f"{name}: library sync failed ({str(exc)[:160]})")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--cli", action="store_true", help="use the logged-in sf CLI (admin) instead of env credentials")
    ap.add_argument("--archive-notes", action="store_true", help="only copy the agents' notes into the repo archive")
    ap.add_argument("--stamp-file", help="with --archive-notes: write the safe-up-to time here")
    ap.add_argument("--mark-archived", metavar="TIME", help="tell Salesforce every note up to TIME is in the repo")
    args = ap.parse_args(argv)
    if args.archive_notes or args.mark_archived:
        sf = CliSalesforce() if args.cli else SalesforceClient.from_env()
        if sf is None:
            log("Salesforce credentials missing; notes not archived")
            return 0
        if args.mark_archived:
            sf.request("POST", "insta/ops/notes-archived", {"through": args.mark_archived}, attempts=2, base="apexrest")
            log(f"Salesforce told: notes up to {args.mark_archived} are in the repo")
            return 0
        through = archive_notes(agent_notes(sf), retired_note_ids(sf))
        log(f"notes archived up to {through or '-'}")
        try:
            log(f"{archive_covered(published_reels(sf))} published Reel(s) added to knowledge/ledger/covered.jsonl")
        except Exception as exc:
            log(f"covered ledger not updated ({str(exc)[:120]})")
        if args.stamp_file:
            Path(args.stamp_file).write_text(through, encoding="utf-8")
        return 0
    records = load_knowledge()
    docs = build_documents(records)
    sf = CliSalesforce() if args.cli else SalesforceClient.from_env()
    if sf is None:
        log("Salesforce credentials missing; nothing synced")
        return 0
    if not args.dry_run:
        try:
            log(f"{mirror_facts(sf, records)} of {len(records)} facts mirrored to Anime_Knowledge__c (find_facts)")
        except Exception as exc:
            log(f"fact mirror failed: {exc}")
    sync_agent_libraries(sf, args.dry_run)
    lib = Library(sf)
    try:
        existing = lib.files()
    except Exception as exc:
        log(f"Data Cloud library not reachable for this user ({str(exc)[:120]}); skipped - find_facts is current")
        return 0
    todo = plan(docs, existing)
    log(f"{len(docs)} shows locally, {len(existing)} in the library; new: {todo['new'] or '-'}; changed: {todo['changed'] or '-'}")
    if args.dry_run or not (todo["new"] or todo["changed"]):
        return 0
    try:
        if todo["new"]:
            lib.add({n: docs[n] for n in todo["new"]})
        for n in todo["changed"]:  # one show at a time so a failure never leaves several shows missing
            lib.delete(existing[n]["fileId"])
            lib.add({n: docs[n]})
    except Exception as exc:
        log(f"library refresh failed: {exc}")
        return 0
    log("library updated; Data Cloud re-indexes in the background (a few minutes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
