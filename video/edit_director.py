"""The Edit Director: an Agentforce agent (prompt template Insta_Edit_Director, Claude Sonnet 5.5, via Apex REST
insta/studio/edit) designs the Reel's edit; this module is the pipeline's side of it - the manual work:
hand the agent the voiced script, the word timings and what each picture shows; record the scenes it writes
(video/web_scene.py); show the frames to the picture checker (Gemini) and hand its notes back for a fix (2 rounds);
then give the renderer the recorded scenes, Senpai's faces word by word and his corner per scene.

Owner, 11 Dec 2026: "the smart work is done by the Salesforce Agentforce agents, the pipeline only handles the manual
work"; "dynamically create content, not just slide shows and voice over"; "no mistakes". Every step can fail on its
own and the Reel still renders: a scene that fails at any point keeps the classic edit, and no agent at all means the
classic edit everywhere (Senpai's eyes, captions and the gobble ending stay).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from .senpai_eyes import SPOTS

FACES = ("grin", "sly", "excited", "shocked", "sad", "angry", "whisper")
MAX_BUILT = 4
REVISE_ROUNDS = 3
# the whole Edit Director round must fit in the Reel job (reel.yml: 75 min for everything); past this, no more fix
# rounds: a scene not clean by then keeps the classic edit
BUDGET_SECONDS = int(os.environ.get("EDIT_DIRECTOR_BUDGET", "1200"))
H = 1920


def log(msg: str) -> None:
    print(f"[edit-director] {msg}", flush=True)


class DirectorError(RuntimeError):
    pass


# ---------------------------------------------------------------------------------------------- reply parsing
def parse_json(text: str) -> dict:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b <= a:
        raise DirectorError("reply had no JSON")
    try:
        return json.loads(text[a:b + 1])
    except ValueError as exc:
        raise DirectorError(f"invalid JSON: {exc}") from None


def parse_scene(text: str) -> Tuple[str, str]:
    """(fragment, note) from '<scene>...</scene><note>...</note>' (fences tolerated)."""
    m = re.search(r"<scene>(.*?)</scene>", text or "", re.S | re.I)
    if not m:
        raise DirectorError("reply had no <scene> block")
    frag = re.sub(r"^\s*```(?:html)?\s*|\s*```\s*$", "", m.group(1).strip())
    note = re.search(r"<note>(.*?)</note>", text, re.S | re.I)
    return frag.strip(), (note.group(1).strip() if note else "")


# ---------------------------------------------------------------------------------------------- the client
class EditDirector:
    """post(path, payload) -> dict is SalesforceClient.apex_post (or a test double)."""

    def __init__(self, post: Callable[[str, dict], Optional[dict]]):
        self.post = post
        self.calls = 0

    @classmethod
    def from_env(cls) -> Optional["EditDirector"]:
        org = os.environ.get("EDIT_DIRECTOR_SF_ORG")  # local tests only: reach the agent through the sf CLI login
        if org:
            def post(path: str, payload: dict) -> Optional[dict]:
                r = subprocess.run(["sf", "api", "request", "rest", "/services/apexrest/" + path, "--method", "POST",
                                    "--body", json.dumps(payload), "-o", org], capture_output=True, text=True, timeout=700)
                return json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip().startswith("{") else {"error": r.stderr[-300:]}

            return cls(post)
        try:
            from integrations.salesforce import SalesforceClient

            sf = SalesforceClient.from_env()
        except Exception:
            return None
        return cls(sf.apex_post) if sf else None

    def ask(self, payload: dict) -> str:
        self.calls += 1
        out = self.post("insta/studio/edit", payload) or {}
        if out.get("error") or not out.get("text"):
            raise DirectorError(str(out.get("error") or "empty reply")[:300])
        return out["text"]

    def direct(self, request: dict) -> dict:
        last = None
        for _ in range(2):
            try:
                return parse_json(self.ask({"task": "direct", **request}))
            except DirectorError as exc:
                last = exc
        raise last

    def scene(self, request: dict, scene: dict, idea: str) -> Tuple[str, str]:
        last = None
        for _ in range(2):
            try:
                return parse_scene(self.ask({"task": "scene", **request, "scene": scene, "idea": idea}))
            except DirectorError as exc:
                last = exc
        raise last

    def revise(self, request: dict, scene: dict, idea: str, fragment: str, notes: List[str],
               screens: Optional[List[str]] = None) -> Tuple[str, str]:
        payload = {"task": "revise", **request, "scene": scene, "idea": idea, "your_scene": fragment, "checker_notes": notes}
        if screens:
            payload["screen_maps"] = screens
        return parse_scene(self.ask(payload))


# ---------------------------------------------------------------------------------------------- the checker
CHECK_PROMPT = """You check frames of ONE animated scene of a vertical anime Reel (1080x1920, watched on phones) before it is published.
The frames are in time order; each is labelled with its time and the words spoken then. The captions and Senpai (glowing eyes in the
{eyes} corner) are added LATER over these frames: the caption band is y={top}-{bottom}px (about {ptop}%-{pbot}% of the height) and must stay
free of faces and important things; the {eyes} corner (about 380x300 px) must stay empty.
The designer's idea: {idea}
Report every real problem a viewer would notice, with the time it happens:
- a face covered by text, a stamp, a string or a circle line; a face cut off by its frame;
- anything important inside the caption band or the {eyes} corner;
- text cut off at the screen edge, overlapping other text, too small to read on a phone, or nonsense/garbled;
- a picture so small or so tinted/washed-out that you cannot tell who it is;
- big empty or dark areas that make the frame look unfinished; everything squeezed into one half;
- a frame that is blank, broken or obviously glitched; things that do not match the words spoken at that time.
Judge only what a viewer would notice as a fault. Things animate: text may still be typing itself out, a photo or stamp may
still be sliding or fading in at that moment; that is not a problem unless it still looks wrong in the next frame. The idea is
the designer's plan, not a checklist: a detail it mentions but the frames do not show is not a problem if the frames still tell
the story. Do not report style choices that work. Reply JSON: {{"ok": bool, "notes": [{{"t": seconds, "problem": str, "fix": str}}]}}"""


def check_frames(gemini, stills: List, times: List[float], said: List[str], layout: dict, idea: str) -> Optional[dict]:
    """Gemini looks at the scene's frames. None when no checker is available (the scene then goes out unchecked
    only if the agent's code ran cleanly - the recorder's own checks still apply)."""
    if gemini is None:
        return None
    from .visual_qa import jpeg_part

    band = layout["band"]
    parts = [{"text": CHECK_PROMPT.format(eyes=layout["eyes"], top=band["top"], bottom=band["bottom"],
                                          ptop=round(100 * band["top"] / H), pbot=round(100 * band["bottom"] / H), idea=idea)}]
    for img, t, words in zip(stills, times, said):
        parts.append({"text": f"t={t:.2f}s, spoken: \"{words}\""})
        parts.append(jpeg_part(img, 432))
    out = gemini.json(parts, temperature=0.1, rounds=2)
    if not isinstance(out, dict):
        return None
    notes = [n for n in out.get("notes") or [] if isinstance(n, dict) and n.get("problem")]
    return {"ok": bool(out.get("ok")) and not notes, "notes": notes}


# ---------------------------------------------------------------------------------------------- the Reel's edit
@dataclass
class EditPlan:
    web: Dict[int, List[Path]] = field(default_factory=dict)   # scene index (0-based) -> recorded frames
    track: List[dict] = field(default_factory=list)            # Senpai faces: [{t, face}] (Reel seconds)
    spots: List[Optional[str]] = field(default_factory=list)   # Senpai corner per scene
    report: dict = field(default_factory=dict)                  # what happened (for the manifest / the agents)


def band_for(style: dict, last_scene: bool = False) -> Dict[str, int]:
    """Where the pipeline will draw over the scene: the captions (one line centred on caption_y) and, in the last scene,
    the FOLLOW pill 190 px below them (CinematicRenderer.finish)."""
    cy = int(H * float(style.get("caption_y", 0.5)))
    half = int(max(90, float(style.get("caption_size", 118)) * 0.95))
    bottom = cy + half
    if last_scene and style.get("outro_cta"):
        bottom = max(bottom, cy + 190 + 45)
    return {"top": max(0, cy - half), "bottom": min(H, bottom)}


def scene_words(narration, i: int) -> List[dict]:
    sc = narration.scenes[i]
    return [{"w": w.text, "s": round(max(0.0, w.start - sc.start), 3), "e": round(max(0.0, w.end - sc.start), 3)} for w in sc.words]


def describe(path: str) -> Tuple[str, Optional[list]]:
    """What the picture library knows about a picture: (about, focus)."""
    from .picture_catalogue import info

    about = info(path) or {}
    chars = ", ".join(about.get("characters") or [])
    what = about.get("what") or ""
    bits = [f"shows {chars}" if chars else "who is in it: unsure", what, about.get("shot") or "", about.get("period") or ""]
    if about.get("quality"):
        bits.append(f"quality: {about['quality']}")
    return "; ".join(b for b in bits if b)[:300], about.get("focus")


def scene_pictures(base, narration, i: int, extra: int = 2) -> List[dict]:
    """The pictures the classic edit picked for scene i (still images only), plus a couple from its neighbours."""
    from PIL import Image

    from .clips import is_clip

    order = [i] + [j for j in (i - 1, i + 1) if 0 <= j < len(narration.scenes)]
    seen, out = set(), []
    for j in order:
        for sh in getattr(base, "shots", []):
            src = getattr(sh, "source", None)
            if getattr(sh, "scene", None) != j or not src or src in seen or is_clip(src) or not Path(src).is_file():
                continue
            seen.add(src)
            try:
                with Image.open(src) as im:
                    w, h = im.size
            except Exception:
                continue
            about, focus = describe(src)
            out.append({"id": f"p{len(out) + 1}", "path": src, "w": w, "h": h, "focus": focus or [0.5, 0.4], "about": about,
                        "scene": j + 1})
            if j != i and sum(1 for p in out if p["scene"] != i + 1) >= extra:
                break
    return out[:8]


def resolve_track(plan: dict, narration) -> List[dict]:
    """Senpai's faces from the agent ({scene, at: word, face}) -> Reel seconds. Unknown words are skipped."""
    out = []
    for x in plan.get("senpai") or []:
        try:
            i = int(x.get("scene")) - 1
            face = str(x.get("face") or "").lower()
            if face not in FACES or not 0 <= i < len(narration.scenes):
                continue
            word, n = (str(x.get("at") or "").split("#") + ["1"])[:2]
            target = re.sub(r"[^a-z0-9']", "", word.lower())
            seen = 0
            for w in narration.scenes[i].words:
                if re.sub(r"[^a-z0-9']", "", w.text.lower()) == target:
                    seen += 1
                    if seen == int(n or 1):
                        out.append({"t": round(w.start, 3), "face": face})
                        break
        except (TypeError, ValueError):
            continue
    return sorted(out, key=lambda x: x["t"])


def key_times(words: List[dict], duration: float, n: int = 6) -> List[float]:
    """Frames the checker sees: just after the first word, spread over the scene, and the very end."""
    ts = [min(duration - 0.05, (words[0]["e"] if words else 0.3) + 0.1)]
    ts += [duration * k / (n - 1) for k in range(1, n - 1)]
    ts.append(max(0.0, duration - 0.15))
    return sorted({round(max(0.0, min(duration - 0.05, t)), 2) for t in ts})


def said_at(words: List[dict], t: float) -> str:
    near = [w["w"] for w in words if w["s"] - 1.2 <= t <= w["e"] + 0.3]
    return " ".join(near[-6:])


def scene_types(factory) -> List[dict]:
    """The kit's scene types (types.js House.catalogue()). Empty when the browser or the kit cannot say."""
    try:
        with factory() as rec:
            get = getattr(rec, "catalogue", None)
            return list(get() or []) if get else []
    except Exception as exc:
        log(f"scene types unavailable ({exc}); custom scenes only")
        return []


def used_type(fragment: str) -> Optional[str]:
    """Which scene type a fragment uses (House.use('board', ...)), if any."""
    m = re.search(r"House\.use\(\s*['\"]([a-z_]+)['\"]", fragment or "")
    return m.group(1) if m else None


def screens_for(maps: Dict[float, str], notes: List[str], n: int = 3) -> List[str]:
    """The screen maps (House.map) of the moments the notes talk about, so the designer, who cannot see the frames,
    can read where everything sits. At most n; the first moments when no note names a time."""
    if not maps:
        return []
    keys = sorted(maps)
    picked: List[float] = []
    for note in notes:
        m = re.match(r"\s*t=([0-9.]+)", note)
        if m:
            try:
                k = min(keys, key=lambda k: abs(k - float(m.group(1))))
            except ValueError:
                continue
            if k not in picked:
                picked.append(k)
    picked = picked or keys
    return [maps[k] for k in sorted(picked[:n])]


def review(rec, frag: str, spec, layout: dict, idea: str, gemini, screens: Optional[List[str]] = None) -> List[str]:
    """Every problem in a scene: it does not run, the kit's measurements (band, corner, faces, text, empty screen),
    then the picture checker's eyes. An empty list means clean. With problems, `screens` gets the text maps of the
    screen at the moments they happen."""
    from . import web_scene

    try:
        times = key_times(spec.words, spec.duration)
        stills, notes = rec.inspect(frag, spec, times)
    except web_scene.SceneError as exc:
        return [f"the scene did not run: {exc}"]
    maps = dict(getattr(rec, "maps", None) or {})
    real = list(getattr(rec, "times", None) or [])
    if len(real) == len(stills):  # the stills were taken at rest, a little after the asked moments
        times = real
    if not notes:  # the measurable problems first; the checker looks once they are gone
        verdict = check_frames(gemini, stills, times,
                               [said_at(spec.words, t) for t in times], layout, idea)
        if verdict is None:
            return []
        notes = [f"t={n.get('t')}s: {n.get('problem')} -> {n.get('fix', '')}" for n in verdict["notes"]]
    if notes and screens is not None:
        screens[:] = screens_for(maps, notes)
    return notes



def plan_edit(script: dict, narration, style: dict, base, director: Optional[EditDirector], gemini, out_dir: Path,
              recorder_factory=None) -> EditPlan:
    """The whole Edit Director round for one Reel. Never raises: anything that fails keeps the classic edit."""
    from . import web_scene

    plan = EditPlan(spots=[None] * len(narration.scenes))
    deadline = time.monotonic() + BUDGET_SECONDS
    report: dict = {"agent": "Insta_Edit_Director", "built": [], "fallback": [], "calls": 0}
    plan.report = report
    if director is None:
        report["skipped"] = "no Salesforce connection"
    elif recorder_factory is None and not web_scene.available():
        report["skipped"] = "no headless browser (playwright) on this machine"
    if report.get("skipped"):
        log(f"skipped: {report['skipped']}; classic edit for every scene")
        return plan
    band = band_for(style)
    scenes, pictures = [], {}
    for i, sc in enumerate(narration.scenes):
        spec = script["scenes"][sc.index] if sc.index < len(script["scenes"]) else {}
        scenes.append({"index": i + 1, "role": sc.role, "narration": spec.get("narration", ""), "start": round(sc.start, 2),
                       "length": round(sc.end - sc.start, 2), "face": spec.get("face", ""), "words": scene_words(narration, i),
                       # what the Planner asked for on this scene: a built scene must carry it (key words, impact text...)
                       "planned": {"emphasis": spec.get("emphasis") or [], "effects": spec.get("fx") or [],
                                   "headline": spec.get("headline") or ""}})
        pictures[i] = scene_pictures(base, narration, i)
    direction_ = script.get("direction") or {}
    hooks = direction_.get("hooks") if isinstance(direction_.get("hooks"), dict) else {}
    reel = {"anime": script.get("anime"), "title": script.get("title"), "format": script.get("format"),
            "mood": script.get("mood"), "brief": str(direction_.get("brief") or "")[:600],
            "share_reason": str(direction_.get("share_reason") or "")[:300],
            "hook": {k: str(hooks.get(k) or "")[:200] for k in ("text", "visual")} if hooks else {}}
    factory = recorder_factory or web_scene.Recorder
    catalogue = scene_types(factory)
    request = {"reel": reel, "scenes": scenes,
               "pictures": {str(i + 1): [{k: p[k] for k in ("id", "w", "h", "focus", "about")} for p in pics]
                            for i, pics in pictures.items()},
               "layout": {"band": band}}
    if catalogue:  # the finished scene types (House.use); the plan picks one per built scene, or "custom"
        request["scene_types"] = [{k: v for k, v in e.items() if k != "example"} for e in catalogue]
    try:
        direction = director.direct(request)
    except Exception as exc:
        report["error"] = f"direct: {exc}"[:300]
        log(f"no edit plan ({exc}); classic edit for every scene")
        return plan
    finally:
        report["calls"] = director.calls
    plan.track = resolve_track(direction, narration)
    for row in direction.get("scenes") or []:
        try:
            i = int(row.get("index")) - 1
        except (TypeError, ValueError):
            continue
        if 0 <= i < len(plan.spots) and row.get("corner") in SPOTS:
            plan.spots[i] = row["corner"]
    report["note"] = str(direction.get("note") or "")[:300]
    builds = [r for r in direction.get("scenes") or [] if r.get("treatment") == "build"]
    builds = [r for r in builds if str(r.get("index", "")).isdigit() and 1 <= int(r["index"]) <= len(scenes)][:MAX_BUILT]
    if not builds:
        log("the Edit Director kept the classic edit for every scene")
        return plan

    def band_of(i: int) -> Dict[str, int]:
        return band_for(style, last_scene=i == len(narration.scenes) - 1)

    def layout_for(i: int) -> dict:
        return {"band": band_of(i), "eyes": plan.spots[i] or "bottom-left"}

    def spec_for(i: int) -> "web_scene.SceneSpec":
        sc = narration.scenes[i]
        return web_scene.SceneSpec(index=i, duration=max(0.5, sc.end - sc.start), words=scene_words(narration, i),
                                   band=band_of(i), eyes=plan.spots[i] or "bottom-left",
                                   pics={p["id"]: p for p in pictures[i]})

    # 1) all scenes written in parallel (network calls)
    by_type = {e.get("type"): e for e in catalogue}
    request.pop("scene_types", None)

    def req_for(i: int, row: dict) -> dict:
        req = dict(request, layout=dict(layout_for(i), slots=slots_cache.get(i)))
        if row.get("type") in by_type:
            req["scene_type"] = by_type[row["type"]]
        return req

    def write(row):
        i = int(row["index"]) - 1
        try:
            req = req_for(i, row)
            return i, row.get("idea", ""), director.scene(req, scenes[i] | {"pictures": request["pictures"][str(i + 1)]},
                                                          row.get("idea", ""))
        except Exception as exc:
            return i, row.get("idea", ""), exc

    rows = {int(r["index"]) - 1: r for r in builds}
    try:
        with factory() as rec:
            slots_cache = {int(r["index"]) - 1: rec.slots(spec_for(int(r["index"]) - 1)) for r in builds}
            with ThreadPoolExecutor(max_workers=min(4, len(builds))) as pool:
                written = list(pool.map(write, builds))
            for i, idea, result in written:
                if isinstance(result, Exception):
                    report["fallback"].append({"scene": i + 1, "why": f"write: {result}"[:200]})
                    continue
                frag, note = result
                if time.monotonic() > deadline:
                    report["fallback"].append({"scene": i + 1, "type": used_type(frag) or "custom", "why": "out of time"})
                    log(f"scene {i + 1}: out of time; classic edit")
                    continue
                spec = spec_for(i)
                req = req_for(i, rows[i])
                rounds, notes, screens = 0, [], []
                while True:
                    notes = review(rec, frag, spec, layout_for(i), idea, gemini, screens)
                    if not notes or rounds >= REVISE_ROUNDS or time.monotonic() > deadline:
                        break
                    rounds += 1
                    log(f"scene {i + 1}: fix round {rounds} ({len(notes)} notes)")
                    try:
                        frag, note = director.revise(req, scenes[i] | {"pictures": request["pictures"][str(i + 1)]},
                                                     idea, frag, notes, screens)
                    except Exception as exc:
                        notes = [f"revise failed: {exc}"]
                        break
                if notes:  # "no mistakes": a scene that is not clean keeps the classic edit
                    report["fallback"].append({"scene": i + 1, "type": used_type(frag) or "custom", "why": "; ".join(notes)[:400], "fix_rounds": rounds})
                    log(f"scene {i + 1}: still {len(notes)} problem(s) after {rounds} fix round(s); classic edit")
                    continue
                try:
                    frames = rec.record(frag, spec, out_dir / "scenes" / f"scene_{i + 1:02d}")
                except web_scene.SceneError as exc:
                    report["fallback"].append({"scene": i + 1, "why": f"record: {exc}"[:200]})
                    continue
                plan.web[i] = frames
                plan.spots[i] = spec.eyes  # Senpai sits in the corner this scene kept empty
                (out_dir / "scenes" / f"scene_{i + 1:02d}.html").write_text(frag, encoding="utf-8")
                report["built"].append({"scene": i + 1, "type": used_type(frag) or "custom", "idea": idea[:200], "note": note[:200], "fix_rounds": rounds})
    except Exception as exc:  # the browser itself failed: classic edit everywhere
        report["error"] = f"recorder: {type(exc).__name__}: {exc}"[:300]
        log(f"recorder failed ({exc}); classic edit")
        plan.web = {}
    report["calls"] = director.calls
    log(f"built {len(plan.web)} scene(s), classic for {len(narration.scenes) - len(plan.web)}")
    return plan
