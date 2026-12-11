"""Candidate designs for the channel's host persona "Senpai" (owner, 11 Dec 2026: "put our own persona that tells the
story"). One-off: draws a few ORIGINAL anime-style host designs with Cloudflare Workers AI (free plan) into
output/host_designs/ for the owner to choose from. Anime style on purpose: Meta's AI labelling page says art that looks
hand-drawn or animated does not need the AI-person label.

    python -m tools.host_designs
"""

from __future__ import annotations

import sys
from pathlib import Path

from video.imagegen import CloudflareImageGenerator

STYLE = ("original character design, anime illustration, clean cel shading, bold line art, vibrant colors, upper body, "
         "facing the viewer, friendly confident expression, plain light gradient background, high quality, "
         "no text, no logo, not based on any existing character")

DESIGNS = {  # round 2 (owner: "out of the box personas"): each has a gimmick and a voice
    "1_spoiler_ghost": "a small cute anime ghost girl floating, translucent pale-blue body fading into a wispy tail, "
                       "short white hair with a tiny film-reel hair clip, one finger to her lips, mischievous smile",
    "2_ink_spirit": "an anime character made of living black ink brush strokes, half-sketched with unfinished pencil "
                    "lines at the edges, glowing amber eyes, holding a giant calligraphy brush, playful grin",
    "3_retired_villain": "a dramatic retired anime final boss with a tattered purple cape, one broken horn, long silver "
                         "hair, sitting relaxed with a cup of tea, smug unimpressed expression",
    "4_delivery_robot": "a tiny cute delivery robot shaped like a cardboard box with a small screen for a face showing "
                        "happy pixel eyes, little antenna, short legs, carrying a glowing film canister",
    "5_cat_detective": "an anime cat detective standing upright, wearing a deerstalker cap and a small trench coat, "
                       "holding a magnifying glass and a case file folder, sly confident smirk",
    "6_light_shadow_twins": "anime twins side by side, a cheerful girl in white and gold with light hair and a calm "
                            "boy in black and violet with dark hair, back to back, he grins mischievously and she "
                            "covers his mouth with her hand",
}


def main() -> int:
    gen = CloudflareImageGenerator.from_env()
    if gen is None:
        print("no Cloudflare credentials (CF_ACCOUNT_ID / CF_API_TOKEN)", file=sys.stderr)
        return 1
    out = Path("output/host_designs")
    out.mkdir(parents=True, exist_ok=True)
    for name, look in DESIGNS.items():
        for seed in (11, 29):
            try:
                path, model = gen.generate(f"{look}, {STYLE}", out / "cache", size=(768, 1024), seed=seed,
                                           prefer="@cf/black-forest-labs/flux-2-klein-4b")
                target = out / f"{name}_s{seed}.jpg"
                target.write_bytes(Path(path).read_bytes())
                print(f"{target} ({model})")
            except Exception as exc:
                print(f"{name} seed {seed}: {type(exc).__name__}: {str(exc)[:160]}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
