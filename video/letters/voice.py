"""The letter's voice: the writer of the letter reading it, in ONE take.

Casting (owner, 12 Dec: "the character's age, gender, close resemblance; you can take the name of the character"):
the writer describes the character's own voice in 1-2 sentences, and Gemini's Voice design turns that into a voice of
our own, once per character (POST /v1beta/voices, stored in the project: 200 voices, kept a year from last use;
aistudio.google.com/docs/voice-design, read 12 Dec 2026). Its id is kept in Salesforce (Agent_Playbook__c
"designed_voices") and reused, so Luffy always sounds like the same Luffy. Google: age, gender, timbre and accent
belong in the voice, not in the per-line style, which carries only the feeling and the letter-reading frame. If a
voice cannot be designed, the closest library voice is cast (assets/voices/gemini_catalog.json, by gender, pitch,
accent and words).

Gemini voices the whole letter in one request (one turn per line, each with its emotion), the take is kept whole
(no cutting and re-gluing: that is what made the old Reels sound broken), and a small recogniser times every word
so the handwriting follows the voice. Kokoro (local, free) is the fallback and the test voice: the owner keeps the
Gemini keys for real Reels and the final check (LETTER_VOICE=kokoro forces it).
"""

from __future__ import annotations

import json
import os
import re
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

import numpy as np

ROOT = Path(__file__).resolve().parent.parent.parent
CATALOG = ROOT / "assets" / "voices" / "gemini_catalog.json"
SR = 24000
MAX_GAP = .85      # s: a pause longer than this between two lines is shortened to KEEP_GAP
KEEP_GAP = .6
TAG_RE = re.compile(r"<[^<>]{1,30}>")
KOKORO = {("male", "low"): "bm_george", ("male", "medium"): "am_michael", ("male", "high"): "am_puck",
          ("female", "low"): "af_bella", ("female", "medium"): "af_heart", ("female", "high"): "af_heart",
          ("neutral", "low"): "am_michael", ("neutral", "medium"): "af_heart", ("neutral", "high"): "af_heart"}


@dataclass
class VoiceTrack:
    wav: Path                                   # the narration, already placed on the Reel clock (starts at 0)
    lines: List[List[dict]]                     # per letter line: [{"w", "s", "e"}] on the Reel clock
    engine: str = ""
    voice: str = ""
    notes: List[str] = field(default_factory=list)

    @property
    def end(self) -> float:
        return max(w["e"] for line in self.lines for w in line)


def written(text: str) -> str:
    """What the reader sees: the line without voice tags like <sigh>."""
    return " ".join(TAG_RE.sub(" ", text or "").split())


# ------------------------------------------------------------------------------------------------ casting
def catalog() -> List[dict]:
    try:
        return json.loads(CATALOG.read_text(encoding="utf-8"))["voices"]
    except Exception:
        return []


def cast(brief: dict, seed: int = 0) -> dict:
    """The library voice that fits the agents' casting brief best.

    brief: {"voice_id": optional exact id, "gender": male|female|neutral, "pitch": low|medium|high,
            "accent": e.g. "British" / "American" / "any", "words": what the voice should sound like}"""
    voices = catalog()
    vid = str(brief.get("voice_id") or "").strip()
    exact = next((v for v in voices if v["id"] == vid), None)
    if exact:
        return exact
    gender = str(brief.get("gender") or "male").lower()
    pitch = str(brief.get("pitch") or "").lower()
    accent = str(brief.get("accent") or "").lower()
    want = set(re.findall(r"[a-z]+", str(brief.get("words") or "").lower())) - {"and", "the", "a", "voice", "with", "of"}
    pool = [v for v in voices if v["g"] == gender] or voices

    def score(v: dict) -> float:
        s = 3.0 if pitch and v["p"] == pitch else 0.0
        if accent and accent != "any":
            s += 1.5 if accent in (v["accent"] + " " + v["lang"]).lower() or (accent == "british" and v["lang"] == "en-GB") else 0
        words = set(re.findall(r"[a-z]+", (v["d"] + " " + v["persona"]).lower()))
        s += 1.0 * len(want & words)
        if "storyteller" in v["persona"].lower() or "narrator" in v["persona"].lower():
            s += .5                                 # voices made for telling a story act better than call-centre ones
        if any(x in v["persona"].lower() for x in ("customer", "support", "call center", "commercial")):
            s -= .75
        return s

    ranked = sorted(pool, key=lambda v: (-score(v), (zlib.crc32(v["id"].encode()) ^ seed) & 0xFFFF))   # deterministic ties
    return ranked[0] if ranked else {"id": "Charon", "name": "Charon", "g": gender, "p": pitch or "low"}


LETTER_FRAME = "reading their own letter aloud, one they never sent; close, private, unhurried"
DESIGN_URL = "https://generativelanguage.googleapis.com/v1beta/voices"
LANGS = {"british": "en-GB", "australian": "en-AU", "indian": "en-IN"}


def voice_key(brief: dict) -> str:
    return re.sub(r"[^a-z0-9]+", " ", f"{brief.get('anime') or ''} | {brief.get('character') or ''}".lower()).strip()


MINOR = re.compile(r"\b(teen\w*|boy|girl|kid|child\w*|schoolboy|schoolgirl|middle school|high school|minor|1[0-7][- ]year)", re.I)


def design_body(brief: dict) -> dict:
    """The Voice design request: the writer's description only. Google blocks the request ("Voice prompt was blocked by
    safety policies", tried 12 Dec 2026) when it names a character or describes a minor, so neither is ever sent; a
    young character is described as an adult in their early twenties. The name stays only in our own key."""
    from video.tts import GEMINI_TTS_MODEL

    text = " ".join(str(brief.get("design") or "").split())[:400]
    voice = {"model": GEMINI_TTS_MODEL, "type": "prompted", "display_name": f"Unsent voice {zlib.crc32(voice_key(brief).encode()):08x}",
             "language_code": LANGS.get(str(brief.get("accent") or "").lower(), "en-US"), "prompted": {"input": text}}
    if brief.get("gender") in ("male", "female"):
        voice["gender"] = brief["gender"]
    return {"store": True, "voice": voice}


def persona(brief: dict) -> str:
    """The writer's description for the style text, without the character's name (the voice model reads names oddly)."""
    text = " ".join(str(brief.get("design") or "").split())
    for name in {str(brief.get("character") or "")} | set(str(brief.get("character") or "").split()):
        if len(name) > 2:
            text = re.sub(re.escape(name), "the writer", text, flags=re.I)
    return text[:220]


def designed_voice(brief: dict, store=None, opener=None) -> dict:
    """The character's own designed voice: the kept one, or a new one (one light request per character, ever).
    store: {"get": callable() -> dict, "put": callable(dict)} (Salesforce on Actions). {} = none (library cast)."""
    key = voice_key(brief)
    if not brief.get("design") or not brief.get("character") or not key:
        return {}
    who = str(brief.get("character") or "").lower()
    if MINOR.search(brief["design"]) or (len(who) > 3 and who in brief["design"].lower()):
        print("[letter voice] the description names the character or a minor (Google blocks both): library voice")
        return {}
    kept = {}
    try:
        kept = (store or {}).get("get", lambda: {})() or {}
    except Exception:
        kept = {}
    if isinstance(kept.get(key), dict) and kept[key].get("id"):
        return dict(kept[key], g=brief.get("gender"), p=brief.get("pitch"), designed=True)
    from video.tts import gemini_keys
    import urllib.request

    body = json.dumps(design_body(brief)).encode()
    for n, k in enumerate(gemini_keys(), start=1):
        try:
            req = urllib.request.Request(DESIGN_URL, data=body, method="POST",
                                         headers={"Content-Type": "application/json", "x-goog-api-key": k})
            with (opener or urllib.request.urlopen)(req, timeout=120) as resp:
                reply = json.loads(resp.read())
            reply = reply.get("voice") if isinstance(reply.get("voice"), dict) else reply
            vid = str(reply.get("id") or str(reply.get("name") or "").split("/")[-1])
            if not vid.startswith("voice"):
                raise RuntimeError(f"no voice id in the reply ({str(reply)[:120]})")
            made = {"id": vid, "name": vid, "who": brief.get("character"), "design": brief.get("design")[:200]}
            print(f"[letter voice] designed a voice for {brief.get('character')}: {vid}")
            try:
                kept[key] = made
                (store or {}).get("put", lambda v: None)(kept)
            except Exception as exc:
                print(f"[letter voice] could not keep the voice id ({type(exc).__name__})")
            return dict(made, g=brief.get("gender"), p=brief.get("pitch"), designed=True)
        except Exception as exc:
            detail = ""
            try:
                detail = json.loads(exc.read()).get("error", {}).get("message", "")   # urllib HTTPError body
            except Exception:
                pass
            print(f"[letter voice] voice design failed on key {n} ({type(exc).__name__}: {str(exc)[:120]} {detail[:160]})")
            if getattr(exc, "code", 0) == 400:
                break   # the request itself was refused: another key gets the same answer
    return {}


# ------------------------------------------------------------------------------------------------ engines
def _gemini_take(lines: List[dict], voice: dict, delivery: str) -> np.ndarray:
    """One request, one turn per line with that line's feeling. Raises on any failure (caller falls back)."""
    from video.tts import GEMINI_TTS_MODEL, GeminiVoice, gemini_keys

    keys = gemini_keys()
    if not keys:
        raise RuntimeError("no Gemini key")
    g = GeminiVoice(keys)
    turns = []
    for line in lines:
        feeling = " ".join(str(line.get("emotion") or delivery or "").split())[:220] or "sincere, from the heart"
        style = "; ".join(x for x in (voice.get("persona") or "", feeling, LETTER_FRAME) if x)
        turns.append({"type": "text", "text": (line.get("say") or line["text"]).strip() + " ",
                      "annotations": [{"type": "speech_metadata", "style": style}]})
    errors = []
    for name in dict.fromkeys([voice["id"], voice.get("name") or ""] + list(voice.get("fallback") or [])):
        if not name:
            continue
        body = {"model": GEMINI_TTS_MODEL, "input": turns, "response_format": {"type": "audio"},
                "generation_config": {"speech_config": [{"voice": name}]}}
        for n, key in enumerate(keys, start=1):
            try:
                return g._request(key, body)
            except Exception as exc:   # a limited key, or this voice id not accepted: next key / the display name
                errors.append(f"{name} key {n}: {type(exc).__name__}: {str(exc)[:80]}")
    raise RuntimeError("Gemini could not voice the letter: " + "; ".join(errors)[:400])


def _kokoro_take(lines: List[dict], voice: dict) -> np.ndarray:
    from video.tts import Narrator, speech_span

    k = Narrator()
    name = KOKORO.get((voice.get("g") or "male", voice.get("p") or "low"), "am_michael")
    parts = []
    for i, line in enumerate(lines):
        audio = k.synthesize(written(line["text"]), name, 1.0)
        s, e = speech_span(audio, SR)
        parts.append(audio[max(0, s - int(.03 * SR)): e + int(.06 * SR)])
        if i < len(lines) - 1:
            parts.append(np.zeros(int(.45 * SR), dtype=np.float32))
    return np.concatenate(parts).astype(np.float32)


# ------------------------------------------------------------------------------------------------ timing
def time_words(lines: List[dict], audio: np.ndarray) -> List[List[dict]]:
    """Every written word's start and end in the take (recogniser), in letter order."""
    from video.align import align_words

    tokens = [written(line["text"]).split() for line in lines]
    flat = [w for t in tokens for w in t]
    times = align_words(flat, audio, SR, min_match=.6)
    if not times:
        raise RuntimeError("could not time the words of the take")
    out, i = [], 0
    for t in tokens:
        out.append([{"w": w, "s": float(times[i + k][0]), "e": float(times[i + k][1])} for k, w in enumerate(t)])
        i += len(t)
    return out


def tighten(audio: np.ndarray, words: List[List[dict]]) -> np.ndarray:
    """Shorten long silences between lines (Gemini leaves ~1 s between turns) to KEEP_GAP; word times move with it."""
    cuts = []
    for a, b in zip(words, words[1:]):
        gap = b[0]["s"] - a[-1]["e"]
        if gap > MAX_GAP:
            mid = (a[-1]["e"] + b[0]["s"]) / 2
            cut = gap - KEEP_GAP
            cuts.append((mid - cut / 2, mid + cut / 2))
    if not cuts:
        return audio
    keep, last = [], 0
    for s, e in cuts:
        keep.append(audio[int(last * SR): int(s * SR)])
        last = e
    keep.append(audio[int(last * SR):])
    shift = lambda t: t - sum(min(e, t) - s for s, e in cuts if t > s)
    for line in words:
        for w in line:
            w["s"], w["e"] = round(shift(w["s"]), 3), round(shift(w["e"]), 3)
    return np.concatenate(keep)


STALL = 4.0   # seconds on one word: Gemini stalled (12 Dec: held words of 1.6-3 s were breaths and pauses)


def check_take(lines: List[dict], words: List[List[dict]], audio: np.ndarray) -> None:
    """A take that skipped words, stalls or runs on is not used."""
    from video.align import take_quality

    text = " ".join(written(l["text"]) for l in lines)
    found, heard = take_quality(text, audio, SR)
    if found is not None and found < .75:
        raise RuntimeError(f"only {found:.0%} of the letter's words were heard in the take")
    n = sum(len(t) for t in words)
    secs = len(audio) / SR
    if secs > n * .75 + 3:
        raise RuntimeError(f"the take is too slow ({secs:.1f} s for {n} words)")
    trim_pauses(words, audio)
    for line in words:
        for w in line:
            if w["e"] - w["s"] > STALL:
                raise RuntimeError(f"the take stalls on {w['w']!r} ({w['e'] - w['s']:.1f} s)")
            # a word held long (a breath, a sigh the recogniser gave it) is written at reading pace, not stretched
            w["e"] = round(min(w["e"], w["s"] + .35 + .1 * len(w["w"])), 3)


def trim_pauses(words: List[List[dict]], audio: np.ndarray, frame: float = .02) -> None:
    """The recogniser often gives a word the pause after it (a breath, a <short pause>): end each long word where its
    sound ends, so only a word that is really drawn out counts as dragged (Actions, 12 Dec: two good Gemini takes
    were refused for 'Twenty-two' 1.8 s and 'Basen' 1.6 s)."""
    hop = int(frame * SR)
    n = len(audio) // hop
    if n < 2:
        return
    rms = np.sqrt(np.mean(audio[: n * hop].reshape(n, hop) ** 2, axis=1))
    floor = .08 * float(np.percentile(rms, 95))
    for line in words:
        for w in line:
            if w["e"] - w["s"] <= 1.0:
                continue
            a, b = int(w["s"] / frame), min(n, int(w["e"] / frame) + 1)
            voiced = np.nonzero(rms[a:b] > floor)[0]
            if len(voiced):
                w["e"] = round(float(min(w["e"], (a + voiced[-1] + 1) * frame + .05)), 3)


def voice_letter(lines: List[dict], brief: dict, intro: float, work: Path, seed: int = 0,
                 delivery: str = "", store=None) -> VoiceTrack:
    """Voice the letter. lines: [{"text", "say" (optional, with inline tags like <sigh>), "emotion"}]."""
    import soundfile as sf

    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    voice = cast(brief, seed)
    notes: List[str] = []
    kokoro_only = os.environ.get("LETTER_VOICE", "").lower() == "kokoro"
    own = {} if kokoro_only else designed_voice(brief, store)
    if own:   # the character's own voice; the library voice stays behind it if Gemini refuses the id
        voice = dict(own, fallback=[voice["id"]], g=voice.get("g"), p=voice.get("p"))
    elif brief.get("design") and not kokoro_only:
        # no designed voice (a young character, which Google will not design, or design unavailable): the closest
        # library voice, told who it is in the style (owner's tip, 12 Dec: age, pitch and tone in plain words)
        voice = dict(voice, persona=persona(brief))
    # Gemini gets a second take before Kokoro: each take differs, and one bad word should not cost the real voice
    engines = ["kokoro"] if kokoro_only else ["gemini", "gemini", "kokoro"]
    for engine in engines:
        try:
            audio = _gemini_take(lines, voice, delivery) if engine == "gemini" else _kokoro_take(lines, voice)
            from video.tts import speech_span

            s, e = speech_span(audio, SR)
            audio = audio[max(0, s - int(.05 * SR)): e + int(.25 * SR)]
            words = time_words(lines, audio)
            audio = tighten(audio, words)
            check_take(lines, words, audio)
            lead = np.zeros(int(intro * SR), dtype=np.float32)
            for line in words:
                for w in line:
                    w["s"], w["e"] = round(w["s"] + intro, 3), round(w["e"] + intro, 3)
            wav = work / "voice.wav"
            sf.write(str(wav), np.concatenate([lead, audio]).astype(np.float32), SR)
            label = voice["id"] if engine == "gemini" else KOKORO.get((voice.get("g"), voice.get("p")), "am_michael")
            return VoiceTrack(wav, words, engine, label, notes)
        except Exception as exc:
            notes.append(f"{engine}: {type(exc).__name__}: {str(exc)[:200]}")
            print(f"[letter voice] {engine} unavailable ({notes[-1]}); next engine")
    raise RuntimeError("no voice could read the letter: " + " | ".join(notes))
