"""Official anime artwork (key-visual posters, banners, character portraits) from AniList,
with Kitsu as a poster fallback, plus an image-quality gate.

The channel owner chose to use official promotional art (2026-11-25). Every image
must pass `verify_image` before use: resolution, not a placeholder, not blank, and,
when the Cloudflare vision model is available, a relevance + safety check.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import urllib.parse
import urllib.request
from io import BytesIO
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from . import neuron_meter


def log(msg: str) -> None:
    import sys

    print(f"[art] {msg}", file=sys.stderr, flush=True)

ANILIST = "https://graphql.anilist.co"
KITSU = "https://kitsu.io/api/edge/anime"
UA = "anime-facts-automation/0.1"
VISION_MODEL = "@cf/meta/llama-3.2-11b-vision-instruct"
VISION_TRIES = 3   # one parse failure used to wave a picture through unchecked
MAX_TOKENS = 300   # 120 truncated the JSON mid-verdict, which guaranteed the parse failure

MEDIA_ART = """query ($search: String) { Media(search: $search, type: ANIME, isAdult: false) {
  id title { english romaji } coverImage { extraLarge color } bannerImage } }"""
CHARACTER_ART = """query ($search: String) { Character(search: $search) {
  name { full } image { large } media(perPage: 3) { nodes { title { english romaji } } } } }"""

MIN_SIZES = {"poster": (380, 520), "banner": (1200, 250), "portrait": (200, 300)}


def _get(url: str, opener: Callable, accept: str = "*/*") -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
    with opener(req, timeout=45) as resp:
        return resp.read()


def _graphql(query: str, variables: dict, opener: Callable) -> dict:
    req = urllib.request.Request(ANILIST, data=json.dumps({"query": query, "variables": variables}).encode(),
                                 headers={"Content-Type": "application/json", "User-Agent": UA}, method="POST")
    with opener(req, timeout=40) as resp:
        return json.loads(resp.read().decode()).get("data") or {}


def _save(raw: bytes, cache: Path, key: str) -> Path:
    from PIL import Image

    cache.mkdir(parents=True, exist_ok=True)
    path = cache / f"official_{hashlib.sha1(key.encode()).hexdigest()[:16]}.jpg"
    with Image.open(BytesIO(raw)) as im:
        im.convert("RGB").save(path, quality=94)
    return path


def show_art(title: str, cache: Path, opener: Callable = urllib.request.urlopen) -> Dict[str, Optional[Path]]:
    """{"poster": path|None, "banner": path|None, "title": canonical title} for a show."""
    out: Dict[str, Optional[Path]] = {"poster": None, "banner": None, "title": title}
    try:
        media = _graphql(MEDIA_ART, {"search": title}, opener).get("Media")
    except Exception:
        media = None
    if media:
        out["title"] = media["title"].get("english") or media["title"].get("romaji") or title
        cover = (media.get("coverImage") or {}).get("extraLarge")
        if cover and "/default." not in cover:
            out["poster"] = _save(_get(cover, opener), cache, cover)
        if media.get("bannerImage"):
            out["banner"] = _save(_get(media["bannerImage"], opener), cache, media["bannerImage"])
    if out["poster"] is None or _size(out["poster"])[0] < MIN_SIZES["poster"][0]:
        try:  # Kitsu often has a slightly larger poster
            data = json.loads(_get(f"{KITSU}?{urllib.parse.urlencode({'filter[text]': title, 'page[limit]': 1})}",
                                   opener, "application/vnd.api+json"))
            poster = ((data.get("data") or [{}])[0].get("attributes") or {}).get("posterImage") or {}
            if poster.get("original"):
                out["poster"] = _save(_get(poster["original"], opener), cache, poster["original"])
        except Exception:
            pass
    return out


def character_art(name: str, anime: str, cache: Path, opener: Callable = urllib.request.urlopen) -> Optional[Path]:
    try:
        ch = _graphql(CHARACTER_ART, {"search": name}, opener).get("Character")
    except Exception:
        return None
    if not ch or not (ch.get("image") or {}).get("large") or "/default." in ch["image"]["large"]:
        return None
    titles = " ".join((n["title"].get("english") or "") + " " + (n["title"].get("romaji") or "")
                      for n in (ch.get("media") or {}).get("nodes", []))
    if anime and anime.split(":")[0].casefold() not in titles.casefold():
        return None  # same name, different series
    return _save(_get(ch["image"]["large"], opener), cache, ch["image"]["large"])


GALLERY = """query ($search: String) { Media(search: $search, type: ANIME, isAdult: false) {
  idMal title { romaji english native } startDate { year } seasonYear
  trailer { id site } streamingEpisodes { title thumbnail } externalLinks { site url }
  characters(sort: [ROLE, FAVOURITES_DESC], perPage: 12) { nodes { name { full native alternative } image { large } } } } }"""


def official_instagram(links: list) -> list:
    """The show's official Instagram handles from AniList external links; English / international first
    (other-language accounts often burn in subtitles)."""
    handles = []
    for link in links:
        if (link.get("site") or "") != "Instagram":
            continue
        m = re.search(r"instagram\.com/([A-Za-z0-9._]+)", link.get("url") or "")
        if m and m.group(1).lower() not in handles:
            handles.append(m.group(1).lower())
    lang = re.compile(r"[._](it|es|fr|de|pt|br|la|jp|kr|tw|th|id|ar|ru)$")
    return sorted(handles, key=lambda h: (bool(lang.search(h)), not h.endswith("_en")))[:3]


_CAST: Dict[str, List[str]] = {}
#: MyAnimeList through Jikan: public, no key, 60 requests a minute (docs.api.jikan.moe).
JIKAN = "https://api.jikan.moe/v4"


def _anilist_cast(anime: str, opener: Callable) -> List[str]:
    # Full names only. AniList's alias list is where the noise lives: "Straw", "Straw Hat" and "Mugi"
    # are all listed as names for Luffy, and a scene about the hat itself would then count as a
    # character scene and never be drawn.
    return [full for full, _aliases, _url in anilist_gallery(anime, opener).get("characters", [])]


def _wiki_cast(anime: str, opener: Callable) -> List[str]:
    from .wiki_art import FandomWiki

    wiki = FandomWiki.for_anime(anime, opener=opener)
    return wiki.cast() if wiki else []


def _jikan_cast(anime: str, opener: Callable) -> List[str]:
    found = json.loads(_get(f"{JIKAN}/anime?q={urllib.parse.quote(anime)}&limit=1", opener).decode("utf-8", "replace"))
    rows = found.get("data") or []
    if not rows:
        return []
    mal_id = rows[0].get("mal_id")
    cast = json.loads(_get(f"{JIKAN}/anime/{int(mal_id)}/characters", opener).decode("utf-8", "replace"))
    return [str(((row.get("character") or {}).get("name") or "")) for row in (cast.get("data") or [])]


#: In order of how well each knows a show, and how fast it answers. They are merged, not raced: a show
#: AniList has three characters for often has a fan wiki with ninety, and vice versa for a new season.
CAST_SOURCES = (("AniList", _anilist_cast), ("fan wiki", _wiki_cast), ("MyAnimeList", _jikan_cast))


def match_terms(names: List[str]) -> List[str]:
    """What to look for in a scene's subject: the full name and every word of it worth matching.

    A writer types "Luffy close-up", not "Monkey D. Luffy". Which word that is cannot be assumed from
    the position: AniList returns "Luffy Monkey" and "Robin Nico" (family name last), fan wikis return
    "Toshirou Kamiya" (family name last too, but the given name is the handle), and a rule that picked
    either end got "Monkey" and "Nico" - a common noun and the wrong half of the name.

    So every word of four letters or more counts. The error this risks is a scene being fetched when it
    could have been drawn, which costs us one drawn frame. The error it avoids is drawing a character
    badly, which is the whole reason the rule exists. Three-letter words stay out: "Ace" matches too
    much ordinary prose to be worth the one scene it would catch.
    """
    terms: List[str] = []
    for name in names:
        for term in [name, *name.split()]:
            cleaned = term.strip(".,")
            if len(cleaned) >= 4 and cleaned not in terms:
                terms.append(cleaned)
    return terms


def character_names(anime: str, opener: Callable = urllib.request.urlopen) -> List[str]:
    """The show's named cast, for deciding what we must fetch rather than draw.

    Everything hangs off this list: a character we do not know the name of is a character we will draw
    badly. One source is one outage or one obscure show away from an empty cast, which silently turns
    the whole rule off - so three free ones are merged, and any that answers is enough.

    A name like "Nami" is three characters long and common enough to match things it should not, so
    one-word names shorter than four letters are kept only when another source agrees on them.
    """
    if not anime or anime == "Anime":
        return []
    if anime in _CAST:
        return _CAST[anime]
    names: List[str] = []
    for label, source in CAST_SOURCES:
        try:
            found = source(anime, opener)
        except Exception as exc:
            log(f"cast from {label} unavailable ({type(exc).__name__})")
            continue
        for name in found:
            part = re.sub(r"\s+", " ", re.sub(r"\s*[(（].*$", "", str(name or ""))).strip()
            if len(part) >= 3 and part not in names:
                names.append(part)
        if len(names) >= 80:
            break
    _CAST[anime] = names[:120]
    log(f"cast for {anime}: {len(_CAST[anime])} names")
    return _CAST[anime]


def anilist_gallery(title: str, opener: Callable = urllib.request.urlopen) -> dict:
    """Image URLs for a show beyond the poster: episode screenshots, main-character portraits, trailer frame.
    {"episodes": [url], "characters": [(name, [aliases], url)], "trailer": url|None}"""
    out: dict = {"episodes": [], "characters": [], "trailer": None, "instagram": []}
    try:
        media = _graphql(GALLERY, {"search": title}, opener).get("Media") or {}
    except Exception:
        return out
    # For finding the same show on Shikimori (MyAnimeList ids) and Bangumi (Japanese titles): video/shikimori_bangumi.py
    out["idMal"] = media.get("idMal")
    out["titles"] = media.get("title") or {}
    out["year"] = (media.get("startDate") or {}).get("year") or media.get("seasonYear")
    out["native_names"] = [((n.get("name") or {}).get("full") or "", (n.get("name") or {}).get("native") or "")
                           for n in (media.get("characters") or {}).get("nodes") or []]
    out["episodes"] = [e["thumbnail"] for e in media.get("streamingEpisodes") or [] if e.get("thumbnail")][:40]
    out["instagram"] = official_instagram(media.get("externalLinks") or [])
    for node in (media.get("characters") or {}).get("nodes") or []:
        url = (node.get("image") or {}).get("large")
        if url and "/default." not in url:
            out["characters"].append((node["name"]["full"], node["name"].get("alternative") or [], url))
    trailer = media.get("trailer") or {}
    if trailer.get("site") == "youtube" and trailer.get("id"):
        out["trailer"] = f"https://i.ytimg.com/vi/{trailer['id']}/maxresdefault.jpg"
        out["trailer_id"] = trailer["id"]
    return out


def download_art(url: str, cache: Path, opener: Callable = urllib.request.urlopen) -> Optional[Path]:
    try:
        path = _save(_get(url, opener), cache, url)
        from .picture_catalogue import remember_source

        remember_source(str(path), url)
        return path
    except Exception:
        return None


def _size(path: Path) -> Tuple[int, int]:
    from PIL import Image

    with Image.open(path) as im:
        return im.size


def basic_checks(path: Path, kind: str) -> Optional[str]:
    """Return a reason string if the image is unusable, else None."""
    from PIL import Image, ImageStat

    w, h = _size(path)
    min_w, min_h = MIN_SIZES[kind]
    if w < min_w or h < min_h:
        return f"too small ({w}x{h}, need {min_w}x{min_h})"
    with Image.open(path) as im:
        stat = ImageStat.Stat(im.convert("L").resize((64, 64)))
    if stat.stddev[0] < 18:
        return "nearly blank / flat image"
    return None


def _verdict(text: str) -> dict:
    """The JSON out of a vision model's answer, tolerating the prose and trailing commas it wraps around it."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        return {}
    blob = text[start:end + 1]
    for candidate in (blob, re.sub(r",\s*([}\]])", r"\1", blob), re.sub(r"'", '"', blob)):
        try:
            out = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(out, dict) and out:
            return out
    return {}


class VisionChecker:
    """Relevance + safety check with a Cloudflare vision model (free allocation)."""

    def __init__(self, account_id: str, token: str, opener: Callable = urllib.request.urlopen):
        self._url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{VISION_MODEL}"
        self._token = token
        self._opener = opener
        self._agreed = False

    @classmethod
    def from_env(cls) -> Optional["VisionChecker"]:
        a, t = os.environ.get("CF_ACCOUNT_ID"), os.environ.get("CF_API_TOKEN")
        return cls(a, t) if a and t else None

    def _run(self, body: dict) -> dict:
        req = urllib.request.Request(self._url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": f"Bearer {self._token}", "Content-Type": "application/json", "User-Agent": UA})
        with self._opener(req, timeout=90) as resp:
            out = json.loads(resp.read().decode())
        # One Reel can run dozens of these: 43 pictures were inspected and rejected on
        # 9 Dec alone. Small each, not small together, and none of it was being counted.
        neuron_meter.charge_vision(VISION_MODEL, str((out.get("result") or {}).get("response") or ""))
        return out

    def check(self, path: Path, subject: str) -> Tuple[bool, str]:
        """(ok, reason). Raises on API problems so callers can fall back to basic checks."""
        from PIL import Image

        if not self._agreed:  # Meta's Llama 3.2 license must be accepted once per account
            try:
                self._run({"prompt": "agree"})
            except Exception:
                pass
            self._agreed = True
        with Image.open(path) as im:
            im = im.convert("RGB")
            im.thumbnail((512, 512))
            buf = BytesIO()
            im.save(buf, "JPEG", quality=85)
        question = (f'This image will be used in an Instagram Reel about "{subject}". Answer ONLY JSON: '
                    '{"anime_art": true/false (is it anime/manga artwork), "matches": true/false (plausibly official art for that subject), '
                    '"safe": true/false (no nudity, no sexualised poses, no gore), "mostly_text": true/false}')
        image_url = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
        # An 11B vision model returns prose around its JSON often enough that one parse is not a check at all:
        # on 8 Dec three of six shots in a Reel fell through to "basic checks only" on JSONDecodeError, so half
        # the pictures went in unseen. Ask again rather than wave them through; MAX_TOKENS fits the whole verdict.
        verdict: dict = {}
        for attempt in range(VISION_TRIES):
            data = self._run({"messages": [{"role": "user", "content": [
                {"type": "text", "text": question}, {"type": "image_url", "image_url": {"url": image_url}}]}],
                "max_tokens": MAX_TOKENS, "temperature": 0 if attempt == 0 else 0.3})
            verdict = _verdict(str((data.get("result") or {}).get("response") or ""))
            if verdict:
                break
        if not verdict:
            raise RuntimeError(f"vision model gave no usable verdict in {VISION_TRIES} tries")
        if not verdict.get("safe", False):
            return False, "vision: not safe"
        if not verdict.get("anime_art", False):
            return False, "vision: not anime artwork"
        if verdict.get("mostly_text"):
            return False, "vision: mostly text"
        return True, "vision: ok" + ("" if verdict.get("matches", True) else " (subject match uncertain)")


class GeminiVision:
    """The same picture check through Gemini, for when Cloudflare's vision model is out of Neurons.

    Gemini is already the channel's second brain - visual QA, picture ranking and cover choice all run on it -
    and it is a separate free allocation, so one provider running dry no longer blinds us. On 9 Dec Cloudflare's
    day was spent by 19:00 and every picture after that went in on basic checks alone.
    """

    def __init__(self, gemini):
        self.gemini = gemini

    @classmethod
    def from_env(cls) -> Optional["GeminiVision"]:
        try:
            from .visual_qa import Gemini
        except Exception:
            return None
        gemini = Gemini.from_env()
        return cls(gemini) if gemini else None

    def check(self, path: Path, subject: str) -> Tuple[bool, str]:
        from PIL import Image

        from .visual_qa import jpeg_part

        with Image.open(path) as im:
            part = jpeg_part(im, width=512)
        question = (f'This image will be used in an Instagram Reel about "{subject}". Answer ONLY JSON: '
                    '{"anime_art": true/false (is it anime/manga artwork), "matches": true/false (plausibly '
                    'official art for that subject), "safe": true/false (no nudity, no sexualised poses, no gore), '
                    '"mostly_text": true/false}')
        verdict = self.gemini.json([{"text": question}, part])
        if not isinstance(verdict, dict):
            raise RuntimeError("Gemini gave no usable verdict")
        return _read_verdict(verdict)


def _read_verdict(verdict: dict) -> Tuple[bool, str]:
    """Gemini's four flags. A missing flag means no, exactly as the Cloudflare checker treats it: a picture
    we could not confirm is not a picture we confirmed.

    Unlike the Cloudflare path this does reject on "matches". There it is only a note, because an 11B model
    cannot reliably tell one black-haired swordsman from another. Gemini can, and a wrong-character picture
    is the single defect the Editor complains about most.
    """
    if not verdict.get("safe", False):
        return False, "vision: not safe"
    if not verdict.get("anime_art", False):
        return False, "vision: not anime artwork"
    if verdict.get("mostly_text"):
        return False, "vision: mostly text"
    if not verdict.get("matches", True):
        return False, "vision: does not show the subject"
    return True, "vision: ok"


_GEMINI_VISION: List[Optional[GeminiVision]] = []


def gemini_vision() -> Optional[GeminiVision]:
    """One per process: building it reads the environment and must not happen per picture."""
    if not _GEMINI_VISION:
        try:
            _GEMINI_VISION.append(GeminiVision.from_env())
        except Exception:
            _GEMINI_VISION.append(None)
    return _GEMINI_VISION[0]


def verify_image(path: Path, kind: str, subject: str, vision: Optional[VisionChecker]) -> Tuple[bool, str]:
    reason = basic_checks(path, kind)
    if reason:
        return False, reason
    first = f"vision unavailable: {'no checker' if vision is None else 'not tried'}"
    if vision is not None:
        try:
            return vision.check(path, subject)
        except Exception as exc:  # out of Neurons, or the model would not answer in JSON
            first = f"vision unavailable: {type(exc).__name__}"
    # Not "pass and hope": waving a picture through unchecked is how Nami ended up in a Reel about Robin.
    backup = gemini_vision()
    if backup is not None:
        try:
            ok, why = backup.check(path, subject)
            return ok, f"{why} (Gemini; {first})"
        except Exception as exc:
            first += f", Gemini: {type(exc).__name__}"
    return True, f"basic checks only ({first})"
