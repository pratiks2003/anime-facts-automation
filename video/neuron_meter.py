"""Every Cloudflare call this run cost, in Neurons.

Why this exists
---------------
Until 9 Dec the day's ledger was written from ONE place - the image generator - while
Cloudflare was being called from five: images, the script writer, the vision checker,
the quality judge and the voice. So we metered about a third of what we spent.

On 9 Dec the ledger said 3,161 of 10,000 Neurons used. Cloudflare said the day's free
allocation was exhausted, and three redraws silently fell back to fetched clips in the
middle of a Reel - which is what the quality checker then scored 5.0 for "standard anime
clips mixed in inconsistently". The agents were told they had ~7,000 Neurons left when
they had none.

This module is a plain process-local accumulator. Every Cloudflare caller charges it;
run_reel flushes the total to Salesforce once, at the end. No network, no imports from
pipeline/ (it is a leaf, so anything may import it).

Rates are Cloudflare's published per-model prices (developers.cloudflare.com/workers-ai/
platform/pricing/, read 9 Dec 2026). Text and vision are per million tokens, speech per
1,000 characters, images per tile/step (those are priced in video.imagegen).
"""

from __future__ import annotations

import sys
import threading
from typing import Dict

#: model -> neurons per MILLION tokens, (input, output)
TOKEN_RATES: Dict[str, tuple] = {
    "@cf/openai/gpt-oss-120b": (31818.0, 68182.0),
    "@cf/meta/llama-3.2-11b-vision-instruct": (4410.0, 61493.0),
}
#: the rate used for a text model we have no published figure for. Deliberately the
#: dearest one we know: a budget that errs high costs us a frame, one that errs low
#: costs us the end of a Reel.
UNKNOWN_TOKEN_RATE = (31818.0, 68182.0)

#: model -> neurons per 1,000 characters of input (speech synthesis is priced per character)
CHAR_RATES: Dict[str, float] = {
    "@cf/deepgram/aura-2-en": 2727.27,
    "@cf/deepgram/aura-2-es": 2727.27,
}

#: Rough token count when a model does not report usage. Cloudflare returns `usage` for
#: chat completions; the plain /ai/run endpoints often do not.
CHARS_PER_TOKEN = 4.0
#: An image sent to a vision model is billed as input tokens; this is a conservative stand-in.
IMAGE_INPUT_TOKENS = 1600

_lock = threading.Lock()
_spent = 0.0
_by_kind: Dict[str, float] = {}


def log(msg: str) -> None:
    print(f"[neurons] {msg}", file=sys.stderr, flush=True)


def _add(kind: str, neurons: float) -> None:
    global _spent
    if neurons <= 0:
        return
    with _lock:
        _spent += neurons
        _by_kind[kind] = _by_kind.get(kind, 0.0) + neurons


def charge_reported(neurons: float, kind: str = "text") -> float:
    """Charge a cost Cloudflare told us itself (chat completions report `usage.neurons`).

    Always preferred over the rate table: it is the real number, not our arithmetic.
    """
    _add(kind, float(neurons))
    return float(neurons)


def charge_tokens(model: str, input_tokens: float = 0, output_tokens: float = 0,
                  kind: str = "text") -> float:
    """Charge a text or vision call. Returns the Neurons added."""
    rate_in, rate_out = TOKEN_RATES.get(model, UNKNOWN_TOKEN_RATE)
    neurons = input_tokens / 1e6 * rate_in + output_tokens / 1e6 * rate_out
    _add(kind, neurons)
    return neurons


def charge_text(model: str, prompt: str = "", reply: str = "", usage: dict | None = None,
                kind: str = "text") -> float:
    """Charge a chat completion, preferring the usage Cloudflare reports over our estimate."""
    if usage:
        return charge_tokens(model, float(usage.get("prompt_tokens") or 0),
                             float(usage.get("completion_tokens") or 0), kind)
    return charge_tokens(model, len(prompt) / CHARS_PER_TOKEN, len(reply) / CHARS_PER_TOKEN, kind)


def charge_vision(model: str, reply: str = "", images: int = 1) -> float:
    """Charge a vision check: the picture dominates the input side."""
    return charge_tokens(model, IMAGE_INPUT_TOKENS * max(1, images),
                         len(reply) / CHARS_PER_TOKEN, kind="vision")


def charge_speech(model: str, text: str) -> float:
    """Charge speech synthesis. The biggest single cost in a Reel, and the easiest to avoid:
    Kokoro renders the same narration on the runner for nothing."""
    rate = CHAR_RATES.get(model)
    if rate is None:
        return 0.0
    neurons = len(text) / 1000.0 * rate
    _add("voice", neurons)
    return neurons


def charge_image(neurons: float) -> float:
    """Images are priced in video.imagegen; this only brings them into the same total."""
    _add("images", float(neurons))
    return float(neurons)


def spent() -> int:
    return int(round(_spent))


def breakdown() -> Dict[str, int]:
    with _lock:
        return {k: int(round(v)) for k, v in sorted(_by_kind.items(), key=lambda kv: -kv[1])}


def drain() -> int:
    """Total so far, and reset. Called once per run, when the ledger is written."""
    global _spent
    with _lock:
        total = int(round(_spent))
        parts = ", ".join(f"{k} {int(round(v))}" for k, v in sorted(_by_kind.items(), key=lambda kv: -kv[1]))
        _spent = 0.0
        _by_kind.clear()
    if total:
        log(f"this run cost {total} Neurons ({parts})")
    return total


def reset() -> None:
    """Tests only."""
    global _spent
    with _lock:
        _spent = 0.0
        _by_kind.clear()
