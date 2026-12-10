"""Shot resolution for the cinematic layout: turn each scene's shot list (from the Visual
Director, or derived from the scene) into concrete image files. It never leaves a shot blank.

Chain per shot: the scene's own asset -> fan-wiki pictures of each subject -> AniList character
portrait -> the show's episode screenshots / trailer frame -> key art -> stock -> a drawn frame, only
for a scene still short after every real source (owner, 10 Dec 2026). Every candidate passes the Image Inspector (video/image_check.py) first; nothing repeats.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Iterator, List, Optional

from .wiki_art import FandomWiki


#: Described moments looked up through the keyed image search per render (image_search.MAX_PER_RUN is 6 in all, so the
#: last-resort character search keeps room). Free allowances: SerpKite 1,000 credits a month after 2,500 free, SerpApi 250.
SCENE_SEARCHES_PER_RUN = 3


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def anime_entry(anime: str) -> dict:
    try:
        from rag.knowledge import load_metadata, normalize_name
        key = normalize_name(anime)
        for entry in load_metadata():
            names = [entry["name"], *entry.get("aliases", [])]
            if any(normalize_name(n) == key for n in names):
                return entry
    except Exception:
        pass
    return {}


def record_characters(scene: dict, extra_records: Optional[List[dict]] = None) -> List[str]:
    """Characters named by the facts this scene cites (good wiki subjects when none is given)."""
    ids = set(scene.get("knowledge_ids") or [])
    if not ids:
        return []
    try:
        from rag.knowledge import load_knowledge
        records = load_knowledge() + list(extra_records or [])
    except Exception:
        records = list(extra_records or [])
    out: List[str] = []
    for r in records:
        if r.get("id") in ids:
            out += [c for c in r.get("characters", []) if c not in out]
    return out


def named_in(text: str, characters: List[str]) -> List[str]:
    """Only characters the narration actually names (a fact about Robin's bounty also lists Doflamingo and
    Kaido, but showing them while the voice talks about Robin is wrong)."""
    words = {w for w in re.findall(r"[a-z0-9]+", (text or "").casefold())}
    out = []
    for c in characters:
        parts = [w for w in re.findall(r"[a-z0-9]+", c.casefold()) if len(w) > 2 and w not in ("the", "von")]
        if parts and any(w in words for w in parts):
            out.append(c)
    return out


def shot_plan(scene: dict, script: dict, count: int, characters: List[str] = ()) -> List[dict]:
    """The Director's shots for a scene, padded/derived to `count` entries."""
    shots = [s for s in (scene.get("shots") or []) if isinstance(s, dict) and (s.get("subject") or s.get("prompt"))]
    if not shots:
        subjects = [x for x in [(scene.get("image_subject") or "").strip(), *characters] if x] or [script["anime"]]
        shots = [{"subject": x, "source": "wiki"} for x in subjects]
    while len(shots) < count:
        shots.append(dict(shots[len(shots) % len(shots)]))
    return shots[:max(count, 1)]


def name_matches(subject: str, name: str, aliases: List[str] = ()) -> bool:
    """'Monkey D. Luffy' ~ AniList 'Luffy Monkey'; 'Rain' ~ 'Rain Garland'."""
    words = {w for w in re.findall(r"[a-z0-9]+", subject.casefold()) if len(w) > 2}
    for n in [name, *aliases]:
        if words & {w for w in re.findall(r"[a-z0-9]+", (n or "").casefold()) if len(w) > 2}:
            return True
    return False


class ShotSources:
    """Candidate pictures for a subject, best source first, downloaded lazily."""

    def __init__(self, script: dict, cache: Path, widen: int = 1):
        self.anime, self.cache = script["anime"], cache
        # How many fetched pictures to ask each source for, as a multiple of the usual. Fetched pictures carry
        # every shot now, so resolve_shots asks for 2x.
        self.widen = max(1, int(widen or 1))
        entry = anime_entry(self.anime)
        self.wiki = None
        self.gallery: dict = {"episodes": [], "characters": [], "trailer": None}
        if self.anime != "Anime":
            self.wiki = FandomWiki.for_anime(self.anime, entry.get("aliases", []), entry.get("fandom", ""))
            try:
                from .official_art import anilist_gallery

                self.gallery = anilist_gallery(self.anime)
            except Exception:
                pass
        self._wiki: dict = {}
        self._more: Optional[dict] = None  # MyAnimeList / Shikimori / Kitsu / TMDB / Bangumi (video/more_art.py), fetched on first need
        from .google_images import GoogleImages

        self.google = GoogleImages.from_env()
        log(f"sources: fan wiki {self.wiki.subdomain + '.fandom.com' if self.wiki else 'none'}; AniList "
            f"{len(self.gallery['episodes'])} episode shots, {len(self.gallery['characters'])} characters, "
            f"trailer {'yes' if self.gallery['trailer'] else 'no'}")

    def _download(self, url: str) -> Optional[str]:
        from .official_art import download_art

        path = download_art(url, self.cache)
        return str(path) if path else None

    def more(self) -> dict:
        if getattr(self, "_more", None) is None:
            self._more = {"scenes": [], "characters": []}
            if getattr(self, "anime", "Anime") != "Anime":
                try:
                    from .more_art import more_gallery

                    gallery = getattr(self, "gallery", None) or {}
                    self._more = more_gallery(self.anime, mal_id=gallery.get("idMal"), anilist=gallery)
                except Exception as exc:
                    log(f"more picture sources unavailable ({type(exc).__name__})")
        return self._more

    def for_subject(self, subject: str) -> Iterator[str]:
        if self.wiki and subject:
            if subject not in self._wiki:
                self._wiki[subject] = [str(x) for x in self.wiki.images(subject, self.cache, limit=8 * self.widen)]
            yield from self._wiki[subject]
        for name, aliases, url in self.gallery["characters"]:
            if subject and name_matches(subject, name, aliases):
                path = self._download(url)
                if path:
                    yield path
        if subject and subject != self.anime:  # MyAnimeList's own pictures of this one character
            from .more_art import character_pictures

            for url in character_pictures(self.more(), subject):
                path = self._download(url)
                if path:
                    yield path

    def for_scene(self, scene: str, subject: str = "") -> Iterator[str]:
        """The exact moment a sentence describes: fan-wiki event pictures, then Google image search."""
        if not scene:
            return
        if self.wiki:
            yield from (str(x) for x in self.wiki.scene_images(scene, self.cache, limit=5 * self.widen))
        if self.google:
            query = f"{self.anime} {scene} anime screenshot"
            yield from (str(x) for x in self.google.images(query, self.cache, limit=3 * self.widen))
        elif getattr(self, "_scene_searches", 0) < SCENE_SEARCHES_PER_RUN:
            # 10 Dec: Google's own search needs GOOGLE_CSE_KEY, which is not set, so a described moment ("Itachi's
            # crow", "the Grand Fleet's ships") was only ever looked for on the fan wiki and the Reel showed the
            # characters instead. The keyed image search (SerpKite, SerpApi) now looks for the moment itself when the
            # wiki has nothing; it shares image_search's per-run cap and 30-day cache. Lazy: only reached when every
            # wiki picture for this moment was refused.
            from .image_search import search

            self._scene_searches = getattr(self, "_scene_searches", 0) + 1
            for url in search(f"{self.anime} {scene}"[:110]):
                path = self._download(url)
                if path:
                    yield path

    def last_resort(self, subject: str) -> Iterator[str]:
        """Google Images through keyed search APIs (video/image_search.py: SerpKite, then SerpApi): only for a scene the
        free sources left short, only with a key, cached 30 days per query and capped per run."""
        from .image_search import search

        name = subject if subject and subject != self.anime else ""
        query = f"{name} {self.anime} anime".strip() if name else f"{self.anime} anime screenshot"
        for url in search(query):
            path = self._download(url)
            if path:
                yield path

    def backdrops(self, setting: str) -> Iterator[str]:
        """AniBG backgrounds (video/anibg.py) for the scene's setting: mood shots only, never the show or a character.
        Downloaded into the render's media cache only (the licence forbids redistributing them as they are)."""
        from .anibg import backdrops

        for url in backdrops(setting):
            path = self._download(url)
            if path:
                yield path

    def general(self) -> Iterator[str]:
        """Pictures of the show itself: official-trailer stills, episode screenshots, main characters."""
        if self.gallery.get("trailer_id"):
            # owner rule: no YouTube downloads - only YouTube's own published thumbnail stills of the official trailer
            tid = self.gallery["trailer_id"]
            for n in ("maxres1", "maxres2", "maxres3"):
                path = self._download(f"https://i.ytimg.com/vi/{tid}/{n}.jpg")
                if path:
                    yield path
        urls = list(self.gallery["episodes"])
        if self.gallery["trailer"]:
            urls.insert(0, self.gallery["trailer"])
        urls += [url for _, _, url in self.gallery["characters"]]
        for url in urls:
            path = self._download(url)
            if path:
                yield path
        # MyAnimeList show pictures, Shikimori screenshots, Kitsu episode thumbnails, TMDB backdrops / stills, Bangumi cast
        # art: scene and mood shots, all before the keyed Google Images last resort. The
        # ranker and the after-render check still judge who is shown, so one never stands in for a named character.
        for url in self.more().get("scenes", []):
            path = self._download(url)
            if path:
                yield path


def image_search_available() -> bool:
    from .image_search import available

    return available()


def resolve_shots(script: dict, narration, style: dict, primary: List[Optional[str]], cache: Path,
                  backup: List[str], extra_records: Optional[List[dict]] = None,
                  last_resort: List[str] = (), inspector=None, clips: Optional[List[str]] = None,
                  banned: Optional[set] = None, clip_scenes: Optional[dict] = None, pool: int = 1,
                  draw_for=None, preferred: Optional[List[List[str]]] = None, sources=None) -> List[List[str]]:
    """Image paths per scene. Every picture is inspected before use and never repeated;
    when a scene runs out of distinct good pictures it gets fewer, longer shots instead.

    Real pictures first (owner, 10 Dec 2026): every fetched source is tried before anything is drawn.
    `draw_for(scene_index, prompt, shot) -> path | None` is called only for a scene still short after all of them;
    it decides what may be drawn (never a named character) and keeps the Reel's budget. Drawn frames pass the
    inspector like any other picture."""
    from .image_check import Inspector

    inspector = inspector or Inspector.create()
    # Fetched pictures carry the Reel, so ask every source for twice the usual: too narrow a fetch is what made
    # the Editor score the 9 Dec Evening Reel 4 for "repeating shots 1, 2, and 3".
    sources = sources or ShotSources(script, cache, widen=2)
    reel_characters: List[str] = []  # everyone this Reel talks about: variety for hook/outro shots
    all_narration = " ".join(sc.get("narration", "") for sc in script["scenes"])
    for scene in script["scenes"]:
        reel_characters += [c for c in named_in(all_narration, record_characters(scene, extra_records))
                            if c not in reel_characters]
    general = iter(sources.general())
    rejections: List[str] = []
    banned = set(banned or ())  # pictures the Visual QA agent rejected
    clip_pool = [c for c in (clips or []) if c not in banned]  # each clip is used once
    # clip editor's placement: {clip: scene index | None (generic: hook/outro only)}; no map = place anywhere
    placement = dict(clip_scenes) if clip_scenes is not None else None

    def clips_for(i: int, last: bool) -> List[str]:
        if placement is None:
            return clip_pool
        mine = [c for c in clip_pool if placement.get(c) == i]
        generic = [c for c in clip_pool if placement.get(c) is None] if (i == 0 or last) else []
        return mine + generic
    ratio = float(style.get("clip_ratio", 0.5))

    bad_paths: set = set()

    small: List[str] = []  # tiny pictures (e.g. 230px portraits): only if nothing better is left
    boxed: dict = {}  # path -> must be shown framed on a blurred background rather than filling the frame
    drawn: set = set()  # frames drawn on demand for this Reel

    def take(path: Optional[str], subject: str, expect: str = "anime", description: str = "") -> bool:
        if not path or path in bad_paths or path in small or path in banned:
            return False
        try:
            from PIL import Image

            with Image.open(path) as im:
                if min(im.size) < 400:
                    small.append(path)
                    return False
        except Exception:
            pass
        verdict = inspector.inspect(Path(path), subject, expect, description)
        if verdict.ok:
            # Already computed for every picture and, until now, thrown away: Verdict.full_bleed says whether
            # this can fill a 9:16 frame or must be boxed on a blurred copy of itself. Shots were taken in pool
            # order, so a landscape picture got used because it arrived first, and "framed layouts make the edit
            # look cheap" became the Editor's most repeated note - discovered only after a 15-minute render.
            boxed[path] = not verdict.full_bleed
        if not verdict.ok:
            bad_paths.add(path)
        if not verdict.ok and "duplicate" not in verdict.reason:
            rejections.append(f"{subject or 'show'}: {Path(path).name} - {verdict.reason}")
        return verdict.ok

    result: List[List[str]] = []
    wanted: List[int] = []  # shots each scene should end up with (pool > 1 collects extra candidates for ranking)

    def stills(paths: List[str]) -> int:
        return sum(1 for x in paths if not Path(x).is_dir())

    for i, (scene, timing) in enumerate(zip(script["scenes"], narration.scenes)):
        count = max(1, round(max(0.5, timing.end - timing.start) / style["image_interval"]))
        paths: List[str] = []
        if primary[i]:
            ai = Path(primary[i]).name.startswith("ai_")
            if take(primary[i], scene.get("image_subject", ""), "scene" if ai else "anime", scene.get("image_prompt", "")):
                paths.append(primary[i])
        last_scene = i == len(script["scenes"]) - 1
        available = clips_for(i, last_scene)
        clip_slots = min(len(available), round(count * ratio))
        if placement is not None:
            clip_slots = min(len(available), max(clip_slots, len([c for c in available if placement.get(c) == i])))
        if i == 0 and available and ratio > 0:
            clip_slots = max(1, clip_slots)  # open on motion
        if i == 0 and clip_slots:
            first = available[0]
            clip_pool.remove(first)
            paths.insert(0, first)
            clip_slots -= 1
        still_target = count - clip_slots
        wanted.append(count)

        def enough_stills(paths: List[str]) -> bool:  # pool 1 = the original rule
            return len(paths) >= still_target if pool <= 1 else stills(paths) >= still_target * pool
        # 0) the picture library's matches (video/picture_catalogue.py): every source scanned, every picture looked
        #    at and described, matched to this sentence - they lead the pool; the searches below only fill what is left
        for path in (preferred[i] if preferred and i < len(preferred) else []):
            if enough_stills(paths):
                break
            if path not in paths and path not in banned and take(path, scene.get("image_subject", "")):
                paths.append(path)
        characters = named_in(scene.get("narration", ""), record_characters(scene, extra_records))
        plan = shot_plan(scene, script, count, characters)
        subjects = [s.get("subject") for s in plan if s.get("source", "wiki") in ("wiki", "official", "any", "")]
        subjects = [x for x in dict.fromkeys([*subjects, *characters, script["anime"], *reel_characters]) if x]
        for shot in plan:  # 1) the exact moment each sentence describes
            if enough_stills(paths):
                break
            for path in sources.for_scene(str(shot.get("scene") or ""), shot.get("subject", "")):
                if path not in paths and take(path, shot.get("subject", "")):
                    paths.append(path)
                    break  # one picture per described moment; the next shot gets its own
        for subject in subjects:  # 2) the people / things named
            for path in sources.for_subject(subject):
                if enough_stills(paths):
                    break
                if path not in paths and take(path, subject):
                    paths.append(path)
            if enough_stills(paths):
                break
        scenes_left = max(1, len(script["scenes"]) - i)
        fair_share = max(clip_slots, -(-len(clip_pool) // scenes_left))  # spread clips over the whole Reel
        added = 0
        def full(paths: List[str]) -> bool:  # pool > 1: extra stills are candidates, not shots
            return len(paths) >= count if pool <= 1 else len(paths) - stills(paths) + min(stills(paths), still_target) >= count

        for clip in clips_for(i, last_scene):  # anime motion between the stills (only where it fits)
            if full(paths) or added >= fair_share:
                break
            clip_pool.remove(clip)
            paths.append(clip)
            added += 1
        def pool_full(paths: List[str]) -> bool:
            return len(paths) >= count if pool <= 1 else stills(paths) >= max(1, count - (len(paths) - stills(paths))) * pool

        while not pool_full(paths):  # the show's own screenshots / trailer / characters (none pulled and dropped)
            path = next(general, None)
            if path is None:
                break
            if take(path, script["anime"]):
                paths.append(path)
        # Still short after every show source: Google Images (keyed, real show art) and AniBG backdrops (free, but
        # never the show's own art: checked as a setting against the scene's description). A scene about a named
        # character asks Google first; a pure setting scene asks AniBG first and spends no credits if it is enough.
        def google() -> None:
            if pool_full(paths) or not image_search_available():
                return
            focus = (characters or [script["anime"]])[0]
            for path in sources.last_resort(focus):
                if pool_full(paths):
                    break
                if path not in paths and take(path, focus):
                    paths.append(path)

        def backdrop() -> None:
            if pool_full(paths) or not hasattr(sources, "backdrops"):
                return
            setting = scene.get("image_prompt") or scene.get("narration") or ""
            for path in sources.backdrops(setting):
                if pool_full(paths):
                    break
                if path not in paths and take(path, "setting", "scene", setting):
                    paths.append(path)

        for step in ((google, backdrop) if characters else (backdrop, google)):
            step()
        if not pool_full(paths):
            for path in [*backup, *last_resort]:
                if pool_full(paths):
                    break
                if path and path not in paths and take(path, script["anime"], "anime" if path in backup else "scene",
                                                       scene.get("image_prompt", "")):
                    paths.append(path)
        # Every fetched source tried and the scene is still short: only now draw, from the Director's shot prompts
        # (an editor's "show this instead" note is first), then the scene's own image_prompt.
        if draw_for is not None and len(paths) < count:
            asks = [(str(sh.get("prompt") or ""), sh) for sh in (scene.get("shots") or []) if isinstance(sh, dict)]
            asks.append((str(scene.get("image_prompt") or ""), None))
            for prompt, shot in asks:
                if len(paths) >= count:
                    break
                if not prompt.strip():
                    continue
                path = draw_for(i, prompt, shot)
                if path and path not in paths and take(path, scene.get("image_subject", ""), "scene", prompt):
                    paths.append(path)
                    drawn.add(path)
        # pictures under 400 px are never used: they look cheap even when framed (fewer, longer shots instead)
        if not paths:  # nothing new left: reuse an earlier picture, never the one just shown
            earlier = [p for row in result for p in row]
            previous = result[-1][-1] if result and result[-1] else None
            reuse = [p for p in earlier if p != previous and p not in banned] or earlier
            if reuse:
                paths.append(reuse[i % len(reuse)])
        # Real before drawn, then a picture that fills the frame before one that can only be boxed on a blurred copy
        # of itself. Stable, so everything else keeps its order, and the primary shot keeps its place.
        head = paths[:1]
        rest = sorted(paths[1:], key=lambda x: (x in drawn, boxed.get(x, False)))
        paths = head + rest
        result.append(paths)
        n_clips = sum(1 for x in paths if Path(x).is_dir())
        n_boxed = sum(1 for x in paths if boxed.get(x))
        log(f"scene {i + 1}: {len(paths)} distinct shot(s) ({count} wanted, {n_clips} clips"
            + (f", {n_boxed} boxed" if n_boxed else "") + ")")
    log(f"image inspector: {inspector.accepted} accepted, {len(rejections)} rejected")
    for r in rejections[:12]:
        log(f"  rejected {r}")
    # Said BEFORE the render, not discovered after it. These two are exactly what the Editor keeps marking a
    # Reel down for, and both are knowable from the shot list alone - no video needed to see them.
    shots_total = sum(len(row) for row in result)
    boxed_total = sum(1 for row in result for x in row if boxed.get(x))
    short = [i + 1 for i, (row, want) in enumerate(zip(result, wanted)) if len(row) < want]
    if boxed_total:
        log(f"warning: {boxed_total} of {shots_total} shots cannot fill the frame and will be boxed on a "
            f"blurred background - the edit will read as cheap")
    if short:
        log(f"warning: scenes {short} have fewer pictures than shots, so earlier pictures come back on screen")
    resolve_shots.rejections = rejections
    resolve_shots.wanted = wanted
    resolve_shots.boxed = boxed_total
    resolve_shots.boxed_paths = {x for row in result for x in row if boxed.get(x)}
    resolve_shots.short_scenes = short
    return result
