"""Two more free, keyless picture sources for a show (10 Dec 2026): Shikimori and Bangumi.

They sit with MyAnimeList / Kitsu in video/more_art.py, so their pictures are tried BEFORE the keyed Google Images
chain (video/image_search.py), which stays the last resort and spends paid-tier credits only when these come up short.

- Shikimori (https://shikimori.io; shikimori.one answers 403): real episode screenshots.
    GET /api/animes/{id}               Shikimori ids ARE MyAnimeList ids, so with AniList's idMal no search is needed
    GET /api/animes?search=...&limit=5 otherwise; hits carry name (romaji) and aired_on
    GET /api/animes/{id}/screenshots   -> [{original, preview}], paths relative to https://shikimori.io
  Docs https://shikimori.io/api/doc/1.0: "API access is limited by 5rps and 90rpm"; "Add your Oauth2 Application name to
  User-Agent requests header. Don't mimic a browser." We send a plain app name and make at most a few calls per show,
  spaced SHIKI_GAP apart and cached in the repo, so a render rarely calls it at all.
- Bangumi (https://api.bgm.tv, spec github.com/bangumi/api open-api/v0.yaml): official character art, often more of
  it than MyAnimeList for a new show.
    POST /v0/search/subjects?limit=5  {"keyword": ..., "filter": {"type": [2]}}   (type 2 = anime)
    GET  /v0/subjects/{id}/characters -> [{id, name (Japanese), relation, images.large}]
    GET  /v0/characters/{id}          -> infobox with romaji / Chinese aliases, to match a script's character name
  User-Agent rules, github.com/bangumi/api/blob/master/docs-raw/user%20agent.md: non-browser clients must send a UA
  with the developer's ID and the app name, open-source projects should add the project homepage, and library default
  UAs may be blocked. Hence BGM_UA below (the public repo's owner/name and URL; no personal data). Public reads need
  no token.

Guards:
- Wrong show: a hit is accepted only when one of its titles (Japanese, romaji, English, aliases) equals one of ours
  after normalising, or contains it with the same year. "最強の魔女" must never pick 最強の王様.
- Named characters: a Bangumi picture is offered for a named character only when the name is matched confidently
  (AniList's native name equals the Bangumi name / alias, or one cast member uniquely shares the most romaji name
  words). Otherwise Bangumi art and every Shikimori screenshot are generic show shots: scene and mood pictures.
- Every picture still goes through the same gates as any other: size, image inspector, picture ranker / character
  check, rejection memory, dedupe, house art style and the after-render check.

Cache: ids and URL lists per show live in assets/picture_memory/shikimori_bangumi_cache.json (committed after each
Reel by reel.yml with the rest of picture_memory). Ids are kept for good; URL lists are refreshed after REUSE_DAYS
(new episodes add screenshots); a show neither site knows is not searched again for REUSE_DAYS. A network error is
never cached.
"""

from __future__ import annotations

import json
import re
import time
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional

SHIKI = "https://shikimori.io"
BGM = "https://api.bgm.tv"
SHIKI_UA = "SenpaiReels/1.0"
BGM_UA = "pratiks2003/SenpaiReels/1.0 (https://github.com/pratiks2003/anime-facts-automation)"
CACHE_FILE = Path(__file__).resolve().parent.parent / "assets" / "picture_memory" / "shikimori_bangumi_cache.json"
REUSE_DAYS = 7
SHIKI_GAP = 0.6   # seconds between Shikimori calls: under its 5/s, and a show needs 2-3 calls, far under 90/min
BGM_GAP = 0.4
MAX_SCREENS = 40
MAX_CAST = 60
MAX_DETAILS = 12  # Bangumi character pages read per show to find romaji aliases (main cast first), each cached

_last = {"shiki": 0.0, "bgm": 0.0}


def log(msg: str) -> None:
    print(f"[art] {msg}", flush=True)


def _wait(which: str, gap: float) -> None:
    pause = gap - (time.time() - _last[which])
    if pause > 0:
        time.sleep(pause)
    _last[which] = time.time()


def _json(req: urllib.request.Request, opener: Callable, timeout: int = 20):
    with opener(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def _shiki(path: str, opener: Callable):
    _wait("shiki", SHIKI_GAP)
    return _json(urllib.request.Request(SHIKI + path, headers={"User-Agent": SHIKI_UA, "Accept": "application/json"}),
                 opener)


def _bgm(path: str, opener: Callable, body: Optional[dict] = None):
    _wait("bgm", BGM_GAP)
    headers = {"User-Agent": BGM_UA, "Accept": "application/json"}
    data = None
    if body is not None:
        data, headers["Content-Type"] = json.dumps(body, ensure_ascii=False).encode("utf-8"), "application/json"
    return _json(urllib.request.Request(BGM + path, data=data, headers=headers,
                                        method="POST" if body is not None else "GET"), opener)


# ---- names and titles --------------------------------------------------------------------------------------------

def norm(text: str) -> str:
    """'テムパル～アイテムの力～' == 'テムパル ~アイテムの力~'; 'Tempal: Item no Chikara' == 'tempal item no chikara'."""
    return "".join(re.findall(r"\w+", unicodedata.normalize("NFKC", str(text or "")).casefold())).replace("_", "")


def _year(date: str) -> Optional[int]:
    m = re.match(r"(\d{4})", str(date or ""))
    return int(m.group(1)) if m else None


def same_show(theirs: Iterable[str], ours: Iterable[str], their_date: str = "", our_year: Optional[int] = None) -> bool:
    """Equal titles (normalised), or one containing the other with the same year. Both years known and 2+ apart =
    a different show even with an equal title (remakes, sequels)."""
    year = _year(their_date)
    if year and our_year and abs(year - our_year) > 1:
        return False
    a = {norm(t) for t in theirs if norm(t)}
    b = {norm(t) for t in ours if norm(t)}
    if a & b:
        return True
    same_year = bool(year and our_year and year == our_year)
    return same_year and any(len(min(x, y, key=len)) >= 6 and (x in y or y in x) for x in a for y in b)


def _infobox_values(infobox, keys: Optional[set] = None) -> List[str]:
    out: List[str] = []
    for item in infobox or []:
        if keys is not None and item.get("key") not in keys:
            continue
        value = item.get("value")
        if isinstance(value, str):
            out.append(value)
        elif isinstance(value, list):
            out += [str(v.get("v")) for v in value if isinstance(v, dict) and v.get("v")]
    return out


def _words(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", unicodedata.normalize("NFKC", text or "").casefold()) if len(w) > 2}


# ---- the cache -----------------------------------------------------------------------------------------------------

class Memory:
    def __init__(self, path: Optional[Path] = None, now: Optional[datetime] = None):
        self.path = Path(path or CACHE_FILE)
        self.now = now or datetime.now(timezone.utc)
        try:
            self.data: Dict[str, dict] = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}

    def show(self, title: str) -> dict:
        return self.data.setdefault(norm(title) or "?", {})

    def fresh(self, entry: Optional[dict]) -> bool:
        try:
            return datetime.fromisoformat(entry["at"]) > self.now - timedelta(days=REUSE_DAYS)
        except (TypeError, KeyError, ValueError):
            return False

    def stamp(self) -> str:
        return self.now.isoformat(timespec="seconds")

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.data, indent=1, sort_keys=True, ensure_ascii=False) + "\n",
                                 encoding="utf-8")
        except OSError:
            pass


def show_info(title: str, anilist: Optional[dict] = None, mal_id: Optional[int] = None) -> dict:
    """What we know about the show from AniList (video/official_art.anilist_gallery) plus a MyAnimeList id."""
    a = anilist or {}
    titles = a.get("titles") or {}
    return {"title": title, "romaji": titles.get("romaji") or "", "english": titles.get("english") or "",
            "native": titles.get("native") or "", "year": a.get("year"),
            "mal_id": mal_id or a.get("idMal"), "native_names": list(a.get("native_names") or [])}


def _ours(info: dict) -> List[str]:
    return [t for t in (info.get("native"), info.get("romaji"), info.get("english"), info.get("title")) if t]


# ---- Shikimori -----------------------------------------------------------------------------------------------------

def shikimori_id(info: dict, opener: Callable) -> Optional[int]:
    if info.get("mal_id"):
        found = _shiki(f"/api/animes/{int(info['mal_id'])}", opener)
        return int(found["id"]) if isinstance(found, dict) and found.get("id") else None
    query = info.get("romaji") or info.get("english") or info.get("title")
    hits = _shiki(f"/api/animes?{urllib.parse.urlencode({'search': query, 'limit': 5})}", opener) or []
    for hit in hits:
        if same_show([hit.get("name") or ""], _ours(info), hit.get("aired_on") or "", info.get("year")):
            return int(hit["id"])
    for hit in hits[:2]:  # an English-only title: the hit's own page lists its English and Japanese titles
        page = _shiki(f"/api/animes/{int(hit['id'])}", opener) or {}
        theirs = [page.get("name") or "", *(page.get("english") or []), *(page.get("japanese") or []),
                  *(page.get("synonyms") or [])]
        if same_show(theirs, _ours(info), page.get("aired_on") or "", info.get("year")):
            return int(hit["id"])
    return None


def shikimori_screens(shiki_id: int, opener: Callable) -> List[str]:
    rows = _shiki(f"/api/animes/{int(shiki_id)}/screenshots", opener) or []
    urls = [SHIKI + r["original"] if str(r.get("original", "")).startswith("/") else r.get("original")
            for r in rows if isinstance(r, dict)]
    return [u for u in urls if u][:MAX_SCREENS]


def shikimori_pictures(info: dict, opener: Callable = urllib.request.urlopen, memory: Optional[Memory] = None) -> List[str]:
    memory = memory or Memory()
    entry = memory.show(info["title"]).setdefault("shikimori", {})
    if memory.fresh(entry):
        return list(entry.get("screens") or [])
    if entry.get("id") is None:  # a known id is kept for good; an unknown show is searched again after REUSE_DAYS
        entry["id"] = shikimori_id(info, opener)
    entry["screens"] = shikimori_screens(entry["id"], opener) if entry["id"] else []
    entry["at"] = memory.stamp()
    memory.save()
    return list(entry["screens"])


# ---- Bangumi -------------------------------------------------------------------------------------------------------

def bangumi_subject(info: dict, opener: Callable) -> Optional[int]:
    """The Japanese title first (what Bangumi is written in), then romaji, then English."""
    tried = set()
    for keyword in _ours(info):
        if norm(keyword) in tried:
            continue
        tried.add(norm(keyword))
        found = _bgm("/v0/search/subjects?limit=5", opener, {"keyword": keyword, "filter": {"type": [2]}}) or {}
        for hit in found.get("data") or []:
            if hit.get("type") not in (None, 2):
                continue
            theirs = [hit.get("name") or "", hit.get("name_cn") or "", *_infobox_values(hit.get("infobox"))]
            if same_show(theirs, _ours(info), hit.get("date") or "", info.get("year")):
                return int(hit["id"])
    return None


def bangumi_characters(subject_id: int, opener: Callable) -> List[dict]:
    rows = _bgm(f"/v0/subjects/{int(subject_id)}/characters", opener) or []
    rows = [r for r in rows if isinstance(r, dict) and r.get("id") and (r.get("images") or {}).get("large")]
    rows.sort(key=lambda r: 0 if r.get("relation") == "主角" else 1)  # 主角 = main character
    return [{"id": int(r["id"]), "name": r.get("name") or "", "relation": r.get("relation") or "",
             "image": r["images"]["large"]} for r in rows[:MAX_CAST]]


def bangumi_cast(info: dict, opener: Callable = urllib.request.urlopen, memory: Optional[Memory] = None) -> List[dict]:
    memory = memory or Memory()
    entry = memory.show(info["title"]).setdefault("bangumi", {})
    if memory.fresh(entry):
        return list(entry.get("characters") or [])
    if entry.get("id") is None:
        entry["id"] = bangumi_subject(info, opener)
    entry["characters"] = bangumi_characters(entry["id"], opener) if entry["id"] else []
    entry["at"] = memory.stamp()
    memory.save()
    return list(entry["characters"])


def bangumi_aliases(char_id: int, opener: Callable, memory: Memory, title: str) -> List[str]:
    """A character page's other names: Chinese name, romaji, Japanese full name (cached for good)."""
    aliases = memory.show(title).setdefault("bangumi", {}).setdefault("aliases", {})
    key = str(int(char_id))
    if key not in aliases:
        page = _bgm(f"/v0/characters/{int(char_id)}", opener) or {}
        aliases[key] = [x for x in [page.get("name") or "", *_infobox_values(page.get("infobox"))] if x]
        memory.save()
    return list(aliases[key])


def match_character(subject: str, info: dict, cast: List[dict], opener: Callable = urllib.request.urlopen,
                    memory: Optional[Memory] = None) -> Optional[dict]:
    """The Bangumi cast member `subject` names, or None when the match is not confident."""
    if not subject or not cast:
        return None
    memory = memory or Memory()
    want = _words(subject)
    # 1) AniList knows the English->Japanese mapping: our name matches one AniList character, whose native name is
    #    a Bangumi name (or one of its aliases).
    natives = [native for full, native in info.get("native_names") or [] if native and want & _words(full)]
    if len(set(map(norm, natives))) == 1:
        target = norm(natives[0])
        for ch in cast:
            if norm(ch["name"]) == target:
                return ch
        for ch in cast[:MAX_DETAILS]:
            try:
                if target in {norm(a) for a in bangumi_aliases(ch["id"], opener, memory, info["title"])}:
                    return ch
            except Exception:
                break
    # 2) Romaji aliases on the Bangumi character pages: one cast member uniquely sharing the most name words.
    if not want:
        return None
    scored = []
    for ch in cast[:MAX_DETAILS]:
        try:
            names = bangumi_aliases(ch["id"], opener, memory, info["title"])
        except Exception:
            break
        scored.append((max((len(want & _words(n)) for n in names), default=0), ch))
    scored.sort(key=lambda t: -t[0])
    if not scored or not scored[0][0]:
        return None
    if len(scored) > 1 and scored[1][0] == scored[0][0]:
        return None  # two characters share the same name words: not confident
    return scored[0][1]
