"""IndexTTS-2 narration worker (bilibili IndexTeam, bilibili model licence). Runs in its OWN venv (.venv-indextts).

IndexTTS-2 pins Python <3.12, torch 2.8, transformers 4.52 and numpy 2.2, which clash with the render's own
dependencies, so it lives in a separate environment and talks to the caller over stdin/stdout, like
video/chatterbox_worker.py and video/voice_worker.py. Zero-shot voice cloning from a reference clip, delivery from a
plain-English emotion description (IndexTTS-2's emo_text mode, turned into an 8-value emotion vector by its bundled
Qwen 0.6B emotion model), CPU only.

  stdin, one JSON object per line:
      {"text": "...", "ref": "assets/voices/am_fenrir.flac", "out": "/tmp/x.wav", "seed": 7,
       "emo_text": "tense, hushed storyteller", "emo_alpha": 0.6}
      emo_text, emo_alpha (0..1, default 0.6), emo_vector (8 floats, instead of emo_text) and out are optional;
      without out the WAV goes to a temp file whose path is in the reply. Speed knobs, IndexTeam's defaults if absent:
      num_beams (GPT beam search, 3) and diffusion_steps (s2mel flow-matching steps, 25).
  stdout, one JSON object per line:
      {"ready": true, "sr": 24000, "load_seconds": 41.2, "threads": 4, "peak_rss_mb": 7100}       (once, after loading)
      {"ok": true, "out": "...", "seconds": 120.4, "audio_seconds": 24.1, "emo_vector": [...], "peak_rss_mb": 9000}
      {"ok": false, "error": "..."}

Only the standard library and the venv's packages are imported here: never the project's own modules.
Usage: <indextts venv>/bin/python -I video/indextts_worker.py [--download]   (--download: fetch the model and exit)
Model folder: $INDEXTTS_MODEL_DIR (default ~/.cache/tts/indextts2).
"""

from __future__ import annotations

import json
import os
import random
import resource
import sys
import tempfile
import time

OUT_SR = 24000  # the render pipeline's sample rate (video/tts.SAMPLE_RATE)
REPO_ID = "IndexTeam/IndexTTS-2"
REVISION = "740dcaff396282ffb241903d150ac011cd4b1ede"  # pinned model snapshot
MODEL_DIR = os.path.expanduser(os.getenv("INDEXTTS_MODEL_DIR", "~/.cache/tts/indextts2"))
# Only what inference reads: skips the README/licence images. gpt.pth 3.5 GB, s2mel.pth 1.2 GB, Qwen emotion 1.2 GB.
FILES = ["config.yaml", "bpe.model", "gpt.pth", "s2mel.pth", "wav2vec2bert_stats.pt", "feat1.pt", "feat2.pt",
         "qwen0.6bemo4-merge/*", "LICENSE*"]
# w2v-bert-2.0: the safetensors weights only (skips the 2.3 GB conformer_shaw.pt duplicate).
W2V_FILES = ["config.json", "preprocessor_config.json", "model.safetensors"]
DEFAULT_NUM_BEAMS = 3  # IndexTeam's defaults; fewer = faster on CPU, at some cost in quality
DEFAULT_DIFFUSION_STEPS = 25
DEFAULT_EMO_ALPHA = 0.6  # IndexTeam's advice for text-driven emotion: 0.6 or lower sounds natural


def peak_rss_mb() -> int:
    return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)  # Linux reports KB


def download() -> str:
    os.environ.setdefault("USE_MODELSCOPE", "false")  # GitHub runners reach Hugging Face directly
    from huggingface_hub import snapshot_download

    token = os.getenv("HF_TOKEN") or None
    snapshot_download(repo_id=REPO_ID, revision=REVISION, allow_patterns=FILES, local_dir=MODEL_DIR, token=token)
    w2v_dir = os.path.join(MODEL_DIR, "hf_cache", "w2v-bert-2.0")
    if not os.path.isfile(os.path.join(w2v_dir, "model.safetensors")):
        snapshot_download(repo_id="facebook/w2v-bert-2.0", allow_patterns=W2V_FILES, local_dir=w2v_dir, token=token)
    from indextts.utils.model_download import ensure_models_available

    ensure_models_available(MODEL_DIR)  # MaskGCT semantic codec, CAMPPlus, BigVGAN generator (single files)
    return MODEL_DIR


def load_model():
    os.environ.setdefault("USE_MODELSCOPE", "false")
    import torch

    torch.set_num_threads(os.cpu_count() or 4)
    from indextts.infer_v2 import IndexTTS2
    from indextts.utils.model_download import ensure_models_available

    aux = ensure_models_available(MODEL_DIR)
    return IndexTTS2(cfg_path=os.path.join(MODEL_DIR, "config.yaml"), model_dir=MODEL_DIR, use_fp16=False,
                     device="cpu", use_cuda_kernel=False, use_deepspeed=False, use_qwen_emo=True, aux_paths=aux)


def main() -> int:
    proto = sys.stdout
    sys.stdout = sys.stderr  # library prints must never corrupt the protocol
    t0 = time.time()
    if "--download" in sys.argv:
        print(f"[indextts] model at {download()} in {time.time() - t0:.1f}s", file=sys.stderr)
        return 0
    model = load_model()

    import numpy as np
    import soundfile as sf  # a librosa dependency, so always in the indextts venv
    import torch
    import torchaudio

    def send(obj: dict) -> None:
        proto.write(json.dumps(obj) + "\n")
        proto.flush()

    # infer() hard-codes 25 diffusion steps; route the job's value into the flow-matching decoder instead.
    steps = [DEFAULT_DIFFUSION_STEPS]
    cfm = model.s2mel.models["cfm"]
    cfm_inference = cfm.inference

    def inference_with_steps(mu, x_lens, prompt, style, f0, n_timesteps, *args, **kwargs):
        return cfm_inference(mu, x_lens, prompt, style, f0, steps[0], *args, **kwargs)

    cfm.inference = inference_with_steps

    send({"ready": True, "sr": OUT_SR, "load_seconds": round(time.time() - t0, 2), "threads": torch.get_num_threads(),
          "peak_rss_mb": peak_rss_mb()})
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            job = json.loads(line)
            t = time.time()
            seed = int(job.get("seed", 0))  # sampling is random: a re-render keeps the same delivery
            random.seed(seed)
            np.random.seed(seed)
            torch.manual_seed(seed)
            steps[0] = int(job.get("diffusion_steps", DEFAULT_DIFFUSION_STEPS))
            emo_vector = job.get("emo_vector")
            if emo_vector is None and job.get("emo_text"):
                # What infer(use_emo_text=True, emo_text=...) does internally; done here so the reply shows the vector.
                emo_vector = list(model.qwen_emo.inference(job["emo_text"]).values())
            sr, pcm = model.infer(spk_audio_prompt=job["ref"], text=job["text"], output_path=None,
                                  emo_vector=emo_vector, emo_alpha=float(job.get("emo_alpha", DEFAULT_EMO_ALPHA)),
                                  use_random=False, verbose=False,
                                  num_beams=int(job.get("num_beams", DEFAULT_NUM_BEAMS)))
            wav = torch.from_numpy(np.asarray(pcm, dtype=np.float32).reshape(-1) / 32768.0)
            if sr != OUT_SR:
                wav = torchaudio.functional.resample(wav, sr, OUT_SR)
            out = job.get("out") or tempfile.mkstemp(suffix=".wav", prefix="indextts-")[1]
            sf.write(out, wav.numpy(), OUT_SR, subtype="FLOAT")  # float: a quiet voice keeps its detail for levelling
            send({"ok": True, "out": out, "seconds": round(time.time() - t, 2),
                  "audio_seconds": round(wav.shape[-1] / OUT_SR, 2),
                  "emo_vector": [round(float(x), 4) for x in emo_vector] if emo_vector is not None else None,
                  "peak_rss_mb": peak_rss_mb()})
        except Exception as exc:  # report and keep serving; the caller decides whether to give up
            send({"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:300]}"})
    return 0


if __name__ == "__main__":
    sys.exit(main())
