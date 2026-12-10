"""Time a narration engine (edge or chatterbox) on the runner with the real Narrator (never posts anything).

Run by .github/workflows/chatterbox-test.yml, or locally with CHATTERBOX_PYTHON pointing at a chatterbox venv:

    python -m tools.chatterbox_bench content/samples/one_piece_luffy.json --out out/ [--voice am_fenrir] [--engine edge]
"""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

NAMES = {"role": "fact", "headline": "names",
         "narration": "Rukia Kuchiki trained under Yoruichi, while Shikamaru watched the whole fight."}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("script")
    ap.add_argument("--out", default="out")
    ap.add_argument("--voice", default="am_fenrir")
    ap.add_argument("--engine", default="chatterbox", choices=("chatterbox", "edge"))
    args = ap.parse_args()

    import soundfile as sf

    from video.tts import ChatterboxVoice, EdgeVoice, Narrator, to_srt

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    scenes = json.loads(Path(args.script).read_text(encoding="utf-8"))["scenes"] + [NAMES]
    cb = ChatterboxVoice.from_env() if args.engine == "chatterbox" else None
    narrator = Narrator(chatterbox=cb, edge=EdgeVoice.from_env() if args.engine == "edge" else None)
    t0 = time.time()
    narration = narrator.narrate(scenes, voice=args.voice, speed=1.1)
    wall = time.time() - t0
    sf.write(out / f"narration-{args.engine}-{args.voice}.wav", narration.audio, narration.sample_rate)
    (out / f"captions-{args.engine}-{args.voice}.srt").write_text(to_srt(narration.scenes), encoding="utf-8")
    report = {"backend": narrator.backend, "voice": narrator.voice_used, "cpus": os.cpu_count(),
              "audio_seconds": round(narration.duration, 1), "narrate_wall_seconds": round(wall, 1)}
    if cb is not None:
        report.update(chatterbox_synth_seconds=round(cb.synth_seconds, 1), chatterbox_audio_seconds=round(cb.audio_seconds, 1),
                      chatterbox_load_seconds=round(cb.load_seconds, 1), budget_used_seconds=round(cb.elapsed(), 1),
                      seconds_per_audio_second=round(cb.synth_seconds / cb.audio_seconds, 2) if cb.audio_seconds else None)
    print(json.dumps(report, indent=2))
    (out / f"timings-{args.engine}-{args.voice}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
