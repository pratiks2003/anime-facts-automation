"""Chatterbox Turbo narration worker (Resemble AI, MIT). Runs in its OWN venv, called by video/tts.ChatterboxVoice.

chatterbox-tts pins torch 2.6, transformers 5.2 and numpy<2, which clash with the render's own dependencies (numpy 2,
faster-whisper, kokoro-onnx), so it lives in a separate environment and talks to the render over stdin/stdout:

  stdin, one JSON object per line:   {"text": "...", "ref": "assets/voices/am_fenrir.flac", "out": "/tmp/x.wav", "seed": 7}
  stdout, one JSON object per line:  {"ready": true, "sr": 24000, "load_seconds": 9.1}            (once, after loading)
                                     {"ok": true, "out": "...", "seconds": 4.2, "audio_seconds": 3.1}
                                     {"ok": false, "error": "..."}

Only the standard library and the chatterbox venv's packages are imported here: never the project's own modules.
Usage: <chatterbox venv>/bin/python -I video/chatterbox_worker.py [--download]   (--download: fetch the model and exit)
"""

from __future__ import annotations

import json
import os
import sys
import time

OUT_SR = 24000  # the render pipeline's sample rate (video/tts.SAMPLE_RATE)
REPO_ID = "ResembleAI/chatterbox-turbo"
# Turbo loads the meanflow decoder only; skipping the plain s3gen.safetensors saves a 1 GB download and cache.
FILES = ["ve.safetensors", "t3_turbo_v1.safetensors", "s3gen_meanflow.safetensors", "conds.pt", "*.json", "*.txt"]


def download() -> str:
    from huggingface_hub import snapshot_download

    return snapshot_download(repo_id=REPO_ID, allow_patterns=FILES, token=os.getenv("HF_TOKEN") or None)


def load_model():
    import torch

    torch.set_num_threads(os.cpu_count() or 4)
    import perth

    # The real watermarker needs an optional dependency; when it is missing perth exports None and the model's
    # constructor crashes (seen on macOS). Keep the real one whenever it is available.
    if getattr(perth, "PerthImplicitWatermarker", None) is None:
        perth.PerthImplicitWatermarker = perth.DummyWatermarker
    from chatterbox.tts_turbo import ChatterboxTurboTTS

    return ChatterboxTurboTTS.from_local(download(), device="cpu")


def main() -> int:
    proto = sys.stdout
    sys.stdout = sys.stderr  # library prints must never corrupt the protocol
    t0 = time.time()
    if "--download" in sys.argv:
        print(f"[chatterbox] model at {download()} in {time.time() - t0:.1f}s", file=sys.stderr)
        return 0
    model = load_model()

    import soundfile as sf  # a librosa dependency, so always in the chatterbox venv
    import torch
    import torchaudio

    def send(obj: dict) -> None:
        proto.write(json.dumps(obj) + "\n")
        proto.flush()

    send({"ready": True, "sr": OUT_SR, "load_seconds": round(time.time() - t0, 2), "threads": torch.get_num_threads()})
    ref_loaded = None
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            job = json.loads(line)
            t = time.time()
            if job["ref"] != ref_loaded:  # the voice's reference clip: embedded once, reused for every scene
                model.prepare_conditionals(job["ref"])
                ref_loaded = job["ref"]
            torch.manual_seed(int(job.get("seed", 0)))  # sampling is random: a re-render keeps the same delivery
            wav = model.generate(job["text"])
            if model.sr != OUT_SR:
                wav = torchaudio.functional.resample(wav, model.sr, OUT_SR)
            sf.write(job["out"], wav.squeeze(0).cpu().float().numpy(), OUT_SR, subtype="PCM_16")
            send({"ok": True, "out": job["out"], "seconds": round(time.time() - t, 2),
                  "audio_seconds": round(wav.shape[-1] / OUT_SR, 2)})
        except Exception as exc:  # report and keep serving; the render decides whether to give up
            send({"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:300]}"})
    return 0


if __name__ == "__main__":
    sys.exit(main())
