"""Editor capabilities: what the video editor can do, as data the agents can read and request.

The Showrunner agents (Planner / Editor) send:
  "style": {any Style Spec key: value}               -> whole-Reel look (video/style.py, clamped)
  "edits": {"hook" | "fact" | "twist" | "theory" | "what_if" | "rank" | "outro" | "all":
            [ "effect_name" or {"fx": "effect_name", "text": "...", "color": "..."} ]}
Anything the editor cannot do is reported back as an unsupported request (a feature request), never silently dropped.

  python -m video.editing   # print the capability manifest (JSON)
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any, Dict, List, Tuple

from .style import style_limits

ROLES = ("hook", "fact", "twist", "theory", "what_if", "rank", "outro", "all")
# names the agents invent -> the role they mean
ROLE_ALIASES = {"hook_visual": "hook", "hook_scene": "hook", "intro": "hook", "opening": "hook", "fact_scenes": "fact",
                "facts": "fact", "character_reveal": "twist", "reveal": "twist", "ending": "outro", "cta": "outro",
                "ranking": "rank", "whatif": "what_if",
                "backstory": "fact", "flashback": "fact", "story": "fact", "detail": "fact", "details": "fact",
                "conclusion": "outro", "verdict": "twist", "answer": "twist"}
EFFECT_ALIASES = {"versus_split": "versus", "vs": "versus", "split_screen": "versus", "freeze_frame": "freeze",
                  "black_and_white": "bw", "grayscale": "bw", "zoom": "zoom_punch", "punch": "zoom_punch",
                  "impact": "impact_text", "blur": "hide", "silhouette": "hide", "mystery": "hide"}
SCENE_KEY = re.compile(r"^(?:scene[ _-]?)?(\d{1,2})$|^(?:hook|fact|twist|outro)[ _-]?scene[ _-]?(\d{1,2})$")

# name -> what it does (shown to the agents); params: optional keys the effect understands
EFFECTS: Dict[str, Dict[str, Any]] = {
    "impact_text": {"does": "Huge slam-in text over the scene's first ~1.4 s (e.g. 'EXPOSED', 'NOBODY NOTICED'). "
                            "Uses 'text', else the scene headline.", "params": ["text", "color"]},
    "versus": {"does": "Split screen: the scene's first two pictures stacked top/bottom with a VS badge "
                       "(for Who Would Win / comparisons). Needs 2+ pictures in the scene.", "params": []},
    "freeze": {"does": "Freeze-frame record-scratch: the first 0.7 s holds still, desaturated, with a white flash "
                       "and a slow push-in (for 'wait... what?' moments).", "params": []},
    "rank_badge": {"does": "Big rank number badge in the top corner for the whole scene (e.g. '#3').",
                   "params": ["text"]},
    "label": {"does": "Small tag at the top for the whole scene (e.g. 'EP 10 SPOILERS', 'NEW EPISODE', 'FINALE'). "
                      "Up to 28 characters.", "params": ["text", "color"]},
    "bw": {"does": "Black-and-white grade for the whole scene (flashback, death, past).", "params": []},
    "red_tint": {"does": "Blood-red danger grade for the whole scene (villain, threat, horror).", "params": []},
    "blue_tint": {"does": "Cold blue grade for the whole scene (sad, lonely, mystery).", "params": []},
    "letterbox": {"does": "Cinematic black bars for the whole scene (epic / backstory moments).", "params": []},
    "zoom_punch": {"does": "Hard zoom punch as the scene starts.", "params": []},
    "glitch": {"does": "Glitch hit (RGB split + slices) as the scene starts, whatever the global transition.",
               "params": []},
    "flash": {"does": "White flash as the scene starts.", "params": []},
    "shake": {"does": "Strong camera shake as the scene starts.", "params": []},
    "slow_zoom": {"does": "Strong continuous push-in on every picture of the scene (tension).", "params": []},
    "hide": {"does": "Hides who is on screen for the whole scene: heavy blur + dark silhouette + a big '?' (Guess Who "
                     "hint scenes; reveal in the next scene with flash / zoom_punch).", "params": []},
}
COLORS = {"red": (235, 40, 40), "yellow": (255, 214, 0), "white": (255, 255, 255), "cyan": (0, 220, 255),
          "green": (60, 230, 90), "pink": (255, 70, 170), "orange": (255, 140, 0)}


def _camera_guide() -> Dict[str, str]:
    from .camera import CAMERA_GUIDE

    return dict(CAMERA_GUIDE)


def manifest() -> Dict[str, Any]:
    """Everything the agents may ask for, with limits. Sent to Salesforce for the Showrunner agents."""
    return {
        "how_to_request": "submit_plan / remake_reel take 'style' (JSON object of Style Spec keys) and 'edits' "
                          "(JSON object: role or scene number -> list of effects). Roles: " + ", ".join(ROLES)
                          + ". To target ONE scene use its number from get_reel_report (\"3\" or \"scene_3\"). "
                          "'transition' is a style key, not a role.",
        "effects": {k: v["does"] + (f" Params: {', '.join(v['params'])}." if v["params"] else "") for k, v in EFFECTS.items()},
        "effect_colors": sorted(COLORS),
        "style": style_limits(),
        "camera": _camera_guide(),
        "transitions": {"cut": "hard cut on the beat", "flash": "a white flash into each shot",
                        "glitch": "an RGB split and torn slices into each shot",
                        "whip": "a fast smeared whip-pan into each shot (direction alternates)",
                        "zoom": "each shot lands out of a fast zoom-blur push",
                        "mix": "clean cuts inside a scene, a whip-pan at every new scene - pace with structure"},
        "always_on": ["word-by-word captions synced to the voice", "cuts snapped to the music beat",
                      "official clips mixed with stills (clip_ratio)", "every picture checked for wrong show / "
                      "duplicates / text / photos before use", "designed cover picked by the quality checker",
                      "AI voice (speed from style.voice_speed)", "music from the licensed library, ducked under the voice"],
        "edit_director": (
            "Built scenes (since 11 Dec 2026). After the pictures are chosen, the Edit Director (an Agentforce prompt "
            "agent, Claude Sonnet 5.5) reads the voiced script, every word's timing, the plan's brief, share_reason, "
            "hook and each scene's planned effects, and decides per scene: keep the classic picture edit, or BUILD the "
            "scene as live motion design (an evidence board with photos, red string and stamps; a dossier that types "
            "facts; a versus split; a timeline; a manga page whose panels slam in; anything it invents) timed to the "
            "spoken words. It builds most scenes from 32 finished scene types it fills with a short brief (board, mask, "
            "redacted, dossier, timeline, web, versus, before_after, ranking, manga, chat, wanted, still, quote, news, "
            "power, map, action, guess, poll, truefalse, clue, status, tier, family, breaking, bignumber, newspaper, "
            "title, comments, notebook, rewind) or writes a custom scene. Up to 4 built scenes a Reel. Every built scene is measured by the kit (nothing in the "
            "caption band or Senpai's corner, no covered faces, readable text, a filled screen) and looked at by the "
            "picture checker, fixed up to 3 times, and if it is still not clean that scene keeps the classic edit. "
            "To steer it: say in the brief what the viewer should SEE (who links to whom, the reveal moment, the "
            "number that matters); keep the planned effects for the classic scenes. The result is in the Reel "
            "manifest under edit_director (built scenes with their type, ideas, fallbacks and why)."),
        "senpai": (
            "Senpai, our narrator, is a pair of glowing eyes in a shadow in one corner of the screen (never over a "
            "face; the corner moves away from the subject). His expression follows the story word by word: the Edit "
            "Director picks the faces (grin, sly, excited, shocked, sad, angry, whisper); the script's per-scene "
            "'face' is the fallback. His mouth moves with the voice. When the last word ends, he gobbles the final "
            "frame (1.4 s: the picture shrinks into his jaws, chomp, gulp) - every Reel ends that way. A whisper "
            "sting plays at the open and in the pause before the twist."),
        "cannot_do_yet": ["custom fonts per Reel", "user-uploaded footage", "lip-sync", "music chosen by name",
                          "audio effects beyond whoosh/impact/pop", "any request not listed here: ask anyway - "
                          "it is logged as a feature request for the developers"],
    }


def parse_json(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return None
    return value


def normalize_edits(edits: Any, aliases: Any = None) -> Tuple[Dict[str, List[dict]], List[str]]:
    """-> (role -> [{"fx", "text"?, "color"?}], unsupported requests as readable strings).
    aliases: the agents' own name mappings (playbook edit_aliases: {"roles": {...}, "effects": {...}})."""
    edits = parse_json(edits)
    extra = aliases if isinstance(aliases, dict) else {}
    role_aliases = {**ROLE_ALIASES, **{str(k).lower(): str(v) for k, v in (extra.get("roles") or {}).items() if str(v) in ROLES}}
    effect_aliases = {**EFFECT_ALIASES, **{str(k).lower(): str(v) for k, v in (extra.get("effects") or {}).items()
                                           if str(v) in EFFECTS}}
    out: Dict[str, List[dict]] = {}
    unsupported: List[str] = []
    if not isinstance(edits, dict):
        if edits:
            unsupported.append(f"edits not understood: {str(edits)[:200]}")
        return out, unsupported
    for role, items in edits.items():
        role_key = str(role).strip().lower().replace(" ", "_").replace("-", "_")
        role_key = role_aliases.get(role_key, role_key)
        number = SCENE_KEY.match(role_key)
        if number:
            role_key = f"#{int(number.group(1) or number.group(2))}"  # one exact scene (1-based)
        elif role_key == "transition":
            unsupported.append("'transition' is a style key (style.transition: cut | flash | glitch | whip | zoom | mix), not a scene")
            continue
        elif role_key not in ROLES:
            unsupported.append(f"unknown scene role '{role}' (use {', '.join(ROLES)} or a scene number)")
            continue
        for item in items if isinstance(items, list) else [items]:
            fx = dict(item) if isinstance(item, dict) else {"fx": item}
            name = str(fx.get("fx") or fx.get("effect") or "").strip().lower().replace(" ", "_").replace("-", "_")
            name = effect_aliases.get(name, name)
            if name not in EFFECTS:
                unsupported.append(f"{role_key}: '{fx.get('fx') or fx.get('effect') or item}'")
                continue
            clean = {"fx": name}
            if fx.get("text"):
                clean["text"] = str(fx["text"]).strip()[:40]
            if str(fx.get("color") or "").lower() in COLORS:
                clean["color"] = str(fx["color"]).lower()
            out.setdefault(role_key, []).append(clean)
    return out, unsupported


def style_overrides(style: dict, requested: Any) -> Tuple[dict, List[str]]:
    """Merge agent style requests over the chosen style (clamped); unknown keys become feature requests."""
    from .style import DEFAULT_STYLE, resolve_style

    requested = parse_json(requested)
    if not isinstance(requested, dict) or not requested:
        return style, []
    unknown = [f"style.{k}" for k in requested if k not in DEFAULT_STYLE]
    merged = resolve_style({**style, **{k: v for k, v in requested.items() if k in DEFAULT_STYLE}})
    return merged, unknown


def apply_edits(script: dict, edits: Dict[str, List[dict]]) -> int:
    """Attach effects to scenes by role ('all' = every scene). Returns how many were placed."""
    placed = 0
    for n, scene in enumerate(script.get("scenes") or [], start=1):
        wanted = list(edits.get("all", [])) + list(edits.get(str(scene.get("role")), [])) + list(edits.get(f"#{n}", []))
        if wanted:
            existing = scene.setdefault("fx", [])
            for fx in wanted:
                if fx not in existing:
                    existing.append(fx)
                    placed += 1
    return placed


def scene_fx(scene: dict) -> Dict[str, dict]:
    """fx name -> params for one scene (writer-chosen 'fx' entries are validated the same way)."""
    out: Dict[str, dict] = {}
    for item in scene.get("fx") or []:
        fx = item if isinstance(item, dict) else {"fx": item}
        name = str(fx.get("fx") or "").lower()
        if name in EFFECTS:
            out[name] = fx
    return out


if __name__ == "__main__":
    json.dump(manifest(), sys.stdout, indent=2)
    sys.exit(0)
