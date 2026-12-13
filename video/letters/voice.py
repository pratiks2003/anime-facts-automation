"""The letter's voice: the writer of the letter reading it, in ONE take.

Narrator (owner, 12 Dec: "not impersonating the character; narration, like a letter reader", then "one voice for the
whole channel"): one narrator introduces the letter ("A letter Luffy wrote to Shanks, and never sent. It reads..."),
reads the character's words with feeling, and may close it. The voice is one of Gemini's classic expressive voices
(classic_voices(): Puck, Fenrir, Leda, Kore... with Google's description of each; the ones the old Reels used, "you
could feel the emotions"). The Letter Writer chose it once; it is kept (Agent_Playbook__c "narrator_voice",
pipeline/letter_reel.py) so every Reel sounds like Unsent. cast() is only the fallback when no valid voice is named.
Each turn's style is its feeling plus how the narrator speaks it (NARRATION for the frame, READING for the letter).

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
from typing import List, Optional

import numpy as np

ROOT = Path(__file__).resolve().parent.parent.parent
CATALOG = ROOT / "assets" / "voices" / "gemini_catalog.json"
SR = 24000
MAX_GAP = .7       # s: a pause longer than this between two lines is shortened to KEEP_GAP (owner, 12 Dec: the 0.9-1.6 s
KEEP_GAP = .5      # gaps Gemini leaves between turns sounded like artificial pauses; a sentence break is ~0.5 s)
PACE = 1.10        # owner, 12 Dec: "a little fast reading ... will keep the viewer attached": 10% faster, same pitch
# Owner, 13 Dec: "I don't care [about the word limit] as long as the reel is a little fast-paced and no one feels sleepy".
# A long letter is read faster instead of being cut: the narration is sped up until it fits VOICE_SECONDS, at most MAX_PACE.
VOICE_SECONDS = 40.0   # + ~8.5 s of reveal, signature and Kon = a Reel under ~50 s
MAX_PACE = 1.25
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
    opening: List[dict] = field(default_factory=list)   # the narrator's words before / after the letter (not drawn)
    closing: List[dict] = field(default_factory=list)
    weak: str = ""                                      # set when the take is usable but unclear: the Reel is held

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


STOP = {"and", "the", "a", "an", "voice", "with", "of", "who", "he", "she", "his", "her", "in", "to", "that", "is"}


def classic_voices() -> List[dict]:
    """The voices the writer chooses from: id, gender, pitch, accent and Google's description."""
    return [{"id": v["id"], "gender": v["g"], "pitch": v["p"], "accent": v["accent"], "sounds": v["d"]}
            for v in catalog() if v["id"] == v["name"].lower()]


def cast(brief: dict, seed: int = 0) -> dict:
    """The library voice that fits the agents' casting brief best.

    brief: {"voice_id": optional exact id, "gender": male|female|neutral, "pitch": low|medium|high,
            "accent": e.g. "British" / "American" / "any", "words": what the voice should sound like}"""
    voices = catalog()
    vid = str(brief.get("voice_id") or "").strip()
    exact = next((v for v in voices if v["id"] == vid.lower() and v["id"] == v["name"].lower()), None)   # the agent's pick
    if exact:
        return exact
    gender = str(brief.get("gender") or "male").lower()
    pitch = str(brief.get("pitch") or "").lower()
    accent = str(brief.get("accent") or "").lower()
    want = set(re.findall(r"[a-z]+", f"{brief.get('words') or ''} {brief.get('design') or ''}".lower())) - STOP
    classic = [v for v in voices if v["id"] == v["name"].lower()]   # Puck, Fenrir, Leda...: not the extended personas
    pool = [v for v in classic if v["g"] == gender] or classic or voices

    def score(v: dict) -> float:
        s = 3.0 if pitch and v["p"] == pitch else 0.0
        if accent and accent != "any":
            s += 1.5 if accent in (v["accent"] + " " + v["lang"]).lower() or (accent == "british" and v["lang"] == "en-GB") else 0
        words = set(re.findall(r"[a-z]+", (v["d"] + " " + v["persona"]).lower()))
        s += 1.0 * len(want & words)
        role = v["persona"].lower()
        if any(x in role for x in ("storyteller", "narrator", "voiceover", "podcaster", "companion")):
            s += 1.0                                # voices that act, not voices that explain
        if any(x in role for x in ("support", "tutor", "commerce", "advisor", "call center")):
            s -= 1.5
        return s

    ranked = sorted(pool, key=lambda v: (-score(v), (zlib.crc32(v["id"].encode()) ^ seed) & 0xFFFF))   # deterministic ties
    return ranked[0] if ranked else {"id": "Charon", "name": "Charon", "g": gender, "p": pitch or "low"}


NARRATION = ("the narrator telling the viewer about a letter that was never sent: natural and expressive, warm, "
             "drawing them in, never flat or read out")
READING = ("the narrator reading the letter aloud, with the writer's real feeling but not acting as them: natural and "
           "expressive, the feeling follows the words, never flat or read out")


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
        style = f"{feeling}; {NARRATION if line.get('role') == 'narrator' else READING}"
        turns.append({"type": "text", "text": (line.get("say") or line["text"]).strip() + " ",
                      "annotations": [{"type": "speech_metadata", "style": style}]})
    errors = []
    for name in dict.fromkeys([voice["id"], voice.get("name") or ""]):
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


HEARD = .75        # share of the letter's words the recogniser must hear in a take
LAST_HEARD = .6    # the last engine's take, when every other failed: used, but the Reel is held for the owner


def check_take(lines: List[dict], words: List[List[dict]], audio: np.ndarray, floor: float = HEARD) -> Optional[float]:
    """A take that skipped words, stalls or runs on is not used. Returns the share of words heard."""
    from video.align import take_quality

    text = " ".join(written(l["text"]) for l in lines)
    found, heard = take_quality(text, audio, SR)
    if found is not None and found < floor:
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
    return found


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


def quicken(audio: np.ndarray, words: List[List[dict]], pace: float) -> np.ndarray:
    """The take read `pace` times faster without changing the voice's pitch (FFmpeg atempo); word times follow."""
    import shutil

    if abs(pace - 1) < .005 or not len(audio):
        return audio
    if not shutil.which("ffmpeg"):   # the Reel machines install FFmpeg; a bare test runner may not have it
        print("[letter voice] no FFmpeg: the take keeps its own pace")
        return audio
    import subprocess
    import tempfile

    import soundfile as sf

    with tempfile.TemporaryDirectory() as d:
        src, dst = Path(d) / "in.wav", Path(d) / "out.wav"
        sf.write(str(src), audio.astype(np.float32), SR)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-af", f"atempo={pace:.3f}",
                        "-ar", str(SR), "-ac", "1", str(dst)], check=True, capture_output=True)
        out, _ = sf.read(str(dst), dtype="float32")
    if out.ndim > 1:
        out = out.mean(axis=1)
    for line in words:
        for w in line:
            w["s"], w["e"] = round(w["s"] / pace, 3), round(w["e"] / pace, 3)
    return out.astype(np.float32)


def voice_letter(lines: List[dict], brief: dict, intro: float, work: Path, seed: int = 0,
                 delivery: str = "", opening: Optional[dict] = None, closing: Optional[dict] = None) -> VoiceTrack:
    """Voice the letter in one take: the narrator's opening, the letter's lines, the narrator's closing.
    lines: [{"text", "say" (optional, with inline tags like <sigh>), "emotion"}]. The letter's first word is placed no
    earlier than `intro` (the form's opening animation), with the opening spoken over that animation."""
    import soundfile as sf

    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    voice = cast(brief, seed)
    notes: List[str] = []
    kokoro_only = os.environ.get("LETTER_VOICE", "").lower() == "kokoro"
    # Gemini gets a second take before Kokoro: each take differs, and one bad word should not cost the real voice
    engines = ["kokoro"] if kokoro_only else ["gemini", "gemini", "kokoro"]
    head = [dict(opening, role="narrator")] if opening else []
    tail = [dict(closing, role="narrator")] if closing else []
    spoken = head + [dict(ln, role="letter") for ln in lines] + tail
    weak = ""
    for k, engine in enumerate(engines):
        try:
            audio = _gemini_take(spoken, voice, delivery) if engine == "gemini" else _kokoro_take(spoken, voice)
            from video.tts import speech_span

            s, e = speech_span(audio, SR)
            audio = audio[max(0, s - int(.05 * SR)): e + int(.25 * SR)]
            words = time_words(spoken, audio)
            audio = tighten(audio, words)
            audio = quicken(audio, words, PACE)
            secs = len(audio) / SR
            if secs > VOICE_SECONDS:   # a long letter is read faster, not cut (owner, 13 Dec)
                extra = min(MAX_PACE / PACE, secs / VOICE_SECONDS)
                audio = quicken(audio, words, extra)
                notes.append(f"read {PACE * extra:.2f}x to keep the pace ({secs:.0f} s at {PACE}x)")
            # 13 Dec: Gemini's quota was gone and Kokoro's take (68% heard) was refused, so the whole Reel failed. The
            # last engine now passes from LAST_HEARD and the Reel is held for the owner to listen, never lost.
            last = k == len(engines) - 1
            found = check_take(spoken, words, audio, LAST_HEARD if last else HEARD)
            if found is not None and found < HEARD:
                weak = f"voice: only {found:.0%} of the words were clear ({engine}, after: {' | '.join(notes)[:120]})"
            first = words[len(head)][0]["s"] if words[len(head)] else 0.0
            shift = max(.25, intro - first)   # the opening plays over the form appearing; the writing starts after
            lead = np.zeros(int(shift * SR), dtype=np.float32)
            for line in words:
                for w in line:
                    w["s"], w["e"] = round(w["s"] + shift, 3), round(w["e"] + shift, 3)
            wav = work / "voice.wav"
            sf.write(str(wav), np.concatenate([lead, audio]).astype(np.float32), SR)
            label = voice["id"] if engine == "gemini" else KOKORO.get((voice.get("g"), voice.get("p")), "am_michael")
            return VoiceTrack(wav, words[len(head):len(words) - len(tail)], engine, label, notes,
                              opening=words[0] if head else [], closing=words[-1] if tail else [], weak=weak)
        except Exception as exc:
            notes.append(f"{engine}: {type(exc).__name__}: {str(exc)[:200]}")
            print(f"[letter voice] {engine} unavailable ({notes[-1]}); next engine")
    raise RuntimeError("no voice could read the letter: " + " | ".join(notes))
