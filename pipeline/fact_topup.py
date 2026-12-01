"""Weekly fact top-up for the winning shows (run by fact-topup.yml).

Picks the top shows by the Salesforce scoreboard (average Performance_Index__c of their scored Reels, last 30 days) and
ingests a few new Wikipedia pages for each with the usual quote-verified ingest (pipeline.ingest.ingest_page): top
characters first (AniList favourites), then the main article and its "List of ..." pages (characters, story arcs,
chapters, episodes). One LLM call per ingested page, capped per run (default 6 a week).

  python -m pipeline.fact_topup [--shows 3] [--pages 2] [--max-llm-calls 6] [--dry-run]

Pages tried in the last TRIED_DAYS days are skipped (knowledge/weekly_topup_tried.json), so a page that yields no
verified facts doesn't burn an LLM call every week.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional

from rag.knowledge import DEFAULT_KNOWLEDGE_DIR

from .ingest import KnowledgeStore, ingest_page, normalize, wiki_page

MIN_SCORED_REELS = 2  # one lucky Reel doesn't make a winning show
MIN_AVG_INDEX = 1.0  # at or above normal for this account
TRIED_FILE = "weekly_topup_tried.json"
TRIED_DAYS = 60
NOT_SHOWS = {"anime", ""}  # news round-ups ("This Week's Drops") are filed under "Anime"


def log(msg: str) -> None:
    print(f"[fact-topup] {msg}", file=sys.stderr, flush=True)


def scored_reels(sf, days: int = 30) -> List[dict]:
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return sf.query("SELECT Anime__r.Name, Slot__c, Performance_Index__c, Verdict__c FROM Anime_Content__c "
                    f"WHERE Performance_Index__c != null AND Anime__c != null AND CreatedDate >= {since} "
                    "ORDER BY CreatedDate DESC LIMIT 400")


def top_shows(rows: Iterable[dict], n: int = 3, min_reels: int = MIN_SCORED_REELS,
              min_index: float = MIN_AVG_INDEX) -> List[dict]:
    """[{"show", "avg_index", "reels"}] best first. Reels only (carousels are scored on their own scale), no "Too young"."""
    by_show: Dict[str, List[float]] = {}
    names: Dict[str, str] = {}
    for r in rows:
        name = str(((r.get("Anime__r") or {}).get("Name")) or "").strip()
        if normalize(name) in NOT_SHOWS or r.get("Slot__c") == "Carousel" or r.get("Verdict__c") == "Too young":
            continue
        try:
            idx = float(r.get("Performance_Index__c"))
        except (TypeError, ValueError):
            continue
        key = normalize(name)
        names.setdefault(key, name)
        by_show.setdefault(key, []).append(idx)
    ranked = [{"show": names[k], "avg_index": round(sum(v) / len(v), 2), "reels": len(v)}
              for k, v in by_show.items() if len(v) >= min_reels]
    ranked = [s for s in ranked if s["avg_index"] >= min_index]
    ranked.sort(key=lambda s: (-s["avg_index"], -s["reels"], s["show"]))
    return ranked[:n]


def page_candidates(anime: dict) -> List[List[str]]:
    """Wikipedia title groups to try, best first: top characters, the main article, then the show's list pages
    (characters, story arcs, chapters, episodes). Each group is one page: the first title that exists is used."""
    names = list(dict.fromkeys([anime["name"], *[a for a in anime.get("aliases", []) if a.isascii()]]))
    groups: List[List[str]] = [list(t) if isinstance(t, list) else [t] for t in anime.get("characters", [])[:8]]
    groups.append(names + [f"{anime['name']} (manga)"])
    for kind in ("characters", "story arcs", "chapters", "episodes"):
        groups.append([f"List of {n} {kind}" for n in names[:2]])
    return [g for g in (list(dict.fromkeys(t for t in grp if t)) for grp in groups) if g]


def about_show(text: str, show_key: str) -> bool:
    """The page is about this anime (not a namesake: another "Luffy", bleach the chemical)."""
    head = normalize(text[:3000])
    return show_key in head and ("anime" in head or "manga" in head)


def load_tried(directory: Path) -> Dict[str, str]:
    try:
        return json.loads((directory / TRIED_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_tried(directory: Path, tried: Dict[str, str], today: date) -> None:
    keep = {u: d for u, d in tried.items() if d >= (today - timedelta(days=TRIED_DAYS)).isoformat()}
    (directory / TRIED_FILE).write_text(json.dumps(dict(sorted(keep.items())), indent=1) + "\n", encoding="utf-8")


def show_info(show: str, entry: Optional[dict], opener: Callable) -> dict:
    """{"name", "anilist_id", "aliases", "characters"}: AniList's most-favourited characters when the match is sure."""
    from .news import character_titles, search_media, title_of

    base = {"name": entry["name"] if entry else show, "anilist_id": (entry or {}).get("anilist_id"),
            "aliases": list((entry or {}).get("aliases", [])), "characters": []}
    media = search_media(base["name"], opener)
    if not media:
        return base
    names = [title_of(media), (media.get("title") or {}).get("romaji"), (media.get("title") or {}).get("english"),
             *(media.get("synonyms") or [])]
    titles = {normalize(t) for t in names if t}
    same = media.get("id") == base["anilist_id"] if base["anilist_id"] else normalize(base["name"]) in titles
    if not same:
        log(f"{show}: AniList matched {title_of(media)}; using Wikipedia titles only")
        return base
    base["anilist_id"] = base["anilist_id"] or media.get("id")
    base["characters"] = [character_titles(c) for c in ((media.get("characters") or {}).get("nodes") or [])]
    if not entry:
        base["aliases"] = list(dict.fromkeys(t for t in names[1:] if t and normalize(t) != normalize(show)))
    return base


def top_up_show(llm, store: KnowledgeStore, anime: dict, entry: dict, opener: Callable, max_pages: int,
                tried: Dict[str, str], today: date, budget: Dict[str, int]) -> Dict[str, int]:
    """Ingest up to max_pages pages this show hasn't verified facts from (and we didn't try recently)."""
    done = {r["source_url"] for r in store.facts_for(entry["name"]) if r["verified"]}
    recent = (today - timedelta(days=TRIED_DAYS)).isoformat()
    key = normalize(entry["name"]).split(":")[0]
    totals = {"pages": 0, "accepted": 0, "rejected": 0}
    for group in page_candidates(anime):
        if totals["pages"] >= max_pages or budget["llm_calls"] <= 0:
            break
        page = next((pg for pg in (wiki_page(t, opener) for t in group) if pg and about_show(pg[2], key)), None)
        if not page or page[1] in done or tried.get(page[1], "") >= recent:
            continue
        budget["llm_calls"] -= 1
        done.add(page[1])
        result = ingest_page(llm, store, entry, page[0], opener)
        tried[page[1]] = today.isoformat()  # only after the LLM answered: an outage doesn't park the page for 60 days
        log(f"{entry['name']}: {page[0]} -> {result['accepted']} new verified facts ({result['rejected']} rejected)")
        totals["pages"] += 1
        totals["accepted"] += result["accepted"]
        totals["rejected"] += result["rejected"]
    return totals


def run(sf, llm, shows: int = 3, pages: int = 2, max_llm_calls: int = 6, store: Optional[KnowledgeStore] = None,
        opener: Callable = urllib.request.urlopen, today: Optional[date] = None, dry_run: bool = False) -> dict:
    store = store or KnowledgeStore()
    today = today or date.today()
    winners = top_shows(scored_reels(sf), shows)
    report = {"winners": winners, "shows": {}}
    if dry_run or not winners:
        return report
    tried = load_tried(store.dir)
    budget = {"llm_calls": max_llm_calls}
    for w in winners:
        entry = store.anime(w["show"])
        if entry is not None and not entry.get("active", True):
            continue
        anime = show_info(w["show"], entry, opener)
        entry = entry or store.ensure_anime(anime["name"], anime.get("anilist_id"), anime.get("aliases"))
        try:
            report["shows"][entry["name"]] = top_up_show(llm, store, anime, entry, opener, pages, tried, today, budget)
        except Exception as exc:  # LLM quota / Wikipedia down: keep what we have, try the next show
            report["shows"][entry["name"]] = {"error": f"{type(exc).__name__}: {str(exc)[:160]}"}
            log(f"{entry['name']}: top-up stopped ({type(exc).__name__}: {str(exc)[:160]})")
    save_tried(store.dir, tried, today)
    report["llm_calls"] = max_llm_calls - budget["llm_calls"]
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Weekly fact top-up for the top shows")
    parser.add_argument("--shows", type=int, default=3)
    parser.add_argument("--pages", type=int, default=2, help="new Wikipedia pages per show")
    parser.add_argument("--max-llm-calls", type=int, default=6)
    parser.add_argument("--dry-run", action="store_true", help="only print the winning shows")
    args = parser.parse_args(argv)
    from integrations.salesforce import SalesforceClient
    from pipeline.llm import LLM, AgentforceLLM, ChainLLM

    sf = SalesforceClient.from_env()
    if sf is None:
        raise SystemExit("Salesforce is not configured (SF_DOMAIN / SF_CLIENT_ID / SF_CLIENT_SECRET)")
    try:
        cloudflare = LLM.from_env()
    except ValueError:
        cloudflare = None
    llm = ChainLLM([AgentforceLLM(sf), cloudflare])
    report = run(sf, llm, args.shows, args.pages, args.max_llm_calls, store=KnowledgeStore(DEFAULT_KNOWLEDGE_DIR),
                 dry_run=args.dry_run)
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
