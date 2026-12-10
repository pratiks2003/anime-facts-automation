"""Time a narration engine on the runner with the real Narrator (never posts anything).

Run by .github/workflows/chatterbox-test.yml ("Voice engine test"), or locally with VOICES_PYTHON / CHATTERBOX_PYTHON
pointing at the engine's venv:

    python -m tools.chatterbox_bench content/samples/one_piece_luffy.json --out out/ [--voice am_fenrir]
        [--engine qwen|pocket|chatterbox|edge]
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
    ap.add_argument("--engine", default="chatterbox", choices=("qwen", "pocket", "chatterbox", "edge"))
    ap.add_argument("--instruct", default="", help="Qwen only: optional delivery note")
    args = ap.parse_args()

    import soundfile as sf

    from video.tts import ChatterboxVoice, EdgeVoice, Narrator, PocketVoice, QwenVoice, to_srt, voiced_rms

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    scenes = json.loads(Path(args.script).read_text(encoding="utf-8"))["scenes"] + [NAMES]
    engine = {"qwen": lambda: QwenVoice.from_env(instruct=args.instruct), "pocket": PocketVoice.from_env,
              "chatterbox": ChatterboxVoice.from_env, "edge": EdgeVoice.from_env}[args.engine]()
    narrator = Narrator(**{args.engine: engine})
    t0 = time.time()
    narration = narrator.narrate(scenes, voice=args.voice, speed=1.1)
    wall = time.time() - t0
    tag = f"{args.engine}-{args.voice}"
    sf.write(out / f"narration-{tag}.wav", narration.audio, narration.sample_rate)
    (out / f"captions-{tag}.srt").write_text(to_srt(narration.scenes), encoding="utf-8")
    report = {"engine_asked": args.engine, "backend": narrator.backend, "voice": narrator.voice_used,
              "cpus": os.cpu_count(), "audio_seconds": round(narration.duration, 1), "narrate_wall_seconds": round(wall, 1),
              "voiced_rms": round(voiced_rms(narration.audio), 4), "skipped": narrator.skipped}
    if hasattr(engine, "synth_seconds"):
        report.update(synth_seconds=round(engine.synth_seconds, 1), engine_audio_seconds=round(engine.audio_seconds, 1),
                      load_seconds=round(engine.load_seconds, 1), budget_used_seconds=round(engine.elapsed(), 1),
                      seconds_per_audio_second=round(engine.synth_seconds / engine.audio_seconds, 2)
                      if engine.audio_seconds else None)
    print(json.dumps(report, indent=2))
    (out / f"timings-{tag}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
