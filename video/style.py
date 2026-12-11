"""Style Spec: every look-and-feel decision of a Reel as data.

Agents (Creative Strategist) choose or invent styles; the renderer only reads this spec.
Code keeps safe defaults and hard limits (clamps) so no style can break a Reel.
"""

from __future__ import annotations

from typing import Any, Dict

DEFAULT_STYLE: Dict[str, Any] = {
    "name": "Cinematic Story",
    "layout": "cinematic",        # cinematic (full-bleed shots) | classic (cards, headlines)
    "caption_mode": "chunk",      # chunk (stable 2-3 word phrases, spoken word highlighted) | none  (owner's choice)
    "caption_size": 118,          # px
    "caption_y": 0.50,            # vertical position as a fraction of the height
    "keyword_color": True,        # highlight names / emphasis words in the accent colour
    "image_interval": 2.6,        # seconds per shot (cinematic)
    "motion": 0.7,                # 0 = still, 1 = strong zoom/pan
    "grading": "dark",            # none | dark | vivid
    "transition": "glitch",       # cut | flash | glitch | whip | zoom | mix (cuts inside a scene, a whip between scenes)
    "camera": "motivated",        # motivated (each move suits the picture and ends on its subject) | classic (video/camera.py)
    "show_headline": False,
    "show_tags": False,
    "show_brand": False,
    "show_progress": False,
    "watermark": "SENPAI SECRETS",
    "voice_speed": 1.1,           # Kokoro speed (1.1 ~ 185 words/min: clear and human; owner asked for slower reading)
    "music_gain_db": -7.0,        # music bed relative to the voice in pauses (reference Reels sit ~ -7 dB)
    "sfx_density": "medium",      # low | medium | high
    "sfx_palette": "cinematic",   # cinematic | epic | mystery | emotional | playful | off (video/audio_library.SOUND_GUIDE)
    "outro_cta": True,
    "target_seconds": 45,
    "clip_ratio": 0.5,            # share of shots that are short anime video clips (when clips are available)
    "parallax": 0.0,              # 2.5D depth parallax: experimental, OFF (depth on flat anime art tears limbs/faces)
    "beat_punch": 0.6,            # zoom-punch on the music beat (0 = off)
    "shake": 0.5,                 # camera shake when a highlighted word lands (0 = off)
    "speed_lines": True,          # anime action lines on action words
    "voice_gender": "male",       # male (channel voice am_fenrir) | female (af_heart) - a test the scoreboard judges
    "voice_instruct": "",         # optional delivery note for the whole Reel in plain words (Gemini, Qwen); "" = natural
    "voice_name": "",             # optional Gemini narrator of the voice_gender (video/tts.GEMINI_VOICES); "" = default
    "landscape": "pan",           # pan (sharp wide pictures fill the screen and pan across) | framed (old floating look)
    # How the art we DRAW should look, in the words we send the image model. Real show pictures come first (owner,
    # 10 Dec 2026), so this reaches only the frames drawn for shots nothing real covers. Describe the look only
    # (medium, shading, palette, lighting, composition); the frame rules are added for you.
    "art_direction": "",          # "" = the house look (video/imagegen.DEFAULT_LOOK)
    # Which image model draws the frames. Quality against quantity, and it is a real trade: see
    # image_budget_today in the playbook for how many portraits each one still buys today. Ask for an
    # expensive one and you get it while the day can pay; once it cannot, we drop to the best we can
    # afford and say so, rather than failing the Reel or spending the whole day on one frame.
    "image_model": "",            # "" = flux-2-klein-4b (video/imagegen.DEFAULT_MODEL)
    "scene_looks": {},            # role or scene number -> a look for just those scenes (overrides grading there)
    # Senpai, the channel's narrator character (video/senpai_host.py): on every Reel, it is the page's face (owner,
    # 11 Dec 2026). The writer gives each scene a "face"; the renderer keeps it off the characters' faces.
    "host": "senpai",
}

_CHOICES = {
    "layout": ("cinematic", "classic"),
    "caption_mode": ("chunk", "none"),
    # none/dark/vivid are plain grades. cinematic/duotone/screentone are the house looks
    # (video/house_style.py): they run over EVERY picture - fetched frame, official clip
    # and drawn shot alike - so a Reel cannot end up in two visual languages.
    "grading": ("none", "dark", "vivid", "cinematic", "duotone", "screentone", "neon", "pencil", "watercolor",
                "pop_art", "vhs", "bloom", "noir", "sunset", "ink_wash"),
    "transition": ("cut", "flash", "glitch", "whip", "zoom", "mix"),
    "camera": ("motivated", "classic"),
    "sfx_density": ("low", "medium", "high"),
    "sfx_palette": ("cinematic", "epic", "mystery", "emotional", "playful", "off"),
    "voice_gender": ("male", "female"),
    "landscape": ("pan", "framed"),
    "host": ("senpai",),          # the page's identity: the owner wants Senpai in every Reel
}
_RANGES = {
    "caption_size": (60, 150),
    "caption_y": (0.30, 0.70),
    "image_interval": (1.2, 8.0),
    "motion": (0.0, 1.0),
    "voice_speed": (0.95, 1.15),
    "music_gain_db": (-20.0, -4.0),
    "target_seconds": (15, 90),
    "clip_ratio": (0.0, 1.0),
    "parallax": (0.0, 0.0),       # locked off until the layer split is reliable on anime drawings
    "beat_punch": (0.0, 1.0),
    "shake": (0.0, 1.0),
}
_BOOLS = ("keyword_color", "show_headline", "show_tags", "show_brand", "show_progress", "outro_cta", "speed_lines")


def resolve_style(spec: Any) -> Dict[str, Any]:
    """Merge a (possibly partial, possibly agent-written) spec over the defaults, clamping every value."""
    style = dict(DEFAULT_STYLE)
    if not isinstance(spec, dict):
        return style
    for key, value in spec.items():
        if key == "caption_mode" and value == "word":
            value = "chunk"  # one-word captions were retired (owner: 2-3 words per screen read better)
        if key in _CHOICES:
            if value in _CHOICES[key]:
                style[key] = value
        elif key in _RANGES:
            try:
                lo, hi = _RANGES[key]
                style[key] = type(DEFAULT_STYLE[key])(min(hi, max(lo, float(value))))
            except (TypeError, ValueError):
                pass
        elif key in _BOOLS:
            style[key] = bool(value)
        elif key in ("name", "watermark") and isinstance(value, str):
            style[key] = value.strip()[:40]
        elif key == "scene_looks" and isinstance(value, dict):
            # a different look for some scenes: {"hook": "neon", "3": "noir"} (role or scene number -> look)
            style[key] = {str(k).strip().lower().replace("scene_", ""): v for k, v in value.items()
                          if v in _CHOICES["grading"]}
        elif key == "voice_name" and isinstance(value, str):
            from .tts import GEMINI_VOICES

            name = value.strip().capitalize()
            style[key] = name if any(name in pool for pool in GEMINI_VOICES.values()) else ""
        elif key == "voice_instruct" and isinstance(value, str):
            style[key] = " ".join(value.split())[:200]
        elif key == "art_direction" and isinstance(value, str):
            style[key] = value.strip()[:300]
        elif key == "image_model" and isinstance(value, str):
            from .imagegen import NEURONS

            short = value.strip().rsplit("/", 1)[-1]
            if short in NEURONS:  # a name we can actually run and price; anything else keeps the default
                style[key] = f"@cf/black-forest-labs/{short}"
    return style


def style_limits() -> Dict[str, Any]:
    """What an agent may put in a spec (sent to the Strategist / Style Analyst)."""
    from .imagegen import DEFAULT_LOOK, DEFAULT_MODEL, FRAME_RULES, FREE_NEURONS_PER_DAY, NEURONS

    return {"choices": {k: list(v) for k, v in _CHOICES.items()}, "ranges": {k: list(v) for k, v in _RANGES.items()},
            "booleans": list(_BOOLS),
            "text": {"name": "max 40 chars", "watermark": "max 40 chars, '' for none",
                     "image_model": "which model draws the frames: " + ", ".join(
                         f"{m} (~{n} Neurons a portrait)" for m, n in sorted(NEURONS.items(), key=lambda kv: kv[1]))
                     + ". '' = " + DEFAULT_MODEL.rsplit("/", 1)[-1] + ". The account shares "
                     + str(FREE_NEURONS_PER_DAY) + " free Neurons a day (reset 00:00 UTC) across every Reel and "
                     "carousel - get_playbook image_budget_today shows what is left. Named characters always use "
                     "flux-1-schnell whatever you pick, because FLUX.2 refuses to draw recognisable ones.",
                     "voice_instruct": "max 200 chars, '' = off (the default). A delivery note for the whole Reel "
                                       "in plain words, e.g. 'a gripping storyteller, low and dramatic'. The Gemini "
                                       "narrator (first voice) acts it, and each scene's own 'delivery' note (Script "
                                       "Writer) beats it for that scene; Qwen reads it too. The other voices read "
                                       "plainly. The render report's voice_engine says who voiced it.",
                     "voice_name": "'' = the default narrator (Fenrir, or Kore for the female voice). One of Gemini's "
                                   "voices of the voice_gender: male Fenrir, Charon, Puck, Orus, Enceladus, Algenib; "
                                   "female Kore, Aoede, Leda, Zephyr, Callirrhoe, Despina. Only Gemini uses it.",
                     "art_direction": "max 300 chars. How the art we DRAW should look. Characters are NOT drawn - we "
                                      "draw them badly, and a face a fan does not recognise costs more than a fetched "
                                      "one, so any scene showing a named character gets real anime art and the Neurons "
                                      "go on places, objects, weather and mood (owner, 9 Dec). Write this for those: "
                                      "model - medium, shading, palette, lighting, composition. Real show pictures are used "
                                      "first and edited in our house style (owner, 10 Dec 2026); a frame is drawn only "
                                      "for a shot nothing real covers, so this reaches only those frames, and nothing on "
                                      "a day the Neuron allocation is gone - the render report says frames_drawn and "
                                      "could_not_draw. '' = the house look, which is '" + DEFAULT_LOOK + "'. These are always "
                                      "added for you and are not yours to change: " + FRAME_RULES + ".",
                     "grading_note": "grading runs over EVERY picture - fetched frame, official clip and drawn shot "
                                     "alike - so a Reel cannot end up in two visual languages. One floor you cannot "
                                     "switch off: when a Reel is built entirely from fetched pictures, 'none' becomes "
                                     "'cinematic', the gentlest house look. Other people's frames published untouched "
                                     "are not ours; a light grade makes the Reel read as one piece without pushing the "
                                     "art far enough to disfigure a face (owner, 9 Dec). Pick any other grade and it "
                                     "stands, and on a Reel we drew ourselves 'none' stands too."},
            "looks": house_looks(),
            "sounds": sound_palettes(),
            "sfx_palette": "The sound effects for this Reel. You cannot hear them, so 'sounds' says what each palette "
                           "sounds like. Match the story's feel: a sparkle chime under a death scene, or a boxing punch "
                           "under a quiet secret, is what makes a Reel feel cheap. sfx_density sets how many cuts get one.",
            "scene_looks": "Optional: a different look for some scenes, as {role or scene number: look}, e.g. "
                           "{\"hook\": \"neon\", \"3\": \"noir\", \"outro\": \"bloom\"}. Everything else uses "
                           "'grading'. One or two accents read as deliberate; a new look every scene reads as random.",
            "defaults": DEFAULT_STYLE}


def sound_palettes() -> Dict[str, str]:
    from .audio_library import SOUND_GUIDE

    return dict(SOUND_GUIDE)


def house_looks() -> Dict[str, str]:
    from .house_style import LOOK_GUIDE

    return dict(LOOK_GUIDE)
