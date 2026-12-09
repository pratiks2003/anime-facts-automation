"""Permanent memory of rejected pictures, matched by a visual fingerprint (dHash), not by bytes.

The same picture from another site is resized / recompressed / converted, which changes every byte, but its
64-bit dHash stays within a few bits. A rejection is remembered with its reason and scope:

- "global": bad for every Reel (book / volume cover, big title text, live action, merch, game, sketch, NSFW,
  watermark, another show, low quality). Never picked again.
- a subject (e.g. "Zoro"): wrong for that subject only ("shows Nami, not Zoro"). Still allowed for Nami scenes.
- "shows": what the picture really showed (e.g. "Nami"), so it can be tried first when that subject is wanted.

Storage: one small JSONL file per Reel run in assets/rejected_pictures/ (committed by reel.yml), so parallel runs
never conflict. ~120 bytes per entry.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Set

ROOT = Path(__file__).resolve().parent.parent / "assets" / "rejected_pictures"
MATCH_BITS = 6  # dHash Hamming distance that still counts as the same picture

GLOBAL_WORDS = re.compile(
    r"(cover|title|text|logo|caption|subtitle|watermark|live.?action|real.?(photo|world)|photo|merch|figure|toy|"
    r"game|3d|cgi|render|sketch|storyboard|line art|nsfw|nud|gore|different anime|another (anime|show)|other show|"
    r"crossover|mash.?up|fan.?art|low quality|blurry|pixel|magazine|volume|chapter page|poster|advert)", re.I)
# not global on purpose: "framed / small" (layout of a landscape picture) and "filler / does not fit" (depends on the sentence)


def log(msg: str) -> None:
    print(f"[rejects] {msg}", file=sys.stderr, flush=True)


def norm(subject: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(subject or "").lower()).strip()


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def fingerprint(path) -> Optional[int]:
    try:
        from PIL import Image

        from .image_check import dhash

        with Image.open(path) as im:
            return dhash(im.convert("RGB"))
    except Exception:
        return None


SOURCE_STEM = re.compile(r"(wiki|google|official)_[0-9a-f]{8,}$")


def source_key(path) -> str:
    """Where a cached picture came from, as its file name encodes it: wiki_<sha1(url)[:16]>.

    The dHash cannot do this job: it needs the very bytes we are trying not to fetch. On 9 Dec the same
    six wiki covers were downloaded, decoded and CLIP-scored four and five times each, across different
    Reels, every one of them already on this list. Keeping the key lets the fetcher skip the URL instead.
    """
    try:
        stem = Path(path).stem
    except Exception:
        return ""
    return stem if stem and SOURCE_STEM.fullmatch(stem) else ""


def scope_for(reason: str, subject: str = "") -> str:
    """Global when the picture itself is bad; otherwise only for the subject it was wrong for."""
    if GLOBAL_WORDS.search(reason or "") or not norm(subject):
        return "global"
    return norm(subject)


class RejectList:
    def __init__(self, root: Path = ROOT, run_id: str = "local"):
        self.root = Path(root)
        self.run_file = self.root / f"{re.sub(r'[^A-Za-z0-9_-]', '_', run_id)}.jsonl"
        self.entries: List[dict] = []
        if self.root.exists():
            for f in sorted(self.root.glob("*.jsonl")):
                for line in f.read_text(encoding="utf-8").splitlines():
                    try:
                        e = json.loads(line)
                        e["_h"] = int(e["h"], 16)
                        self.entries.append(e)
                    except (ValueError, KeyError):
                        continue

    def __len__(self) -> int:
        return len(self.entries)

    def blocked(self, h: Optional[int], subject: str = "") -> Optional[str]:
        """The reason this picture must not be used for `subject`, or None."""
        if h is None:
            return None
        want = norm(subject)
        for e in self.entries:
            if hamming(h, e["_h"]) <= MATCH_BITS and (e["scope"] == "global" or (want and e["scope"] == want)):
                return e["reason"]
        return None

    def known_to_show(self, h: Optional[int]) -> List[str]:
        """Who earlier checks saw in this picture (e.g. ["nami"])."""
        if h is None:
            return []
        return sorted({e["shows"] for e in self.entries if e.get("shows") and hamming(h, e["_h"]) <= MATCH_BITS})

    def add(self, path=None, reason: str = "", subject: str = "", shows: str = "", anime: str = "",
            h: Optional[int] = None) -> Optional[dict]:
        h = h if h is not None else fingerprint(path)
        if h is None:
            return None
        scope = scope_for(reason, subject)
        if self.blocked(h, "" if scope == "global" else scope) and not shows:
            return None  # already remembered
        entry = {"h": format(h, "016x"), "scope": scope, "reason": str(reason)[:120], "shows": norm(shows)[:40],
                 "anime": str(anime)[:60]}
        src = source_key(path)
        if src:
            entry["src"] = src
        self._write(entry)
        log(f"remembered ({scope}): {entry['reason']}" + (f" - shows {entry['shows']}" if entry["shows"] else ""))
        return entry

    def _write(self, entry: dict) -> None:
        entry = {k: v for k, v in entry.items() if not k.startswith("_")}
        self.root.mkdir(parents=True, exist_ok=True)
        with self.run_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        self.entries.append(dict(entry, _h=int(entry["h"], 16)))

    def dead_sources(self) -> Set[str]:
        """Cache keys of pictures that are wrong for every Reel. The fetcher skips these URLs entirely.

        Only "global" rejections: a picture that merely showed the wrong person is still right for that
        person's own scenes, so its URL must stay fetchable.
        """
        return {e["src"] for e in self.entries if e.get("src") and e["scope"] == "global"}

    def note_source(self, h: Optional[int], path) -> None:
        """Remember where an already-known bad picture came from, so it is never downloaded again.

        Entries written before this existed have no source, and a picture we recognise by hash never
        reaches add(). Without this the list only learns from pictures it has not seen before - which are
        exactly the ones that were not costing us anything.
        """
        src = source_key(path)
        if h is None or not src or src in self.dead_sources():
            return
        for e in self.entries:
            if e["scope"] == "global" and not e.get("src") and hamming(h, e["_h"]) <= MATCH_BITS:
                # not add(): that refuses anything already remembered, which is every picture we get here
                self._write(dict(e, src=src, h=format(h, "016x")))
                return


_SHARED: Dict[str, RejectList] = {}


def shared(run_id: Optional[str] = None) -> RejectList:
    """One list per process (render + re-render share it, so a rejected picture is never picked twice)."""
    import os

    key = run_id or os.environ.get("REEL_ID") or "local"
    if key not in _SHARED:
        _SHARED[key] = RejectList(run_id=key)
        if len(_SHARED[key]):
            log(f"{len(_SHARED[key])} rejected pictures remembered from earlier Reels")
    return _SHARED[key]
