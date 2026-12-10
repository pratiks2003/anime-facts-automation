"""Narration worker for Qwen3-TTS (Alibaba Qwen, Apache-2.0) and Kyutai Pocket TTS (code MIT, model CC-BY-4.0).

Runs in its OWN venv (.venv-voices, requirements-voices.txt), called by video/tts.QwenVoice and video/tts.PocketVoice.
Both engines want torch and a transformers/huggingface-hub mix that clashes with the render's own dependencies, so
they live in a separate environment and talk to the render over stdin/stdout, like video/chatterbox_worker.py:

  stdin, one JSON object per line:   {"text": "...", "speaker": "Ryan", "out": "/tmp/x.wav", "seed": 7, "instruct": ""}
  stdout, one JSON object per line:  {"ready": true, "sr": 24000, "load_seconds": 9.1}            (once, after loading)
                                     {"ok": true, "out": "...", "seconds": 4.2, "audio_seconds": 3.1}
                                     {"ok": false, "error": "..."}

Only the standard library and the venv's packages are imported here: never the project's own modules.
Usage: <voices venv>/bin/python -I video/voice_worker.py --engine qwen|pocket [--download]
       (--download: fetch the model into the Hugging Face cache, load it once and exit)
"""

from __future__ import annotations

import json
import os
import sys
import time

OUT_SR = 24000  # the render pipeline's sample rate (video/tts.SAMPLE_RATE)
QWEN_MODEL = "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice"


class Qwen:
    def __init__(self):
        import torch
        from qwen_tts import Qwen3TTSModel

        self.torch = torch
        self.model = Qwen3TTSModel.from_pretrained(QWEN_MODEL, device_map="cpu", dtype=torch.float32)

    def speak(self, job: dict):
        self.torch.manual_seed(int(job.get("seed", 0)))  # sampling is random: a re-render keeps the same delivery
        wavs, sr = self.model.generate_custom_voice(text=job["text"], language="English", speaker=job["speaker"],
                                                    instruct=(job.get("instruct") or None))
        return wavs[0], sr


class Pocket:
    def __init__(self):
        import torch
        from pocket_tts import TTSModel

        self.torch = torch
        self.model = TTSModel.load_model()
        self.states = {}

    def speak(self, job: dict):
        self.torch.manual_seed(int(job.get("seed", 0)))
        voice = job["speaker"]
        if voice not in self.states:  # the voice's prompt state: built once, reused for every scene
            self.states[voice] = self.model.get_state_for_audio_prompt(voice)
        audio = self.model.generate_audio(self.states[voice], job["text"])
        return audio.cpu().float().numpy(), self.model.sample_rate


ENGINES = {"qwen": Qwen, "pocket": Pocket}


def main() -> int:
    proto = sys.stdout
    sys.stdout = sys.stderr  # library prints must never corrupt the protocol
    engine = sys.argv[sys.argv.index("--engine") + 1] if "--engine" in sys.argv else "qwen"
    t0 = time.time()
    import torch

    torch.set_num_threads(os.cpu_count() or 4)
    model = ENGINES[engine]()
    if "--download" in sys.argv:
        print(f"[{engine}] model loaded in {time.time() - t0:.1f}s", file=sys.stderr)
        return 0

    import numpy as np
    import soundfile as sf  # a qwen-tts dependency, so always in the voices venv

    def send(obj: dict) -> None:
        proto.write(json.dumps(obj) + "\n")
        proto.flush()

    send({"ready": True, "sr": OUT_SR, "load_seconds": round(time.time() - t0, 2), "threads": torch.get_num_threads()})
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            job = json.loads(line)
            t = time.time()
            wav, sr = model.speak(job)
            wav = np.asarray(wav, dtype=np.float32).reshape(-1)
            if sr != OUT_SR:  # linear resample; both engines speak at 24 kHz already, this is a guard
                idx = np.linspace(0, len(wav) - 1, int(len(wav) * OUT_SR / sr))
                wav = np.interp(idx, np.arange(len(wav)), wav).astype(np.float32)
            sf.write(job["out"], wav, OUT_SR, subtype="FLOAT")  # float: a quiet voice keeps its detail for levelling
            send({"ok": True, "out": job["out"], "seconds": round(time.time() - t, 2),
                  "audio_seconds": round(len(wav) / OUT_SR, 2)})
        except Exception as exc:  # report and keep serving; the render decides whether to give up
            send({"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:300]}"})
    return 0


if __name__ == "__main__":
    sys.exit(main())
