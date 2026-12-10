"""Decide what a Reel is about and gather the verified facts to write it from.

Evergreen formats: pick an anime (trending + popular, not used in the last few Reels),
take its verified facts that weren't used recently, and top up the knowledge base
from Wikipedia (quote-verified) when it runs low.
News formats: live AniList data (pipeline.news).
"""

from __future__ import annotations

import hashlib
import re
import urllib.request
from dataclasses import dataclass, field
from datetime import date
from typing import Callable, Dict, List, Optional, Set

from rag.retriever import SPOILER_RANK, AnimeRAG

from .ingest import KnowledgeStore, ingest_page, normalize, wiki_page
from .news import character_titles, news_facts, search_media, title_of, trending_popular

NEWS_FORMATS = {"This Week's Drops", "Why It's Trending", "Hype Check", "Season Preview", "Just Announced"}
CATEGORY_PREFS: Dict[str, Set[str]] = {
    "Backstory": {"backstory", "character_profile", "relationship", "character_goal"},
    "Behind the Scenes": {"production", "trivia"},
    "Hidden Details": {"trivia", "world_building", "ability"},
    "Who Would Win": {"ability", "character_profile"},
    "Quiz": {"character_profile", "ability", "backstory", "character_goal"},
}
MIN_FACTS = 8
MAX_FACTS = 14
MAX_SPOILER = "medium"


@dataclass
class Plan:
    format: str
    anime: str
    anilist_id: Optional[int]
    facts: List[dict]
    context: str = ""
    extra_records: List[dict] = field(default_factory=list)  # live news facts (not in knowledge files)
    ingested: Dict[str, int] = field(default_factory=dict)
    media: List[dict] = field(default_factory=list)  # AniList media for news formats


def _daily_seed(*parts: str) -> int:
    return int(hashlib.sha1("|".join((date.today().isoformat(),) + parts).encode()).hexdigest(), 16)


def choose_anime(store: KnowledgeStore, recent_anime: List[str], hint: str, slot_seed: str,
                 opener: Callable = urllib.request.urlopen, avoid: Optional[List[str]] = None) -> dict:
    """Return {"name", "anilist_id", "aliases", "characters"}.

    `avoid`: anime already in the bank (owner: one Reel per anime). Unlike `recent_anime`, never relaxed.
    """
    if hint:
        media = search_media(hint, opener)
        if media:
            return {"name": title_of(media), "anilist_id": media["id"],
                    "aliases": [t for t in [media["title"].get("romaji"), media["title"].get("english"), *(media.get("synonyms") or [])] if t],
                    "characters": [character_titles(c) for c in media["characters"]["nodes"]]}
    recent = {normalize(a) for a in recent_anime[:4]}
    candidates: List[dict] = []
    try:
        for m in trending_popular(opener):
            candidates.append({"name": title_of(m), "anilist_id": m["id"],
                               "aliases": [t for t in [m["title"].get("romaji"), m["title"].get("english"), *(m.get("synonyms") or [])] if t],
                               "characters": [character_titles(c) for c in m["characters"]["nodes"]]})
    except Exception:
        pass  # AniList down: fall back to the anime we already cover
    for e in store.metadata:
        if e.get("active", True) and not any(normalize(c["name"]) == normalize(e["name"]) or (e.get("anilist_id") and c["anilist_id"] == e.get("anilist_id")) for c in candidates):
            candidates.append({"name": e["name"], "anilist_id": e.get("anilist_id"), "aliases": e.get("aliases", []), "characters": []})
    blocked = {normalize(a) for a in avoid or []}
    if blocked:
        candidates = [c for c in candidates if normalize(c["name"]) not in blocked
                      and not any(normalize(t) in blocked for t in c.get("aliases") or [])] or candidates
    fresh = [c for c in candidates if normalize(c["name"]) not in recent] or candidates
    # Rotate deterministically per day+slot among the top few so it isn't always the #1 trend.
    top = fresh[:5]
    return top[_daily_seed(slot_seed) % len(top)]


def named_fact_ids(text: str) -> Set[str]:
    """Fact ids the team asked for in a plan ("Spoilers: NAR-011/013/015", "cite OP-037"), not the ones it ruled out.

    "NAR-011/013/015" is shorthand for three ids. A sentence that says not / avoid / exclude / never / without is a
    list of facts to keep OUT ("Do not use OP-020, OP-024"), so its ids are skipped.
    """
    wanted: Set[str] = set()
    for sentence in re.split(r"(?<=[.;!?])\s+|\n", str(text or "")):
        if re.search(r"\b(not|don't|avoid|exclud\w*|never|without|skip\w*|no)\b", sentence, re.I):
            continue
        for prefix, first, rest in re.findall(r"\b([A-Z]{2,6})-(\d{2,4})((?:/\d{2,4})*)", sentence):
            wanted.add(f"{prefix}-{first}")
            wanted.update(f"{prefix}-{n}" for n in rest.split("/") if n)
    return wanted


def usable_facts(store: KnowledgeStore, anime: str, recent_ids: Set[str], format_name: str, topic: str,
                 wanted: Optional[Set[str]] = None) -> List[dict]:
    """The verified facts the writer gets, best for the topic first.

    Facts used by recent Reels are skipped only when nobody chose a topic (then they are a variety guard). When the team
    did choose one, the facts that carry it are the point: on 9 Dec the Planner planned Itachi's crow from NAR-011/013/015,
    the writer never received them (an earlier build of the same Reel had used them), and the fact checker refused the
    script three rewrites running for claims the facts would have supported.
    """
    limit = SPOILER_RANK[MAX_SPOILER]
    skip = set() if topic else set(recent_ids)
    wanted = set(wanted or ())
    # Facts the team named in its plan always reach the writer, whatever their spoiler level: the cap is a default for
    # Reels nobody planned, not a rule over the team's choice. 10 Dec: the Itachi crow Reel's plan said "Spoilers:
    # NAR-011/013/015"; all three are 'high', the cap dropped them, the writer left the crow out and the checker then
    # held the edit for a crow the narration never mentions.
    chosen = [r for r in store.facts_for(anime) if r["id"] in wanted and r["verified"] and r["canon_status"] != "theory"]
    facts = [r for r in store.facts_for(anime)
             if r["verified"] and r["canon_status"] != "theory" and SPOILER_RANK[r["spoiler_level"]] <= limit
             and r["id"] not in skip and r["id"] not in wanted]
    prefs = CATEGORY_PREFS.get(format_name, set())
    if topic:
        rag = AnimeRAG(records=facts) if facts else None
        hits = rag.retrieve(topic, top_k=MAX_FACTS, max_spoiler=MAX_SPOILER).results if rag else []
        order = {h.knowledge_id: i for i, h in enumerate(hits)}
        facts.sort(key=lambda r: order.get(r["id"], len(order)))
    else:
        seed = _daily_seed(anime, format_name)
        facts.sort(key=lambda r: (r["category"] not in prefs, hashlib.sha1(f"{seed}{r['id']}".encode()).hexdigest()))
    return (chosen + facts)[:max(MAX_FACTS, len(chosen))]


def wiki_candidates(anime: dict) -> List[str]:
    titles = [anime["name"], *anime.get("aliases", [])]
    return list(dict.fromkeys(titles + [f"{anime['name']} (manga)"]))


def top_up(llm, store: KnowledgeStore, anime: dict, entry: dict, opener: Callable, max_pages: int = 2) -> Dict[str, int]:
    """Ingest up to max_pages new Wikipedia pages (main article, then popular characters).
    Only pages that already produced *verified* facts count as done."""
    done_urls = {r["source_url"] for r in store.facts_for(entry["name"]) if r["verified"]}
    totals = {"pages": 0, "accepted": 0, "rejected": 0}
    anime_key = normalize(entry["name"]).split(":")[0]
    candidates: List[tuple] = []  # (page title, is_main)
    for title in wiki_candidates(anime):
        page = wiki_page(title, opener)
        if page and ("anime" in normalize(page[2][:3000]) or "manga" in normalize(page[2][:3000])):
            candidates.append((page[0], True))
            break
    for titles in anime.get("characters", [])[:6]:
        for title in (titles if isinstance(titles, list) else [titles]):
            page = wiki_page(title, opener)
            if page and anime_key in normalize(page[2][:2500]):
                candidates.append((page[0], False))
                break
    for title, _ in candidates:
        if totals["pages"] >= max_pages:
            break
        page = wiki_page(title, opener)
        if not page or page[1] in done_urls:
            continue
        result = ingest_page(llm, store, entry, page[0], opener)
        totals["pages"] += 1
        totals["accepted"] += result["accepted"]
        totals["rejected"] += result["rejected"]
    return totals


def hot_news_plan(format_name: str, hot_topic: dict, opener: Callable) -> Plan:
    from .news import topic_facts

    news = topic_facts(str(hot_topic.get("anime")), str(hot_topic.get("headline") or hot_topic.get("topic") or ""),
                       str(hot_topic.get("evidence") or ""), str(hot_topic.get("source_url") or ""), opener)
    return Plan(format_name, news["shows"][0], (news["media"][0] or {}).get("id"), news["facts"], news["headline_context"],
                extra_records=news["facts"], media=news["media"])


def live_plan(format_name: str, anime: str, topic: str, opener: Callable) -> Plan:
    """Live, sourced facts for one show from AniList, for when our own library cannot carry the team's choice.

    Our library is 194 facts across seven big shounen. The team is meant to pick whatever they think will work -
    an underdog show, something breaking, a title nobody has covered - and AniList knows every show there is.
    Without this, their choice quietly became someone else's.
    """
    return hot_news_plan(format_name, {"anime": anime, "topic": topic or anime, "headline": topic or "", "heat": 0},
                         opener)


def plan_reel(llm, format_name: str, anime_hint: str = "", topic: str = "", recent_ids: Optional[Set[str]] = None,
              recent_anime: Optional[List[str]] = None, slot_seed: str = "", store: Optional[KnowledgeStore] = None,
              opener: Callable = urllib.request.urlopen, strict_anime: bool = True,
              hot_topic: Optional[dict] = None, avoid_anime: Optional[List[str]] = None,
              wanted_ids: Optional[Set[str]] = None) -> Plan:
    recent_ids = recent_ids or set()
    hot_anime = str((hot_topic or {}).get("anime") or "").strip()
    if hot_anime and format_name in NEWS_FORMATS:
        return hot_news_plan(format_name, hot_topic, opener)
    if format_name in NEWS_FORMATS:
        if anime_hint:
            # The team named the show. A news format used to throw that away and fetch a general trending
            # roundup, so the angle they wrote it for had no facts behind it: on 9 Dec a Reel angled at
            # "why Chopper matters to live-action season 2" was planned from One Piece award-nomination facts,
            # and the checker refused it three rewrites running. Their show is the point of the Reel.
            try:
                return live_plan(format_name, anime_hint, topic, opener)
            except Exception as exc:
                print(f"[planner] no live facts for {anime_hint!r} ({type(exc).__name__}); using the general roundup")
        news = news_facts(format_name, opener)
        if not news["facts"]:
            raise RuntimeError(f"AniList returned nothing for {format_name}")
        main = news["shows"][0] if format_name in ("Why It's Trending", "Hype Check") else "Anime"
        return Plan(format_name, main, None, news["facts"], news["headline_context"], extra_records=news["facts"],
                    media=news["media"])

    store = store or KnowledgeStore()
    if not anime_hint and topic and store.anime(topic):
        anime_hint, topic = store.anime(topic)["name"], ""  # the "topic" is really an anime name
    anime = choose_anime(store, recent_anime or [], anime_hint, slot_seed or format_name, opener, avoid=avoid_anime)
    entry = store.ensure_anime(anime["name"], anime.get("anilist_id"), anime.get("aliases"))
    facts = usable_facts(store, entry["name"], recent_ids, format_name, topic, wanted_ids)
    ingested: Dict[str, int] = {}
    if len(facts) < MIN_FACTS:
        try:
            ingested = top_up(llm, store, anime, entry, opener)
        except Exception as exc:  # LLM quota / Wikipedia down: write from what we already have
            ingested = {"error": 1}
            print(f"[planner] knowledge top-up skipped: {type(exc).__name__}: {str(exc)[:160]}")
        facts = usable_facts(store, entry["name"], recent_ids, format_name, topic, wanted_ids)
    if len(facts) < 6 and hot_anime:
        # the hot topic is about a show we know too little about (< 6 verified facts): tell it as news
        # (live, sourced facts) - no quizzes/backstories built on thin material
        # instead of switching to another show - the topic is the point of this Reel
        print(f"[planner] only {len(facts)} verified facts for {entry['name']}; telling the hot topic as news")
        return hot_news_plan("Why It's Trending", hot_topic, opener)
    if len(facts) < 3 and not hot_anime:
        # We simply have not learned much about this show yet. Research it, rather than quietly making a
        # Reel about a show we happen to know better - which is what used to happen, and is why an underdog
        # show could never actually get covered however often it came up.
        #
        # This used to require anime_hint, so it only protected a show an agent had named. A show that came
        # up through trending was left to the swap below and became whichever show our fact library covered
        # best - in practice One Piece, Black Clover or Bleach. Trending picks deserve the same research.
        try:
            print(f"[planner] only {len(facts)} verified facts for {entry['name']}; using live sourced facts instead "
                  f"of switching shows")
            return live_plan(format_name if format_name in NEWS_FORMATS else "Why It's Trending",
                             entry["name"], topic, opener)
        except Exception as exc:
            print(f"[planner] no live facts for {entry['name']!r} ({type(exc).__name__}); falling back")
    if len(facts) < 3 and (not anime_hint or not strict_anime):
        # Last resort, and only after live research above has already failed: fall back to the
        # best-covered show we know, so a slot is never lost. (Only an anime the owner asked for
        # explicitly is strict.)
        known = sorted(store.metadata, key=lambda e: -len(usable_facts(store, e["name"], recent_ids, format_name, "")))
        for alt in known:
            alt_facts = usable_facts(store, alt["name"], recent_ids, format_name, "")
            if len(alt_facts) >= 3:
                print(f"[planner] {entry['name']} has too few verified facts; switching to {alt['name']}")
                entry, facts = alt, alt_facts
                break
    if len(facts) < 3 and anime_hint and strict_anime:
        # the Showrunner chose this show on purpose: its recently used facts may come back with a fresh angle
        reused = usable_facts(store, entry["name"], set(), format_name, topic, wanted_ids)
        if len(reused) >= 3:
            print(f"[planner] {entry['name']}: fresh facts used up; reusing {len(reused)} older facts with a new angle")
            facts = reused
    if len(facts) < 3:
        total = len([r for r in store.facts_for(entry["name"]) if r["verified"]])
        raise RuntimeError(f"only {len(facts)} verified facts available for {entry['name']} ({total} in total, the rest were "
                           f"used by recent Reels or are spoilers/theories). This show is exhausted for now: plan or remake "
                           f"with a DIFFERENT show (see fact counts on the scoreboard).")
    return Plan(format_name, entry["name"], entry.get("anilist_id"), facts, ingested=ingested)
