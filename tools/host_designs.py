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

DESIGNS = {
    "1_hoodie_guy": "a cheerful young man anime host with messy dark-teal hair, round glasses pushed up on his head, "
                    "an oversized black hoodie with a small cherry-blossom pin, holding a glowing smartphone, grinning",
    "2_mysterious_girl": "a sly young woman anime host with silver bob hair and violet eyes, a long navy coat with gold "
                         "buttons, one finger raised to her lips like she is sharing a secret, a knowing smile",
    "3_senpai_student": "a confident upperclassman anime host in a dark school blazer with a loosened red tie, spiky "
                        "chestnut hair, one hand in his pocket, pointing at the viewer with a smirk",
    "4_fox_mascot": "a cute chibi anime fox spirit mascot with a fluffy white tail, wearing a tiny black headset and "
                    "a red scarf, big expressive eyes, excited pose with paws up",
    "5_storyteller": "a calm young storyteller anime host with long black hair tied back, a dark kimono-style jacket "
                     "over a modern shirt, holding an open glowing book, gentle mysterious smile",
    "6_gamer_girl": "an energetic young woman anime host with pink twin tails and cat-ear headphones, a cropped "
                    "jacket with neon trim, giving a thumbs up and a wink",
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
