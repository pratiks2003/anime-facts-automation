"""Narration engines (10 Dec): Edge TTS first, then Chatterbox Turbo, then Kokoro; Aura only when switched on.

One Reel is always voiced by one engine. Neither Edge nor Chatterbox is ever reached here: both are faked.
"""

import json
import os
import queue
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from video import tts
from video.tts import (CHATTERBOX_REFERENCES, EDGE_VOICES, PROVIDER_CHAIN, ChatterboxVoice, EdgeVoice, Narrator,
                       VoiceTooSlow, voice_gender, voice_provider)

SCENES = [{"role": "hook", "headline": "h", "narration": "Rukia trained hard. Then she won."},
          {"role": "fact", "headline": "f", "narration": "Yoruichi watched."},
          {"role": "outro", "headline": "o", "narration": "Follow for more."}]


class FakeKokoro:
    def __init__(self):
        self.calls = []
        self.tokenizer = mock.Mock(phonemize=lambda t, lang: t)

    def create(self, text, voice, speed, **kw):
        self.calls.append((text, voice))
        return np.ones(4800, dtype=np.float32) * 0.3, 24000


class FakeChatterbox:
    """Stands in for ChatterboxVoice inside Narrator."""

    def __init__(self, fail_on=None, exc=RuntimeError("boom")):
        self.calls, self.closed, self.fail_on, self.exc = [], 0, fail_on, exc

    def synthesize(self, text, voice):
        self.calls.append((text, voice))
        if self.fail_on is not None and len(self.calls) >= self.fail_on:
            raise self.exc
        return np.ones(7200, dtype=np.float32) * 0.4

    def close(self):
        self.closed += 1

    def elapsed(self):
        return 1.0

    def summary(self):
        return "ok"


def narrator(**kw):
    n = Narrator(**kw)
    n.respell = {"Rukia": "Roo-kee-ah"}
    kokoro = FakeKokoro()
    n._kokoro = kokoro
    n._model_file = n._voices_file = Path(__file__)  # exists: no model download in tests
    return n, kokoro


@mock.patch("video.tts.time_passage", lambda text, audio, sr, offset: [])
class ProviderOrderTests(unittest.TestCase):
    def test_chatterbox_first_kokoro_untouched(self):
        cb = FakeChatterbox()
        n, kokoro = narrator(chatterbox=cb)
        out = n.narrate(SCENES, voice="am_fenrir")
        self.assertEqual(n.backend, "chatterbox")
        self.assertEqual(len(cb.calls), 3)  # one take per scene
        self.assertEqual(kokoro.calls, [])
        self.assertEqual(cb.closed, 1)  # the worker is shut down after the Reel
        self.assertEqual(out.sample_rate, 24000)
        self.assertGreater(out.duration, 0)

    def test_chatterbox_gets_text_respelling_only(self):
        cb = FakeChatterbox()
        n, _ = narrator(chatterbox=cb)
        n.narrate(SCENES, voice="am_fenrir")
        self.assertIn("Roo-kee-ah trained hard.", cb.calls[0][0])
        self.assertNotIn("ˈ", cb.calls[0][0])  # no Kokoro phonemes

    def test_error_moves_whole_reel_to_kokoro(self):
        cb = FakeChatterbox(fail_on=2)  # dies on the second scene
        n, kokoro = narrator(chatterbox=cb)
        out = n.narrate(SCENES, voice="af_heart")
        self.assertEqual(n.backend, "kokoro")
        self.assertEqual(n.voice_used, "af_heart")
        self.assertEqual(len(kokoro.calls), 3)  # every scene again, never a mixed-voice Reel
        self.assertTrue(all(v == "af_heart" for _, v in kokoro.calls))
        self.assertEqual(cb.closed, 1)
        self.assertGreater(out.duration, 0)

    def test_budget_moves_whole_reel_to_kokoro(self):
        cb = FakeChatterbox(fail_on=1, exc=VoiceTooSlow("over budget"))
        n, kokoro = narrator(chatterbox=cb)
        n.narrate(SCENES, voice="am_fenrir")
        self.assertEqual(n.backend, "kokoro")
        self.assertEqual(len(kokoro.calls), 3)

    def test_no_chatterbox_means_kokoro(self):
        n, kokoro = narrator()
        n.narrate(SCENES, voice="am_fenrir")
        self.assertEqual(n.backend, "kokoro")
        self.assertEqual(len(kokoro.calls), 3)

    def test_aura_when_switched_on_leads_then_chatterbox(self):
        aura = mock.Mock()
        aura.synthesize.side_effect = RuntimeError("429 daily allocation")
        cb = FakeChatterbox()
        n, kokoro = narrator(aura=aura, chatterbox=cb)
        n.narrate(SCENES, voice="af_heart")
        self.assertEqual(aura.synthesize.call_count, 1)  # no per-sentence retries on a dead Aura
        self.assertIn(aura.synthesize.call_args[0][1], tts.AURA_FEMALE)  # same gender as af_heart
        self.assertEqual(n.backend, "chatterbox")
        self.assertEqual(kokoro.calls, [])


class SwitchTests(unittest.TestCase):
    def test_aura_off_by_default(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("VOICE_PROVIDER", None)
            self.assertEqual(voice_provider({}), "edge")
            self.assertEqual(voice_provider(None), "edge")
            self.assertEqual(voice_provider({"voice_provider": "robot"}), "edge")
            channel = json.loads((tts.PROJECT_ROOT / "channel.json").read_text())
            self.assertEqual(voice_provider(channel), "edge")
            self.assertEqual(PROVIDER_CHAIN["edge"], ("edge", "chatterbox"))  # then Kokoro
            self.assertNotIn("aura", PROVIDER_CHAIN["edge"])

    def test_aura_can_be_switched_back_on(self):
        os.environ.pop("VOICE_PROVIDER", None)
        self.assertEqual(voice_provider({"voice_provider": "aura"}), "aura")
        with mock.patch.dict(os.environ, {"VOICE_PROVIDER": "Aura"}):
            self.assertEqual(voice_provider({"voice_provider": "chatterbox"}), "aura")
        with mock.patch.dict(os.environ, {"VOICE_PROVIDER": "kokoro"}):
            self.assertEqual(voice_provider({}), "kokoro")

    def test_from_env_without_venv_is_none(self):
        with mock.patch.dict(os.environ, {"CHATTERBOX_PYTHON": "/nonexistent/python"}):
            self.assertIsNone(ChatterboxVoice.from_env())


class ReferenceClipTests(unittest.TestCase):
    def test_gender_from_voice_name(self):
        self.assertEqual(voice_gender("am_fenrir"), "male")
        self.assertEqual(voice_gender("af_heart"), "female")
        self.assertEqual(voice_gender("bf_emma"), "female")
        self.assertEqual(voice_gender("luna"), "female")
        self.assertEqual(voice_gender("apollo"), "male")

    def test_clips_exist_and_are_long_enough(self):
        for gender, path in CHATTERBOX_REFERENCES.items():
            info = sf.info(str(path))
            self.assertGreater(info.duration, 5.0, path)  # Chatterbox refuses prompts of 5 s or less
            self.assertLess(info.duration, 20.0, path)

    def test_worker_imports_nothing_from_the_project(self):
        src = tts.CHATTERBOX_WORKER.read_text()
        self.assertNotIn("from video", src)
        self.assertNotIn("from .", src)


class FakeProc:
    """A chatterbox_worker.py that answers instantly with a short WAV."""

    def __init__(self, sr=24000, ready=True):
        self.jobs, self.out = [], queue.Queue()
        self.sr = sr
        self.killed = False
        if ready:
            self.out.put(json.dumps({"ready": True, "sr": 24000, "load_seconds": 3.0, "threads": 4}) + "\n")
        proc = self

        class Stdin:
            def write(self, line):
                job = json.loads(line)
                proc.jobs.append(job)
                sf.write(job["out"], np.ones(proc.sr, dtype=np.float32) * 0.2, proc.sr)
                proc.out.put(json.dumps({"ok": True, "out": job["out"], "seconds": 2.0, "audio_seconds": 1.0}) + "\n")

            def flush(self):
                pass

            def close(self):
                proc.out.put(None)

        class Stdout:
            def __iter__(self):
                while True:
                    line = proc.out.get()
                    if line is None:
                        return
                    yield line

        self.stdin, self.stdout = Stdin(), Stdout()

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.killed = True


class ChatterboxVoiceTests(unittest.TestCase):
    def make(self, proc, clock=None, budget=480.0):
        return ChatterboxVoice("/fake/python", budget=budget, popen=lambda *a, **k: proc, clock=clock)

    def test_reference_clip_follows_voice_gender(self):
        proc = FakeProc()
        cb = self.make(proc)
        audio = cb.synthesize("Hello there.", "af_heart")
        cb.synthesize("Hello again.", "am_fenrir")
        cb.close()
        self.assertTrue(proc.jobs[0]["ref"].endswith("af_heart.flac"))
        self.assertTrue(proc.jobs[1]["ref"].endswith("am_fenrir.flac"))
        self.assertEqual(len(audio), 24000)
        self.assertEqual(cb.audio_seconds, 2.0)

    def test_resamples_to_pipeline_rate(self):
        cb = self.make(FakeProc(sr=16000))
        audio = cb.synthesize("Hello there.", "am_fenrir")
        cb.close()
        self.assertEqual(len(audio), 24000)  # one second at 24 kHz

    def test_time_budget_raises(self):
        now = [0.0]
        proc = FakeProc()
        orig = proc.stdin.write

        def slow_write(line):
            now[0] += 60.0
            orig(line)

        proc.stdin.write = slow_write
        cb = self.make(proc, clock=lambda: now[0], budget=100.0)
        cb.synthesize("One.", "am_fenrir")
        with self.assertRaises(VoiceTooSlow):
            cb.synthesize("Two.", "am_fenrir")
        cb.close()

    def test_render_work_between_scenes_does_not_count(self):
        now = [0.0]
        cb = self.make(FakeProc(), clock=lambda: now[0], budget=100.0)
        cb.synthesize("One.", "am_fenrir")
        now[0] += 500.0  # aligning captions, not voicing
        cb.synthesize("Two.", "am_fenrir")
        self.assertLess(cb.elapsed(), 1.0)
        cb.close()

    def test_worker_that_never_gets_ready_times_out(self):
        cb = self.make(FakeProc(ready=False), budget=0.2)
        with self.assertRaises(VoiceTooSlow):
            cb.synthesize("One.", "am_fenrir")
        cb.close()

    def test_worker_error_is_raised(self):
        proc = FakeProc()

        def bad_write(line):
            proc.out.put(json.dumps({"ok": False, "error": "RuntimeError: nope"}) + "\n")

        proc.stdin.write = bad_write
        cb = self.make(proc)
        with self.assertRaises(RuntimeError):
            cb.synthesize("One.", "am_fenrir")
        cb.close()

    @mock.patch("video.tts.time_passage", lambda text, audio, sr, offset: [])
    def test_slow_worker_falls_back_to_kokoro_end_to_end(self):
        now = [0.0]
        proc = FakeProc()
        orig = proc.stdin.write

        def slow_write(line):
            now[0] += 200.0  # every scene costs 200 s: the third one is past a 480 s budget
            orig(line)

        proc.stdin.write = slow_write
        cb = self.make(proc, clock=lambda: now[0], budget=480.0)
        n, kokoro = narrator(chatterbox=cb)
        n.narrate(SCENES, voice="am_fenrir")
        self.assertEqual(n.backend, "kokoro")
        self.assertEqual(len(kokoro.calls), 3)


class FakeEdge:
    """Stands in for EdgeVoice inside Narrator."""

    def __init__(self, fail_on=None):
        self.calls, self.fail_on = [], fail_on

    def synthesize(self, text, voice, speed=1.1):
        self.calls.append((text, voice, speed))
        if self.fail_on is not None and len(self.calls) >= self.fail_on:
            raise RuntimeError("Edge audio too short")
        return np.ones(9600, dtype=np.float32) * 0.5

    def summary(self):
        return "ok"


@mock.patch("video.tts.time_passage", lambda text, audio, sr, offset: [])
class EdgeOrderTests(unittest.TestCase):
    def test_edge_first_then_nothing_else(self):
        edge, cb = FakeEdge(), FakeChatterbox()
        n, kokoro = narrator(edge=edge, chatterbox=cb)
        n.narrate(SCENES, voice="am_fenrir")
        self.assertEqual(n.backend, "edge")
        self.assertEqual(n.voice_used, "en-US-AndrewMultilingualNeural")
        self.assertEqual(len(edge.calls), 3)
        self.assertEqual(cb.calls, [])
        self.assertEqual(kokoro.calls, [])
        self.assertIn("Roo-kee-ah", edge.calls[0][0])  # text respelling, plain text

    def test_edge_failure_mid_reel_revoices_whole_reel_with_chatterbox(self):
        edge, cb = FakeEdge(fail_on=3), FakeChatterbox()  # dies on the last scene
        n, kokoro = narrator(edge=edge, chatterbox=cb)
        out = n.narrate(SCENES, voice="af_heart")
        self.assertEqual(n.backend, "chatterbox")
        self.assertEqual(len(cb.calls), 3)  # all three scenes again: no Edge audio survives
        self.assertEqual(kokoro.calls, [])
        self.assertEqual(len(n.skipped), 1)
        self.assertTrue(n.skipped[0].startswith("edge"))
        self.assertAlmostEqual(out.audio.max(), 0.9, places=3)
        # every scene's audio is Chatterbox's (0.4 level before normalising), none of Edge's (0.5)
        voiced = out.audio[np.abs(out.audio) > 0]
        self.assertEqual(len(np.unique(np.round(voiced, 4))), 1)

    def test_edge_and_chatterbox_fail_then_kokoro(self):
        n, kokoro = narrator(edge=FakeEdge(fail_on=1), chatterbox=FakeChatterbox(fail_on=2))
        n.narrate(SCENES, voice="am_fenrir")
        self.assertEqual(n.backend, "kokoro")
        self.assertEqual(len(kokoro.calls), 3)
        self.assertEqual([s.split(":")[0] for s in n.skipped], ["edge", "chatterbox"])

    def test_female_voice_maps_to_ava(self):
        n, _ = narrator(edge=FakeEdge())
        n.narrate(SCENES, voice="af_heart")
        self.assertEqual(n.voice_used, EDGE_VOICES["female"])


class FakeCommunicate:
    def __init__(self, payload=b"x" * 5000, delay=0.0, log=None):
        self.payload, self.delay, self.log = payload, delay, log if log is not None else []

    def __call__(self, text, voice, rate="+0%", **kw):
        self.log.append((text, voice, rate))
        outer = self

        class C:
            async def save(self, path):
                import asyncio
                if outer.delay:
                    await asyncio.sleep(outer.delay)
                Path(path).write_bytes(outer.payload)
        return C()


class EdgeVoiceTests(unittest.TestCase):
    def test_gender_rate_and_decode(self):
        comm = FakeCommunicate()
        edge = EdgeVoice(communicate=comm, decode=lambda p: np.ones(24000 * 2, dtype=np.float32))
        audio = edge.synthesize("Four short words here.", "af_heart", 1.1)
        self.assertEqual(len(audio), 48000)
        self.assertEqual(comm.log[0][1], "en-US-AvaMultilingualNeural")
        self.assertEqual(comm.log[0][2], "+0%")  # the house pace 1.1 is Edge's natural pace
        edge.synthesize("Four short words here.", "am_fenrir", 1.21)
        self.assertEqual(comm.log[1][1], "en-US-AndrewMultilingualNeural")
        self.assertEqual(comm.log[1][2], "+10%")

    def test_empty_audio_raises(self):
        edge = EdgeVoice(communicate=FakeCommunicate(payload=b""), decode=lambda p: np.ones(48000, dtype=np.float32))
        with self.assertRaises(RuntimeError):
            edge.synthesize("Hello there friend.", "am_fenrir")

    def test_short_audio_raises(self):
        edge = EdgeVoice(communicate=FakeCommunicate(), decode=lambda p: np.ones(2400, dtype=np.float32))
        with self.assertRaises(RuntimeError):
            edge.synthesize("This sentence has quite a lot of words in it for a tenth of a second.", "am_fenrir")

    def test_timeout_raises(self):
        edge = EdgeVoice(timeout=0.05, communicate=FakeCommunicate(delay=1.0),
                         decode=lambda p: np.ones(48000, dtype=np.float32))
        with self.assertRaises(Exception):
            edge.synthesize("Hello there friend.", "am_fenrir")

    def test_decode_audio_with_ffmpeg(self):
        import shutil
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg missing")
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "a.wav"
            sf.write(p, np.zeros(16000, dtype=np.float32), 16000)
            self.assertEqual(len(tts.decode_audio(p)), 24000)


class FeatureTagTests(unittest.TestCase):
    def test_engine_lands_in_scoreboard_features(self):
        from pipeline.run_reel import reel_features
        tags = reel_features({"scenes": [{"narration": "Hi."}]}, {}, 40.0, False, {}, "", "edge")
        self.assertIn("engine=edge", tags)


if __name__ == "__main__":
    unittest.main()
