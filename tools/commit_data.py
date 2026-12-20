"""Commit the data a workflow run produced (knowledge, caches, picture shelves) without ever failing on a clash.

Why (13 Dec 2026): 16 of 83 failed Reel runs in 30 hours rendered fine and then died in "Commit new verified
knowledge": two runs had both updated knowledge/season.json, `git pull --rebase` stopped on the conflict, and the next
two tries said "Pulling is not possible because you have unmerged files". The Reel was made; the job was red and the
run's new knowledge was lost.

Now: keep this run's version of every changed data file, move to the newest main, and merge each file with what is
there: JSON objects key by key, lists of records by their id, .jsonl line by line. This run's entries win, the other
run's entries are kept. Then commit and push; if someone pushed in between, do it again (up to 6 times).

    python -m tools.commit_data -m "message" knowledge/ assets/picture_memory/ ...
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

ID_KEYS = ("id", "anilist_id", "h", "key", "url", "name")
TRIES = 6


def git(*args: str, check: bool = True) -> str:
    out = subprocess.run(["git", *args], capture_output=True, text=True)
    if check and out.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {out.stderr.strip()[:300]}")
    return out.stdout


def changed(paths: List[str]) -> List[str]:
    """Files under `paths` that differ from HEAD (new, changed or deleted)."""
    out = git("status", "--porcelain", "--untracked-files=all", "--", *paths)
    files = []
    for line in out.splitlines():
        name = line[3:].strip().strip('"')
        if " -> " in name:
            name = name.split(" -> ", 1)[1]
        files.append(name)
    return files


MISSING = object()


def merge(base, theirs, ours):
    """Three-way merge of JSON values. Whatever this run did not change takes main's newest value; what it changed
    wins; keys and records only one side added are kept."""
    if ours == base or ours is theirs:
        return theirs
    if theirs == base:
        return ours
    if isinstance(theirs, dict) and isinstance(ours, dict):
        b = base if isinstance(base, dict) else {}
        out = {}
        for k in list(theirs) + [k for k in ours if k not in theirs]:
            v = merge(b.get(k, MISSING), theirs.get(k, MISSING), ours.get(k, MISSING))
            if v is not MISSING:
                out[k] = v
        return out
    if isinstance(theirs, list) and isinstance(ours, list):
        b = base if isinstance(base, list) else []
        key = _id_key(theirs + ours + b) if (theirs or ours) else None
        if key is None:   # the same list as a set: both sides' new entries
            return theirs + [x for x in ours if x not in theirs and x not in b]
        bi, ti, oi = ({x[key]: x for x in xs} for xs in (b, theirs, ours))
        out = []
        for k in list(ti) + [k for k in oi if k not in ti]:
            v = merge(bi.get(k, MISSING), ti.get(k, MISSING), oi.get(k, MISSING))
            if v is not MISSING:
                out.append(v)
        return out
    return ours


def _id_key(items: list) -> Optional[str]:
    if not items or not all(isinstance(x, dict) for x in items):
        return None
    for k in ID_KEYS:
        if all(k in x and isinstance(x[k], (str, int)) for x in items):
            return k
    return None


def merge_text(path: str, base: Optional[str], theirs: Optional[str], ours: Optional[str]) -> Optional[str]:
    """The merged content of one file (None = delete it)."""
    if ours is None or theirs is None:
        return ours
    if path.endswith(".jsonl"):
        # 20 Dec 2026: two desk runs wrote the same ids (AS-013..018) in different words; a line-by-line merge kept
        # both, and the duplicate ids failed every Reel. Records with an id are matched by id; this run's wins.
        def rid(ln: str):
            try:
                v = json.loads(ln)
            except ValueError:
                return None
            return v.get("id") if isinstance(v, dict) and isinstance(v.get("id"), (str, int)) else None
        mine = {rid(ln): ln for ln in ours.splitlines() if rid(ln) is not None}
        out, seen_lines, seen_ids = [], set(), set()
        for ln in theirs.splitlines() + ours.splitlines():
            k = rid(ln)
            if k is not None:
                if k in seen_ids:
                    continue
                ln = mine.get(k, ln)
                seen_ids.add(k)
            if ln.strip() and ln not in seen_lines:
                out.append(ln)
                seen_lines.add(ln)
        return "".join(ln + "\n" for ln in out)
    if path.endswith(".json"):
        try:
            a, o = json.loads(theirs), json.loads(ours)
            b = json.loads(base) if base else None
        except ValueError:
            return ours
        indent = 2 if "\n  " in ours[:200] else (0 if "\n" in ours.strip() else None)
        return json.dumps(merge(b, a, o), ensure_ascii=False, indent=indent) + ("\n" if ours.endswith("\n") else "")
    return ours


def read(path: str) -> Optional[str]:
    try:
        return Path(path).read_text()
    except (OSError, UnicodeDecodeError):
        return None


def commit(message: str, paths: List[str], branch: str = "main") -> bool:
    files = changed(paths)
    if not files:
        print("[commit] nothing new")
        return False
    ours: Dict[str, Optional[str]] = {f: read(f) for f in files}
    base: Dict[str, Optional[str]] = {f: git("show", f"HEAD:{f}", check=False) or None for f in files}
    binary = {f: Path(f).read_bytes() for f in files if ours[f] is None and Path(f).is_file()}
    for attempt in range(1, TRIES + 1):
        git("fetch", "-q", "origin", branch)
        git("reset", "-q", "--hard", f"origin/{branch}")
        for f in files:
            if f in binary:
                Path(f).parent.mkdir(parents=True, exist_ok=True)
                Path(f).write_bytes(binary[f])
                continue
            merged = merge_text(f, base[f], read(f), ours[f])
            if merged is None:
                Path(f).unlink(missing_ok=True)
            else:
                Path(f).parent.mkdir(parents=True, exist_ok=True)
                Path(f).write_text(merged)
        present = [p for p in paths if Path(p).exists() or git("ls-files", "--", p, check=False).strip()]
        git("add", "-A", "--", *present)
        if not git("diff", "--cached", "--name-only").strip():
            print("[commit] main already has all of it")
            return False
        git("-c", "user.name=github-actions[bot]",
            "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com", "commit", "-q", "-m", message)
        if subprocess.run(["git", "push", "-q", "origin", f"HEAD:{branch}"]).returncode == 0:
            print(f"[commit] pushed {len(files)} files (try {attempt})")
            return True
        print(f"[commit] someone pushed first; merging again (try {attempt})")
        time.sleep(2 + 3 * attempt)
    raise RuntimeError(f"could not push after {TRIES} tries")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Commit a run's data files, merging with whatever main has now.")
    ap.add_argument("-m", "--message", required=True)
    ap.add_argument("paths", nargs="+")
    args = ap.parse_args(argv)
    existing = [p for p in args.paths if Path(p).exists() or git("ls-files", "--", p, check=False).strip()]
    if not existing:
        print("[commit] nothing new")
        return 0
    commit(args.message, existing)
    return 0


if __name__ == "__main__":
    sys.exit(main())
