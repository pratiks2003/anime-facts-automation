"""Local CPU drawing worker. Runs in its OWN venv (.venv-localdraw), called by video/localdraw.LocalImageGenerator.

optimum-intel caps transformers below 5.16, which needs tokenizers <= 0.23.0, and the render pins tokenizers 0.23.3
(the CLIP inspector and faster-whisper), so the drawing stack lives in a separate environment and talks over
stdin/stdout:

  stdin, one JSON object per line:   {"prompt": "...", "seed": 7, "out": "/tmp/x.png", "width": 512, "height": 912,
                                      "steps": 4}
  stdout, one JSON object per line:  {"ready": true, "load_seconds": 31.2}                        (once, after loading)
                                     {"ok": true, "out": "...", "seconds": 14.3}
                                     {"ok": false, "error": "..."}

Model (downloads from Hugging Face without a login or token):
  Meina/MeinaMix_V11                 anime fine-tune of Stable Diffusion 1.5     license: CreativeML OpenRAIL-M
  latent-consistency/lcm-lora-sdv1-5 LCM-LoRA: 4 steps instead of ~30           license: openrail++
The LoRA is fused into the model and the result exported to OpenVINO IR once (--prepare); reel.yml keeps that folder
in the Actions cache. OpenVINO was 1.3-2.5x faster than PyTorch on the same runner (local-draw-test.yml, 10 Dec).

Only the standard library and the venv's packages are imported here: never the project's own modules.
Usage: .venv-localdraw/bin/python -I video/localdraw_worker.py --model-dir ~/.cache/localdraw [--prepare]
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

BASE = "Meina/MeinaMix_V11"
LCM_LORA = "latent-consistency/lcm-lora-sdv1-5"
OV_DIR = "meinamix-lcm-ov"


def prepare(model_dir: Path) -> Path:
    """Download, fuse the LCM-LoRA, export to OpenVINO IR with FP16-compressed weights (~2 GB). Idempotent."""
    target = model_dir / OV_DIR
    if (target / "model_index.json").exists():
        return target
    import openvino as ov
    import torch
    from diffusers import StableDiffusionPipeline
    from optimum.intel import OVStableDiffusionPipeline

    t0 = time.time()
    with tempfile.TemporaryDirectory() as tmp:
        fused = Path(tmp) / "fused"
        pipe = StableDiffusionPipeline.from_pretrained(BASE, torch_dtype=torch.float32, safety_checker=None,
                                                       requires_safety_checker=False)
        pipe.load_lora_weights(LCM_LORA)
        pipe.fuse_lora()
        pipe.unload_lora_weights()
        pipe.save_pretrained(fused)
        del pipe
        staging = model_dir / (OV_DIR + ".tmp")
        shutil.rmtree(staging, ignore_errors=True)
        OVStableDiffusionPipeline.from_pretrained(fused, export=True, compile=False).save_pretrained(staging)
    # Weights stored as FP16 halve the cache (4 GB -> 2 GB); the CPU decompresses them at load, so the maths and
    # the pictures are the same as the benchmarked FP32 export.
    core = ov.Core()
    for xml in staging.rglob("*.xml"):
        model = core.read_model(xml)
        tmp_xml = xml.with_suffix(".fp16.xml")
        ov.save_model(model, tmp_xml, compress_to_fp16=True)
        del model
        xml.unlink()
        xml.with_suffix(".bin").unlink(missing_ok=True)
        tmp_xml.rename(xml)
        tmp_xml.with_suffix(".bin").rename(xml.with_suffix(".bin"))
    staging.rename(target)
    print(f"[localdraw] prepared {target} in {time.time() - t0:.0f}s", file=sys.stderr)
    return target


def load(model_dir: Path):
    from diffusers import LCMScheduler
    from optimum.intel import OVStableDiffusionPipeline

    pipe = OVStableDiffusionPipeline.from_pretrained(prepare(model_dir), compile=False)
    pipe.scheduler = LCMScheduler.from_config(pipe.scheduler.config)
    pipe.compile()
    pipe.set_progress_bar_config(disable=True)
    return pipe


def main() -> int:
    proto = sys.stdout
    sys.stdout = sys.stderr  # library prints must never corrupt the protocol
    args = sys.argv[1:]
    default_dir = Path.home() / ".cache" / "localdraw"
    model_dir = Path(args[args.index("--model-dir") + 1]).expanduser() if "--model-dir" in args else default_dir
    t0 = time.time()
    if "--prepare" in args:
        print(prepare(model_dir), file=sys.stderr)
        return 0
    import torch

    def send(obj: dict) -> None:
        proto.write(json.dumps(obj) + "\n")
        proto.flush()

    try:
        pipe = load(model_dir)
    except Exception as exc:
        send({"ready": False, "error": f"{type(exc).__name__}: {str(exc)[:300]}"})
        return 1
    send({"ready": True, "load_seconds": round(time.time() - t0, 2), "cpus": os.cpu_count()})
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            job = json.loads(line)
            t = time.time()
            image = pipe(prompt=job["prompt"], width=int(job["width"]), height=int(job["height"]),
                         num_inference_steps=int(job.get("steps", 4)), guidance_scale=1.0,
                         generator=torch.Generator("cpu").manual_seed(int(job.get("seed", 0)))).images[0]
            image.save(job["out"])
            send({"ok": True, "out": job["out"], "seconds": round(time.time() - t, 2)})
        except Exception as exc:  # report and keep serving; the render decides whether to give up
            send({"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:300]}"})
    return 0


if __name__ == "__main__":
    sys.exit(main())
