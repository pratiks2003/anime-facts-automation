"""Drop respellings of ordinary English words from assets/pronunciations.json.

The learner used to respell any capitalised word it did not recognise, so plain English ended up in there and the voice
read it wrong - "One Piece" became "One Peese", "Tite Kubo" became "Teet Koo-boh", and a viewer told us so in a comment.
pronounce.is_ordinary_english now blocks them at the source; this clears what the old rule already wrote.

  python -m tools.prune_pronunciations [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import sys

from video.pronounce import FILE, prune


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    data = json.loads(FILE.read_text(encoding="utf-8"))
    before = len(data.get("respell") or {})
    dropped = prune(data)
    for name, spoken in sorted(dropped.items()):
        print(f"  drop  {name:14} -> {spoken}")
    print(f"{len(dropped)} of {before} respellings dropped; {before - len(dropped)} real names kept")
    if not args.dry_run and dropped:
        FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"written: {FILE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
