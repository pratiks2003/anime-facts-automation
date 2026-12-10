"""Benchmark a LOCAL image generator on the GitHub Actions runner (CPU only, no GPU).

Run by .github/workflows/local-draw-test.yml. Draws a handful of portrait frames from scene prompts like the ones our
writers produce, times each, and writes the images plus timings.txt to the output folder.

Model: Meina/MeinaMix_V11 (anime fine-tune of Stable Diffusion 1.5, license CreativeML OpenRAIL-M) with
latent-consistency/lcm-lora-sdv1-5 (license openrail++) so it draws in ~6 steps instead of ~30. Both download from
Hugging Face without a login or token.

    python -m tools.local_draw_bench --backend torch|openvino --out out/ [--steps 6] [--taesd]
    python -m tools.local_draw_bench --production --out out/    (the Reel's own path: video/localdraw.py + worker)
"""

from __future__ import annotations

import argparse
import os
import time
from pathlib import Path

BASE = "Meina/MeinaMix_V11"
LCM_LORA = "latent-consistency/lcm-lora-sdv1-5"
TAESD = "madebyollin/taesd"
SIZE = (512, 912)       # 9:16-ish, multiples of 8; upscaled to the renderer's 896x1600
TARGET = (896, 1600)

# Scenery / object / mood shots - the kind we draw (characters are fetched, never drawn: owner, 9 Dec).
PROMPTS = [
    "A mysterious ancient mural in a giant's hall, a shadowy horned figure looming over Viking giants, Norse architecture",
    "A stormy sea at night, a small wooden ship tossed by huge waves, lightning splitting the sky",
    "A glowing anime-style TV screen in a dark room surrounded by floating anime posters",
    "A city rooftop at night, a lone silhouette watching a giant glowing screen over neon streets",
    "A cozy CD shop interior, warm lamps, shelves of records, music notes swirling in the air",
    "A dark magic grimoire floating open in a ruined stone chapel, purple runes glowing, dust in light beams",
]
LOOK = "anime key visual, cel shading, vibrant colors, dramatic cinematic lighting, detailed background"
NEGATIVE = "text, letters, watermark, logo, signature, speech bubble, lowres, blurry, worst quality, jpeg artifacts"


def load(backend: str, taesd: bool, cache: str):
    import torch
    from diffusers import LCMScheduler, StableDiffusionPipeline

    torch.set_num_threads(os.cpu_count() or 4)
    fused = Path(cache) / "meinamix-lcm-fused"
    if not (fused / "model_index.json").exists():
        pipe = StableDiffusionPipeline.from_pretrained(BASE, torch_dtype=torch.float32, safety_checker=None,
                                                       requires_safety_checker=False)
        pipe.load_lora_weights(LCM_LORA)
        pipe.fuse_lora()
        pipe.unload_lora_weights()
        pipe.to(torch.float16).save_pretrained(fused)  # half the size in the cache; loaded back as float32
        del pipe
    if backend == "torch":
        pipe = StableDiffusionPipeline.from_pretrained(fused, torch_dtype=torch.float32, safety_checker=None,
                                                       requires_safety_checker=False)
        if taesd:
            from diffusers import AutoencoderTiny
            pipe.vae = AutoencoderTiny.from_pretrained(TAESD, torch_dtype=torch.float32)
    else:
        from optimum.intel import OVStableDiffusionPipeline

        ov_dir = Path(cache) / "meinamix-lcm-ov"
        if not (ov_dir / "model_index.json").exists():
            OVStableDiffusionPipeline.from_pretrained(fused, export=True, compile=False,
                                                      torch_dtype=torch.float32).save_pretrained(ov_dir)
        pipe = OVStableDiffusionPipeline.from_pretrained(ov_dir, compile=False)
        if os.environ.get("OV_STATIC") == "1":
            # optimum doubles the UNet batch for classifier-free guidance; with guidance 1.0 we run batch 1
            pipe.reshape(batch_size=1, height=SIZE[1], width=SIZE[0], num_images_per_prompt=1)
        pipe.compile()
    pipe.scheduler = LCMScheduler.from_config(pipe.scheduler.config)
    return pipe


def production(out: Path) -> None:
    """Draw through LocalImageGenerator exactly as a Reel does (LOCAL_DRAW=1, venv worker, prepared model)."""
    from video.imagegen import build_prompt
    from video.localdraw import LocalImageGenerator

    gen = LocalImageGenerator.from_env()
    if gen is None:
        raise SystemExit("local drawing is not available (see the log above)")
    lines = [f"production path, cpus={os.cpu_count()}, budget={gen.budget_seconds:.0f}s"]
    for i, scene in enumerate(PROMPTS):
        t = time.time()
        path, model = gen.generate(build_prompt(scene, "One Piece"), out, seed=1000 + i)
        path.rename(out / f"frame{i + 1}.jpg")
        lines.append(f"frame {i + 1}: {time.time() - t:.1f}s{' (includes model load)' if i == 0 else ''} | {scene[:70]}")
        print(lines[-1], flush=True)
    lines.append(f"total used: {gen.used_seconds:.1f}s for {gen.frames} frames ({gen.slowest:.1f}s slowest)")
    print(lines[-1])
    (out / "timings.txt").write_text("\n".join(lines) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--production", action="store_true")
    ap.add_argument("--backend", default="torch", choices=["torch", "openvino"])
    ap.add_argument("--steps", type=int, default=6)
    ap.add_argument("--guidance", type=float, default=1.0)
    ap.add_argument("--taesd", action="store_true")
    ap.add_argument("--cache", default="models/localdraw")
    ap.add_argument("--out", default="out")
    args = ap.parse_args()

    from PIL import Image, ImageFilter

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if args.production:
        return production(out)
    lines = [f"backend={args.backend} steps={args.steps} guidance={args.guidance} taesd={args.taesd} "
             f"size={SIZE} cpus={os.cpu_count()}"]
    t0 = time.time()
    pipe = load(args.backend, args.taesd, args.cache)
    lines.append(f"load+prepare: {time.time() - t0:.1f}s")
    print(lines[-1], flush=True)

    kwargs = dict(width=SIZE[0], height=SIZE[1], num_inference_steps=args.steps, guidance_scale=args.guidance)
    if args.guidance > 1.0:
        kwargs["negative_prompt"] = NEGATIVE
    t = time.time()
    pipe(prompt="warm up, anime landscape", **{**kwargs, "num_inference_steps": 1})
    lines.append(f"warmup (1 step): {time.time() - t:.1f}s")
    print(lines[-1], flush=True)

    import torch

    times = []
    for i, scene in enumerate(PROMPTS):
        prompt = f"{scene}, {LOOK}"
        t = time.time()
        gen = torch.Generator("cpu").manual_seed(1000 + i)
        image = pipe(prompt=prompt, generator=gen, **kwargs).images[0]
        draw = time.time() - t
        image.save(out / f"frame{i + 1}_raw.png")
        t2 = time.time()
        big = image.convert("RGB").resize(TARGET, Image.LANCZOS).filter(ImageFilter.UnsharpMask(1.2, 60, 2))
        big.save(out / f"frame{i + 1}.jpg", quality=92)
        times.append(draw + time.time() - t2)
        lines.append(f"frame {i + 1}: {draw:.1f}s draw + {time.time() - t2:.2f}s upscale  | {scene[:70]}")
        print(lines[-1], flush=True)
    lines.append(f"mean per frame: {sum(times) / len(times):.1f}s  max: {max(times):.1f}s")
    lines.append(f"10-frame Reel: {sum(times) / len(times) * 10 / 60:.1f} min (+ load {lines[1]})")
    print("\n".join(lines[-2:]))
    (out / "timings.txt").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
