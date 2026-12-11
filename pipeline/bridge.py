"""Loved X? Watch This: a well-known older show as the bridge to one that is airing now.

Owner, 11 Dec 2026: "old stories once in a while, as a bridge - loved Bleach? watch this airing show". A pair is made
only from what AniList's data says the two shows share:
- AniList users' recommendations (either direction; the rating is how many users voted for the pair),
- the same main animation studio,
- the same people in key roles (original creator, director, series composition, character design, music...),
- genres and non-spoiler tags they both carry (tags ranked >= MIN_TAG_RANK).
Every fact the writer gets is one of those data points, written out by code - never a similarity an LLM guessed.

AniList GraphQL (https://graphql.anilist.co) is keyless; it refuses requests without a User-Agent (pipeline.news._post
sends one) and allows about 30 requests a minute. The desk refreshes the pairs once a day in two batched queries.
"""

from __future__ import annotations

import re
import urllib.request
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional, Tuple

from .ingest import normalize
from .news import _post, _record, clean_description, title_of

FORMAT = "Loved X? Watch This"
MIN_OLD_POPULARITY = 150000   # "well-known": on this many AniList lists (data cut, not taste)
MIN_AGE_YEARS = 2             # an older show, not this year's other hit
MIN_TAG_RANK = 60
BRIDGE_SHOWS = 12             # airing shows the desk pairs each day
REFRESH_HOURS = 20
# Tags nearly every show carries say nothing about why a fan of one would love the other
GENERIC_TAGS = {"Male Protagonist", "Female Protagonist", "Primarily Adult Cast", "Primarily Teen Cast",
                "Primarily Female Cast", "Primarily Male Cast", "Primarily Child Cast", "Heterosexual", "Ensemble Cast",
                "Full CGI", "Episodic"}
KEY_ROLES = re.compile(r"original (creator|story)|story & art|^story$|^art$|^director$|series composition|"
                       r"character design|^music$|chief director", re.I)

DETAIL_FIELDS = """id title { romaji english } synonyms siteUrl popularity status seasonYear format source description
  startDate { year } genres tags { name rank isMediaSpoiler }
  studios(isMain: true) { nodes { name } }
  staff(sort: RELEVANCE, perPage: 12) { edges { role node { id name { full } } } }
  characters(sort: [ROLE, FAVOURITES_DESC], perPage: 4) { nodes { name { full } } }
  nextAiringEpisode { episode airingAt }"""
BATCH_QUERY = """query ($ids: [Int]) { Page(perPage: 25) { media(id_in: $ids, type: ANIME) { %s
  relations { edges { relationType node { id } } }
  recommendations(sort: RATING_DESC, perPage: 10) { nodes { rating mediaRecommendation {
    id title { romaji english } popularity status seasonYear format } } } } } }""" % DETAIL_FIELDS
SEARCH_QUERY = """query ($search: String) { Media(search: $search, type: ANIME, isAdult: false) { %s
  relations { edges { relationType node { id } } }
  recommendations(sort: RATING_DESC, perPage: 25) { nodes { rating mediaRecommendation {
    id title { romaji english } popularity status seasonYear format } } } } }""" % DETAIL_FIELDS


def log(msg: str) -> None:
    from .episodes import log as _log

    _log(f"[bridge] {msg}")


def _year(media: dict) -> Optional[int]:
    return media.get("seasonYear") or (media.get("startDate") or {}).get("year")


def _franchise_words(media: dict) -> set:
    from .episodes import base_name

    words = set()
    for t in [(media.get("title") or {}).get("english"), (media.get("title") or {}).get("romaji")]:
        if t:
            words |= {w for w in re.findall(r"[a-z0-9]+", normalize(base_name(t)[0])) if len(w) > 3}
    return words


def same_franchise(a: dict, b: dict) -> bool:
    """Sequels, prequels and spin-offs are not a bridge (relations, or most of the title words shared)."""
    related = {e["node"]["id"] for e in ((a.get("relations") or {}).get("edges") or [])} | \
              {e["node"]["id"] for e in ((b.get("relations") or {}).get("edges") or [])}
    if a.get("id") in related or b.get("id") in related:
        return True
    wa, wb = _franchise_words(a), _franchise_words(b)
    return bool(wa and wb) and 2 * len(wa & wb) >= min(len(wa), len(wb))


def is_well_known_older(media: dict, now: datetime) -> bool:
    year = _year(media)
    return (media.get("popularity") or 0) >= MIN_OLD_POPULARITY and bool(year) and year <= now.year - MIN_AGE_YEARS \
        and media.get("format") in (None, "TV", "TV_SHORT", "ONA")


def rec_rating(a: dict, b: dict) -> int:
    """How many AniList users recommended one for fans of the other (the larger of the two directions)."""
    best = 0
    for x, y in ((a, b), (b, a)):
        for node in ((x.get("recommendations") or {}).get("nodes") or []):
            m = node.get("mediaRecommendation") or {}
            if m.get("id") == y.get("id"):
                best = max(best, node.get("rating") or 0)
    return best


def _staff(media: dict) -> Dict[int, Tuple[str, str]]:
    out: Dict[int, Tuple[str, str]] = {}
    for e in ((media.get("staff") or {}).get("edges") or []):
        role = re.sub(r"\s*\(.*?\)", "", e.get("role") or "").strip()
        node = e.get("node") or {}
        if node.get("id") and KEY_ROLES.search(role) and node["id"] not in out:
            out[node["id"]] = ((node.get("name") or {}).get("full") or "", role)
    return out


def _tags(media: dict) -> List[str]:
    return [t["name"] for t in media.get("tags") or [] if not t.get("isMediaSpoiler") and (t.get("rank") or 0) >= MIN_TAG_RANK
            and t["name"] not in GENERIC_TAGS]


def traits(old: dict, new: dict) -> dict:
    """What the data says the two shows share."""
    studios_old = {s["name"] for s in ((old.get("studios") or {}).get("nodes") or [])}
    studios = [s["name"] for s in ((new.get("studios") or {}).get("nodes") or []) if s["name"] in studios_old]
    so, sn = _staff(old), _staff(new)
    staff = [(sn[i][0], so[i][1], sn[i][1]) for i in sn if i in so][:3]
    genres = [g for g in new.get("genres") or [] if g in (old.get("genres") or [])]
    old_tags = set(_tags(old))
    tags = [t for t in _tags(new) if t in old_tags][:5]
    return {"recommendations": rec_rating(old, new), "studios": studios, "staff": staff, "genres": genres, "tags": tags}


def score(t: dict) -> float:
    return min(t["recommendations"], 200) / 10 + 4 * len(t["studios"]) + 4 * len(t["staff"]) + len(t["genres"]) \
        + 0.7 * len(t["tags"])


def is_bridge(t: dict) -> bool:
    """A real link (users recommend the pair, or same studio / same people) plus a shared feel (genres or tags)."""
    return (t["recommendations"] >= 3 or bool(t["studios"]) or bool(t["staff"])) and len(t["genres"]) + len(t["tags"]) >= 2


def describe(t: dict) -> str:
    parts = []
    if t["recommendations"]:
        parts.append(f"{t['recommendations']} AniList recommendation votes")
    if t["studios"]:
        parts.append("same studio " + ", ".join(t["studios"]))
    for name, _, role in t["staff"][:2]:
        parts.append(f"same {role.lower()} {name}")
    shared = t["genres"][:3] + t["tags"][:3]
    if shared:
        parts.append("both " + ", ".join(shared))
    return "; ".join(parts)


def _batch(ids: List[int], opener: Callable) -> Dict[int, dict]:
    out: Dict[int, dict] = {}
    for i in range(0, len(ids), 25):
        for m in _post(BATCH_QUERY, {"ids": ids[i:i + 25]}, opener)["Page"]["media"] or []:
            out[m["id"]] = m
    return out


def best_old_for(new: dict, olds: Dict[int, dict], now: datetime) -> Optional[Tuple[dict, dict]]:
    """The well-known older show that shares the most with an airing one."""
    best = None
    for old in olds.values():
        if old["id"] == new["id"] or not is_well_known_older(old, now) or same_franchise(old, new):
            continue
        t = traits(old, new)
        if is_bridge(t) and (best is None or score(t) > score(best[1])):
            best = (old, t)
    return best


def refresh_bridges(state: dict, now: Optional[datetime] = None, opener: Callable = urllib.request.urlopen,
                    force: bool = False) -> dict:
    """Once a day: for the most popular airing shows, the older hit that bridges to each (state["bridges"])."""
    now = now or datetime.now(timezone.utc)
    book = state.get("bridges") or {}
    stamp = book.get("updated_at")
    if not force and stamp and (now - datetime.fromisoformat(stamp)).total_seconds() < REFRESH_HOURS * 3600:
        return {"pairs": len(book.get("pairs") or {}), "refreshed": False}
    airing = [s for s in state.get("shows") or [] if s.get("anilist_id")][:BRIDGE_SHOWS]
    news = _batch([s["anilist_id"] for s in airing], opener)
    old_ids = []
    for m in news.values():
        for node in ((m.get("recommendations") or {}).get("nodes") or []):
            r = node.get("mediaRecommendation") or {}
            if r.get("id") and is_well_known_older(r, now) and r["id"] not in old_ids:
                old_ids.append(r["id"])
    olds = _batch(old_ids[:50], opener) if old_ids else {}
    pairs = {}
    for show in airing:
        new = news.get(show["anilist_id"])
        found = best_old_for(new, olds, now) if new else None
        if not found:
            continue
        old, t = found
        pairs[str(show["anilist_id"])] = {"old": title_of(old), "old_id": old["id"], "traits": t,
                                          "line": f"bridge: loved {title_of(old)}? ({describe(t)})"}
    state["bridges"] = {"updated_at": now.isoformat(timespec="seconds"), "pairs": pairs}
    log(f"{len(pairs)} bridges for {len(airing)} airing shows")
    return {"pairs": len(pairs), "refreshed": True}


def bridge_facts(old: dict, new: dict, t: dict, start: int = 1) -> List[dict]:
    """Every shared trait as a fact the writer may cite (AniList pages as sources)."""
    o, n = title_of(old), title_of(new)
    facts: List[dict] = []

    def add(media: dict, title: str, content: str) -> None:
        r = _record(start + len(facts), media, title, content)
        r["tags"] = ["news", "bridge"]
        facts.append(r)

    if t["recommendations"]:
        add(new, f"Fans of {o} recommend {n}",
            f"On AniList, {t['recommendations']} users voted {n} as a recommendation for fans of {o}.")
    for studio in t["studios"]:
        add(new, f"Same studio: {studio}", f"{o} and {n} are both animated by {studio}.")
    for name, role_old, role_new in t["staff"]:
        add(new, f"{name} worked on both",
            f"{name} worked on both shows: {role_old.lower()} on {o} and {role_new.lower()} on {n}.")
    if t["genres"]:
        add(new, "Shared genres", f"AniList lists both {o} and {n} as {', '.join(t['genres'])}.")
    if t["tags"]:
        add(new, "Shared themes", f"AniList tags both {o} and {n} with {', '.join(t['tags'])}.")
    year = _year(old)
    if year:
        add(old, f"{o}, the older hit",
            f"{o} first aired in {year} and is on {old.get('popularity', 0):,} AniList users' lists.")
    for media, who in ((new, n), (old, o)):
        premise = clean_description(media.get("description"), 400)
        if premise:
            add(media, f"{who}: the premise", f"{who}: {premise}")
    return facts


def pair_for(anime_hint: str, topic: str, state: dict, opener: Callable = urllib.request.urlopen,
             now: Optional[datetime] = None) -> Tuple[dict, dict, dict]:
    """(old, new, traits) for the team's choice.

    - The team named an airing show: its best older bridge.
    - The team named an older show (in the show field, or "Loved Bleach?" in the topic): the airing show it bridges to.
    - Nothing named: the airing show with the strongest bridge.
    """
    from .planner import _season_show

    now = now or datetime.now(timezone.utc)
    named_old = ""
    m = re.search(r"(?i)\bloved\s+(.+?)\s*\?", topic or "")
    if m and not re.fullmatch(r"(?i)x|it|this", m.group(1).strip()):
        named_old = m.group(1).strip()
    airing = _season_show(state, anime_hint) if anime_hint else None
    if anime_hint and not airing and not named_old:
        named_old = anime_hint  # "Bleach" in the show field: the bridge starts from it
    season_ids = [s["anilist_id"] for s in state.get("shows") or [] if s.get("anilist_id")]
    if named_old:
        old = _post(SEARCH_QUERY, {"search": named_old}, opener).get("Media")
        if not old:
            raise RuntimeError(f"AniList does not know {named_old!r}; name the older show as AniList titles it.")
        targets = [airing["anilist_id"]] if airing else season_ids[:25]
        news = _batch(targets, opener)
        best = None
        for new in news.values():
            if new["id"] == old["id"] or same_franchise(old, new):
                continue
            t = traits(old, new)
            if is_bridge(t) and (best is None or score(t) > score(best[2])):
                best = (old, new, t)
        if not best:
            raise RuntimeError(f"no airing show shares enough with {title_of(old)} on AniList (recommendations, studio, "
                               "staff, genres, tags). Pick another older show, or let the pipeline choose the pair.")
        return best
    targets = [airing] if airing else [s for s in state.get("shows") or [] if s.get("anilist_id")][:BRIDGE_SHOWS]
    news = _batch([s["anilist_id"] for s in targets], opener)
    old_ids = list(dict.fromkeys(
        (node.get("mediaRecommendation") or {}).get("id") for m in news.values()
        for node in ((m.get("recommendations") or {}).get("nodes") or [])
        if is_well_known_older(node.get("mediaRecommendation") or {}, now)))
    olds = _batch([i for i in old_ids if i][:50], opener) if old_ids else {}
    best = None
    for new in news.values():
        found = best_old_for(new, olds, now)
        if found and (best is None or score(found[1]) > score(best[2])):
            best = (found[0], new, found[1])
    if not best:
        who = airing["name"] if airing else "any airing show"
        raise RuntimeError(f"AniList shows no well-known older show that shares enough with {who} (recommendations, "
                           "studio, staff, genres, tags). Pick another airing show or another format.")
    return best


def bridge_plan(llm, format_name: str, anime_hint: str, topic: str, store, opener: Callable):
    """A Reel that walks fans of an older hit into an airing show, from AniList's data only."""
    from . import episodes
    from .planner import Plan, _season_show, airing_fact

    state = episodes.load_state(store.dir)
    old, new, t = pair_for(anime_hint, topic, state, opener)
    facts = bridge_facts(old, new, t)
    show = _season_show(state, title_of(new)) or {}
    if show:
        facts += airing_fact(show, len(facts) + 1)
    try:  # the airing show's newest episode, only what a newcomer can hear (no big spoilers)
        told = [f for f in episodes.episode_facts(store, show.get("name") or title_of(new))
                if f.get("spoiler_level") in ("none", "low")][:3]
    except Exception:
        told = []
    for i, r in enumerate(facts):
        r["id"] = f"NEWS-{i + 1:03d}"
    context = (f"BRIDGE ({format_name}): fans of {title_of(old)} ({_year(old)}) -> {title_of(new)}, airing now. "
               f"What the data says they share: {describe(t)}. Tell {title_of(old)} fans why {title_of(new)} is their "
               f"next watch, from these facts only; no spoilers for either show.")
    return Plan(format_name, show.get("name") or title_of(new), new["id"], told + facts, context, extra_records=facts)
