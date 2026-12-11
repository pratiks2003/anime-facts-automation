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

STYLE = ("original character design, anime illustration, cel shading, bold ink line art, dark moody night palette, "
         "near-black navy background, hot pink (#FF5FAE) and white as the only accent colors, pink rim light, "
         "mysterious secret-keeper vibe, cinematic shadows, upper body, high quality, no text, no logo, "
         "not based on any existing character")

DESIGNS = {  # round 3 (owner: "doesn't follow our page theme"): the page is dark, white + hot pink, "secrets"
    "1_the_whisper": "a hooded figure whose face is hidden in shadow except glowing hot pink eyes and a sly grin, "
                     "one gloved finger raised to the lips, black hoodie with pink drawstrings",
    "2_living_shadow": "a cute living shadow creature, a pure black silhouette blob with two big glowing pink eyes and "
                       "a wide white toothy grin, small horns of smoke, leaning in as if telling a secret",
    "3_half_mask_senpai": "a young man wearing a cracked white half fox mask with pink markings over one side of his "
                          "face, the visible eye winking, black high-collar coat lined in hot pink, messy white hair",
    "4_secret_letter": "a cool young woman with black hair and a single hot pink streak, black school uniform, holding "
                       "up a sealed black envelope with a pink wax seal shaped like the letter S, smirking",
    "5_neon_alley": "a young man leaning on a wall in a rainy dark alley lit by a pink neon sign, hood down, earpiece, "
                    "half his face in shadow, glancing sideways as if he knows something",
    "6_shadow_cat": "a sleek black anime cat with glowing pink eyes and a pink scarf, sitting on a stack of old "
                    "sealed files in the dark, tail curled like a question mark, smug look",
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
