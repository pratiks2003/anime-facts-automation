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
from .news import IST, _record, character_titles, news_facts, search_media, title_of, trending_popular

NEWS_FORMATS = {"This Week's Drops", "Why It's Trending", "Hype Check", "Season Preview", "Just Announced"}
# Current-season formats (owner, 11 Dec: "go with the latest episodes ... that is how we get the latest crowd"). Built
# from the episode desk's quote-verified episode facts (pipeline/episodes.py), not from old lore.
EPISODE_FORMATS = {
    "Episode Breakdown": "the big moments of the episode that just aired, told so a fan who watched relives them and one "
                         "who did not wants to watch",
    "Fans Are Asking": "the question this episode leaves fans with, answered only as far as the facts go; end on the "
                       "open question so viewers argue in the comments",
    "Before Next Episode": "where the story stands after the newest episode and when the next one airs: the setup, "
                           "the stakes, what to watch for - questions, never invented predictions",
    "Predictions": "the threads this episode left open and what each could lead to, every claim from the facts and "
                   "every guess framed as a question to the viewer",
    "Season So Far": "the season's story in order for someone who is behind or new, ending where the newest episode "
                     "left off and when the next one airs",
    "Hidden Gem": "an airing show most people are not watching yet: its premise, its best moment so far, why it is "
                  "worth starting now",
    "Week In Anime": "the biggest moments of this week's episodes across several airing shows",
    # pipeline/adaptation.py: offered only where the fan wiki or a comparison article gave verified changes
    "Anime vs Manga": "what the newest episode changed, cut or added compared with the manga / light novel it adapts, "
                      "each change from the verified comparison facts",
}
SPOILER_FORMATS = {"Episode Breakdown", "Fans Are Asking", "Before Next Episode", "Predictions", "Season So Far",
                   "Week In Anime", "Anime vs Manga"}
# Owner, 11 Dec: old stories once in a while, as a bridge ("loved Bleach? watch this airing show"). pipeline/bridge.py
BRIDGE_FORMAT = "Loved X? Watch This"
CATEGORY_PREFS: Dict[str, Set[str]] = {
    "Backstory": {"backstory", "character_profile", "relationship", "character_goal"},
    "Behind the Scenes": {"production", "trivia"},
    "Hidden Details": {"trivia", "world_building", "ability"},
    "Who Would Win": {"ability", "character_profile"},
    "Quiz": {"character_profile", "ability", "backstory", "character_goal"},
    "Letter": {"relationship", "backstory", "character_goal", "character_profile"},  # what a letter between two people rests on
}
LETTER_STORY = {"relationship", "backstory", "character_goal", "character_profile", "plot_event", "ability",
                "world_building"}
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
    fresh_until: Optional[int] = None  # unix time the Reel's news goes old (the next episode airs)
    episode: Optional[dict] = None  # {"show", "aliases", "number", "aired_at"}: the episode a current-season Reel tells


def _daily_seed(*parts: str) -> int:
    return int(hashlib.sha1("|".join((date.today().isoformat(),) + parts).encode()).hexdigest(), 16)


def choose_anime(store: KnowledgeStore, recent_anime: List[str], hint: str, slot_seed: str,
                 opener: Callable = urllib.request.urlopen, avoid: Optional[List[str]] = None) -> dict:
    """Return {"name", "anilist_id", "aliases", "characters"}.

    `avoid`: anime already in the bank (owner: one Reel per anime). Unlike `recent_anime`, never relaxed.
    """
    if hint:
        try:
            media = search_media(hint, opener)
        except Exception:
            media = None
        if media:
            return {"name": title_of(media), "anilist_id": media["id"],
                    "aliases": [t for t in [media["title"].get("romaji"), media["title"].get("english"), *(media.get("synonyms") or [])] if t],
                    "characters": [character_titles(c) for c in media["characters"]["nodes"]]}
        # AniList did not answer: the team named this show, so it stays this show (13 Dec: with AniList unreachable
        # the daily rotation below turned a named One Piece Reel into Naruto). Our own library knows most shows.
        key = normalize(hint)
        for e in store.metadata:
            if key in {normalize(e["name"]), *(normalize(a) for a in e.get("aliases") or [])}:
                return {"name": e["name"], "anilist_id": e.get("anilist_id"), "aliases": e.get("aliases", []), "characters": []}
        return {"name": hint, "anilist_id": None, "aliases": [], "characters": []}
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

    Facts used by another Reel in the coverage window are never passed to the writer. For a planned topic, only
    verified facts that actually match that topic are eligible; a thin or unsupported story must be dropped, not padded
    with unrelated facts from the same show.
    """
    limit = SPOILER_RANK[MAX_SPOILER]
    skip = set(recent_ids)
    wanted = set(wanted or ())
    # Facts the team named in its plan always reach the writer, whatever their spoiler level: the cap is a default for
    # Reels nobody planned, not a rule over the team's choice. Recent-use exclusion still applies.
    chosen = [r for r in store.facts_for(anime) if r["id"] in wanted and r["id"] not in skip
              and r["verified"] and r["canon_status"] != "theory"]
    facts = [r for r in store.facts_for(anime)
             if r["verified"] and r["canon_status"] != "theory" and SPOILER_RANK[r["spoiler_level"]] <= limit
             and r["id"] not in skip and r["id"] not in wanted]
    prefs = CATEGORY_PREFS.get(format_name, set())
    if format_name == "Letter":
        # A letter rests on the story between people: production, trivia and news only lead the writer off the cast
        # (12 Dec: One Piece got mostly production facts and the writer returned an empty letter three times).
        # A letter may lean on a story an earlier Reel told, so recently used story facts come back when few are left.
        story = lambda r: r["category"] in LETTER_STORY
        facts = [r for r in facts if story(r)]
        if len(facts) < MIN_FACTS:
            again = [r for r in store.facts_for(anime) if story(r) and r["id"] in skip and r["id"] not in wanted
                     and r["verified"] and r["canon_status"] != "theory" and SPOILER_RANK[r["spoiler_level"]] <= limit]
            facts += again[: MIN_FACTS - len(facts)]
    if topic:
        rag = AnimeRAG(records=facts) if facts else None
        hits = rag.retrieve(topic, top_k=MAX_FACTS, max_spoiler=MAX_SPOILER).results if rag else []
        order = {h.knowledge_id: i for i, h in enumerate(hits)}
        facts = [r for r in facts if r["id"] in order]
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


def _episode_no(fact: dict) -> int:
    tag = next((t for t in fact.get("tags", []) if t.startswith("ep-")), "ep-0")
    return int(tag[3:]) if tag[3:].isdigit() else 0


def _season_show(state: dict, name: str) -> Optional[dict]:
    key = normalize(name)
    for show in state.get("shows") or []:
        names = {normalize(n) for n in [show["name"], *show.get("aliases", [])]}
        if key in names or any(key and (key in n or n in key) for n in names if len(n) > 5):
            return show
    return None


def airing_fact(show: dict, n: int) -> List[dict]:
    """Live, sourced schedule facts (AniList) for one airing show: latest aired and next episode."""
    from datetime import datetime

    media = {"id": show["anilist_id"], "siteUrl": show.get("url"), "title": {"english": show["name"]},
             "characters": {"nodes": [{"name": {"full": c}} for c in show.get("characters", [])]}}
    out = []
    if show.get("last_episode") and show.get("last_aired_at"):
        when = datetime.fromtimestamp(show["last_aired_at"], IST).strftime("%A %d %b, %H:%M IST")
        out.append(_record(n + len(out), media, f"{show['name']} latest episode",
                           f"Episode {show['last_episode']} of {show['name']} aired {when}"
                           + (", the finale of this season." if show.get("finale") else ".")))
    if show.get("next_episode") and show.get("next_airing_at"):
        when = datetime.fromtimestamp(show["next_airing_at"], IST).strftime("%A %d %b, %H:%M IST")
        out.append(_record(n + len(out), media, f"{show['name']} next episode",
                           f"Episode {show['next_episode']} of {show['name']} airs {when}."))
    return out


def episode_plan(llm, format_name: str, anime_hint: str, topic: str, store: KnowledgeStore, opener: Callable,
                 avoid_anime: Optional[List[str]] = None, urls: Optional[List[str]] = None) -> Plan:
    """A current-season Reel from the episode desk's facts: the newest told episode first, the schedule as news facts.

    The team names the show (or the desk picks the airing show whose newest episode it can tell). Links the team found
    with its own search are read too: only facts quoted from those pages are kept (pipeline.episodes.ingest_url).
    """
    from . import episodes

    state = episodes.load_state(store.dir)
    try:  # refresh the season and tell the named show's newest episode if nobody has yet (cheap when nothing is new)
        episodes.run_desk(llm, store, max_llm_calls=2 if anime_hint else 4, only=anime_hint or None, opener=opener,
                          directory=store.dir)
        state = episodes.load_state(store.dir)
    except Exception as exc:
        print(f"[planner] episode desk unavailable ({type(exc).__name__}: {str(exc)[:120]}); using what we have")
    blocked = {normalize(a) for a in avoid_anime or []}
    shows = [s for s in state.get("shows") or [] if normalize(s["name"]) not in blocked]
    if format_name == "Anime vs Manga":
        return adaptation_plan(format_name, anime_hint, state, shows, store, opener)
    if format_name == "Week In Anime":
        picks = [s for s in shows if s.get("latest_facts")][:5]
        if len(picks) < 2:
            raise RuntimeError("Week In Anime needs at least two airing shows with a told episode; the episode desk has "
                               f"{len(picks)}. Plan one show's Episode Breakdown instead.")
        facts: List[dict] = []
        for show in picks:
            facts += [f for f in episodes.episode_facts(store, show["name"]) if _episode_no(f) == show["told_episode"]][:3]
        extra = [r for i, show in enumerate(picks) for r in airing_fact(show, 1 + 3 * i)]
        for i, r in enumerate(extra):
            r["id"] = f"NEWS-{i + 1:03d}"
        context = "This week's biggest anime moments: " + "; ".join(
            f"{s['name']} ep {s['told_episode']}" for s in picks) + ". SPOILERS - the Reel opens with a spoiler label."
        return Plan(format_name, "Anime", None, facts + extra, context, extra_records=extra)
    show = _season_show(state, anime_hint) if anime_hint else None
    if anime_hint and not show:
        media = search_media(anime_hint, opener)
        if media:
            show = {"anilist_id": media["id"], "name": title_of(media), "aliases": [], "url": media.get("siteUrl"),
                    "characters": [], "popularity": media.get("popularity") or 0}
        else:  # the team's choice stands: never quietly swap it for another show
            show = {"anilist_id": None, "name": anime_hint, "aliases": [], "characters": []}
    if not show:
        told = [s for s in shows if s.get("latest_facts")]
        if format_name == "Hidden Gem":  # the quieter half of the season: shows most people have not found yet
            told.sort(key=lambda s: s.get("popularity", 0))
        if not told:
            raise RuntimeError("no airing show has a told episode yet (the episode desk found no summaries). Plan a "
                               "show from the airing_now list whose line says facts are ready, or an evergreen format.")
        show = told[0]
    entry = store.ensure_anime(show["name"], show.get("anilist_id"), show.get("aliases"))
    for url in urls or []:
        try:
            episodes.ingest_url(llm, store, entry["name"], url, episode=show.get("last_episode"),
                                aired_at=show.get("last_aired_at"), opener=opener, anilist_id=show.get("anilist_id"))
        except Exception as exc:
            print(f"[planner] could not read {url} ({type(exc).__name__})")
    told = episodes.episode_facts(store, entry["name"])
    newest = _episode_no(told[0]) if told else 0
    if format_name == "Season So Far":
        facts = sorted(told, key=lambda f: (_episode_no(f), f["id"]))[-MAX_FACTS:]
    elif format_name == "Hidden Gem":
        facts = told[:6] + usable_facts(store, entry["name"], set(), format_name, "")[:6]
    else:
        facts = [f for f in told if _episode_no(f) == newest] + [f for f in told if _episode_no(f) == newest - 1]
        facts = facts[:MAX_FACTS]
    extra = airing_fact(show, 1)
    if format_name == "Hidden Gem":
        try:
            extra += hot_news_plan(format_name, {"anime": entry["name"], "topic": topic}, opener).facts
        except Exception:
            pass
    if len(facts) < 3 and format_name != "Hidden Gem":
        raise RuntimeError(f"only {len(facts)} verified episode facts for {entry['name']} (its newest summary is not "
                           "written yet). Plan a show whose airing_now line says facts are ready, or add a recap link "
                           "you found to the plan's notes - the pipeline reads it and keeps what it can quote.")
    for i, r in enumerate(extra):  # one numbering across the schedule and AniList facts
        r["id"] = f"NEWS-{i + 1:03d}"
    spoiler = format_name in SPOILER_FORMATS
    context = (f"CURRENT SEASON: {entry['name']}, episode {newest} ({format_name}: {EPISODE_FORMATS.get(format_name) or "a format the team made for this episode - deliver what its name and the brief promise"}). "
               + (f"SPOILERS for episode {newest}: the Reel opens with a spoiler label. " if spoiler and newest else "")
               + " ".join(f["content"] for f in extra[:2]))
    fresh = show.get("next_airing_at") if format_name != "Hidden Gem" else None
    aired = (state.get("episodes", {}).get(f"{show.get('anilist_id')}:{newest}") or {}).get("aired_at") \
        or (show.get("last_aired_at") if show.get("last_episode") == newest else None)
    episode = {"show": entry["name"], "aliases": show.get("aliases", []), "number": newest, "aired_at": aired} \
        if newest and aired else None
    return Plan(format_name, entry["name"], show.get("anilist_id"), facts + extra, context, extra_records=extra,
                media=[], fresh_until=fresh, episode=episode)


def adaptation_plan(format_name: str, anime_hint: str, state: dict, shows: List[dict], store: KnowledgeStore,
                    opener: Callable) -> Plan:
    """Anime vs Manga: the newest compared episode of the named show (or the show with the most verified changes)."""
    from . import adaptation, episodes

    if anime_hint:
        show = _season_show(state, anime_hint) or {"name": anime_hint, "anilist_id": None, "aliases": []}
        candidates = [show]
    else:
        candidates = sorted((s for s in shows if s.get("adaptation")), key=lambda s: -(s.get("popularity") or 0))
    for show in candidates:
        entry = store.anime(show["name"]) or (store.ensure_anime(show["name"], show.get("anilist_id"), show.get("aliases"))
                                              if show.get("anilist_id") else None)
        if not entry:
            continue
        compared = adaptation.adaptation_facts(store, entry["name"])
        newest = _episode_no(compared[0]) if compared else 0
        facts = [f for f in compared if _episode_no(f) == newest]
        if len(adaptation.changes(facts)) < adaptation.MIN_CHANGES:
            continue
        word = adaptation.source_word(show) or "manga"
        beats = [f for f in episodes.episode_facts(store, entry["name"]) if _episode_no(f) == newest][:4]
        extra = airing_fact(show, 1) if show.get("anilist_id") else []
        for i, r in enumerate(extra):
            r["id"] = f"NEWS-{i + 1:03d}"
        context = (f"ANIME VS {word.upper()}: {entry['name']}, episode {newest} compared with the {word} it adapts. "
                   f"Every change named must come from the facts tagged adaptation (what the {word} did, what the "
                   f"anime did); the episode facts are only there to place each change in the story. "
                   f"SPOILERS for episode {newest}: the Reel opens with a spoiler label. "
                   + " ".join(f["content"] for f in extra[:2]))
        aired = (state.get("episodes", {}).get(f"{show.get('anilist_id')}:{newest}") or {}).get("aired_at") \
            or (show.get("last_aired_at") if show.get("last_episode") == newest else None)
        episode = {"show": entry["name"], "aliases": show.get("aliases", []), "number": newest, "aired_at": aired} \
            if newest and aired else None
        return Plan(format_name, entry["name"], show.get("anilist_id"), facts[:MAX_FACTS] + beats + extra, context,
                    extra_records=extra, fresh_until=show.get("next_airing_at"), episode=episode)
    who = anime_hint or "any airing show"
    raise RuntimeError(f"no verified anime-vs-manga changes for {who} yet (the fan wiki has no differences section and "
                       "no comparison article was found). Pick a show whose airing_now line says 'anime vs manga', or "
                       "another format.")


def same_name(a: str, b: str) -> bool:
    """Loose show match: 'ONE PIECE' / 'One Piece', 'Black Clover' / 'Black Clover Season 2'."""
    a, b = normalize(a), normalize(b)
    return bool(a and b) and (a in b or b in a)


def plan_reel(llm, format_name: str, anime_hint: str = "", topic: str = "", recent_ids: Optional[Set[str]] = None,
              recent_anime: Optional[List[str]] = None, slot_seed: str = "", store: Optional[KnowledgeStore] = None,
              opener: Callable = urllib.request.urlopen, strict_anime: bool = True,
              hot_topic: Optional[dict] = None, avoid_anime: Optional[List[str]] = None,
              wanted_ids: Optional[Set[str]] = None, urls: Optional[List[str]] = None) -> Plan:
    recent_ids = recent_ids or set()
    from . import episodes
    from .writer import FORMAT_GUIDE

    if format_name not in FORMAT_GUIDE and anime_hint and \
            (_season_show(episodes.load_state((store or KnowledgeStore()).dir), anime_hint) or {}).get("told_episode"):
        # Owner, 11 Dec: the format can come from the material. A format the team invented for an airing show
        # ("It Escalated" for an episode that goes from a shield errand to fighting the Pope) is told from that
        # episode's facts, like the current-season formats.
        return episode_plan(llm, format_name, anime_hint, topic, store or KnowledgeStore(), opener, avoid_anime, urls)
    if format_name == BRIDGE_FORMAT:
        from .bridge import bridge_plan

        return bridge_plan(llm, format_name, anime_hint, topic, store or KnowledgeStore(), opener)
    if format_name in EPISODE_FORMATS:
        return episode_plan(llm, format_name, anime_hint, topic, store or KnowledgeStore(), opener, avoid_anime, urls)
    hot_anime = str((hot_topic or {}).get("anime") or "").strip()
    if anime_hint and hot_anime and not same_name(hot_anime, anime_hint):
        print(f"[planner] the hot topic is about {hot_anime}, this Reel is about {anime_hint}: ignoring it")
        hot_topic, hot_anime = None, ""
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
    planned_story = bool(topic.strip() or wanted_ids)
    if len(facts) < MIN_FACTS:
        try:
            ingested = top_up(llm, store, anime, entry, opener)
        except Exception as exc:  # LLM quota / Wikipedia down: write from what we already have
            ingested = {"error": 1}
            print(f"[planner] knowledge top-up skipped: {type(exc).__name__}: {str(exc)[:160]}")
        facts = usable_facts(store, entry["name"], recent_ids, format_name, topic, wanted_ids)
    if len(facts) < 6 and hot_anime and not planned_story:
        # the hot topic is about a show we know too little about (< 6 verified facts): tell it as news
        # (live, sourced facts) only when nobody selected a specific story; no quizzes/backstories on thin material
        # instead of switching to another show - the topic is the point of this Reel
        print(f"[planner] only {len(facts)} verified facts for {entry['name']}; telling the hot topic as news")
        return hot_news_plan("Why It's Trending", hot_topic, opener)
    if len(facts) < 3 and not hot_anime and not planned_story:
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
    if len(facts) < 3 and not planned_story and (not anime_hint or not strict_anime):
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
    if len(facts) < 3 and format_name == "Letter":
        # 12-13 Dec: 11 letter Reels failed here (One Piece 49 facts, Naruto 31, Bleach 75: "the rest were used by
        # recent Reels"). A letter is a character's feelings resting on a fact; the same fact can carry another letter,
        # so a fact used before may come back, and a planned topic the facts cannot carry falls back to the show's.
        for t, why in ((topic, "facts used by recent Reels may come back"),
                       ("", "the planned topic has too few facts: writing from the show's facts")):
            again = usable_facts(store, entry["name"], set(), format_name, t, wanted_ids)
            if len(again) >= 3:
                print(f"[planner] only {len(facts)} fresh facts for {entry['name']}; {why} ({len(again)})")
                facts = again
                break
    if len(facts) < 3:
        total = len([r for r in store.facts_for(entry["name"]) if r["verified"]])
        raise RuntimeError(f"only {len(facts)} verified facts available for {entry['name']} ({total} in total, the rest were "
                           f"used by recent Reels, do not support the planned topic, or are spoilers/theories). "
                           f"This {'planned topic' if planned_story else 'show'} is unsupported for now: drop/refill it with a different supported story "
                           f"(see the 30-day coverage and fact inventory).")
    return Plan(format_name, entry["name"], entry.get("anilist_id"), facts, ingested=ingested)
