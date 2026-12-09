"""AI-generated scene artwork via Cloudflare Workers AI (free plan: 10,000 Neurons/day).

On the Workers Free plan, requests beyond the daily allocation FAIL instead of being
billed, so this can never cost money. Env vars (GitHub Secrets in CI):
  CF_ACCOUNT_ID, CF_API_TOKEN   (token template "Workers AI": Read + Edit)
  CF_IMAGE_MODEL                optional, default below

Cost per 768x1344 portrait, from Cloudflare's published Neuron prices (checked 8 Dec 2026). A portrait is
3.94 tiles of 512x512 and 1.03 MP, and the free allowance is 10,000 Neurons a day for the whole account:
  flux-2-klein-4b  ~103   (26.05 per output 512x512 tile)   -> ~97 images/day   DEFAULT
  flux-1-schnell   ~58    (4.80/tile + 9.60/step at 4 steps, square only)
  flux-2-klein-9b  ~1,364 (1363.64 for the first megapixel) -> ~7 images/day
klein-9b was the default until 8 Dec, which is why AI art was rare: a single ten-shot Reel would have eaten
136% of the day's whole allowance, so the pipeline fell back to fan-wiki screenshots almost every time.
klein-4b makes a fully drawn Reel affordable: ~1,030 Neurons a Reel, about six Reels a day.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from . import neuron_meter

API = "https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}"
DEFAULT_MODEL = "@cf/black-forest-labs/flux-2-klein-4b"
FALLBACK_MODELS = ["@cf/black-forest-labs/flux-1-schnell", "@cf/black-forest-labs/flux-2-klein-9b"]
# Per-scene art style (channel owner's choice, 2026-11-24): scenes featuring anime
# characters use FLUX.1 schnell, which draws them on-model (FLUX.2's output filter
# rejects recognisable characters). Scenery/object scenes use FLUX.2 Klein for
# native 9:16 portrait output.
CHARACTER_MODELS = ["@cf/black-forest-labs/flux-1-schnell", "@cf/black-forest-labs/flux-2-klein-4b"]
MULTIPART_MODELS = {"flux-2-dev", "flux-2-klein-4b", "flux-2-klein-9b"}
# 9:16-ish, multiples of 64. 768x1344 was 4% too small: the renderer needs 1.6x upscale at most to show a picture
# full-screen, and 768x1344 needed 1.657x, so every frame we drew was demoted to a small picture on a blurred
# background. On 9 Dec eight of ten shots came out "framed", which caps the edit score at 6 by the editor's own
# rule - we were paying to draw art and then showing it in a box. 896x1600 needs 1.40x and fills the frame.
PORTRAIT = (896, 1600)
SCHNELL_STEPS = 4  # FLUX.1 schnell is distilled for 1-4 steps; 8 doubled the Neuron cost for no visible gain

FREE_NEURONS_PER_DAY = 10_000

# Cloudflare's published image prices, read from developers.cloudflare.com/workers-ai/platform/pricing/ on
# 9 Dec 2026. Kept as the rates themselves rather than as totals, so the cost of a frame follows PORTRAIT instead
# of going stale the moment we change the size - which is exactly how the old numbers would have lied today.
_TILE = 512 * 512
_RATES = {           # per 512x512 output tile, and per step where the model charges for steps
    "flux-1-schnell":   {"tile": 4.80, "step": 9.60, "steps": SCHNELL_STEPS},
    "flux-2-klein-4b":  {"tile": 26.05},
    "flux-2-dev":       {"tile": 37.50, "per_step": True, "steps": 4},
    "flux-2-klein-9b":  {"mp_first": 1363.64, "mp_rest": 181.82},  # this one is priced by megapixel, not by tile
}


def _price(model: str, size: Tuple[int, int] = PORTRAIT) -> int:
    rate = _RATES.get(model)
    if not rate:
        return 150  # a model we have no published price for: assume mid, and let the ledger correct us
    pixels = size[0] * size[1]
    if "mp_first" in rate:
        megapixels = pixels / 1_000_000
        return round(rate["mp_first"] + max(0.0, megapixels - 1.0) * rate["mp_rest"])
    tiles = pixels / _TILE
    if rate.get("per_step"):
        return round(rate["tile"] * tiles * rate["steps"])
    return round(rate["tile"] * tiles + rate.get("step", 0) * rate.get("steps", 0))


# Neurons per generated portrait at the size we actually draw.
NEURONS = {model: _price(model) for model in _RATES}


def log(msg: str) -> None:
    print(f"[imagegen] {msg}", file=sys.stderr, flush=True)


def cost(model: str) -> int:
    """Rough Neuron cost of one portrait from this model; a mid value when we have no published figure."""
    return NEURONS.get(model.rsplit("/", 1)[-1], 150)

# How a drawn frame must be BUILT, so the editor can use it. Not art direction: a frame with a speech bubble or a
# burnt-in logo is unusable whatever the look, and a square one does not fit a Reel. This part stays in code.
FRAME_RULES = "vertical 9:16 framing, no text, no letters, no watermark, no logo, no speech bubbles"

# How a drawn frame should LOOK. This is the whole visual identity of the channel, and since 8 Dec we draw every
# frame - so one constant here would make every Reel we ever post look the same, which is the mass-produced feel
# that costs reach in the first place. It belongs to the team: it is a key in the style spec (video/style.py), so
# the Creative Strategist can set it, invent a style around it and let the scoreboard judge it. This is only the
# value a style gets when it does not say.
DEFAULT_LOOK = ("high quality anime key visual illustration, cel shading, vibrant saturated colors, "
                "dramatic cinematic lighting, dynamic composition, detailed background")


class ImageGenError(RuntimeError):
    pass


class QuotaExceeded(ImageGenError):
    """Daily free Neuron allocation used up (requests are blocked, not billed)."""


class BudgetExhausted(ImageGenError):
    """Our own ledger says the day's Neurons are spent - we stop before Cloudflare has to refuse us."""


def affordable_models(neurons_left: Optional[int]) -> List[str]:
    """The models we can still pay for today, cheapest first. None = we do not know, so allow everything."""
    models = sorted(NEURONS, key=NEURONS.get)
    if neurons_left is None:
        return [f"@cf/black-forest-labs/{m}" for m in models]
    return [f"@cf/black-forest-labs/{m}" for m in models if NEURONS[m] <= neurons_left]


def build_prompt(scene_prompt: str, anime: str, look: str = "") -> str:
    """The Director's shot, the show, the team's chosen look, and the rules that keep the frame usable."""
    return (f"{scene_prompt.strip().rstrip('.')}. Setting and art style inspired by the anime {anime}. "
            f"{(look or DEFAULT_LOOK).strip().rstrip('.')}, {FRAME_RULES}")


def _multipart(fields: Dict[str, str]) -> Tuple[bytes, str]:
    boundary = f"----animefacts{uuid.uuid4().hex}"
    parts = []
    for name, value in fields.items():
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode()
        )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


class CloudflareImageGenerator:
    def __init__(self, account_id: str, api_token: str, model: str = DEFAULT_MODEL,
                 opener: Callable = urllib.request.urlopen, sleep: Callable[[float], None] = time.sleep,
                 neurons_left: Optional[int] = None):
        if not account_id or not api_token:
            raise ValueError("CF_ACCOUNT_ID and CF_API_TOKEN are required")
        self._account = account_id
        self._token = api_token
        self.model = model
        self._opener = opener
        self._sleep = sleep
        # What is left of the account's 10,000 free Neurons today (UTC), as the ledger in Salesforce last knew it.
        # None means we have no ledger - then we simply try, and Cloudflare's own 429 stops us.
        self.neurons_left = neurons_left
        self.spent = 0

    def can_afford(self, model: str) -> bool:
        return self.neurons_left is None or cost(model) <= self.neurons_left - self.spent

    @classmethod
    def from_env(cls, neurons_left: Optional[int] = None) -> Optional["CloudflareImageGenerator"]:
        account, token = os.environ.get("CF_ACCOUNT_ID", ""), os.environ.get("CF_API_TOKEN", "")
        if not account or not token:
            return None
        return cls(account, token, os.environ.get("CF_IMAGE_MODEL") or DEFAULT_MODEL, neurons_left=neurons_left)

    def _request(self, model: str, prompt: str, size: Tuple[int, int], seed: int) -> bytes:
        short = model.rsplit("/", 1)[-1]
        url = API.format(account=self._account, model=model)
        if short in MULTIPART_MODELS:
            body, ctype = _multipart({"prompt": prompt, "width": str(size[0]), "height": str(size[1]),
                                      "seed": str(seed)})
        else:  # flux-1-schnell: JSON, square output, prompt + steps only
            body, ctype = json.dumps({"prompt": prompt[:2048], "steps": SCHNELL_STEPS}).encode(), "application/json"
        request = urllib.request.Request(url, data=body, method="POST")
        request.add_header("Authorization", f"Bearer {self._token}")
        request.add_header("Content-Type", ctype)

        for attempt in range(1, 4):
            try:
                with self._opener(request, timeout=180) as response:
                    raw = response.read()
                    if response.headers.get("Content-Type", "").startswith("image/"):
                        return raw
                    payload = json.loads(raw.decode("utf-8"))
                    image = (payload.get("result") or {}).get("image")
                    if not payload.get("success", True) or not image:
                        raise ImageGenError(f"{short}: no image in response ({str(payload.get('errors'))[:300]})")
                    return base64.b64decode(image)
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="replace")[:500]
                low = detail.lower()
                if exc.code == 429 and ("neuron" in low or "daily" in low or "allocation" in low or "limit" in low):
                    raise QuotaExceeded(f"{short}: daily free allocation exhausted") from None
                if exc.code in (429, 500, 502, 503, 504) and attempt < 3:
                    self._sleep(10 * attempt)
                    continue
                raise ImageGenError(f"{short}: HTTP {exc.code}: {detail}") from None
            except urllib.error.URLError as exc:
                if attempt < 3:
                    self._sleep(5 * attempt)
                    continue
                raise ImageGenError(f"{short}: network error {type(exc).__name__}") from None
        raise ImageGenError("unreachable")

    def generate(self, prompt: str, cache_dir: Path, size: Tuple[int, int] = PORTRAIT, seed: int = 7,
                 character: bool = False, prefer: str = "") -> Tuple[Path, str]:
        """Return (path to JPEG, model used). Cached by model+prompt+size+seed.

        `prefer` is the model the team asked for (style spec image_model). It is used when the day's Neurons can
        still pay for it; when they cannot we drop to the best model we CAN pay for and say so in the log, rather
        than failing the Reel or silently spending the day on one frame.
        character=True: the scene shows anime characters -> FLUX.1 schnell first (FLUX.2 refuses recognisable ones).
        """
        from io import BytesIO

        from PIL import Image

        errors: List[str] = []
        wanted = prefer or self.model
        order = CHARACTER_MODELS if character else [wanted] + [m for m in FALLBACK_MODELS if m != wanted]
        affordable = [m for m in order if self.can_afford(m)]
        if not affordable:
            cheapest = affordable_models(self.neurons_left)
            if not cheapest:
                raise BudgetExhausted(
                    f"today's Neurons are spent ({self.spent} used this run); drawing stops until 00:00 UTC")
            affordable = [cheapest[0]]
        if affordable[0] != order[0]:
            log(f"{order[0].rsplit('/', 1)[-1]} costs {cost(order[0])} Neurons and we have "
                f"{(self.neurons_left or 0) - self.spent} left today; drawing with {affordable[0].rsplit('/', 1)[-1]}")
        for model in affordable:
            key = hashlib.sha1(f"{model}|{prompt}|{size}|{seed}".encode()).hexdigest()[:16]
            path = cache_dir / f"ai_{key}.jpg"
            if path.exists():
                return path, model
            try:
                raw = self._request(model, prompt, size, seed)
                with Image.open(BytesIO(raw)) as im:
                    cache_dir.mkdir(parents=True, exist_ok=True)
                    im.convert("RGB").save(path, quality=93)
                self.spent += cost(model)
                neuron_meter.charge_image(cost(model))  # same total as voice, vision and text
                return path, model
            except QuotaExceeded:
                raise
            except ImageGenError as exc:
                errors.append(str(exc))
                continue
        raise ImageGenError("all models failed: " + " | ".join(errors))
