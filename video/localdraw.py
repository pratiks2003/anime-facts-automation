"""Draw frames on the GitHub runner's own CPU when Cloudflare cannot (daily Neurons spent, or the service is down).

Cloudflare's free 10,000 Neurons a day draw about nine Reels. After that every frame used to be a fetched picture,
which is the unoriginal media that cost us Instagram reach (commit 1c5f525). This is the fallback: slower, but it has
no daily cap and costs nothing.

Model (downloaded from Hugging Face without a login or token; details in video/localdraw_worker.py):
  Meina/MeinaMix_V11                 anime fine-tune of Stable Diffusion 1.5   license: CreativeML OpenRAIL-M
  latent-consistency/lcm-lora-sdv1-5 LCM-LoRA, 4 steps instead of ~30         license: openrail++
Both licenses allow use (commercial included) under their use restrictions; the project is non-commercial anyway
(owner, 9 Dec). Run through OpenVINO in its own venv (.venv-localdraw: its pins clash with requirements.txt).

Measured on ubuntu-latest (4 vCPU, no GPU), 512x912, 4 steps (local-draw-test.yml, 10 Dec 2026): 9.5 s a frame on a
Xeon 6975P, 14.3 s on an EPYC 9V45, 30.6 s on an EPYC 9V74, ~59 s on an EPYC 7763 - the runner's CPU is a lottery.
The frame is upscaled to the renderer's 896x1600. Every frame goes through the same inspector and house-style checks
as a Cloudflare frame: this only replaces where the pixels come from. A per-Reel time budget (LOCAL_DRAW_BUDGET_S,
default 600 s, model load included) keeps a Reel from spending the whole job drawing; when it is used up we raise
BudgetExhausted and the pipeline fetches pictures, as before.

Enabled with LOCAL_DRAW=1 (reel.yml). Off everywhere else, and off when the venv or the prepared model is missing.
"""

from __future__ import annotations

import atexit
import hashlib
import json
import os
import select
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable, Optional, Tuple

from .imagegen import FRAME_RULES, PORTRAIT, BudgetExhausted, ImageGenError, QuotaExceeded

MODEL_NAME = "local/meinamix-v11-lcm"
DRAW_SIZE = (512, 912)  # 9:16-ish, multiples of 8 (SD1.5 is trained at 512)
STEPS = 4               # LCM: 4 steps looked as good as 6 in the benchmark and took two thirds of the time
DEFAULT_DIR = Path.home() / ".cache" / "localdraw"  # outside models/: reel.yml caches that whole folder for Kokoro
OV_DIR = "meinamix-lcm-ov"  # = localdraw_worker.OV_DIR
DEFAULT_PYTHON = Path(".venv-localdraw/bin/python")
WORKER = Path(__file__).with_name("localdraw_worker.py")
DEFAULT_BUDGET_S = 600
LOAD_TIMEOUT_S = 300


def log(msg: str) -> None:
    print(f"[localdraw] {msg}", file=sys.stderr, flush=True)


def local_prompt(prompt: str) -> str:
    """The same prompt Cloudflare gets, minus the "no text, no logo" rules.

    CLIP has no negation: in a Stable Diffusion prompt "no letters, no watermark" asks FOR letters and watermarks.
    The frame rules are kept by other means here - the portrait size is fixed in code, and the inspector rejects
    frames with text. The scene comes first because CLIP reads only the first 77 tokens.
    """
    text = prompt.replace(f", {FRAME_RULES}", "").replace(FRAME_RULES, "").strip().rstrip(",. ")
    return f"{text}, vertical portrait composition"


def _readline(proc, timeout: float) -> dict:
    """One JSON line from the worker, or an error when it dies or takes longer than `timeout`."""
    ready, _, _ = select.select([proc.stdout], [], [], timeout)
    if not ready:
        proc.kill()
        raise TimeoutError(f"no answer in {timeout:.0f}s")
    line = proc.stdout.readline()
    if not line:
        raise RuntimeError(f"worker exited (code {proc.poll()})")
    return json.loads(line)


def worker_loader(python: Path, model_dir: Path, popen: Callable = subprocess.Popen):
    """Start the worker in its venv and return draw(prompt, seed) -> PIL image."""
    from PIL import Image

    proc = popen([str(python), "-I", str(WORKER), "--model-dir", str(model_dir)], stdin=subprocess.PIPE,
                 stdout=subprocess.PIPE, stderr=None, text=True, bufsize=1)
    atexit.register(lambda: proc.poll() is None and proc.kill())
    hello = _readline(proc, LOAD_TIMEOUT_S)
    if not hello.get("ready"):
        raise RuntimeError(hello.get("error") or "worker did not start")
    log(f"worker ready in {hello.get('load_seconds')}s on {hello.get('cpus')} CPUs")
    scratch = Path(tempfile.mkdtemp(prefix="localdraw-"))

    def draw(prompt: str, seed: int, timeout: float = 300):
        out = scratch / f"{seed}-{hashlib.sha1(prompt.encode()).hexdigest()[:10]}.png"
        proc.stdin.write(json.dumps({"prompt": prompt, "seed": seed, "out": str(out), "width": DRAW_SIZE[0],
                                     "height": DRAW_SIZE[1], "steps": STEPS}) + "\n")
        proc.stdin.flush()
        answer = _readline(proc, timeout)
        if not answer.get("ok"):
            raise RuntimeError(answer.get("error") or "worker failed")
        with Image.open(out) as im:
            return im.convert("RGB")

    return draw


class LocalImageGenerator:
    """Same interface as CloudflareImageGenerator: generate(prompt, cache_dir, ...) -> (path, model)."""

    model = MODEL_NAME

    def __init__(self, model_dir: Path = DEFAULT_DIR, budget_seconds: float = DEFAULT_BUDGET_S,
                 loader: Optional[Callable] = None, clock: Callable[[], float] = time.monotonic,
                 python: Path = DEFAULT_PYTHON):
        self.model_dir = Path(model_dir)
        self.python = Path(python)
        self.budget_seconds = float(budget_seconds)
        self._loader = loader
        self._clock = clock
        self._draw = None
        self._broken = ""
        self.used_seconds = 0.0  # loading + drawing, this Reel
        self.slowest = 0.0       # the slowest frame so far: the estimate for the next one
        self.frames = 0
        self.spent = 0           # Neurons: none, ever (kept so the ledger code reads it like Cloudflare's)
        self.neurons_left = None

    @classmethod
    def from_env(cls) -> Optional["LocalImageGenerator"]:
        if os.environ.get("LOCAL_DRAW", "").strip().lower() not in ("1", "true", "yes", "on"):
            return None
        python = Path(os.environ.get("LOCAL_DRAW_PYTHON") or DEFAULT_PYTHON)
        model_dir = Path(os.environ.get("LOCAL_DRAW_DIR") or DEFAULT_DIR)
        if not python.exists():
            log(f"LOCAL_DRAW is on but {python} is missing; local drawing is off")
            return None
        if not (model_dir / OV_DIR / "model_index.json").exists():
            log(f"LOCAL_DRAW is on but the prepared model is not in {model_dir}; local drawing is off")
            return None
        try:
            budget = float(os.environ.get("LOCAL_DRAW_BUDGET_S") or DEFAULT_BUDGET_S)
        except ValueError:
            budget = DEFAULT_BUDGET_S
        return cls(model_dir, budget, python=python)

    def remaining(self) -> float:
        return self.budget_seconds - self.used_seconds

    def generate(self, prompt: str, cache_dir: Path, size: Tuple[int, int] = PORTRAIT, seed: int = 7,
                 character: bool = False, prefer: str = "") -> Tuple[Path, str]:
        from PIL import Image, ImageFilter

        key = hashlib.sha1(f"{MODEL_NAME}|{prompt}|{size}|{seed}".encode()).hexdigest()[:16]
        path = Path(cache_dir) / f"ai_{key}.jpg"
        if path.exists():
            return path, MODEL_NAME
        if self._broken:
            raise ImageGenError(f"local drawing is unavailable ({self._broken})")
        if self.used_seconds + self.slowest > self.budget_seconds:
            raise BudgetExhausted(f"local drawing used {self.used_seconds:.0f}s of its {self.budget_seconds:.0f}s "
                                  f"budget for this Reel ({self.frames} frame(s))")
        if self._draw is None:
            started = self._clock()
            try:
                self._draw = (self._loader(self.model_dir) if self._loader
                              else worker_loader(self.python, self.model_dir))
            except Exception as exc:
                self._broken = f"{type(exc).__name__}: {str(exc)[:200]}"
                raise ImageGenError(f"local model failed to load ({self._broken})") from None
            finally:
                self.used_seconds += self._clock() - started
            log(f"model loaded in {self.used_seconds:.0f}s")
        started = self._clock()
        try:
            image = self._draw(local_prompt(prompt), seed)  # a hung worker is killed by its own timeout
            frame = image.convert("RGB").resize(size, Image.LANCZOS).filter(ImageFilter.UnsharpMask(1.2, 60, 2))
            Path(cache_dir).mkdir(parents=True, exist_ok=True)
            frame.save(path, quality=93)
        except Exception as exc:
            raise ImageGenError(f"local drawing failed ({type(exc).__name__}: {str(exc)[:200]})") from None
        finally:
            took = self._clock() - started
            self.used_seconds += took
            self.slowest = max(self.slowest, took)
        self.frames += 1
        log(f"drew frame {self.frames} in {took:.0f}s ({self.remaining():.0f}s of the budget left)")
        return path, MODEL_NAME


class FallbackImageGenerator:
    """Cloudflare first; the runner's CPU when Cloudflare is out of Neurons or not answering.

    Once Cloudflare says the day is spent it is not asked again this Reel. A plain failure (outage, network) sends
    that one frame to the local model, and two in a row stop asking Cloudflare too - each one costs up to three
    retries with back-off. When both are out, the local generator's BudgetExhausted reaches the pipeline, which then
    fetches pictures exactly as it did before this existed.
    """

    def __init__(self, primary, local: LocalImageGenerator):
        self.primary = primary
        self.local = local
        self.primary_out = primary is None
        self._failures = 0

    @property
    def spent(self) -> int:
        return getattr(self.primary, "spent", 0) if self.primary is not None else 0

    @property
    def neurons_left(self):
        return getattr(self.primary, "neurons_left", None)

    @property
    def model(self) -> str:
        return self.local.model if self.primary_out else self.primary.model

    def generate(self, prompt: str, cache_dir: Path, size: Tuple[int, int] = PORTRAIT, seed: int = 7,
                 character: bool = False, prefer: str = "") -> Tuple[Path, str]:
        if not self.primary_out:
            try:
                result = self.primary.generate(prompt, cache_dir, size=size, seed=seed, character=character,
                                               prefer=prefer)
                self._failures = 0
                return result
            except (QuotaExceeded, BudgetExhausted) as exc:
                self.primary_out = True
                log(f"Cloudflare is out for today ({exc}); drawing on the runner instead")
            except ImageGenError as exc:
                self._failures += 1
                if self._failures >= 2:
                    self.primary_out = True
                log(f"Cloudflare could not draw this frame ({str(exc)[:160]}); drawing it on the runner")
        return self.local.generate(prompt, cache_dir, size=size, seed=seed, character=character, prefer=prefer)


def image_generator(neurons_left: Optional[int] = None):
    """The generator a Reel draws with: Cloudflare, backed by the local model when LOCAL_DRAW is on."""
    from .imagegen import CloudflareImageGenerator

    primary = CloudflareImageGenerator.from_env(neurons_left=neurons_left)
    local = LocalImageGenerator.from_env()
    if local is None:
        return primary
    return FallbackImageGenerator(primary, local)


