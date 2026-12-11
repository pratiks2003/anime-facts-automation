"""Anime vs Manga: what the newest episode changed, cut or added compared with the manga / light novel it adapts.

Sources, in order:
1. The show's fan wiki episode page (found by its air date, pipeline.episodes.fan_wiki_episode_page). Fandom episode
   pages carry the chapters an episode adapts in their infobox ("| chapter = [[Chapter 304]]<br />[[Chapter 305]]",
   "| manga chapter = ...") and often a section such as "Manga and Anime Differences" (checked live 11 Dec: Tokyo
   Revengers ep 60 has both; Black Clover ep 178 has the chapters only).
2. Web search (Tavily, Exa: pipeline.episodes engines) for "<show> episode N anime vs manga differences", inside the
   episode desk's daily search budget, after the recap searches. The page must name the show, the episode and the
   source material.

Facts are quote-verified like every other fact (pipeline.ingest.build_records): an LLM proposes comparisons, code keeps
only those whose evidence quote is on the page. The chapter correspondence is read from the infobox by code. Facts are
tagged "adaptation", "ep-N", "aired-DATE" and one of cut / added / changed / expanded / reordered / chapters.

The format is offered only where at least MIN_CHANGES comparison facts exist for an episode (airing_now line
"anime vs manga: ...").
"""

from __future__ import annotations

import re
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from typing import Callable, Dict, List, Optional, Tuple

from .ingest import KnowledgeStore, build_records, normalize

FORMAT = "Anime vs Manga"
SOURCE_WORDS = {"MANGA": "manga", "WEB_MANGA": "manga", "COMIC": "manga", "DOUJINSHI": "manga",
                "LIGHT_NOVEL": "light novel", "NOVEL": "novel", "WEB_NOVEL": "web novel"}
CHANGE_KINDS = ("cut", "added", "changed", "expanded", "reordered")
MIN_CHANGES = 2          # comparison facts an episode needs before the format is offered
MIN_DIFFERENCES = 80     # characters of a differences section worth an LLM call
WIKI_RETRY_HOURS = 12    # differences sections are often written days after the broadcast
SEARCH_HOURS = 24
SEARCHES_PER_EPISODE = 2
WIKI_LOOKUPS_PER_RUN = 6
SEARCHES_PER_RUN = 1     # recap searches come first: the episode itself matters more than its comparison
SECTION_RE = re.compile(r"differen|anime[- ]only|anime[- ]original|anime notes|changes|adaptation|vs\.? (?:the )?"
                        r"(?:manga|novel)|manga (?:and|&) anime|anime (?:and|&) manga", re.I)
CHAPTER_FIELD_RE = re.compile(r"^\s*\|\s*([A-Za-z _]*(?:chapter|volume|novel)[A-Za-z _]*?)\s*=\s*(.+?)\s*$", re.I | re.M)
COMPARE_RE = re.compile(r"\b(differen\w*|chang\w+|cut|skipp\w+|omit\w*|added|anime[- ]original|expand\w*|adapt\w*)\b", re.I)

ADAPTATION_SYSTEM = """You extract how ONE anime episode adapts its source %s, from a text that compares them.
Rules:
- Use ONLY comparisons the text states: what the anime cut, added (anime-original), changed, expanded, toned down or
  reordered compared with the source, and which chapters / volumes the episode covers.
- Never add outside knowledge, never judge which version is better, skip the writer's opinions and ratings.
- Every fact needs "evidence_quote": an EXACT, contiguous, copy-pasted excerpt (20-250 characters) of the text.
- 2-7 facts. "content": one or two plain sentences (max 300 characters) that say what the source did and what the
  anime did, when the text says both.
- "tags": exactly one of cut | added | changed | expanded | reordered | chapters.
- "spoiler_level": none | low | medium | high (deaths, reveals, twists, endings = high).
Return JSON: {"facts": [{"title": str, "content": str, "evidence_quote": str, "characters": [str],
"category": "production", "spoiler_level": str, "tags": [str]}]}"""


def log(msg: str) -> None:
    from .episodes import log as _log

    _log(f"[adaptation] {msg}")


def source_word(show: dict) -> Optional[str]:
    """'manga' / 'light novel' / ... when AniList says the show adapts one; None for originals and games."""
    return SOURCE_WORDS.get(str(show.get("source") or "").upper())


def chapters_field(wikitext: str) -> Tuple[str, str]:
    """(field name, cleaned value) of the infobox field that lists the adapted chapters / volumes, or ("", "")."""
    from .episodes import clean_wikitext

    for key, value in CHAPTER_FIELD_RE.findall(wikitext):
        if re.search(r"previous|next|prev\b|see|for\b", key, re.I):
            continue
        cleaned = re.sub(r"\s+,", ",", clean_wikitext(re.sub(r"<br\s*/?>", ", ", value, flags=re.I))).strip(" ,")
        if re.search(r"\d", cleaned):
            return key.strip(), cleaned
    return "", ""


def chapter_numbers(value: str) -> str:
    """'Chapter 229, Chapter 230, Chapter 231' -> 'chapters 229-231'; anything else as written."""
    nums = [int(n) for n in re.findall(r"(?i)chapters?\s*(\d+)", value)]
    if len(nums) >= 2 and nums == list(range(nums[0], nums[0] + len(nums))):
        return f"chapters {nums[0]}-{nums[-1]}"
    if len(nums) == 1:
        return f"chapter {nums[0]}"
    return value[:120]


def differences_text(wikitext: str) -> str:
    """The text of the page's comparison sections ("Manga and Anime Differences", "Anime Notes", ...)."""
    from .episodes import clean_wikitext

    sections = re.split(r"\n==+\s*([^=\n]+?)\s*==+", wikitext)
    body = "\n".join(sections[i + 1] for i in range(1, len(sections) - 1, 2) if SECTION_RE.search(sections[i]))
    lines = [clean_wikitext(line.lstrip("*# ")) for line in body.splitlines()]
    return "\n".join(line for line in lines if line)[:6000]


def fan_wiki_adaptation(show: dict, episode: int, aired_at: int, opener: Callable = urllib.request.urlopen) -> Optional[dict]:
    """The episode's fan wiki page: its chapter correspondence and its differences section."""
    from .episodes import fan_wiki_episode_page

    found = fan_wiki_episode_page(show, episode, aired_at, "", opener)
    if not found:
        return None
    wiki, page, text = found
    key, chapters = chapters_field(text)
    diffs = differences_text(text)
    if not chapters and len(diffs) < MIN_DIFFERENCES:
        return None
    lines = ([f"{key} = {chapters}"] if chapters else []) + ([diffs] if diffs else [])
    return {"source": "fan wiki", "url": f"https://{wiki.subdomain}.fandom.com/wiki/" + urllib.parse.quote(page.replace(" ", "_")),
            "license": "CC BY-SA 3.0", "source_type": "wiki", "text": "\n".join(lines),
            "chapters": chapters, "chapters_line": f"{key} = {chapters}" if chapters else "",
            "differences": len(diffs) >= MIN_DIFFERENCES}


def web_adaptation(show: dict, episode: int, aired_at: int, opener: Callable = urllib.request.urlopen,
                   engines=None) -> Optional[dict]:
    """A page found by web search that compares this episode with its source, read from the page itself if we can."""
    from . import episodes as ep

    word = source_word(show) or "manga"
    since = datetime.fromtimestamp(aired_at, ep.JST).date() - timedelta(days=1)
    query = f"{ep.base_name(show['name'])[0]} episode {episode} anime vs {word} differences"
    for engine in engines or ep.SEARCH_ENGINES:
        try:
            hits = engine(query, since, opener)
        except Exception as exc:
            log(f"{engine.__name__} failed for {show['name']} ep {episode}: {type(exc).__name__}")
            continue
        for hit in hits:
            host = urllib.parse.urlparse(hit["url"]).netloc
            if not host or ep.BLOCKED_HOSTS.search(host):
                continue
            try:
                text = ep.page_text(hit["url"], opener)
            except Exception:
                text = ""
            if len(text) < ep.MIN_SUMMARY:
                text = re.sub(r"[ \t]+", " ", hit.get("text") or "")[:12000]
            if len(text) < ep.MIN_SUMMARY or not ep.about_episode(text, show["name"], episode):
                continue
            norm = normalize(text)
            if word.split()[-1] not in norm or len(COMPARE_RE.findall(text)) < 2:
                continue  # a recap, not a comparison with the source
            log(f"{show['name']} ep {episode}: comparison found by {hit['engine']} at {host}")
            return {"url": hit["url"], "source": f"{host} (found by {hit['engine']})", "license": None,
                    "source_type": "news", "text": text[:8000], "chapters": "", "chapters_line": "", "differences": True}
    return None


def ingest_adaptation(llm, store: KnowledgeStore, show: dict, episode: int, aired_at: int, source: dict) -> List[dict]:
    """The chapter correspondence (read by code) and the quote-verified comparisons (LLM proposes, code checks)."""
    from .episodes import episode_tags

    entry = store.ensure_anime(show["name"], show.get("anilist_id"), show.get("aliases"))
    word = source_word(show) or "manga"
    tags = ["adaptation"] + episode_tags(episode, aired_at)[1:]  # no "episode" tag: these are not story beats
    proposals: List[dict] = []
    if source.get("chapters_line"):
        proposals.append({"title": f"Adapts {chapter_numbers(source['chapters'])}",
                          "content": f"Episode {episode} of {show['name']} adapts {word} {chapter_numbers(source['chapters'])}.",
                          "evidence_quote": source["chapters_line"] if len(source["chapters_line"]) >= 20
                          else source["text"][:200], "characters": [], "category": "production",
                          "spoiler_level": "none", "tags": ["chapters"]})
    if source.get("differences"):
        reply = llm.json(ADAPTATION_SYSTEM % word, f"Anime: {show['name']}\nEpisode {episode}\nSource: {word}\n\n"
                         f"TEXT ({source['url']}):\n{source['text']}", max_tokens=2500, temperature=0.2)
        proposals += [f for f in reply.get("facts") or [] if isinstance(f, dict)]
    records, rejected = build_records(proposals, entry, source["url"], source["text"])
    for r in records:
        kind = next((t for t in r["tags"] if t in CHANGE_KINDS + ("chapters",)), "changed")
        r["title"] = f"Ep {episode} vs {word}: {re.sub(r'^Ep \d+[^:]*:\s*', '', r['title'])}"[:120]
        r["category"] = "production"
        r["tags"] = tags + [kind]
        r["source_type"], r["license"] = source["source_type"], source["license"]
        r["notes"] = f"auto-verified: evidence quote matched the {source['source']} comparison for episode {episode}"
    accepted = store.add(entry, records)
    log(f"{show['name']} ep {episode}: {len(accepted)} anime-vs-{word} facts from {source['source']} "
        f"({rejected} quotes did not match)")
    return accepted


def adaptation_facts(store: KnowledgeStore, anime: str) -> List[dict]:
    """A show's anime-vs-source facts, newest episode first."""
    from .planner import _episode_no

    facts = [r for r in store.facts_for(anime) if "adaptation" in r.get("tags", []) and r.get("verified")]
    return sorted(facts, key=lambda r: (-_episode_no(r), r["id"]))


def changes(facts: List[dict]) -> List[dict]:
    """The comparison facts (what changed), not the chapter correspondence."""
    return [f for f in facts if any(t in CHANGE_KINDS for t in f.get("tags", []))]


def adaptation_summary(state: dict, show: dict) -> Optional[str]:
    """The airing_now note that says this show has Anime vs Manga material, or None."""
    told = [(int(k.split(":")[1]), v) for k, v in (state.get("adaptations") or {}).items()
            if k.split(":")[0] == str(show.get("anilist_id")) and v.get("changes", 0) >= MIN_CHANGES]
    if not told:
        return None
    episode, rec = max(told, key=lambda t: t[0])
    word = source_word(show) or "manga"
    chapters = f", {chapter_numbers(rec['chapters'])}" if rec.get("chapters") else ""
    return f"anime vs {word}: {rec['changes']} verified changes for ep {episode}{chapters}"


def run_adaptations(llm, store: KnowledgeStore, shows: List[dict], state: dict, now: datetime,
                    opener: Callable = urllib.request.urlopen, max_calls: int = 2) -> Dict[str, object]:
    """Look for the newest episode's comparison with its source for the shows that adapt one, fairly in turn."""
    from . import episodes as ep

    book = state.setdefault("adaptations", {})
    report: Dict[str, object] = {"ingested": {}, "searched": [], "looked": 0}
    queue = []
    for show in shows:
        if not source_word(show) or not show.get("last_episode") or not show.get("last_aired_at"):
            continue
        key = f"{show['anilist_id']}:{show['last_episode']}"
        rec = book.get(key) or {}
        if rec.get("facts") is not None and rec.get("changes", 0) >= MIN_CHANGES:
            continue  # this episode's comparison is in the library
        ever = any(v.get("changes", 0) >= MIN_CHANGES for k, v in book.items() if k.startswith(f"{show['anilist_id']}:"))
        queue.append(((ever, rec.get("tried_at") or "", -(show.get("popularity") or 0)), show, key, rec))
    queue.sort(key=lambda q: q[0])
    calls = searches = 0
    searches_left = min(SEARCHES_PER_RUN, ep.search_allowance(state, now)) if ep.search_available() else 0
    for _, show, key, _ in queue:
        if calls >= max_calls:
            break
        episode, aired_at = show["last_episode"], show["last_aired_at"]
        rec = book.setdefault(key, {"show": show["name"], "episode": episode})
        source = None
        tried = ep._when(rec.get("tried_at"))
        if report["looked"] < WIKI_LOOKUPS_PER_RUN and (not tried or now - tried >= timedelta(hours=WIKI_RETRY_HOURS)):
            report["looked"] += 1
            rec["tried_at"] = now.isoformat(timespec="seconds")
            try:
                source = fan_wiki_adaptation(show, episode, aired_at, opener)
            except Exception as exc:
                log(f"{show['name']} ep {episode}: fan wiki unavailable ({type(exc).__name__})")
            if source and source.get("chapters"):
                rec["chapters"] = source["chapters"]
        searched = ep._when(rec.get("searched_at"))
        if (not source or not source.get("differences")) and searches < searches_left \
                and rec.get("searches", 0) < SEARCHES_PER_EPISODE \
                and (not searched or now - searched >= timedelta(hours=SEARCH_HOURS)) \
                and now.timestamp() - aired_at >= ep.SEARCH_AFTER_HOURS * 3600:
            searches += 1
            ep.spend_search(state, now)
            rec["searched_at"] = now.isoformat(timespec="seconds")
            rec["searches"] = rec.get("searches", 0) + 1
            try:
                found = web_adaptation(show, episode, aired_at, opener)
            except Exception as exc:
                found = None
                log(f"{show['name']} ep {episode}: search failed ({type(exc).__name__})")
            report["searched"].append(f"{show['name']} ep {episode}: {'found' if found else 'nothing usable'}")
            if found:  # keep the wiki's chapter line with the article's comparisons
                if source and source.get("chapters_line"):
                    found = {**found, "text": source["chapters_line"] + "\n" + found["text"],
                             "chapters": source["chapters"], "chapters_line": source["chapters_line"]}
                source = found
        if not source or (not source.get("differences") and rec.get("facts") is not None):
            continue  # nothing new (the chapter line alone was stored on an earlier run)
        try:
            calls += 1 if source.get("differences") else 0
            facts = ingest_adaptation(llm, store, show, episode, aired_at, source)
        except Exception as exc:  # LLM quota: try again next run
            rec.pop("tried_at", None)
            log(f"{show['name']} ep {episode}: {type(exc).__name__}: {str(exc)[:120]}")
            break
        ids = list(dict.fromkeys((rec.get("facts") or []) + [f["id"] for f in facts]))
        known = {f["id"]: f for f in store.facts_for(show["name"])}
        rec.update(facts=ids, url=source["url"], source=source["source"],
                   changes=len(changes([known[i] for i in ids if i in known])))
        report["ingested"][f"{show['name']} ep {episode}"] = len(facts)
    return report
