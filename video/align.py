"""Word timing for captions: listen to the generated voice and find when each word is actually spoken.

Kokoro returns audio without word timestamps, so captions used to be spread over a sentence by word length (they drift
on names and numbers). Here a small speech recogniser (faster-whisper "tiny.en", CPU, free) transcribes each sentence
with word timestamps and our script words are matched to what it heard. Unmatched words are interpolated between
their matched neighbours. If too little matches (or the model is unavailable), the caller falls back to the old method.
"""

from __future__ import annotations

import difflib
import re
import sys
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np

MODEL_DIR = Path(__file__).resolve().parent.parent / "models" / "whisper"
_model = None
_failed = False


def log(msg: str) -> None:
    print(f"[align] {msg}", file=sys.stderr, flush=True)


def _load():
    global _model, _failed
    if _model is None and not _failed:
        try:
            from faster_whisper import WhisperModel

            _model = WhisperModel("tiny.en", device="cpu", compute_type="int8", download_root=str(MODEL_DIR))
        except Exception as exc:
            _failed = True
            log(f"aligner unavailable ({type(exc).__name__}: {str(exc)[:120]}); captions use estimated timing")
    return _model


def _norm(word: str) -> str:
    return re.sub(r"[^a-z0-9]", "", word.lower())


def _resample(audio: np.ndarray, sr: int, target: int = 16000) -> np.ndarray:
    if sr == target:
        return audio.astype(np.float32)
    n = int(len(audio) * target / sr)
    return np.interp(np.linspace(0, len(audio) - 1, n), np.arange(len(audio)), audio).astype(np.float32)


def align_words(words: List[str], audio: np.ndarray, sr: int, min_match: float = 0.5) -> Optional[List[Tuple[float, float]]]:
    """(start, end) seconds within `audio` for every script word, or None when alignment is not trustworthy."""
    model = _load()
    if model is None or not words:
        return None
    try:
        segments, _ = model.transcribe(_resample(audio, sr), language="en", word_timestamps=True, beam_size=1,
                                       condition_on_previous_text=False, vad_filter=False)
        heard = [(w.word, float(w.start), float(w.end)) for seg in segments for w in (seg.words or [])]
    except Exception as exc:
        log(f"alignment failed ({type(exc).__name__}); estimated timing used")
        return None
    if not heard:
        return None
    a = [_norm(w) for w in words]
    b = [_norm(w) for w, _, _ in heard]
    times: List[Optional[Tuple[float, float]]] = [None] * len(words)
    for block in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        for k in range(block.size):
            _, s, e = heard[block.b + k]
            times[block.a + k] = (s, e)
    matched = sum(t is not None for t in times)
    if matched < max(1, int(len(words) * min_match)):
        return None
    # interpolate unmatched words (names said with a respelling, numbers...) between matched neighbours
    first = heard[0][1]
    last = heard[-1][2]
    i = 0
    while i < len(times):
        if times[i] is not None:
            i += 1
            continue
        j = i
        while j < len(times) and times[j] is None:
            j += 1
        t0 = times[i - 1][1] if i > 0 else first
        t1 = times[j][0] if j < len(times) else last
        weights = [len(words[k]) + 2 for k in range(i, j)]
        total = float(sum(weights)) or 1.0
        cursor = t0
        for k, wgt in zip(range(i, j), weights):
            span = max(0.0, (t1 - t0)) * wgt / total
            times[k] = (cursor, cursor + span)
            cursor += span
        i = j
    return [(round(s, 3), round(max(e, s + 0.05), 3)) for s, e in times]


def take_quality(text: str, audio: np.ndarray, sr: int) -> Tuple[Optional[float], float]:
    """(share of the script's lower-case words heard in order, words heard / words written) for a whole take.

    Names (capitalised words) are left out of the share: tiny.en mishears them even when they are said right. None
    when the recogniser is unavailable."""
    model = _load()
    if model is None:
        return None, 0.0
    segments, _ = model.transcribe(_resample(audio, sr), language="en", beam_size=1, condition_on_previous_text=False,
                                   vad_filter=False)
    heard = [_norm(w) for seg in segments for w in seg.text.split() if _norm(w)]
    written = [w for w in text.split() if _norm(w)]
    plain = [_norm(w) for w in written if not w[:1].isupper()]
    if not written:
        return None, 0.0
    matcher = difflib.SequenceMatcher(None, plain, heard, autojunk=False)
    found = sum(b.size for b in matcher.get_matching_blocks()) / max(1, len(plain))
    return round(found, 3), round(len(heard) / len(written), 3)
