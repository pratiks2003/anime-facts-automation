"""Official Instagram accounts for a show, from Wikidata (P2003 "Instagram username").

- show accounts: the anime / manga / franchise items themselves (e.g. One Piece -> onepiece_staff) - all on-topic;
- studio accounts: their production companies (P272), e.g. Toei Animation -> toei_animation - posts about many shows,
  so they are used like distributors (a caption must mention the show).
General streamers / broadcasters (Netflix, Hulu, ...) are left out: dozens of regional, mostly live-action accounts.
Free, no key; failures return nothing (clips then come from the channel's distributor accounts only).
"""

from __future__ import annotations

import json
import sys
import urllib.parse
import urllib.request
from functools import lru_cache
from typing import Dict, List

API = "https://www.wikidata.org/w/api.php"
UA = "anime-facts-automation/1.0 (official-account lookup)"
KINDS = ("anime television series", "anime", "manga", "media franchise", "original net animation", "anime film")
SKIP_COMPANIES = ("netflix", "hulu", "amazon", "disney", "prime video", "hbo", "tv tokyo", "fuji tv", "mbs", "nhk", "tbs")


def log(msg: str) -> None:
    print(f"[clips] {msg}", file=sys.stderr, flush=True)


def _get(params: dict, opener=urllib.request.urlopen) -> dict:
    url = API + "?" + urllib.parse.urlencode({**params, "format": "json"})
    with opener(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=20) as r:
        return json.loads(r.read().decode())


def _handles(entity: dict) -> List[str]:
    out = []
    for c in (entity.get("claims") or {}).get("P2003", []):
        try:
            out.append(str(c["mainsnak"]["datavalue"]["value"]).strip().lstrip("@"))
        except (KeyError, TypeError):
            continue
    return out


@lru_cache(maxsize=64)
def official_accounts(anime: str, max_studios: int = 3) -> Dict[str, List[str]]:
    try:
        found = _get({"action": "wbsearchentities", "search": anime, "language": "en", "type": "item", "limit": 8})
        ids = [e["id"] for e in found.get("search", []) if any(k in (e.get("description") or "").lower() for k in KINDS)][:4]
        if not ids:
            return {"show": [], "studios": []}
        ents = _get({"action": "wbgetentities", "ids": "|".join(ids), "props": "claims"})["entities"]
        show, companies = [], []
        for e in ents.values():
            show += _handles(e)
            for c in (e.get("claims") or {}).get("P272", []):
                try:
                    companies.append(c["mainsnak"]["datavalue"]["value"]["id"])
                except (KeyError, TypeError):
                    continue
        studios = []
        if companies:
            ce = _get({"action": "wbgetentities", "ids": "|".join(dict.fromkeys(companies[:10])), "props": "claims|labels",
                       "languages": "en"})["entities"]
            for e in ce.values():
                label = ((e.get("labels") or {}).get("en") or {}).get("value", "").lower()
                hs = _handles(e)
                if hs and not any(s in label for s in SKIP_COMPANIES):
                    studios.append(hs[0])  # the main account only
        out = {"show": list(dict.fromkeys(show))[:3], "studios": list(dict.fromkeys(studios))[:max_studios]}
        log(f"official accounts for {anime} (Wikidata): {out}")
        return out
    except Exception as exc:
        log(f"Wikidata account lookup failed for {anime} ({type(exc).__name__})")
        return {"show": [], "studios": []}
