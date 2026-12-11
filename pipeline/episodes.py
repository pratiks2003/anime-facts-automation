"""Episode desk: what is airing this season, and what just happened in it.

Owner, 11 Dec 2026: "go with the latest episodes that have been released for the current season ... make curiosity about
the current season anime - that is how we will get the latest crowd." Until then nothing in the system knew what
happened in an episode that had aired; it only knew when the next one airs.

- season_snapshot(): every show that aired an episode in the last AIRED_DAYS days or is airing now (AniList, keyless),
  with its latest aired episode, when it aired, the next one and when, and whether that was the finale.
- episode_source(): the newest episode's summary, from Wikipedia's episode tables ({{Episode list}} rows carry
  OriginalAirDate + ShortSummary; tested 11 Dec: Apothecary Diaries ep 58, Blue Box ep 34, Black Clover S2 ep 10 all
  had 800-1500 character summaries within a week) and else the show's fan wiki.
- ingest_episode(): the usual quote-verified extractor (pipeline.ingest.build_records) on that summary. Facts are tagged
  "episode", "ep-<n>", "aired-<date>" so planners and the repeat guard can see them; they get stable library ids.

knowledge/season.json holds the snapshot and which episodes were already ingested (so a summary is fetched once and an
episode without one yet is retried later, not every run).
"""

from __future__ import annotations

import html
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from rag.knowledge import DEFAULT_KNOWLEDGE_DIR

from .ingest import USER_AGENT, WIKI_API, KnowledgeStore, build_records, normalize
from .news import ANILIST, IST, _post, title_of

SEASON_FILE = "season.json"
AIRED_DAYS = 8           # a weekly show's latest episode is always inside this window
MIN_POPULARITY = 8000    # AniList list-adds: below this a show has almost no audience to reach yet (data cut, not taste)
MAX_SHOWS = 40
MIN_SUMMARY = 200        # characters; shorter is a stub ("TBA", a one-liner) with nothing to tell
RETRY_HOURS = 6          # an episode whose summary was not written yet is looked for again after this
SEARCH_HOURS = 24        # a web search for one episode's recap at most once a day (free search allowances)
# Free search allowances (Tavily free: 1,000 searches a month; Exa free: $10). One "search" = Tavily, then Exa only when
# Tavily found no usable page. The day cap is what protects the month: the desk also runs inside every Reel job.
SEARCHES_PER_RUN = 4
SEARCHES_PER_DAY = 24    # -> at most ~720 a month
SEARCHES_PER_EPISODE = 3  # a show nobody writes recaps for does not eat the allowance every day of its week
SEARCH_AFTER_HOURS = 3   # recap sites need a few hours after the broadcast
SEARCH_RESULTS = 6
AIRED_PAGES = 6          # 11 Dec: 8 days of broadcasts filled 135 schedule rows (3 pages of 50); room to grow
JST = timezone(timedelta(hours=9))

SHOW_FIELDS = """id title { romaji english } synonyms siteUrl popularity trending averageScore episodes status format
  season seasonYear isAdult genres source nextAiringEpisode { episode airingAt }
  characters(sort: [ROLE, FAVOURITES_DESC], perPage: 6) { nodes { name { full } } }"""

AIRED_QUERY = """query ($page: Int, $from: Int, $to: Int) { Page(page: $page, perPage: 50) { pageInfo { hasNextPage }
  airingSchedules(airingAt_greater: $from, airingAt_lesser: $to, sort: TIME_DESC) { episode airingAt media { %s } } } }""" % SHOW_FIELDS

RECENT_QUERY = """query ($id: Int, $now: Int) { Page(perPage: 3) {
  airingSchedules(mediaId: $id, airingAt_lesser: $now, sort: TIME_DESC) { episode airingAt } } }"""

AIRING_QUERY = """query { Page(perPage: 50) {
  media(type: ANIME, status: RELEASING, sort: POPULARITY_DESC, isAdult: false) { %s } } }""" % SHOW_FIELDS

EPISODE_SYSTEM = """You extract the key story beats of ONE anime episode from its summary.
Rules:
- Use ONLY what the summary states. Never add outside knowledge, never guess what happens next.
- Every fact needs "evidence_quote": an EXACT, contiguous, copy-pasted excerpt (20-250 characters) of the summary.
- 4-7 facts, in story order: the opening situation, turning points, reveals, the cliffhanger or ending.
- "content": one or two plain sentences (max 300 characters) that a fan who watched would recognise.
- "spoiler_level": none | low | medium | high (deaths, reveals, twists, the ending = high).
- "category": plot_event, or relationship / ability / backstory when that fits better.
Return JSON: {"facts": [{"title": str, "content": str, "evidence_quote": str, "characters": [str],
"category": str, "spoiler_level": str, "tags": [str]}]}"""


def log(msg: str) -> None:
    print(f"[episodes] {msg}", file=sys.stderr, flush=True)


# ------------------------------------------------------------------------------------------------ season snapshot

def _show(media: dict) -> dict:
    t = media.get("title") or {}
    nxt = media.get("nextAiringEpisode") or {}
    return {"anilist_id": media["id"], "name": title_of(media),
            "aliases": [a for a in dict.fromkeys([t.get("english"), t.get("romaji"), *(media.get("synonyms") or [])]) if a],
            "url": media.get("siteUrl"), "popularity": media.get("popularity") or 0, "trending": media.get("trending") or 0,
            "score": media.get("averageScore"), "episodes": media.get("episodes"), "status": media.get("status"),
            "season": f"{media.get('season') or ''} {media.get('seasonYear') or ''}".strip(),
            "genres": (media.get("genres") or [])[:4], "source": media.get("source"),
            "characters": [c["name"]["full"] for c in ((media.get("characters") or {}).get("nodes") or [])][:6],
            "next_episode": nxt.get("episode"), "next_airing_at": nxt.get("airingAt"),
            "last_episode": None, "last_aired_at": None}


def season_snapshot(now: Optional[datetime] = None, opener: Callable = urllib.request.urlopen) -> List[dict]:
    """Shows with an episode in the last AIRED_DAYS days or airing now, most popular first."""
    now = now or datetime.now(timezone.utc)
    shows: Dict[int, dict] = {}
    for page in range(1, AIRED_PAGES + 1):
        data = _post(AIRED_QUERY, {"page": page, "from": int((now - timedelta(days=AIRED_DAYS)).timestamp()),
                                   "to": int(now.timestamp())}, opener)["Page"]
        for s in data.get("airingSchedules") or []:
            m = s.get("media") or {}
            if not m or m.get("isAdult") or (m.get("popularity") or 0) < MIN_POPULARITY:
                continue
            show = shows.setdefault(m["id"], _show(m))
            if not show["last_aired_at"] or s["airingAt"] > show["last_aired_at"]:  # newest first, but be sure
                show["last_episode"], show["last_aired_at"] = s["episode"], s["airingAt"]
        if not (data.get("pageInfo") or {}).get("hasNextPage"):
            break
    try:  # airing shows on a break this week still belong to the season
        for m in _post(AIRING_QUERY, {}, opener)["Page"]["media"]:
            if not m.get("isAdult") and (m.get("popularity") or 0) >= MIN_POPULARITY:
                shows.setdefault(m["id"], _show(m))
    except Exception as exc:
        log(f"airing list unavailable ({type(exc).__name__})")
    out = sorted(shows.values(), key=lambda s: -s["popularity"])[:MAX_SHOWS]
    for s in out:
        s["finale"] = bool(s["episodes"] and s["last_episode"] and s["last_episode"] >= s["episodes"])
    return out


# ------------------------------------------------------------------------------------------------ Wikipedia tables

def _wiki_json(params: dict, opener: Callable) -> dict:
    params = {**params, "format": "json", "formatversion": "2"}
    req = urllib.request.Request(f"{WIKI_API}?{urllib.parse.urlencode(params)}", headers={"User-Agent": USER_AGENT})
    with opener(req, timeout=40) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def base_name(name: str) -> Tuple[str, Optional[int]]:
    """("The Apothecary Diaries", 3) from "The Apothecary Diaries Season 3"."""
    m = re.search(r"\b(?:season|part|cour)\s*(\d+)|\b(\d+)(?:st|nd|rd|th) season", name, re.I)
    number = int(m.group(1) or m.group(2)) if m else None
    base = re.sub(r"\s*\b(season|part|cour)\s*\d+.*$|\s*\b\d+(st|nd|rd|th) season.*$", "", name, flags=re.I).strip(" :-")
    return base or name, number


def page_candidates(show: dict) -> List[str]:
    out: List[str] = []
    for name in [show["name"], *show.get("aliases", [])]:
        if not name or not name.isascii():
            continue
        base, number = base_name(name)
        if number:
            out += [f"{base} season {number}", f"List of {base} episodes (season {number})"]
        out += [f"List of {base} episodes", f"List of {base} episodes".replace(": ", " ")]
    return list(dict.fromkeys(out))


def clean_wikitext(text: str) -> str:
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"<ref[^>/]*/>|<ref[^>]*>.*?</ref>", "", text, flags=re.S)
    for _ in range(3):  # nested templates ({{efn|...{{nihongo|..}}}}) peel from the inside
        text = re.sub(r"\{\{(?:nihongo|lang|transl)\|[^{}|]*\|([^{}|]*)[^{}]*\}\}", r"\1", text, flags=re.I)
        text = re.sub(r"\{\{[^{}]*\}\}", "", text)
    text = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"\[https?://\S+ ([^\]]*)\]", r"\1", text)
    text = re.sub(r"'{2,}", "", text)
    text = re.sub(r"<[^>]+>", " ", html.unescape(text))
    return re.sub(r"\s+", " ", text).strip()


def episode_rows(wikitext: str) -> List[dict]:
    """{{Episode list ...}} rows -> [{"number", "number_in_season", "title", "aired", "summary"}]."""
    rows = []
    for chunk in re.split(r"\{\{\s*Episode list(?:/sublist)?\s*", wikitext)[1:]:
        body = chunk.split("\n}}")[0]
        fields: Dict[str, str] = {}
        for key, value in re.findall(r"\|[ \t]*(\w+)[ \t]*=[ \t]*(.*?)(?=\n[ \t]*\|[ \t]*\w+[ \t]*=|\Z)", body, flags=re.S):
            fields[key] = value.strip()
        aired = None
        m = re.search(r"(\d{4})\|(\d{1,2})\|(\d{1,2})", fields.get("OriginalAirDate", ""))
        if m:
            aired = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        else:
            try:
                aired = datetime.strptime(clean_wikitext(fields.get("OriginalAirDate", "")), "%B %d, %Y").date()
            except ValueError:
                pass

        def num(key: str) -> Optional[int]:
            d = re.match(r"\d+", clean_wikitext(fields.get(key, "")))
            return int(d.group(0)) if d else None

        rows.append({"number": num("EpisodeNumber"), "number_in_season": num("EpisodeNumber2"),
                     "title": clean_wikitext(fields.get("Title", "")), "aired": aired,
                     "summary": clean_wikitext(fields.get("ShortSummary", ""))})
    return rows


def pick_row(rows: List[dict], episode: int, aired_at: int) -> Optional[dict]:
    """The row for this broadcast: same Japanese air date (+/- 1 day for time zones), else the same season number."""
    day = datetime.fromtimestamp(aired_at, JST).date()
    near = [r for r in rows if r["aired"] and abs((r["aired"] - day).days) <= 1]
    if near:
        exact = [r for r in near if episode in (r["number_in_season"], r["number"])]
        return (exact or near)[0]
    numbered = [r for r in rows if r["number_in_season"] == episode]
    return numbered[-1] if len(numbered) == 1 else None


def wikipedia_episode(show: dict, episode: int, aired_at: int, opener: Callable = urllib.request.urlopen) -> Optional[dict]:
    titles = page_candidates(show)
    try:  # the season page may have a name we did not guess
        base = base_name(show["name"])[0]
        hits = _wiki_json({"action": "query", "list": "search", "srsearch": f"{base} episodes", "srlimit": "5"}, opener)
        titles += [h["title"] for h in hits.get("query", {}).get("search", [])
                   if normalize(base) in normalize(h["title"]) and re.search(r"episodes|season", h["title"], re.I)]
    except Exception:
        pass
    for title in dict.fromkeys(titles):
        try:
            data = _wiki_json({"action": "parse", "page": title, "prop": "wikitext", "redirects": "1"}, opener)
        except Exception:
            continue
        parsed = data.get("parse") or {}
        if not parsed.get("wikitext"):
            continue
        row = pick_row(episode_rows(parsed["wikitext"]), episode, aired_at)
        if row and len(row["summary"]) >= MIN_SUMMARY:
            url = "https://en.wikipedia.org/wiki/" + urllib.parse.quote(parsed["title"].replace(" ", "_"), safe="():_,'-")
            return {"source": "Wikipedia", "url": url, "license": "CC BY-SA 4.0", "source_type": "encyclopedia",
                    "title": row["title"], "text": row["summary"]}
        if row:
            log(f"{show['name']} ep {episode}: Wikipedia row found on {parsed['title']!r}, summary not written yet")
            return {"source": "Wikipedia", "pending": True, "title": row["title"]}
    return None


# ------------------------------------------------------------------------------------------------ fan wiki

def date_strings(day: date) -> List[str]:
    return [day.strftime("%B %-d, %Y"), day.strftime("%-d %B %Y"), day.isoformat(), day.strftime("%B %-dth, %Y")]


def fan_wiki_episode_page(show: dict, episode: int, aired_at: int, episode_title: str = "",
                          opener: Callable = urllib.request.urlopen):
    """(FandomWiki, page title, wikitext) of this broadcast's episode page, found by its air date; None if none."""
    try:
        from video.wiki_art import FandomWiki
    except Exception:
        return None
    wiki = FandomWiki.for_anime(show["name"], show.get("aliases", []), opener=opener)
    if not wiki:
        return None
    day = datetime.fromtimestamp(aired_at, JST).date()
    days = [day, day - timedelta(days=1), day + timedelta(days=1)]
    dates = [d for x in days for d in date_strings(x)]
    titles: List[str] = []
    for query in ['"%s"' % days[0].strftime("%B %-d, %Y"), '"%s"' % days[1].strftime("%B %-d, %Y"),
                  episode_title, f"Episode {episode}"]:
        if not query:
            continue
        try:
            hits = wiki._q(action="query", list="search", srsearch=query, srlimit=6)
        except Exception:
            continue
        titles += [h["title"] for h in (hits.get("query") or {}).get("search") or []
                   if not re.search(r"\blist\b|/episodes|\(anime\)$|^anime$|gallery", h["title"], re.I)]
    for page in list(dict.fromkeys(titles))[:8]:
        try:
            data = wiki._q(action="parse", page=page, prop="wikitext", redirects="1")
        except Exception:
            continue
        text = (data.get("parse") or {}).get("wikitext") or ""
        text = text.get("*", "") if isinstance(text, dict) else text
        if text and any(d in text for d in dates):  # this broadcast, not the 2022 episode of the same number
            return wiki, page, text
    return None


def fan_wiki_episode(show: dict, episode: int, aired_at: int, episode_title: str = "",
                     opener: Callable = urllib.request.urlopen) -> Optional[dict]:
    """The show's fan wiki page for this broadcast and its summary section.

    Fan wikis name episode pages every way there is ("Episode 60", "Season 3 Episode 10", the episode's own title), so
    the page is found by its air date - a search for the date string - and must carry that date in its own text.
    """
    found = fan_wiki_episode_page(show, episode, aired_at, episode_title, opener)
    if not found:
        return None
    wiki, page, text = found
    sections = re.split(r"\n==+\s*([^=\n]+?)\s*==+", text)
    body = " ".join(sections[i + 1] for i in range(1, len(sections) - 1, 2)
                    if re.search(r"synopsis|summary|plot|story|recap|premise", sections[i], re.I))
    body = clean_wikitext(body)
    if len(body) < MIN_SUMMARY:
        return None
    return {"source": "fan wiki", "url": f"https://{wiki.subdomain}.fandom.com/wiki/"
            + urllib.parse.quote(page.replace(" ", "_")), "license": "CC BY-SA 3.0", "source_type": "wiki",
            "title": episode_title or page, "text": body[:6000]}


def episode_source(show: dict, episode: int, aired_at: int, opener: Callable = urllib.request.urlopen) -> Optional[dict]:
    wiki = wikipedia_episode(show, episode, aired_at, opener)
    if wiki and not wiki.get("pending"):
        return wiki
    fan = fan_wiki_episode(show, episode, aired_at, (wiki or {}).get("title", ""), opener)
    return fan or None


# ------------------------------------------------------------------------------------------------ ingest

def episode_tags(episode: int, aired_at: int, finale: bool = False) -> List[str]:
    aired = datetime.fromtimestamp(aired_at, JST).date().isoformat()
    return ["episode", f"ep-{episode}", f"aired-{aired}"] + (["finale"] if finale else [])


def ingest_episode(llm, store: KnowledgeStore, show: dict, episode: int, aired_at: int, source: dict) -> List[dict]:
    """Quote-verified story beats of one episode, appended to the show's knowledge file."""
    entry = store.ensure_anime(show["name"], show.get("anilist_id"), show.get("aliases"))
    title = f'Episode {episode}' + (f' "{source["title"]}"' if source.get("title") else "")
    reply = llm.json(EPISODE_SYSTEM, f"Anime: {show['name']}\n{title}\n\nSUMMARY:\n{source['text']}",
                     max_tokens=2500, temperature=0.2)
    records, rejected = build_records(reply.get("facts") or [], entry, source["url"], source["text"])
    tags = episode_tags(episode, aired_at, bool(show.get("finale")) and episode == show.get("last_episode"))
    for r in records:
        r["title"] = f"Ep {episode}: {r['title']}"[:120]
        r["tags"] = tags + [t for t in r["tags"] if t not in tags][:4]
        r["source_type"], r["license"] = source["source_type"], source["license"]
        r["notes"] = f"auto-verified: evidence quote matched the {source['source']} summary of episode {episode}"
    accepted = store.add(entry, records)
    log(f"{show['name']} ep {episode}: {len(accepted)} facts from {source['source']} ({rejected} quotes did not match)")
    return accepted


def episode_facts(store: KnowledgeStore, anime: str) -> List[dict]:
    """A show's episode facts, newest episode first, story order within an episode."""
    facts = [r for r in store.facts_for(anime) if "episode" in r.get("tags", []) and r.get("verified")]

    def ep(r: dict) -> int:
        tag = next((t for t in r["tags"] if t.startswith("ep-")), "ep-0")
        return int(tag[3:]) if tag[3:].isdigit() else 0
    return sorted(facts, key=lambda r: (-ep(r), r["id"]))


# ------------------------------------------------------------------------------------------------ fan talk

THREADS_QUERY = """query ($id: Int) { Page(perPage: 8) {
  threads(mediaCategoryId: $id, sort: CREATED_AT_DESC) { id title replyCount viewCount createdAt } } }"""
COMMENTS_QUERY = """query ($id: Int) { Page(perPage: 40) {
  threadComments(threadId: $id) { likeCount comment(asHtml: false) } } }"""
CRUDE = re.compile(r"\b(tit+(s|ies|ty)|tidd|titt|booty|thicc|waifu material|boob|ass\b|fuck|shit|dick|cock|pussy|sex|nsfw|horny|hentai|nigg|fag|retard)", re.I)
FAN_TALK_SHOWS = 12


def fan_talk(show: dict, episode: int, opener: Callable = urllib.request.urlopen) -> Optional[dict]:
    """What fans said about this episode in its AniList discussion thread: size, and the most-liked comments (no names).
    Evidence of what fans feel and ask - never a fact for a script."""
    import time as _time

    threads = _post(THREADS_QUERY, {"id": show["anilist_id"]}, opener)["Page"]["threads"] or []
    thread = next((t for t in threads if re.search(r"\bepisode\s*0*%d\b" % episode, t["title"], re.I)), None)
    if not thread:
        return None
    _time.sleep(2.2)  # AniList allows 30 requests a minute
    comments = _post(COMMENTS_QUERY, {"id": thread["id"]}, opener)["Page"]["threadComments"] or []
    top = []
    for c in sorted(comments, key=lambda c: -(c.get("likeCount") or 0)):
        text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>|~!|!~|__|\*\*|img\d*\(.*?\)", " ", c.get("comment") or ""))).strip()
        if len(text) < 12 or CRUDE.search(text):
            continue
        top.append(text[:180])
        if len(top) >= 5:
            break
    return {"episode": episode, "thread": thread["title"][:120], "replies": thread.get("replyCount") or 0,
            "views": thread.get("viewCount") or 0, "top": top}


# ------------------------------------------------------------------------------------------------ any web page

# Owner, 11 Dec: "discard my rule, block nothing" - the TEXT of any page may be read and quoted. Only Meta's own sites
# stay out (repo rule 3: Instagram/Meta traffic stays minimal and only through the API, to protect the account).
# Pictures and video clips are not taken from these pages: clips still come from official accounts only.
BLOCKED_HOSTS = re.compile(r"(^|\.)(instagram\.com|facebook\.com|fb\.com|threads\.net)$", re.I)
URL_RE = re.compile(r"https?://[^\s\"'<>)\]]+")

ARTICLE_SYSTEM = """You extract verifiable facts about an anime from a web article (episode recap, review or news).
Rules:
- Use ONLY what the article states as fact. Skip the writer's opinions, guesses, ratings and anything about other shows.
- Every fact needs "evidence_quote": an EXACT, contiguous, copy-pasted excerpt (20-250 characters) of the article.
- 3-7 facts. "content": one or two plain sentences (max 300 characters).
- "spoiler_level": none | low | medium | high (deaths, reveals, twists, endings = high).
- "category": plot_event, relationship, ability, backstory, production or trivia.
Return JSON: {"facts": [{"title": str, "content": str, "evidence_quote": str, "characters": [str],
"category": str, "spoiler_level": str, "tags": [str]}]}"""


def page_text(url: str, opener: Callable = urllib.request.urlopen, limit: int = 12000) -> str:
    """The readable paragraphs of a web page (scripts, menus and markup dropped)."""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; " + USER_AGENT + ")",
                                               "Accept": "text/html"})
    with opener(req, timeout=30) as resp:
        raw = resp.read(3_000_000).decode("utf-8", "replace")
    raw = re.sub(r"(?is)<(script|style|noscript|nav|header|footer|aside|form)[^>]*>.*?</\1>", " ", raw)
    paras = [html.unescape(re.sub(r"<[^>]+>", "", p)) for p in re.findall(r"(?is)<p[^>]*>(.*?)</p>", raw)]
    paras = [re.sub(r"\s+", " ", p).strip() for p in paras]
    return "\n".join(p for p in paras if len(p) > 60)[:limit]


def ingest_url(llm, store: KnowledgeStore, anime: str, url: str, episode: Optional[int] = None,
               aired_at: Optional[int] = None, opener: Callable = urllib.request.urlopen,
               anilist_id: Optional[int] = None) -> List[dict]:
    """Facts from a page the team found (the agents' Google search): kept only where the quote is on the page."""
    if BLOCKED_HOSTS.search(urllib.parse.urlparse(url).netloc or ""):
        log(f"skipped {url}: not a source we use")
        return []
    try:
        text = page_text(url, opener)
    except Exception as exc:  # 11 Dec: Anime News Network refuses our reader (HTTP 403)
        log(f"{url}: our reader was refused ({type(exc).__name__}); asking Exa for the page text")
        text = ""
    if len(text) < MIN_SUMMARY:
        text = engine_text(url, opener) or text
    show_words = [w for w in re.findall(r"[a-z0-9]+", normalize(base_name(anime)[0])) if len(w) > 2][:3]
    if len(text) < MIN_SUMMARY or (show_words and not all(w in normalize(text) for w in show_words)):
        log(f"skipped {url}: no article text about {anime}")
        return []
    entry = store.ensure_anime(anime, anilist_id)
    label = f"Episode {episode}" if episode else "Article"
    reply = llm.json(ARTICLE_SYSTEM, f"Anime: {anime}\n{label}\n\nARTICLE ({url}):\n{text}", max_tokens=2500,
                     temperature=0.2)
    records, rejected = build_records(reply.get("facts") or [], entry, url, text)
    tags = episode_tags(episode, aired_at) if episode and aired_at else (["episode", f"ep-{episode}"] if episode else [])
    for r in records:
        if episode:
            r["title"] = f"Ep {episode}: {r['title']}"[:120]
        r["tags"] = tags + [t for t in r["tags"] if t not in tags][:4]
        r["source_type"], r["license"] = "news", None
        r["notes"] = f"auto-verified: evidence quote matched the text of {urllib.parse.urlparse(url).netloc}"
    accepted = store.add(entry, records)
    log(f"{anime}: {len(accepted)} facts from {url} ({rejected} quotes did not match)")
    return accepted


# ------------------------------------------------------------------------------------------------ web search
# Owner, 11 Dec 2026: use Exa and Tavily (free tiers) for episodes Wikipedia and the fan wiki have not written up.
# They only FIND recap pages: we open the page ourselves and keep only facts quoted from it (build_records), as
# with the agents' links. A search engine's own summary never reaches a script.

def _search_post(url: str, body: dict, headers: dict, opener: Callable) -> dict:
    req = urllib.request.Request(url, json.dumps(body).encode("utf-8"),
                                 {"Content-Type": "application/json", **headers})
    with opener(req, timeout=40) as resp:
        return json.loads(resp.read().decode("utf-8"))


def tavily_search(query: str, since: date, opener: Callable = urllib.request.urlopen) -> List[dict]:
    key = os.environ.get("TAVILY_API_KEY", "").strip()
    if not key:
        return []
    data = _search_post("https://api.tavily.com/search",
                        {"query": query, "search_depth": "basic", "max_results": SEARCH_RESULTS,
                         "include_raw_content": "text", "start_date": since.isoformat()},
                        {"Authorization": f"Bearer {key}"}, opener)
    return [{"url": r.get("url") or "", "title": r.get("title") or "", "engine": "Tavily",
             "text": r.get("raw_content") or r.get("content") or ""} for r in data.get("results") or []]


def exa_search(query: str, since: date, opener: Callable = urllib.request.urlopen) -> List[dict]:
    key = os.environ.get("EXA_API_KEY", "").strip()
    if not key:
        return []
    data = _search_post("https://api.exa.ai/search",
                        {"query": query, "type": "auto", "numResults": SEARCH_RESULTS,
                         "startPublishedDate": f"{since.isoformat()}T00:00:00Z",
                         "contents": {"text": {"maxCharacters": 12000}}},
                        {"x-api-key": key}, opener)
    return [{"url": r.get("url") or "", "title": r.get("title") or "", "engine": "Exa",
             "text": r.get("text") or ""} for r in data.get("results") or []]


SEARCH_ENGINES = (tavily_search, exa_search)


SOURCE_RE = re.compile(r"(?i)\bsource:\s*([^;|\n]{8,160})")


def find_page(described: str, opener: Callable = urllib.request.urlopen) -> Optional[str]:
    """The address of a page the agents described by title and site (11 Dec: Salesforce's trust layer turns links the
    agents write into "URL_Redacted", so they name the page instead and we look it up)."""
    since = (datetime.now(timezone.utc) - timedelta(days=30)).date()
    site = re.sub(r"[^a-z0-9]", "", normalize(described.split(" - ")[0])) if " - " in described else ""
    for engine in SEARCH_ENGINES:
        try:
            hits = [h for h in engine(described.strip(), since, opener)
                    if urllib.parse.urlparse(h["url"]).netloc and not BLOCKED_HOSTS.search(urllib.parse.urlparse(h["url"]).netloc)]
            # the site the agent named first ("Anime News Network" -> animenewsnetwork.com), and a page that is an
            # article (11 Dec: a tavily.com company page and an episode-date index came back first)
            hits.sort(key=lambda h: (not (site and site in re.sub(r"[^a-z0-9]", "", urllib.parse.urlparse(h["url"]).netloc)),
                                     len(urllib.parse.urlparse(h["url"]).path.strip("/")) < 12))
            if hits:
                log(f"source {described[:80]!r} -> {hits[0]['url']} ({hits[0]['engine']})")
                return hits[0]["url"]
        except Exception as exc:
            log(f"{engine.__name__} could not look up {described[:60]!r}: {type(exc).__name__}")
    return None


def engine_text(url: str, opener: Callable = urllib.request.urlopen) -> str:
    """The text of one page through Exa's contents endpoint, for sites that refuse our own reader."""
    key = os.environ.get("EXA_API_KEY", "").strip()
    if not key:
        return ""
    try:
        data = _search_post("https://api.exa.ai/contents", {"urls": [url], "text": {"maxCharacters": 12000}},
                            {"x-api-key": key}, opener)
        rows = data.get("results") or []
        return re.sub(r"[ \t]+", " ", (rows[0].get("text") or "") if rows else "")[:12000]
    except Exception as exc:
        log(f"Exa could not read {url}: {type(exc).__name__}")
        return ""


def search_available() -> bool:
    return any(os.environ.get(k, "").strip() for k in ("TAVILY_API_KEY", "EXA_API_KEY"))


def about_episode(text: str, show_name: str, episode: int) -> bool:
    """The page is about this show (its name's words) and names this episode number."""
    norm = normalize(text)
    words = [w for w in re.findall(r"[a-z0-9]+", normalize(base_name(show_name)[0])) if len(w) > 2][:3]
    if words and not all(w in norm for w in words):
        return False
    return bool(re.search(rf"\b(episode|ep\.?|#)\s*{episode}\b", norm))


def web_episode(show: dict, episode: int, aired_at: int, opener: Callable = urllib.request.urlopen,
                engines=None) -> Optional[dict]:
    """A recap page for this episode found by web search, its text read from the page itself when we can."""
    since = datetime.fromtimestamp(aired_at, JST).date() - timedelta(days=1)
    query = f"{base_name(show['name'])[0]} episode {episode} recap"
    for engine in engines or SEARCH_ENGINES:
        try:
            hits = engine(query, since, opener)
        except Exception as exc:
            log(f"{engine.__name__} failed for {show['name']} ep {episode}: {type(exc).__name__}: {str(exc)[:120]}")
            continue
        log(f"{engine.__name__} for {query!r}: {len(hits)} results "
            f"({', '.join(urllib.parse.urlparse(h['url']).netloc for h in hits[:6]) or '-'})")
        for hit in hits:
            host = urllib.parse.urlparse(hit["url"]).netloc
            if not host or BLOCKED_HOSTS.search(host):  # Meta's sites only (rule 3); owner: block nothing else
                continue
            try:
                text = page_text(hit["url"], opener)
            except Exception:
                text = ""
            if len(text) < MIN_SUMMARY:  # the site refused our reader: the engine's copy of the same page
                text = re.sub(r"[ \t]+", " ", hit["text"] or "")[:12000]
            if len(text) < MIN_SUMMARY or not about_episode(text, show["name"], episode):
                continue
            log(f"{show['name']} ep {episode}: recap found by {hit['engine']} at {host}")
            return {"url": hit["url"], "source": f"{host} (found by {hit['engine']})", "license": None,
                    "source_type": "news", "title": "", "text": text[:8000]}
    return None


# ------------------------------------------------------------------------------------------------ the desk

def load_state(directory: Path = DEFAULT_KNOWLEDGE_DIR) -> dict:
    try:
        return json.loads((Path(directory) / SEASON_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"shows": [], "episodes": {}}


def save_state(state: dict, directory: Path = DEFAULT_KNOWLEDGE_DIR) -> None:
    (Path(directory) / SEASON_FILE).write_text(json.dumps(state, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def _when(value: Optional[str]) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(value) if value else None
    except ValueError:
        return None


def search_allowance(state: dict, now: datetime) -> int:
    """Searches still allowed today (UTC day), across every desk run."""
    budget = state.get("search_budget") or {}
    used = budget.get("used", 0) if budget.get("day") == now.date().isoformat() else 0
    return max(0, SEARCHES_PER_DAY - used)


def spend_search(state: dict, now: datetime) -> None:
    day = now.date().isoformat()
    budget = state.get("search_budget") or {}
    state["search_budget"] = {"day": day, "used": (budget.get("used", 0) if budget.get("day") == day else 0) + 1}


def _show_records(state: dict, anilist_id) -> List[dict]:
    prefix = f"{anilist_id}:"
    return [v for k, v in (state.get("episodes") or {}).items() if k.startswith(prefix)]


def search_queue(candidates: List[Tuple[dict, List[Tuple[int, int]]]], state: dict, now: datetime) -> List[Tuple[dict, int, int]]:
    """Which airing shows get a recap search, fairest first.

    11 Dec: 27 of 40 airing shows had no told episode because the three searches of each run always went to the most
    popular shows (and their previous episode too), and an episode tried by Wikipedia was locked for six hours whether
    or not it had been searched. Now every show without a told newest episode takes its turn: shows that never had an
    episode told first, then the show searched longest ago, then popularity. One search per show per run; an episode is
    searched at most once a day and SEARCHES_PER_EPISODE times in all; the episode before is tried when the newest is
    resting. Recap sites need a few hours after the broadcast.
    """
    queue = []
    for show, broadcasts in candidates:
        records = _show_records(state, show.get("anilist_id"))
        ever_told = any(r.get("facts") for r in records)
        last = max((r.get("searched_at") or "" for r in records), default="")
        for episode, aired_at in broadcasts:
            rec = state["episodes"].get(f"{show['anilist_id']}:{episode}") or {}
            if rec.get("facts"):
                break  # the newest we can tell is told
            if now.timestamp() - aired_at < SEARCH_AFTER_HOURS * 3600:
                continue
            if rec.get("searches", 1 if rec.get("searched_at") else 0) >= SEARCHES_PER_EPISODE:
                continue
            searched = _when(rec.get("searched_at"))
            if searched and now - searched < timedelta(hours=SEARCH_HOURS):
                continue
            queue.append(((ever_told, last, -(show.get("popularity") or 0)), show, episode, aired_at))
            break
    queue.sort(key=lambda q: q[0])
    return [(show, episode, aired_at) for _, show, episode, aired_at in queue]


def run_desk(llm, store: KnowledgeStore, now: Optional[datetime] = None, max_llm_calls: int = 8,
             only: Optional[str] = None, opener: Callable = urllib.request.urlopen,
             directory: Path = DEFAULT_KNOWLEDGE_DIR) -> dict:
    """Refresh the season snapshot and ingest the newest episodes that have a summary now. Returns a report.

    1. Free sources (Wikipedia, fan wiki) for every airing show whose newest episode is not told yet.
    2. Web search (Tavily, Exa) for the shows still without one, in fair turns (search_queue), within the day's budget.
    3. Anime vs manga comparisons (pipeline.adaptation) and "loved X? watch this" bridges (pipeline.bridge).
    """
    now = now or datetime.now(timezone.utc)
    state = load_state(directory)
    shows = season_snapshot(now, opener)
    state["updated_at"] = now.isoformat(timespec="seconds")
    state["shows"] = shows
    state.setdefault("episodes", {})
    report = {"shows": len(shows), "ingested": {}, "pending": [], "searched": [], "errors": []}
    calls = 0
    wanted = [s for s in shows if not only or normalize(only) in {normalize(n) for n in [s["name"], *s["aliases"]]}]
    untold: List[Tuple[dict, List[Tuple[int, int]]]] = []  # shows whose newest episode is still untold -> web search
    for show in wanted:
        if not show.get("last_episode"):
            continue
        if (state["episodes"].get(f"{show['anilist_id']}:{show['last_episode']}") or {}).get("facts"):
            continue  # the newest episode is told
        broadcasts = [(show["last_episode"], show["last_aired_at"])]
        if show["last_episode"] > 1:  # the newest summary is often written a few days late: the one before is still news
            try:
                rows = _post(RECENT_QUERY, {"id": show["anilist_id"], "now": int(now.timestamp())}, opener)["Page"]
                broadcasts += [(r["episode"], r["airingAt"]) for r in rows["airingSchedules"]
                               if r["episode"] == show["last_episode"] - 1]
            except Exception:
                pass
        for episode, aired_at in broadcasts:
            key = f"{show['anilist_id']}:{episode}"
            seen = state["episodes"].get(key) or {}
            if seen.get("facts"):
                break  # the newest one we can tell is already in the library
            if calls >= max_llm_calls:
                break
            tried = _when(seen.get("tried_at"))
            if tried and now - tried < timedelta(hours=RETRY_HOURS):
                continue
            record = state["episodes"].setdefault(key, {"show": show["name"], "episode": episode, "aired_at": aired_at})
            record["tried_at"] = now.isoformat(timespec="seconds")
            try:
                source = episode_source(show, episode, aired_at, opener)
            except Exception as exc:
                report["errors"].append(f"{show['name']}: {type(exc).__name__}: {str(exc)[:120]}")
                continue
            if not source:
                report["pending"].append(f"{show['name']} ep {episode}")
                continue
            try:
                calls += 1
                facts = ingest_episode(llm, store, show, episode, aired_at, source)
            except Exception as exc:  # LLM quota: try again next run
                record.pop("tried_at", None)
                report["errors"].append(f"{show['name']}: {type(exc).__name__}: {str(exc)[:120]}")
                break
            record.update(facts=[f["id"] for f in facts], url=source["url"], source=source["source"])
            report["ingested"][f"{show['name']} ep {episode}"] = len(facts)
            break
        if not (state["episodes"].get(f"{show['anilist_id']}:{show['last_episode']}") or {}).get("facts"):
            untold.append((show, broadcasts))  # even when the episode before is told: the newest is the news
    if search_available():
        allowance = min(SEARCHES_PER_RUN, search_allowance(state, now))
        for show, episode, aired_at in search_queue(untold, state, now):
            if allowance <= 0 or calls >= max_llm_calls:
                break
            allowance -= 1
            spend_search(state, now)
            key = f"{show['anilist_id']}:{episode}"
            record = state["episodes"].setdefault(key, {"show": show["name"], "episode": episode, "aired_at": aired_at})
            record["searched_at"] = now.isoformat(timespec="seconds")
            record["searches"] = record.get("searches", 0) + 1
            try:
                source = web_episode(show, episode, aired_at, opener)
            except Exception as exc:
                record["search_result"] = f"error: {type(exc).__name__}"
                report["errors"].append(f"search {show['name']}: {type(exc).__name__}: {str(exc)[:120]}")
                continue
            if not source:
                record["search_result"] = "no page that names this episode"
                report["searched"].append(f"{show['name']} ep {episode}: nothing usable")
                continue
            record["search_result"] = f"found: {source['source']}"
            try:
                calls += 1
                facts = ingest_episode(llm, store, show, episode, aired_at, source)
            except Exception as exc:
                report["errors"].append(f"{show['name']}: {type(exc).__name__}: {str(exc)[:120]}")
                break
            record.update(facts=[f["id"] for f in facts], url=source["url"], source=source["source"])
            report["searched"].append(f"{show['name']} ep {episode}: {len(facts)} facts from {source['source']}")
            report["ingested"][f"{show['name']} ep {episode}"] = len(facts)
    try:  # what the anime changed from the manga / light novel (fan wiki first, then the search budget left)
        from .adaptation import run_adaptations

        report["adaptation"] = run_adaptations(llm, store, wanted, state, now, opener,
                                               max_calls=max(0, max_llm_calls - calls) if not only else 1)
    except Exception as exc:
        report["errors"].append(f"adaptation: {type(exc).__name__}: {str(exc)[:120]}")
    if not only:
        try:  # "loved X? watch this": older hits that share real traits with an airing show (AniList, once a day)
            from .bridge import refresh_bridges

            report["bridges"] = refresh_bridges(state, now, opener)
        except Exception as exc:
            report["errors"].append(f"bridges: {type(exc).__name__}: {str(exc)[:120]}")
    import time as _time

    for show in [s for s in shows if s.get("last_episode")][:FAN_TALK_SHOWS]:  # what fans say about the newest episode
        try:
            _time.sleep(2.2)
            talk = fan_talk(show, show["last_episode"], opener)
            if talk:
                show["fan_talk"] = talk
        except Exception as exc:
            report["errors"].append(f"fan talk {show['name']}: {type(exc).__name__}")
    for show in shows:  # what the agents and planner see
        told = [(int(k.split(":")[1]), v) for k, v in state["episodes"].items()
                if k.split(":")[0] == str(show["anilist_id"]) and v.get("facts")]
        newest = max(told, key=lambda t: t[0]) if told else None
        show["told_episode"] = newest[0] if newest else None
        show["latest_facts"] = len(newest[1]["facts"]) if newest else 0
        if newest:  # the story itself, so the agents can see what kind of Reel this material makes
            ids = set(newest[1]["facts"])
            try:
                show["beats"] = [re.sub(r"^Ep \d+:\s*", "", f["title"]) for f in store.facts_for(show["name"])
                                 if f.get("id") in ids][:7]
            except Exception:
                show["beats"] = []
        try:
            from .adaptation import adaptation_summary

            show["adaptation"] = adaptation_summary(state, show)
        except Exception:
            show["adaptation"] = None
    state["last_run"] = {"at": now.isoformat(timespec="seconds"), "only": only or None,
                         "ingested": report["ingested"], "searched": report["searched"],
                         "search_budget": state.get("search_budget"), "errors": report["errors"][:10]}
    save_state(state, directory)
    return report


def airing_now(state: Optional[dict] = None, now: Optional[datetime] = None, limit: int = 20) -> List[str]:
    """Readable lines for the agents: show, latest episode and how long ago, facts ready, next episode."""
    state = state or load_state()
    now = now or datetime.now(timezone.utc)
    lines = []
    ordered = sorted(state.get("shows") or [], key=lambda s: (not s.get("latest_facts"), -(s.get("popularity") or 0)))
    for s in ordered[:limit]:  # shows we can tell first: a plan on them can be made today
        parts = [s["name"]]
        if s.get("last_episode"):
            hours = int((now.timestamp() - s["last_aired_at"]) // 3600)
            ago = f"{hours} h ago" if hours < 48 else f"{hours // 24} days ago"
            ready = (f"{s['latest_facts']} verified facts for ep {s['told_episode']}" if s.get("latest_facts")
                     else "no episode summary yet")
            parts.append(f"ep {s['last_episode']}{' (FINALE)' if s.get('finale') else ''} aired {ago}, {ready}")
            if s.get("beats"):
                parts.append("what happens: " + "; ".join(s["beats"]))
        if s.get("adaptation"):  # Anime vs Manga material exists (pipeline.adaptation)
            parts.append(s["adaptation"])
        bridge = ((state.get("bridges") or {}).get("pairs") or {}).get(str(s.get("anilist_id")))
        if bridge and bridge.get("line"):  # Loved X? Watch This material exists (pipeline.bridge)
            parts.append(bridge["line"])
        if s.get("next_episode") and s.get("next_airing_at"):
            parts.append(f"ep {s['next_episode']} airs {datetime.fromtimestamp(s['next_airing_at'], IST).strftime('%a %d %b %H:%M IST')}")
        parts.append(f"popularity {s.get('popularity', 0):,}, trending {s.get('trending', 0)}")
        lines.append(" | ".join(parts))
    return lines


def fan_talk_lines(state: Optional[dict] = None, limit: int = 8) -> List[str]:
    """"<show> ep N thread (R replies, V views): "comment" | "comment"" - busiest threads first."""
    state = state or load_state()
    talks = [(s["name"], s["fan_talk"]) for s in state.get("shows") or [] if s.get("fan_talk")]
    talks.sort(key=lambda t: -(t[1].get("replies") or 0))
    return [f"{name} ep {t['episode']} thread ({t['replies']} replies, {t['views']} views): "
            + " | ".join(f'"{c}"' for c in t["top"][:4]) for name, t in talks[:limit]]


def main(argv=None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Episode desk: season snapshot + newest episode facts")
    parser.add_argument("--max-llm-calls", type=int, default=8)
    parser.add_argument("--only", default="", help="one show")
    parser.add_argument("--dry-run", action="store_true", help="snapshot and sources only, no LLM")
    args = parser.parse_args(argv)
    if args.dry_run:
        now = datetime.now(timezone.utc)
        for s in season_snapshot(now)[:MAX_SHOWS]:
            src = episode_source(s, s["last_episode"], s["last_aired_at"]) if s.get("last_episode") else None
            print(f"{s['name'][:45]:45} ep {s.get('last_episode')} pop {s['popularity']:>7} -> "
                  f"{(src or {}).get('source', '-')} {len((src or {}).get('text', ''))} chars")
        return 0
    from integrations.salesforce import SalesforceClient
    from pipeline.llm import LLM, AgentforceLLM, ChainLLM

    sf = SalesforceClient.from_env()
    try:
        cloudflare = LLM.from_env()
    except ValueError:
        cloudflare = None
    llm = ChainLLM([AgentforceLLM(sf) if sf else None, cloudflare])
    report = run_desk(llm, KnowledgeStore(DEFAULT_KNOWLEDGE_DIR), max_llm_calls=args.max_llm_calls, only=args.only or None)
    print(json.dumps(report, indent=1))
    if sf:
        try:
            publish_airing_now(sf)
        except Exception as exc:
            log(f"could not publish airing_now to Salesforce ({type(exc).__name__}: {str(exc)[:160]})")
    return 0


def publish_airing_now(sf, state: Optional[dict] = None) -> None:
    """The agents read it from the playbook key airing_now (planning evidence + get_mission_progress)."""
    state = state or load_state()
    value = json.dumps({"updated_at": state.get("updated_at"), "lines": airing_now(state),
                        "fan_talk": fan_talk_lines(state)}, ensure_ascii=False)
    sf.upsert("Agent_Playbook__c", "Key__c", "airing_now", {"Name": "airing_now", "Value__c": value[:32000]})


if __name__ == "__main__":
    sys.exit(main())
