"""Narration (Gemini TTS, then Qwen3-TTS, then Pocket TTS, then Chatterbox Turbo, then Kokoro ONNX) and word-level timings for karaoke captions.

Neither voice returns word timestamps, so each sentence is synthesised separately
and its words are placed inside the measured speech span. Pauses inside a sentence
(commas, colons, dashes) are matched to detected silences when the counts agree,
which keeps captions in sync with natural pauses.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np

from . import neuron_meter

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MODEL_DIR = PROJECT_ROOT / "models"
MODEL_FILE = MODEL_DIR / "kokoro-v1.0.onnx"
VOICES_FILE = MODEL_DIR / "voices-v1.0.bin"
PRONUNCIATIONS_FILE = PROJECT_ROOT / "assets" / "pronunciations.json"
VOICES_DIR = PROJECT_ROOT / "assets" / "voices"

SAMPLE_RATE = 24000
SENTENCE_GAP = 0.18  # s of silence between sentences (a natural breath)
SCENE_GAP = 0.30     # s of silence between scenes
LEAD_IN = 0.15       # s of silence at the very start


@dataclass
class Word:
    text: str
    start: float
    end: float


@dataclass
class SceneTiming:
    index: int
    role: str
    headline: str
    start: float
    end: float
    words: List[Word] = field(default_factory=list)


@dataclass
class Narration:
    audio: np.ndarray
    sample_rate: int
    scenes: List[SceneTiming]

    @property
    def duration(self) -> float:
        return len(self.audio) / self.sample_rate

    def timeline_dict(self) -> dict:
        return {"duration": round(self.duration, 3), "scenes": [asdict(s) for s in self.scenes]}


def split_sentences(text: str) -> List[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]


def split_clauses(sentence: str) -> List[str]:
    parts = re.split(r"(?<=[,;:])\s+|\s+(?:-|–|—)\s+", sentence)
    return [p.strip() for p in parts if p and p.strip()]


def load_pronunciations(path: Path = PRONUNCIATIONS_FILE) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8")).get("respell", {})


DOUBLED = re.compile(r"\b([A-Za-z]{2,})-\1\b", re.IGNORECASE)


def split_doubled(text: str) -> str:
    """"Love-Love" -> "Love Love". Audio only; the caption keeps the hyphen.

    Every Devil Fruit in One Piece is named this way - Gum-Gum, Flame-Flame, Love-Love, Flower-Flower,
    Chop-Chop, Rumble-Rumble - and Kokoro reads the hyphenated form as one mangled word: the Hancock Reel
    on 9 Dec said "lu lu fruit" out loud. Respelling them one at a time means every new Fruit costs a Reel
    to discover, so handle the shape instead of the words.
    """
    return DOUBLED.sub(lambda m: f"{m.group(1)} {m.group(1)}", text)


def joined_form(spoken: str) -> str:
    """"Shee-kah-mah-roo" -> "Sheekahmahroo": one word per name word.

    The hyphenated syllables were made for Kokoro, whose phonemes we smooth (one_stress). Qwen, Pocket, Chatterbox and
    Edge read each hyphenated piece as its own word: the owner heard "shii kaa maa ruu, kuu chii kii" (10 Dec), and a
    recogniser heard Pocket say "Shikama Roo ... Rooki A. Kuchi Kiki". Joined, Pocket was heard as "Shikamaru ...
    Rukia Kuchiki ... Yoruichi"."""
    from video.pronounce import spoken_form

    return " ".join(w.replace("-", "") for w in spoken_form(spoken).split())


def apply_pronunciations(text: str, respell: dict, joined: bool = False) -> str:
    """Replace hard names with phonetic spellings (affects audio only, never captions). joined: no hyphens inside a
    name (every engine except Kokoro, which reads phonemes)."""
    from video.pronounce import spoken_form

    for word, spoken in respell.items():
        said = joined_form(spoken) if joined else spoken_form(spoken)
        text = re.sub(rf"\b{re.escape(word)}\b", lambda _m, said=said: said, text, flags=re.IGNORECASE)
    return split_doubled(text)  # after the dictionary, so an explicit respelling still wins


LONG_VOWEL = re.compile(r"(?<=[iuɑɔoea])ː")


def one_stress(phonemes: str) -> str:
    """"ɹˈuːkˈiːˈɑː" -> "ɹˈukiɑ": a respelled name said as ONE word.

    Kokoro reads each piece of a respelling ("Roo-kee-ah") as its own stressed word with long vowels, so names came
    out slow and robotic next to the 1.1x narration around them: the Rukia Reel on 10 Dec. Keep the first stress of
    each word, drop the rest, and shorten the long vowels: plain short vowels are how Japanese names are said anyway.
    """
    out = []
    for word in phonemes.split(" "):
        i = word.find("ˈ")
        head, tail = (word[: i + 1], word[i + 1:]) if i >= 0 else ("", word)
        out.append(head + LONG_VOWEL.sub("", tail.replace("ˈ", "").replace("ˌ", "")))
    return " ".join(out)


def kokoro_phonemes(text: str, respell: dict, phonemize) -> str:
    """The sentence as Kokoro phonemes, with every respelled name smoothed into one natural word (see one_stress)."""
    from video.pronounce import spoken_form

    phonemes = phonemize(apply_pronunciations(text, respell))
    for word, spoken in respell.items():
        said = spoken_form(spoken)
        if "-" not in said or not re.search(rf"\b{re.escape(word)}\b", text, re.IGNORECASE):
            continue
        piece = phonemize(split_doubled(said)).strip(" .")
        if piece and piece in phonemes:
            phonemes = phonemes.replace(piece, one_stress(piece))
    return phonemes


def speech_span(audio: np.ndarray, sr: int, threshold_ratio: float = 0.04) -> Tuple[int, int]:
    """First and last sample above an amplitude threshold (trims leading/trailing silence)."""
    if len(audio) == 0:
        return 0, 0
    env = np.abs(audio)
    threshold = max(env.max() * threshold_ratio, 1e-4)
    loud = np.nonzero(env > threshold)[0]
    if len(loud) == 0:
        return 0, len(audio)
    return int(loud[0]), int(loud[-1]) + 1


def find_pauses(audio: np.ndarray, sr: int, start: int, end: int, min_gap: float = 0.09) -> List[Tuple[int, int]]:
    """Silent gaps (>= min_gap s) strictly inside [start, end)."""
    frame = int(sr * 0.01)
    if end - start < frame * 4:
        return []
    seg = np.abs(audio[start:end])
    n = len(seg) // frame
    energy = seg[: n * frame].reshape(n, frame).mean(axis=1)
    quiet = energy < max(energy.max() * 0.03, 1e-4)
    gaps, run_start = [], None
    for i, q in enumerate(quiet):
        if q and run_start is None:
            run_start = i
        elif not q and run_start is not None:
            if (i - run_start) * 0.01 >= min_gap and run_start > 0:
                gaps.append((start + run_start * frame, start + i * frame))
            run_start = None
    return gaps


def distribute_words(words: List[str], t0: float, t1: float) -> List[Word]:
    """Spread words over [t0, t1] proportionally to their length."""
    if not words:
        return []
    weights = [len(re.sub(r"\W", "", w)) + 2 for w in words]
    total = float(sum(weights))
    out, cursor = [], t0
    for word, weight in zip(words, weights):
        span = (t1 - t0) * weight / total
        out.append(Word(word, round(cursor, 3), round(cursor + span, 3)))
        cursor += span
    return out


def time_sentence(sentence: str, audio: np.ndarray, sr: int, offset: float) -> List[Word]:
    words = sentence.split()
    try:  # real timings: a speech recogniser listens to the voice (falls back to estimates below)
        from .align import align_words

        times = align_words(words, audio, sr)
    except Exception:
        times = None
    if times:
        return [Word(w, round(offset + t0, 3), round(offset + t1, 3)) for w, (t0, t1) in zip(words, times)]
    s, e = speech_span(audio, sr)
    clauses = split_clauses(sentence)
    if len(clauses) > 1:
        pauses = find_pauses(audio, sr, s, e)
        if len(pauses) == len(clauses) - 1:
            words: List[Word] = []
            bounds = [s] + [p for gap in pauses for p in gap] + [e]
            for i, clause in enumerate(clauses):
                c0, c1 = bounds[2 * i], bounds[2 * i + 1]
                words += distribute_words(clause.split(), offset + c0 / sr, offset + c1 / sr)
            return words
    return distribute_words(sentence.split(), offset + s / sr, offset + e / sr)


def time_passage(text: str, audio: np.ndarray, sr: int, offset: float) -> List[Word]:
    """Word timings for one or more sentences said in one take: the recogniser first, then the pauses at sentence and
    clause ends, then an even spread (the same fallbacks as time_sentence)."""
    sentences = split_sentences(text)
    if len(sentences) <= 1:
        return time_sentence(text, audio, sr, offset)
    words = text.split()
    try:
        from .align import align_words

        times = align_words(words, audio, sr)
    except Exception:
        times = None
    if times:
        return [Word(w, round(offset + t0, 3), round(offset + t1, 3)) for w, (t0, t1) in zip(words, times)]
    s, e = speech_span(audio, sr)
    parts = [c for sent in sentences for c in split_clauses(sent)]
    pauses = find_pauses(audio, sr, s, e)
    if len(pauses) == len(parts) - 1:
        out: List[Word] = []
        bounds = [s] + [p for gap in pauses for p in gap] + [e]
        for i, part in enumerate(parts):
            out += distribute_words(part.split(), offset + bounds[2 * i] / sr, offset + bounds[2 * i + 1] / sr)
        return out
    return distribute_words(words, offset + s / sr, offset + e / sr)


# Narrator voices, in order (owner, 10 Dec, second change): Qwen3-TTS "Ryan" (Alibaba Qwen, Apache-2.0), then Kyutai
# Pocket TTS "stuart_bell" (code MIT, model CC-BY-4.0: the YouTube description credits it), then Chatterbox Turbo
# (Resemble AI, MIT), then Kokoro (local, always there). Qwen, Pocket and Chatterbox run on the runner in their own
# venvs as subprocess workers. One Reel is always voiced by ONE engine: any failure or overrun re-voices the whole Reel
# with the next one. The female voice (the agents' voice_gender test) has no Qwen speaker, so it starts at Pocket "eve".
# Edge TTS is out of the default chain since 10 Dec: its unofficial endpoint closed on every GitHub runner (WebSocket
# 1006) and only cost ~30 s a Reel. It still works where it is reachable: voice_provider "edge" puts it first again.
# Aura-2 (Deepgram on Cloudflare Workers AI) stays off by default (it spends Neurons that drawing needs); voice_provider
# "aura" (channel.json) or VOICE_PROVIDER=aura turns it back on.
# Gemini TTS leads since 10 Dec (owner: "use gemini ... if one [key] goes down use another"): it acts the script, a
# delivery note per scene, and is free on our keys. The local engines stay behind it, unchanged.
VOICE_PROVIDERS = ("gemini", "qwen", "pocket", "chatterbox", "kokoro", "edge", "aura")
DEFAULT_VOICE_PROVIDER = "gemini"
# Which engines a provider choice starts from; each falls through to the ones after it, Kokoro last.
LOCAL_CHAIN = ("qwen", "pocket", "chatterbox")
PROVIDER_CHAIN = {"gemini": ("gemini",) + LOCAL_CHAIN, "qwen": LOCAL_CHAIN, "pocket": ("pocket", "chatterbox"),
                  "chatterbox": ("chatterbox",), "kokoro": (), "edge": ("edge",) + LOCAL_CHAIN,
                  "aura": ("aura",) + LOCAL_CHAIN}
NARRATE_ORDER = ("aura", "edge", "gemini", "qwen", "pocket", "chatterbox")  # the order Narrator tries its engines
GEMINI_TTS_MODEL = "gemini-3.8-flash-tts"
GEMINI_TTS_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
# Gemini's prebuilt voices the agents may pick (style voice_name), by gender. The first of each is the default.
GEMINI_VOICES = {"male": ["Fenrir", "Charon", "Puck", "Orus", "Enceladus", "Algenib"],
                 "female": ["Kore", "Aoede", "Leda", "Zephyr", "Callirrhoe", "Despina"]}
GEMINI_DEFAULT_DELIVERY = ("a gripping anime storyteller telling a friend a story: natural and expressive, the "
                           "feeling follows the words, never flat or read out")
GEMINI_TIMEOUT = 150.0  # s for the whole Reel in one request (a 40 s Reel came back in ~11-25 s)
GEMINI_RETRY_WAIT = 25.0  # s: every key was rate-limited (free tier is a few requests a minute): one more round
EDGE_VOICES = {"male": "en-US-AndrewMultilingualNeural", "female": "en-US-AvaMultilingualNeural"}
EDGE_TIMEOUT = 60.0  # s per scene; slower means the service is struggling: the Reel moves on
AURA_MODEL = "@cf/deepgram/aura-2-en"
AURA_MALE = ["apollo", "arcas", "orion", "odysseus", "atlas", "zeus"]
AURA_FEMALE = ["thalia", "luna", "andromeda", "helena", "asteria", "aurora"]
AURA_VOICES = AURA_MALE + AURA_FEMALE
KOKORO_VOICES = ["af_heart", "af_bella", "am_fenrir", "am_michael", "am_puck", "bm_george"]
# Chatterbox speaks in the voice of a short reference clip. Ours are Kokoro's own channel voices (Apache-2.0), so the
# voice_gender test still compares the same two people.
CHATTERBOX_REFERENCES = {"male": VOICES_DIR / "am_fenrir.flac", "female": VOICES_DIR / "af_heart.flac"}
CHATTERBOX_BUDGET = 480.0  # s for a whole Reel's narration, model load included; slower than this -> next voice
CHATTERBOX_WORKER = Path(__file__).resolve().parent / "chatterbox_worker.py"
CHATTERBOX_VENV_PYTHON = PROJECT_ROOT / ".venv-chatterbox" / "bin" / "python"
# Qwen3-TTS 0.6B CustomVoice and Pocket TTS share one venv (.venv-voices, requirements-voices.txt) and one worker.
VOICE_WORKER = Path(__file__).resolve().parent / "voice_worker.py"
VOICES_VENV_PYTHON = PROJECT_ROOT / ".venv-voices" / "bin" / "python"
QWEN_SPEAKERS = {"male": "Ryan"}  # Qwen's English speakers are Ryan and Aiden, both male: female starts at Pocket
QWEN_BUDGET = 720.0   # s for a whole Reel, model load included: CPU Qwen is ~5-7x slower than real time
POCKET_VOICES = {"male": "stuart_bell", "female": "eve"}
POCKET_BUDGET = 300.0  # s; Pocket runs faster than real time on a CPU, so this only catches a hung worker
# Engines whose licence asks for credit. Shown in the YouTube description only (never on the video or the IG caption).
VOICE_CREDITS = {"pocket": "Voice: Kyutai Pocket TTS (CC BY 4.0)"}
# Pocket's stuart_bell speaks far quieter than Qwen's Ryan (raw peak ~0.12 vs ~0.7). After the usual peak levelling
# the voiced RMS is raised to at least this (Ryan sits ~0.12 there, Stuart ~0.15), with a soft limiter so nothing
# clips (owner: "a little louder").
LOUDNESS_TARGET_RMS = {"pocket": 0.17}
MAX_LOUDNESS_GAIN = 2.0  # +6 dB at most
NARRATION_BUDGET = 1260.0  # s for all the worker engines together (Qwen + Pocket + Chatterbox): keeps the job in time


def voice_credit(engine: str) -> str:
    """The licence credit for the engine that voiced a Reel ('' when none is needed)."""
    return VOICE_CREDITS.get(engine or "", "")


def soft_limit(audio: np.ndarray, knee: float = 0.75, ceiling: float = 0.95) -> np.ndarray:
    """Leave everything under the knee alone; squeeze louder samples smoothly under the ceiling (never clips)."""
    a = np.asarray(audio, dtype=np.float32)
    mag = np.abs(a)
    over = mag > knee
    if not over.any():
        return a
    out = a.copy()
    room = ceiling - knee
    out[over] = np.sign(a[over]) * (knee + room * np.tanh((mag[over] - knee) / room))
    return out


def voiced_rms(audio: np.ndarray, floor: float = 0.02) -> float:
    """RMS over the samples that carry speech (silences between scenes would drag a plain RMS down)."""
    a = np.asarray(audio, dtype=np.float32)
    v = a[np.abs(a) > floor * (float(np.abs(a).max()) or 1.0)]
    return float(np.sqrt(np.mean(v ** 2))) if len(v) else 0.0


def level_narration(audio: np.ndarray, engine: str = "") -> np.ndarray:
    """Peak to 0.9 as always; an engine listed in LOUDNESS_TARGET_RMS is then raised to that loudness, softly limited."""
    peak = float(np.abs(audio).max()) or 1.0
    out = (np.asarray(audio, dtype=np.float32) * (0.9 / peak)).astype(np.float32)
    target = LOUDNESS_TARGET_RMS.get(engine or "")
    if target:
        rms = voiced_rms(out)
        if 0 < rms < target:
            out = soft_limit(out * min(MAX_LOUDNESS_GAIN, target / rms))
    return out


def pick_voice(pool: List[str], seed: str) -> str:
    """Random-per-Reel but stable for a given Reel id (re-renders keep their voice)."""
    import hashlib

    return pool[int(hashlib.sha1(seed.encode()).hexdigest(), 16) % len(pool)]


def voice_provider(channel: Optional[dict] = None) -> str:
    """Which voice leads: VOICE_PROVIDER (env) beats channel.json voice_provider; unknown values mean the default."""
    import os

    choice = (os.environ.get("VOICE_PROVIDER") or (channel or {}).get("voice_provider") or "").strip().lower()
    return choice if choice in VOICE_PROVIDERS else DEFAULT_VOICE_PROVIDER


def voice_gender(voice: str) -> str:
    """Kokoro names carry the gender in the second letter (af_heart, am_fenrir, bf_emma); Aura names are listed."""
    v = (voice or "").lower()
    if v in AURA_FEMALE or (len(v) > 2 and v[2] == "_" and v[1] == "f"):
        return "female"
    return "male"


def aura_voice_for(voice: str) -> str:
    """An Aura speaker for a Kokoro voice name: same gender, stable for the same name."""
    if voice in AURA_VOICES:
        return voice
    return pick_voice(AURA_FEMALE if voice_gender(voice) == "female" else AURA_MALE, voice or "voice")


class AuraVoice:
    """Deepgram Aura-2 via Cloudflare Workers AI REST (free daily allocation)."""

    def __init__(self, account_id: str, token: str, opener=None):
        import urllib.request

        self._url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{AURA_MODEL}"
        self._token = token
        self._opener = opener or urllib.request.urlopen

    @classmethod
    def from_env(cls) -> Optional["AuraVoice"]:
        import os

        a, t = os.environ.get("CF_ACCOUNT_ID"), os.environ.get("CF_API_TOKEN")
        return cls(a, t) if a and t else None

    def synthesize(self, text: str, voice: str) -> np.ndarray:
        import io
        import json as _json
        import urllib.request

        import soundfile as sf

        body = {"text": text, "speaker": voice, "encoding": "linear16", "container": "wav", "sample_rate": SAMPLE_RATE}
        req = urllib.request.Request(self._url, data=_json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": f"Bearer {self._token}", "Content-Type": "application/json",
                                              "User-Agent": "anime-facts-automation/0.1"})
        with self._opener(req, timeout=90) as resp:
            raw = resp.read()
        # Aura is billed per character and is the single dearest thing in a Reel: a 30-second
        # narration costs roughly 2,200 Neurons, more than every drawn frame put together.
        # Kokoro renders the same words on the runner for nothing, so this has to be visible
        # to the agents as a trade rather than disappear into the day's budget.
        neuron_meter.charge_speech(AURA_MODEL, text)
        audio, sr = sf.read(io.BytesIO(raw), dtype="float32")
        if audio.ndim > 1:
            audio = audio.mean(axis=1)
        if sr != SAMPLE_RATE:  # simple linear resample (Aura honours sample_rate, this is a guard)
            idx = np.linspace(0, len(audio) - 1, int(len(audio) * SAMPLE_RATE / sr))
            audio = np.interp(idx, np.arange(len(audio)), audio).astype(np.float32)
        return audio


def gemini_keys() -> List[str]:
    """GEMINI_API_KEY, then GEMINI_API_KEY_2, _3... Google limits per project, so each must be another project/account."""
    import os

    keys = [os.environ.get("GEMINI_API_KEY", "")] + [os.environ.get(f"GEMINI_API_KEY_{n}", "") for n in range(2, 6)]
    seen: List[str] = []
    for k in keys:
        if k.strip() and k.strip() not in seen:
            seen.append(k.strip())
    return seen


def split_at_scenes(passages: List[str], audio: np.ndarray, sr: int, align=None) -> List[np.ndarray]:
    """Cut one take of the whole Reel back into one piece per scene.

    The recogniser places every word; each cut sits halfway between a scene's last word and the next scene's first.
    Without it, the longest silences are taken as the scene breaks (Gemini leaves ~0.8-1 s between turns)."""
    if len(passages) == 1:
        return [audio]
    counts = [len(p.split()) for p in passages]
    cuts: List[int] = []
    try:
        if align is None:
            from .align import align_words as align
        times = align(" ".join(passages).split(), audio, sr)
    except Exception:
        times = None
    if times:
        i = 0
        for n in counts[:-1]:
            i += n
            cuts.append(int((times[i - 1][1] + times[i][0]) / 2 * sr))
    else:
        s, e = speech_span(audio, sr)
        gaps = sorted(find_pauses(audio, sr, s, e, min_gap=0.25), key=lambda g: g[0] - g[1])[: len(passages) - 1]
        if len(gaps) < len(passages) - 1:
            raise RuntimeError(f"could not find the {len(passages) - 1} scene breaks in the take")
        cuts = [(a + b) // 2 for a, b in sorted(gaps)]
    edges = [0] + cuts + [len(audio)]
    pieces = [audio[a:b] for a, b in zip(edges, edges[1:])]
    if any(len(p) < int(0.3 * sr) for p in pieces) or edges != sorted(edges):
        raise RuntimeError("the scene breaks in the take do not line up with the script")
    return pieces


class GeminiVoice:
    """Gemini TTS: the whole Reel in ONE request, each scene a turn with its own delivery note in plain words.

    One request per Reel keeps us far inside the free tier's daily requests. Keys are tried in order (a rate-limited
    or refused key moves to the next); when every key fails the Reel moves to the next voice. Free-tier content may be
    used by Google to improve its products (the owner knows: our scripts are public anyway)."""

    def __init__(self, keys: List[str], opener=None, sleep=None, timeout: float = GEMINI_TIMEOUT,
                 voice_name: str = "", delivery: str = "", align=None):
        import time
        import urllib.request

        self.keys = list(keys)
        self._opener = opener or urllib.request.urlopen
        self._sleep = sleep or time.sleep
        self.timeout = timeout
        self.voice_name = voice_name
        self.delivery = " ".join((delivery or "").split())[:300]
        self._align = align
        self._pieces: dict = {}
        self.key_used = 0

    @classmethod
    def from_env(cls, voice_name: str = "", delivery: str = "") -> Optional["GeminiVoice"]:
        keys = gemini_keys()
        return cls(keys, voice_name=voice_name, delivery=delivery) if keys else None

    def speakers(self) -> dict:
        return GEMINI_VOICES

    def voice_label(self, voice: str) -> str:
        pool = GEMINI_VOICES[voice_gender(voice)]
        return self.voice_name if self.voice_name in pool else pool[0]

    def body(self, passages: List[str], deliveries: List[str], voice: str) -> dict:
        turns = [{"type": "text", "text": text + " ",
                  "annotations": [{"type": "speech_metadata", "style": note or self.delivery or GEMINI_DEFAULT_DELIVERY}]}
                 for text, note in zip(passages, deliveries)]
        return {"model": GEMINI_TTS_MODEL, "input": turns, "response_format": {"type": "audio"},
                "generation_config": {"speech_config": [{"voice": self.voice_label(voice)}]}}

    def _request(self, key: str, body: dict) -> np.ndarray:
        import base64
        import io
        import json as _json
        import urllib.request

        import soundfile as sf

        req = urllib.request.Request(GEMINI_TTS_URL, data=_json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "x-goog-api-key": key})
        with self._opener(req, timeout=self.timeout) as resp:
            reply = _json.loads(resp.read())
        data = next((c["data"] for step in reply.get("steps", []) for c in step.get("content", []) if c.get("data")), "")
        if not data:
            raise RuntimeError("Gemini returned no audio")
        audio, sr = sf.read(io.BytesIO(base64.b64decode(data)), dtype="float32")
        if audio.ndim > 1:
            audio = audio.mean(axis=1)
        if sr != SAMPLE_RATE:
            idx = np.linspace(0, len(audio) - 1, int(len(audio) * SAMPLE_RATE / sr))
            audio = np.interp(idx, np.arange(len(audio)), audio).astype(np.float32)
        return audio

    def prepare(self, scenes: List[dict], voice: str) -> None:
        """Voice the whole Reel now; synthesize() then hands back each scene's piece."""
        import urllib.error

        passages = [" ".join(split_sentences(str(sc.get("narration") or ""))) for sc in scenes]
        spoken = [(p, " ".join(str(sc.get("delivery") or "").split())[:300]) for p, sc in zip(passages, scenes) if p]
        if not spoken:
            raise RuntimeError("nothing to say")
        body = self.body([p for p, _ in spoken], [d for _, d in spoken], voice)
        errors: List[str] = []
        for attempt in range(2):
            limited = False
            for n, key in enumerate(self.keys, start=1):
                try:
                    audio = self._request(key, body)
                    pieces = split_at_scenes([p for p, _ in spoken], audio, SAMPLE_RATE, align=self._align)
                    self._pieces = {p: a for (p, _), a in zip(spoken, pieces)}
                    self.key_used = n
                    return
                except urllib.error.HTTPError as exc:
                    limited = limited or exc.code == 429
                    errors.append(f"key {n}: HTTP {exc.code}")
                except Exception as exc:  # a timeout, no audio, breaks not found: the next key gets a go
                    errors.append(f"key {n}: {type(exc).__name__}: {str(exc)[:80]}")
            if not limited or attempt:
                break
            self._sleep(GEMINI_RETRY_WAIT)
        raise RuntimeError("Gemini could not voice the Reel (" + "; ".join(errors)[:300] + ")")

    def synthesize(self, text: str, voice: str) -> np.ndarray:
        if text not in self._pieces:
            raise RuntimeError("Gemini has no take for this passage")
        return self._pieces[text]

    def summary(self) -> str:
        return f"{GEMINI_TTS_MODEL}, key {self.key_used} of {len(self.keys)}"

    def close(self) -> None:
        self._pieces = {}


class GarbledTake(RuntimeError):
    """The recogniser heard something other than the script: repeated or invented words, or most words missing."""


TAKE_MIN_FOUND = 0.75      # share of the script's ordinary (lower-case) words the recogniser must hear
TAKE_MAX_LENGTH = 1.35     # words heard / words written; good takes sit at 1.0-1.2 (names split into pieces)


def check_take(engine: str, scenes: List[dict], narration: "Narration", quality=None) -> None:
    """Listen to a finished take and refuse a garbled one, so narrate() moves the Reel to the next voice.

    10 Dec, Qwen "Ryan" on name-heavy lines: "Tch, tch, tch, tch, tch, Meru forfeited the tamari", a sentence said twice
    ("... never rushed. Yobi wa uchiki never rushed"), "Then she go Maru for fat it". Heard/written was 1.45-2.1 for
    those and 1.0-1.2 for every good take. Names are left out of the found-share: the recogniser mishears them even when
    they are said right. Skipped when the recogniser is unavailable (no worse than before)."""
    text = " ".join(str(sc.get("narration") or "") for sc in scenes)
    try:
        from .align import take_quality

        found, length = (quality or take_quality)(text, narration.audio, narration.sample_rate)
    except Exception as exc:
        print(f"[tts] take not checked ({type(exc).__name__})")
        return
    if found is None:
        return
    print(f"[tts] {engine} take: {found:.0%} of the words heard, {length:.2f}x as many words as written")
    if found < TAKE_MIN_FOUND or length > TAKE_MAX_LENGTH:
        raise GarbledTake(f"the recogniser heard {found:.0%} of the words and {length:.2f}x as many words as written "
                          f"(repeated, invented or missing words)")


class VoiceTooSlow(RuntimeError):
    """A worker engine would blow the Reel's narration time budget: the whole Reel moves to the next voice."""


class WorkerVoice:
    """A narration engine in its own venv, one worker process per Reel, JSON lines over stdin/stdout.

    The worker loads the model once and voices every scene; each request waits only as long as the Reel's narration
    budget has left, so a slow runner falls back to the next voice instead of stalling the render.
    Subclasses set name, worker, args and job().
    """

    name = "worker"
    label = "Worker"
    worker_path = CHATTERBOX_WORKER
    hf_home_env = ""  # env var naming this engine's own Hugging Face cache (CI caches it); unset = the default cache

    def __init__(self, python: str, worker: Optional[Path] = None, budget: float = CHATTERBOX_BUDGET,
                 popen=None, clock=None):
        import subprocess
        import time

        self.python, self.worker, self.budget = str(python), Path(worker or self.worker_path), float(budget)
        self._popen = popen or subprocess.Popen
        self._clock = clock or time.monotonic
        self._proc = None
        self._lines = None
        self._spent = 0.0      # s spent waiting on the worker (load + synthesis), what the budget counts
        self._call_t0 = None   # start of the wait in progress
        self._tmp = None
        self._count = 0
        self.synth_seconds = 0.0
        self.audio_seconds = 0.0
        self.load_seconds = 0.0

    def args(self) -> List[str]:
        return []

    def speakers(self) -> dict:
        """gender -> what this engine speaks for it; a gender missing here skips the engine."""
        return {"male": "male", "female": "female"}

    def job(self, text: str, voice: str) -> dict:
        raise NotImplementedError

    def _env(self) -> dict:
        import os

        import multiprocessing

        threads = str(multiprocessing.cpu_count())
        env = dict(os.environ, TQDM_DISABLE="1", OMP_NUM_THREADS=threads, MKL_NUM_THREADS=threads,
                   TOKENIZERS_PARALLELISM="false", HF_HUB_DISABLE_TELEMETRY="1")
        if self.hf_home_env and os.environ.get(self.hf_home_env):
            env["HF_HOME"] = os.environ[self.hf_home_env]
        return env

    def elapsed(self) -> float:
        """Seconds of the Reel's narration budget used so far (the render's own work in between does not count)."""
        return self._spent + (0.0 if self._call_t0 is None else self._clock() - self._call_t0)

    def _begin(self) -> None:
        self._call_t0 = self._clock()

    def _end(self) -> None:
        if self._call_t0 is not None:
            self._spent += self._clock() - self._call_t0
            self._call_t0 = None

    def _remaining(self) -> float:
        left = self.budget - self.elapsed()
        if left <= 0:
            raise VoiceTooSlow(f"{self.label} over its {self.budget:.0f}s budget")
        return left

    def _read(self) -> dict:
        import queue

        try:
            line = self._lines.get(timeout=self._remaining())
        except queue.Empty:
            raise VoiceTooSlow(f"{self.label} over its {self.budget:.0f}s budget") from None
        if line is None:
            raise RuntimeError(f"{self.label} worker exited")
        return json.loads(line)

    def start(self) -> None:
        if self._proc is not None:
            return
        import queue
        import subprocess
        import tempfile
        import threading

        self._begin()
        self._tmp = tempfile.mkdtemp(prefix=f"{self.name}-")
        # -I: the worker must not import our modules (video/ holds names like style.py, media.py)
        self._proc = self._popen([self.python, "-I", str(self.worker)] + self.args(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 text=True, bufsize=1, cwd=str(PROJECT_ROOT), env=self._env())
        self._lines = queue.Queue()

        def pump(stream, sink):
            for raw in stream:
                sink.put(raw)
            sink.put(None)

        threading.Thread(target=pump, args=(self._proc.stdout, self._lines), daemon=True).start()
        while True:  # skip any stray output until the worker says it is ready
            msg = self._read()
            if msg.get("ready"):
                self.load_seconds = float(msg.get("load_seconds") or 0.0)
                print(f"[tts] {self.label} ready in {self.load_seconds:.1f}s ({msg.get('threads')} threads)")
                self._end()
                return

    def synthesize(self, text: str, voice: str) -> np.ndarray:
        self.start()
        self._begin()
        try:
            return self._synthesize(text, voice)
        finally:
            self._end()

    def _synthesize(self, text: str, voice: str) -> np.ndarray:
        import hashlib

        import soundfile as sf

        self._count += 1
        out = str(Path(self._tmp) / f"{self._count:03d}.wav")
        seed = int(hashlib.sha1(text.encode()).hexdigest()[:8], 16)
        self._proc.stdin.write(json.dumps(dict(self.job(text, voice), text=text, out=out, seed=seed)) + "\n")
        self._proc.stdin.flush()
        msg = self._read()
        if not msg.get("ok"):
            raise RuntimeError(f"{self.label} failed: {msg.get('error')}")
        self.synth_seconds += float(msg.get("seconds") or 0.0)
        self.audio_seconds += float(msg.get("audio_seconds") or 0.0)
        audio, sr = sf.read(msg["out"], dtype="float32")
        if audio.ndim > 1:
            audio = audio.mean(axis=1)
        if sr != SAMPLE_RATE:  # the worker writes 24 kHz already; this is a guard
            idx = np.linspace(0, len(audio) - 1, int(len(audio) * SAMPLE_RATE / sr))
            audio = np.interp(idx, np.arange(len(audio)), audio).astype(np.float32)
        seconds = len(audio) / SAMPLE_RATE
        if seconds < max(0.4, 0.12 * len(text.split())):  # a real voice needs roughly 0.12 s or more per word
            raise RuntimeError(f"{self.label} audio too short ({seconds:.1f}s for {len(text.split())} words)")
        return audio

    def close(self) -> None:
        import shutil

        if self._proc is not None:
            try:
                self._proc.stdin.close()
            except Exception:
                pass
            try:
                self._proc.wait(timeout=5)
            except Exception:
                self._proc.kill()
        self._proc = None
        if self._tmp:
            shutil.rmtree(self._tmp, ignore_errors=True)
            self._tmp = None

    def summary(self) -> str:
        rate = self.synth_seconds / self.audio_seconds if self.audio_seconds else 0.0
        return (f"{self.audio_seconds:.1f}s audio in {self.synth_seconds:.1f}s ({rate:.2f}s per audio second), "
                f"load {self.load_seconds:.1f}s, total {self.elapsed():.1f}s")

    @classmethod
    def _python_from_env(cls, env_var: str, default: Path) -> Optional[str]:
        import os

        python = os.environ.get(env_var) or str(default)
        if not Path(python).exists():
            print(f"[tts] {cls.label} venv not found ({python}); next voice")
            return None
        return python

    @staticmethod
    def _budget_from_env(env_var: str, default: float) -> float:
        import os

        try:
            return float(os.environ.get(env_var) or default)
        except ValueError:
            return default


class ChatterboxVoice(WorkerVoice):
    """Chatterbox Turbo in a separate venv (its pins clash with ours), one worker per Reel (chatterbox_worker.py)."""

    name, label, worker_path, hf_home_env = "chatterbox", "Chatterbox", CHATTERBOX_WORKER, "CHATTERBOX_HF_HOME"

    @classmethod
    def from_env(cls) -> Optional["ChatterboxVoice"]:
        """CHATTERBOX_PYTHON names the venv's interpreter; otherwise .venv-chatterbox in the repo. None when absent."""
        python = cls._python_from_env("CHATTERBOX_PYTHON", CHATTERBOX_VENV_PYTHON)
        return cls(python, budget=cls._budget_from_env("CHATTERBOX_BUDGET_SECONDS", CHATTERBOX_BUDGET)) if python else None

    def job(self, text: str, voice: str) -> dict:
        return {"ref": str(CHATTERBOX_REFERENCES[voice_gender(voice)])}

    def voice_label(self, voice: str) -> str:
        return f"{voice_gender(voice)}:{CHATTERBOX_REFERENCES[voice_gender(voice)].stem}"


class QwenVoice(WorkerVoice):
    """Qwen3-TTS 0.6B CustomVoice, speaker Ryan (the owner's pick, 10 Dec), in .venv-voices (voice_worker.py).

    instruct is an optional delivery note in plain words (style voice_instruct); off by default: the plain Ryan voice
    is the one the owner liked.
    """

    name, label, worker_path, hf_home_env = "qwen", "Qwen3-TTS", VOICE_WORKER, "QWEN_HF_HOME"

    def __init__(self, python: str, worker: Optional[Path] = None, budget: float = QWEN_BUDGET, popen=None, clock=None,
                 instruct: str = ""):
        super().__init__(python, worker, budget, popen, clock)
        self.instruct = (instruct or "").strip()

    @classmethod
    def from_env(cls, instruct: str = "") -> Optional["QwenVoice"]:
        """VOICES_PYTHON names the venv's interpreter (else .venv-voices); QWEN_TTS_BUDGET_S the Reel's budget."""
        python = cls._python_from_env("VOICES_PYTHON", VOICES_VENV_PYTHON)
        return cls(python, budget=cls._budget_from_env("QWEN_TTS_BUDGET_S", QWEN_BUDGET), instruct=instruct) if python else None

    def args(self) -> List[str]:
        return ["--engine", "qwen"]

    def speakers(self) -> dict:
        return dict(QWEN_SPEAKERS)

    def job(self, text: str, voice: str) -> dict:
        return {"speaker": QWEN_SPEAKERS[voice_gender(voice)], "instruct": self.instruct}

    def voice_label(self, voice: str) -> str:
        return QWEN_SPEAKERS[voice_gender(voice)] + (" (instruct)" if self.instruct else "")


class PocketVoice(WorkerVoice):
    """Kyutai Pocket TTS (model CC-BY-4.0, credited on YouTube), stuart_bell / eve, in .venv-voices (voice_worker.py)."""

    name, label, worker_path, hf_home_env = "pocket", "Pocket TTS", VOICE_WORKER, "POCKET_HF_HOME"

    def __init__(self, python: str, worker: Optional[Path] = None, budget: float = POCKET_BUDGET, popen=None, clock=None):
        super().__init__(python, worker, budget, popen, clock)

    @classmethod
    def from_env(cls) -> Optional["PocketVoice"]:
        python = cls._python_from_env("VOICES_PYTHON", VOICES_VENV_PYTHON)
        return cls(python, budget=cls._budget_from_env("POCKET_TTS_BUDGET_S", POCKET_BUDGET)) if python else None

    def args(self) -> List[str]:
        return ["--engine", "pocket"]

    def speakers(self) -> dict:
        return dict(POCKET_VOICES)

    def job(self, text: str, voice: str) -> dict:
        return {"speaker": POCKET_VOICES[voice_gender(voice)]}

    def voice_label(self, voice: str) -> str:
        return POCKET_VOICES[voice_gender(voice)]


class EdgeVoice:
    """Microsoft Edge neural voices via edge-tts (rany2/edge-tts, LGPL-3.0 + MIT). Free, no key, unofficial endpoint.

    The service only takes plain text plus rate/pitch, so names go in through the text respelling. It returns MP3,
    which ffmpeg decodes to the pipeline's 24 kHz mono. Errors, empty or suspiciously short audio and slow answers all
    raise, and Narrator then re-voices the whole Reel with the next engine.
    """

    def __init__(self, timeout: float = EDGE_TIMEOUT, communicate=None, decode=None):
        self.timeout = float(timeout)
        self._communicate = communicate
        self._decode = decode or decode_audio
        self.calls = 0
        self.audio_seconds = 0.0
        self.synth_seconds = 0.0

    @classmethod
    def from_env(cls) -> Optional["EdgeVoice"]:
        try:
            import edge_tts  # noqa: F401
        except Exception as exc:
            print(f"[tts] edge-tts not installed ({type(exc).__name__}); next voice")
            return None
        return cls()

    @staticmethod
    def rate_for(speed: float) -> str:
        """The style's voice_speed was tuned on Kokoro, where 1.1 is the house pace: 1.1 = Edge's own natural pace."""
        pct = int(round((float(speed or 1.1) / 1.1 - 1.0) * 100))
        return f"{max(-50, min(50, pct)):+d}%"

    def synthesize(self, text: str, voice: str, speed: float = 1.1) -> np.ndarray:
        import asyncio
        import tempfile
        import time

        communicate = self._communicate
        if communicate is None:
            import edge_tts

            communicate = edge_tts.Communicate
        name = EDGE_VOICES[voice_gender(voice)]
        t0 = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="edge-") as tmp:
            path = Path(tmp) / "voice.mp3"

            async def run():
                await asyncio.wait_for(communicate(text, name, rate=self.rate_for(speed)).save(str(path)), self.timeout)

            asyncio.run(run())
            if not path.exists() or path.stat().st_size < 1000:
                raise RuntimeError("Edge returned no audio")
            audio = self._decode(path)
        seconds = len(audio) / SAMPLE_RATE
        if seconds < max(0.4, 0.12 * len(text.split())):  # a real voice needs roughly 0.12 s or more per word
            raise RuntimeError(f"Edge audio too short ({seconds:.1f}s for {len(text.split())} words)")
        self.calls += 1
        self.audio_seconds += seconds
        self.synth_seconds += time.monotonic() - t0
        return audio

    def summary(self) -> str:
        return f"{self.audio_seconds:.1f}s audio in {self.synth_seconds:.1f}s over {self.calls} calls"


def decode_audio(path: Path) -> np.ndarray:
    """Any audio file -> mono float32 at SAMPLE_RATE (ffmpeg, already required by the render)."""
    import subprocess

    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "1", "-ar", str(SAMPLE_RATE), "-"],
                         check=True, capture_output=True, timeout=120).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


class Narrator:
    def __init__(self, model_file: Path = MODEL_FILE, voices_file: Path = VOICES_FILE, aura: Optional[AuraVoice] = None,
                 chatterbox: Optional[ChatterboxVoice] = None, edge: Optional[EdgeVoice] = None,
                 qwen: Optional[QwenVoice] = None, pocket: Optional[PocketVoice] = None,
                 gemini: Optional[GeminiVoice] = None, narration_budget: float = NARRATION_BUDGET, clock=None):
        import time

        self._model_file, self._voices_file = model_file, voices_file
        self._kokoro = None
        self.aura = aura
        self.edge = edge
        self.gemini = gemini
        self.qwen = qwen
        self.pocket = pocket
        self.chatterbox = chatterbox
        self.narration_budget = float(narration_budget)
        self._clock = clock or time.monotonic
        self.skipped: List[str] = []  # engines that failed this Reel, and why (for the log and the manifest)
        self.respell = load_pronunciations()
        self.backend = "kokoro"
        self.voice_used = None

    @property
    def credit(self) -> str:
        """Licence credit for the engine that voiced the Reel ('' for most): goes in the YouTube description only."""
        return voice_credit(self.backend)

    def _kokoro_engine(self):
        if self._kokoro is None:
            from kokoro_onnx import Kokoro  # imported lazily: heavy

            if not Path(self._model_file).exists() or not Path(self._voices_file).exists():
                raise FileNotFoundError(f"Kokoro model files missing in {MODEL_DIR}. Run: python -m video.fetch_models")
            self._kokoro = Kokoro(str(self._model_file), str(self._voices_file))
        return self._kokoro

    def voices(self) -> List[str]:
        return list(self._kokoro_engine().get_voices())

    def synthesize(self, text: str, voice: str, speed: float) -> np.ndarray:
        if self.backend == "aura":
            return self.aura.synthesize(apply_pronunciations(text, self.respell, joined=True), aura_voice_for(voice))
        if self.backend == "edge":  # plain text only (the service refuses custom SSML)
            return self.edge.synthesize(apply_pronunciations(text, self.respell, joined=True), voice, speed)
        if self.backend == "gemini":  # plain text: Gemini says the names itself, respellings only confuse it
            return self.gemini.synthesize(text, voice)
        if self.backend in ("qwen", "pocket", "chatterbox"):  # joined respelling: Kokoro's phoneme smoothing does not apply
            return getattr(self, self.backend).synthesize(apply_pronunciations(text, self.respell, joined=True), voice)
        engine = self._kokoro_engine()
        try:
            phonemes = kokoro_phonemes(text, self.respell, lambda t: engine.tokenizer.phonemize(t, "en-us"))
            samples, sr = engine.create(phonemes, voice=voice, speed=speed, is_phonemes=True)
        except Exception as exc:  # never lose the narration over the smoothing
            print(f"[tts] name smoothing skipped ({type(exc).__name__}: {str(exc)[:80]})")
            samples, sr = engine.create(apply_pronunciations(text, self.respell), voice=voice, speed=speed, lang="en-us")
        if sr != SAMPLE_RATE:
            raise RuntimeError(f"unexpected Kokoro sample rate {sr}")
        return np.asarray(samples, dtype=np.float32)

    def narrate_random(self, scenes: List[dict], seed: str, speed: float = 1.1) -> "Narration":
        """A voice picked at random for this Reel (stable per Reel id), through the usual provider order."""
        if self.aura is not None:
            return self.narrate(scenes, voice=pick_voice(AURA_VOICES, seed), speed=speed)
        return self.narrate(scenes, voice=pick_voice(KOKORO_VOICES, seed), speed=speed)

    def narrate(self, scenes: List[dict], voice: str = "am_fenrir", speed: float = 1.1) -> Narration:
        """The whole Reel in ONE voice: Aura / Edge (only when switched on), Gemini, Qwen, Pocket, Chatterbox, then Kokoro.

        Any failure part-way (an error, empty or short audio, a timeout, an engine past its time budget) re-voices the
        WHOLE Reel with the next engine: a Reel never mixes two voices. voice is a Kokoro name (am_fenrir / af_heart);
        the other engines keep its gender, and an engine with no speaker of that gender is skipped.
        """
        self.skipped = []
        gender = voice_gender(voice)
        started = self._clock()
        for name in NARRATE_ORDER:
            engine = getattr(self, name)
            if engine is None:
                continue
            speakers = getattr(engine, "speakers", None)
            speakers = speakers() if callable(speakers) else None
            if isinstance(speakers, dict) and gender not in speakers:
                continue  # e.g. no female Qwen speaker: the female voice starts at Pocket
            if isinstance(engine, WorkerVoice):  # all the local engines together stay inside the narration budget
                left = self.narration_budget - (self._clock() - started)
                if left < 30:
                    self.skipped.append(f"{name}: no narration time left")
                    print(f"[tts] {name} skipped: the Reel's narration time is used up")
                    continue
                engine.budget = min(engine.budget, left)
            self.backend, self.voice_used = name, self._voice_label(name, voice)
            try:
                prepare = getattr(engine, "prepare", None)
                if prepare:  # Gemini voices the whole Reel in one request first
                    prepare(scenes, voice)
                narration = self._narrate(scenes, voice, 1.0 if name == "aura" else speed)
                check_take(name, scenes, narration)
                summary = getattr(engine, "summary", None)
                print(f"[tts] Reel voiced by {name} ({self.voice_used})" + (f": {summary()}" if summary else ""))
                return narration
            except Exception as exc:
                self.skipped.append(f"{name}: {type(exc).__name__}: {str(exc)[:120]}")
                print(f"[tts] {name} unavailable ({type(exc).__name__}: {str(exc)[:160]}); whole Reel with the next voice")
            finally:
                close = getattr(engine, "close", None)
                if close:
                    close()
        kokoro_voice = voice if "_" in (voice or "") else ("af_heart" if gender == "female" else "am_fenrir")
        self.backend, self.voice_used = "kokoro", kokoro_voice
        narration = self._narrate(scenes, self.voice_used, speed)
        print(f"[tts] Reel voiced by kokoro ({kokoro_voice})")
        return narration

    def _voice_label(self, engine: str, voice: str) -> str:
        if engine == "aura":
            return aura_voice_for(voice)
        if engine == "edge":
            return EDGE_VOICES[voice_gender(voice)]
        label = getattr(getattr(self, engine, None), "voice_label", None)
        return label(voice) if label else f"{voice_gender(voice)}:{CHATTERBOX_REFERENCES[voice_gender(voice)].stem}"

    def _narrate(self, scenes: List[dict], voice: str, speed: float) -> Narration:
        sr = SAMPLE_RATE
        chunks: List[np.ndarray] = [np.zeros(int(LEAD_IN * sr), dtype=np.float32)]
        cursor = LEAD_IN
        timings: List[SceneTiming] = []

        for index, scene in enumerate(scenes):
            scene_start = cursor
            words: List[Word] = []
            # One scene in ONE breath: the voice carries its intonation from sentence to sentence, the way a
            # storyteller does. Sentence by sentence (until 10 Dec) every line restarted flat after a fixed silence
            # and the Reel sounded like lines being read out (owner). The recogniser still times every word.
            passage = " ".join(split_sentences(scene["narration"]))
            pieces = [passage] if passage else []
            try:
                audio = self.synthesize(passage, voice, speed) if passage else None
            except Exception as exc:  # one long Kokoro call failed: sentence by sentence for this scene
                if self.backend != "kokoro":
                    raise  # any other engine's trouble: narrate moves the whole Reel to the next voice
                print(f"[tts] scene {index + 1} in one take failed ({type(exc).__name__}); sentence by sentence")
                audio, pieces = None, split_sentences(scene["narration"])
            for piece in pieces:
                if audio is None:
                    audio = self.synthesize(piece, voice, speed)
                s, e = speech_span(audio, sr)
                audio = audio[max(0, s - int(0.03 * sr)): e + int(0.05 * sr)]  # trim silence, keep a breath
                words += time_passage(piece, audio, sr, cursor)
                chunks.append(audio)
                cursor += len(audio) / sr
                chunks.append(np.zeros(int(SENTENCE_GAP * sr), dtype=np.float32))
                cursor += SENTENCE_GAP
                audio = None
            if index < len(scenes) - 1:
                chunks.append(np.zeros(int(SCENE_GAP * sr), dtype=np.float32))
                cursor += SCENE_GAP
            timings.append(SceneTiming(index, scene["role"], scene["headline"], round(scene_start, 3), round(cursor, 3), words))

        tail = np.zeros(int(0.8 * sr), dtype=np.float32)  # let the outro breathe
        chunks.append(tail)
        timings[-1].end = round(cursor + len(tail) / sr, 3)
        return Narration(level_narration(np.concatenate(chunks), self.backend), sr, timings)


WEAK_END = set("""a an the of to in on at as by for from with into onto over and but or nor than that his her their its
my your our""".split())


def group_words(words: List[Word], max_words: int = 3, max_chars: int = 18, gap: Optional[float] = None) -> List[List[int]]:
    """Caption phrases as word indices: short, broken after punctuation or a pause, and never ending on a small word.

    The 9 Dec Black Clover Reel flashed "LAND OF THE", "A LITTLE", "ACTED AS A": a phrase that ends on "the" or "a"
    says nothing on its own. When a break would land after such a word, that word starts the next phrase instead
    ("FROM THE LAND" / "OF THE SUN").
    """
    groups: List[List[int]] = []
    current: List[int] = []

    def text(idx: List[int]) -> str:
        return " ".join(words[k].text for k in idx)

    def weak(k: int) -> bool:
        return re.sub(r"[^a-z']", "", words[k].text.lower()) in WEAK_END

    for i, w in enumerate(words):
        paused = gap is not None and current and w.start - words[current[-1]].end > gap
        if current and (paused or len(current) >= max_words or len(text(current + [i])) > max_chars):
            carry: List[int] = []
            while not paused and len(current) > 2 and weak(current[-1]):  # never leaves one word alone
                carry.insert(0, current.pop())
            groups.append(current)
            current = carry
        current.append(i)
        if re.search(r"[.!?,;:]$", w.text):
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    return groups


def caption_chunks(words: List[Word], max_words: int = 3, max_chars: int = 18) -> List[List[Word]]:
    """Group words into short caption chunks, breaking after punctuation (see group_words)."""
    return [[words[k] for k in g] for g in group_words(words, max_words, max_chars)]


def to_srt(scenes: List[SceneTiming]) -> str:
    def ts(t: float) -> str:
        ms = int(round(t * 1000))
        return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"

    lines, n = [], 1
    for scene in scenes:
        for chunk in caption_chunks(scene.words, max_words=6, max_chars=42):
            lines.append(f"{n}\n{ts(chunk[0].start)} --> {ts(chunk[-1].end)}\n{' '.join(w.text for w in chunk)}\n")
            n += 1
    return "\n".join(lines)
