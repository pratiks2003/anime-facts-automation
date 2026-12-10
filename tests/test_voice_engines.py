"""Narration engines (10 Dec): Gemini TTS, then Qwen3-TTS, then Pocket TTS, then Chatterbox Turbo, then Kokoro; Edge and Aura only
when switched on.

One Reel is always voiced by one engine. No real engine is ever reached here: all of them are faked.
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

_TAKE_CHECK = mock.patch.object(tts, "check_take", lambda *a, **k: None)  # fake audio: the take check has its own tests


def setUpModule():
    _TAKE_CHECK.start()


def tearDownModule():
    _TAKE_CHECK.stop()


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
        self.assertIn("Rookeeah trained hard.", cb.calls[0][0])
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
    def test_gemini_leads_by_default_then_the_local_voices(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("VOICE_PROVIDER", None)
            self.assertEqual(voice_provider({}), "gemini")
            self.assertEqual(voice_provider(None), "gemini")
            self.assertEqual(voice_provider({"voice_provider": "robot"}), "gemini")
            channel = json.loads((tts.PROJECT_ROOT / "channel.json").read_text())
            self.assertEqual(voice_provider(channel), "gemini")
            self.assertEqual(PROVIDER_CHAIN["gemini"], ("gemini", "qwen", "pocket", "chatterbox"))  # then Kokoro
            self.assertEqual(PROVIDER_CHAIN["qwen"], ("qwen", "pocket", "chatterbox"))
            self.assertNotIn("aura", PROVIDER_CHAIN["gemini"])
            self.assertNotIn("edge", PROVIDER_CHAIN["gemini"])

    def test_edge_can_be_switched_back_on(self):
        os.environ.pop("VOICE_PROVIDER", None)
        self.assertEqual(voice_provider({"voice_provider": "edge"}), "edge")
        self.assertEqual(PROVIDER_CHAIN["edge"], ("edge", "qwen", "pocket", "chatterbox"))
        with mock.patch.dict(os.environ, {"VOICE_PROVIDER": "Edge"}):
            self.assertEqual(voice_provider({}), "edge")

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
        self.assertIn("Rookeeah", edge.calls[0][0])  # joined respelling (10 Dec: hyphens were read as separate words)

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


def speech_like(n, peak, seed=1):
    """Laplacian noise: about the 17-18 dB crest factor of real narration, so loudness maths behaves as on speech."""
    audio = np.random.default_rng(seed).laplace(size=n).astype(np.float32)
    return audio * (peak / float(np.abs(audio).max()))


class FakeLocal:
    """Stands in for QwenVoice / PocketVoice inside Narrator (same speakers() contract)."""

    def __init__(self, speakers, level=0.4, fail_on=None, exc=RuntimeError("boom")):
        self._speakers, self.level, self.fail_on, self.exc = speakers, level, fail_on, exc
        self.calls, self.closed = [], 0

    def speakers(self):
        return dict(self._speakers)

    def voice_label(self, voice):
        return self._speakers[voice_gender(voice)]

    def synthesize(self, text, voice):
        self.calls.append((text, voice))
        if self.fail_on is not None and len(self.calls) >= self.fail_on:
            raise self.exc
        return speech_like(9600, self.level)

    def close(self):
        self.closed += 1


def qwen_fake(**kw):
    return FakeLocal(tts.QWEN_SPEAKERS, **kw)


def pocket_fake(**kw):
    return FakeLocal(tts.POCKET_VOICES, **kw)


@mock.patch("video.tts.time_passage", lambda text, audio, sr, offset: [])
class LocalChainTests(unittest.TestCase):
    def test_male_chain_qwen_first(self):
        q, p, cb = qwen_fake(), pocket_fake(), FakeChatterbox()
        n, kokoro = narrator(qwen=q, pocket=p, chatterbox=cb)
        n.narrate(SCENES, voice="am_fenrir")
        self.assertEqual((n.backend, n.voice_used), ("qwen", "Ryan"))
        self.assertEqual(len(q.calls), 3)
        self.assertEqual((p.calls, cb.calls, kokoro.calls), ([], [], []))
        self.assertIn("Rookeeah trained hard.", q.calls[0][0])  # pronunciations go through apply_pronunciations
        self.assertEqual(n.credit, "")  # Apache-2.0: no credit line

    def test_female_chain_starts_at_pocket_eve(self):
        q, p, cb = qwen_fake(), pocket_fake(), FakeChatterbox()
        n, _ = narrator(qwen=q, pocket=p, chatterbox=cb)
        n.narrate(SCENES, voice="af_heart")
        self.assertEqual(q.calls, [])  # no English female Qwen speaker
        self.assertEqual((n.backend, n.voice_used), ("pocket", "eve"))
        self.assertEqual(n.skipped, [])

    def test_female_falls_to_chatterbox_af_heart_then_kokoro(self):
        p, cb = pocket_fake(fail_on=1), FakeChatterbox(fail_on=1)
        n, kokoro = narrator(qwen=qwen_fake(), pocket=p, chatterbox=cb)
        n.narrate(SCENES, voice="af_heart")
        self.assertEqual(cb.calls[0][1], "af_heart")
        self.assertEqual(n.backend, "kokoro")
        self.assertEqual(n.voice_used, "af_heart")
        self.assertEqual([s.split(":")[0] for s in n.skipped], ["pocket", "chatterbox"])

    def test_qwen_failure_mid_reel_revoices_whole_reel_with_pocket(self):
        q, p = qwen_fake(level=0.5, fail_on=3), pocket_fake(level=0.4)
        n, kokoro = narrator(qwen=q, pocket=p, chatterbox=FakeChatterbox())
        out = n.narrate(SCENES, voice="am_fenrir")
        self.assertEqual((n.backend, n.voice_used), ("pocket", "stuart_bell"))
        self.assertEqual(len(p.calls), 3)  # every scene again: no Qwen audio survives
        self.assertEqual(q.closed, 1)
        self.assertTrue(n.skipped[0].startswith("qwen"))
        only_pocket, _ = narrator(pocket=pocket_fake(level=0.4))
        np.testing.assert_array_equal(out.audio, only_pocket.narrate(SCENES, voice="am_fenrir").audio)  # no Qwen audio
        self.assertEqual(n.credit, tts.VOICE_CREDITS["pocket"])

    def test_qwen_budget_overrun_moves_to_pocket(self):
        q = qwen_fake(fail_on=1, exc=VoiceTooSlow("Qwen3-TTS over its 720s budget"))
        p = pocket_fake()
        n, _ = narrator(qwen=q, pocket=p)
        n.narrate(SCENES, voice="am_fenrir")
        self.assertEqual(n.backend, "pocket")
        self.assertIn("VoiceTooSlow", n.skipped[0])

    def test_all_local_engines_fail_then_kokoro(self):
        n, kokoro = narrator(qwen=qwen_fake(fail_on=1), pocket=pocket_fake(fail_on=2), chatterbox=FakeChatterbox(fail_on=1))
        n.narrate(SCENES, voice="am_fenrir")
        self.assertEqual(n.backend, "kokoro")
        self.assertEqual(len(kokoro.calls), 3)
        self.assertEqual([s.split(":")[0] for s in n.skipped], ["qwen", "pocket", "chatterbox"])

    def test_edge_off_unless_given(self):
        edge = FakeEdge()
        n, _ = narrator(qwen=qwen_fake())
        n.narrate(SCENES, voice="am_fenrir")
        self.assertEqual(n.backend, "qwen")
        n2, _ = narrator(edge=edge, qwen=qwen_fake())  # voice_provider "edge" passes it in: it leads again
        n2.narrate(SCENES, voice="am_fenrir")
        self.assertEqual(n2.backend, "edge")


class LoudnessTests(unittest.TestCase):
    def quiet_speech(self, peak=0.12):
        audio = speech_like(24000 * 4, peak)
        audio[:2400] = 0  # a pause
        return audio

    def test_pocket_is_raised_and_never_clips(self):
        raw = self.quiet_speech()
        plain = tts.level_narration(raw, "qwen")
        loud = tts.level_narration(raw, "pocket")
        self.assertAlmostEqual(float(np.abs(plain).max()), 0.9, places=3)
        self.assertGreater(tts.voiced_rms(loud), tts.voiced_rms(plain))
        self.assertGreaterEqual(tts.voiced_rms(loud), tts.LOUDNESS_TARGET_RMS["pocket"] * 0.95)
        self.assertLessEqual(float(np.abs(loud).max()), 0.95)

    def test_pocket_at_least_as_loud_as_a_typical_ryan(self):
        loud = tts.level_narration(self.quiet_speech(), "pocket")
        self.assertGreaterEqual(tts.voiced_rms(loud), 0.12)  # Ryan's voiced RMS after peak levelling (10 Dec sample)

    def test_gain_is_capped(self):
        sparse = np.zeros(24000, dtype=np.float32)
        sparse[::400] = 0.1  # very peaky: needs far more than +6 dB to reach the target
        loud = tts.level_narration(sparse, "pocket")
        plain = tts.level_narration(sparse, "")
        self.assertLessEqual(tts.voiced_rms(loud), tts.voiced_rms(plain) * tts.MAX_LOUDNESS_GAIN + 1e-6)

    def test_soft_limit_leaves_quiet_samples_alone(self):
        a = np.array([0.1, -0.5, 0.7, 1.4, -2.0], dtype=np.float32)
        out = tts.soft_limit(a)
        np.testing.assert_allclose(out[:3], a[:3])
        self.assertTrue(np.all(np.abs(out) < 0.95))
        self.assertGreater(out[3], 0.75)

    @mock.patch("video.tts.time_passage", lambda text, audio, sr, offset: [])
    def test_narrator_applies_gain_only_for_pocket(self):
        n, _ = narrator(pocket=FakeLocal(tts.POCKET_VOICES, level=0.1))
        out = n.narrate(SCENES, voice="am_fenrir")
        n2, _ = narrator(qwen=FakeLocal(tts.QWEN_SPEAKERS, level=0.1))
        out2 = n2.narrate(SCENES, voice="am_fenrir")
        self.assertGreater(tts.voiced_rms(out.audio), tts.voiced_rms(out2.audio))
        self.assertLessEqual(float(np.abs(out.audio).max()), 0.95)


class WorkerEngineTests(unittest.TestCase):
    def test_qwen_job_and_instruct(self):
        proc = FakeProc()
        q = tts.QwenVoice("/fake/python", popen=lambda cmd, **k: proc.__setattr__("cmd", cmd) or proc, instruct="  low and dramatic ")
        q.synthesize("Hello there.", "am_fenrir")
        q.close()
        self.assertEqual(proc.cmd[-2:], ["--engine", "qwen"])
        self.assertEqual(proc.jobs[0]["speaker"], "Ryan")
        self.assertEqual(proc.jobs[0]["instruct"], "low and dramatic")
        self.assertEqual(q.voice_label("am_fenrir"), "Ryan (instruct)")

    def test_qwen_instruct_off_by_default(self):
        proc = FakeProc()
        q = tts.QwenVoice("/fake/python", popen=lambda *a, **k: proc)
        q.synthesize("Hello there.", "am_fenrir")
        q.close()
        self.assertEqual(proc.jobs[0]["instruct"], "")
        from video.style import resolve_style
        self.assertEqual(resolve_style({})["voice_instruct"], "")
        self.assertEqual(resolve_style({"voice_instruct": " Tell it\nlike a story "})["voice_instruct"], "Tell it like a story")

    def test_pocket_job_voices(self):
        proc = FakeProc()
        p = tts.PocketVoice("/fake/python", popen=lambda cmd, **k: proc.__setattr__("cmd", cmd) or proc)
        p.synthesize("Hello there.", "am_fenrir")
        p.synthesize("Hello there.", "af_heart")
        p.close()
        self.assertEqual(proc.cmd[-2:], ["--engine", "pocket"])
        self.assertEqual([j["speaker"] for j in proc.jobs], ["stuart_bell", "eve"])

    def test_qwen_budget_overrun_raises(self):
        now = [0.0]
        proc = FakeProc()
        orig = proc.stdin.write

        def slow_write(line):
            now[0] += 400.0
            orig(line)

        proc.stdin.write = slow_write
        q = tts.QwenVoice("/fake/python", budget=720.0, popen=lambda *a, **k: proc, clock=lambda: now[0])
        q.synthesize("One.", "am_fenrir")
        with self.assertRaises(VoiceTooSlow):
            q.synthesize("Two.", "am_fenrir")
        q.close()

    def test_budget_from_env(self):
        with mock.patch.dict(os.environ, {"VOICES_PYTHON": __file__, "QWEN_TTS_BUDGET_S": "300"}):
            self.assertEqual(tts.QwenVoice.from_env().budget, 300.0)
        with mock.patch.dict(os.environ, {"VOICES_PYTHON": "/nonexistent/python"}):
            self.assertIsNone(tts.QwenVoice.from_env())
            self.assertIsNone(tts.PocketVoice.from_env())

    def test_own_hf_cache_per_engine(self):
        with mock.patch.dict(os.environ, {"QWEN_HF_HOME": "/cache/qwen", "POCKET_HF_HOME": "/cache/pocket"}):
            self.assertEqual(tts.QwenVoice("/x")._env()["HF_HOME"], "/cache/qwen")
            self.assertEqual(tts.PocketVoice("/x")._env()["HF_HOME"], "/cache/pocket")

    def test_worker_imports_nothing_from_the_project(self):
        src = tts.VOICE_WORKER.read_text()
        self.assertNotIn("from video", src)
        self.assertNotIn("from .", src)

    @mock.patch("video.tts.time_passage", lambda text, audio, sr, offset: [])
    def test_slow_qwen_end_to_end_falls_to_pocket(self):
        now = [0.0]
        slow = FakeProc()
        orig = slow.stdin.write

        def slow_write(line):
            now[0] += 300.0  # 300 s a scene: the third is past a 720 s budget
            orig(line)

        slow.stdin.write = slow_write
        q = tts.QwenVoice("/fake/python", budget=720.0, popen=lambda *a, **k: slow, clock=lambda: now[0])
        p = tts.PocketVoice("/fake/python", popen=lambda *a, **k: FakeProc(), clock=lambda: now[0])
        n, kokoro = narrator(qwen=q, pocket=p, clock=lambda: now[0])
        n.narrate(SCENES, voice="am_fenrir")
        self.assertEqual(n.backend, "pocket")
        self.assertEqual(kokoro.calls, [])
        self.assertTrue(n.skipped[0].startswith("qwen: VoiceTooSlow"))

    @mock.patch("video.tts.time_passage", lambda text, audio, sr, offset: [])
    def test_shared_narration_budget_caps_later_engines(self):
        now = [0.0]
        q = qwen_fake(fail_on=1)
        orig = q.synthesize

        def burn(text, voice):
            now[0] += 1250.0  # Qwen used almost the whole narration budget before failing
            return orig(text, voice)

        q.synthesize = burn
        p = tts.PocketVoice("/fake/python", popen=lambda *a, **k: FakeProc())
        n, kokoro = narrator(qwen=q, pocket=p, clock=lambda: now[0])
        n.narrate(SCENES, voice="am_fenrir")
        self.assertEqual(n.backend, "kokoro")  # 10 s left is not worth starting Pocket
        self.assertIn("pocket: no narration time left", n.skipped)


class YouTubeCreditTests(unittest.TestCase):
    def test_credit_only_for_pocket(self):
        self.assertEqual(tts.voice_credit("pocket"), "Voice: Kyutai Pocket TTS (CC BY 4.0)")
        for engine in ("qwen", "chatterbox", "kokoro", "edge", "aura", "", None):
            self.assertEqual(tts.voice_credit(engine), "")

    def test_description_gets_the_credit_caption_does_not(self):
        from integrations.youtube import shorts_metadata
        caption = "Gear 5 is wild | One Piece\n#onepiece #anime"
        plain = shorts_metadata(caption, "One Piece")
        credited = shorts_metadata(caption, "One Piece", credit=tts.voice_credit("pocket"))
        self.assertNotIn("Pocket", plain["snippet"]["description"])
        self.assertTrue(credited["snippet"]["description"].endswith("\n\nVoice: Kyutai Pocket TTS (CC BY 4.0)"))
        self.assertEqual(plain["snippet"]["title"], credited["snippet"]["title"])
        own = shorts_metadata(caption, "One Piece", {"description": "Zoro's map problem."}, credit="Voice: X")
        self.assertEqual(own["snippet"]["description"], "Zoro's map problem.\n\nVoice: X")
        long = shorts_metadata("x" * 6000, "One Piece", credit="Voice: X")
        self.assertLessEqual(len(long["snippet"]["description"]), 4800)
        self.assertTrue(long["snippet"]["description"].endswith("Voice: X"))

    def test_credit_survives_to_posting_time(self):
        from pipeline.run_reel import render_report, stored_voice_credit
        report = render_report({"voice_engine": "pocket", "voice_credit": tts.voice_credit("pocket")}, {}, [])
        row = {"Render_Report__c": json.dumps(report)}
        self.assertEqual(stored_voice_credit(row), "Voice: Kyutai Pocket TTS (CC BY 4.0)")
        self.assertEqual(stored_voice_credit({"Render_Report__c": json.dumps(render_report({"voice_engine": "qwen"}, {}, []))}), "")
        self.assertEqual(stored_voice_credit({"Render_Report__c": "not json"}), "")
        self.assertEqual(stored_voice_credit({}), "")

    def test_upload_passes_credit_to_metadata(self):
        from integrations import youtube
        with mock.patch.object(youtube, "access_token", return_value="t"), \
                mock.patch.object(youtube, "shorts_metadata", wraps=youtube.shorts_metadata) as meta:
            with tempfile.NamedTemporaryFile(suffix=".mp4") as f:
                youtube.upload_short(Path(f.name), "cap", "One Piece", opener=mock.Mock(side_effect=RuntimeError("offline")),
                                     credit="Voice: X")
        self.assertEqual(meta.call_args[0][3], "Voice: X")


class FeatureTagTests(unittest.TestCase):
    def test_engine_lands_in_scoreboard_features(self):
        from pipeline.run_reel import reel_features
        tags = reel_features({"scenes": [{"narration": "Hi."}]}, {}, 40.0, False, {}, "", "edge")
        self.assertIn("engine=edge", tags)


if __name__ == "__main__":
    unittest.main()


class TakeCheckTests(unittest.TestCase):
    """A garbled take (repeated/invented words, most words missing) moves the Reel to the next voice."""

    def narration(self):
        return tts.Narration(np.zeros(1000, dtype=np.float32), 24000, [])

    def test_good_take_is_kept(self):
        real = _TAKE_CHECK.temp_original
        real("qwen", SCENES, self.narration(), quality=lambda *a: (0.98, 1.13))

    def test_repeated_words_are_refused(self):
        real = _TAKE_CHECK.temp_original
        with self.assertRaises(tts.GarbledTake):
            real("qwen", SCENES, self.narration(), quality=lambda *a: (0.8, 2.1))

    def test_missing_words_are_refused(self):
        real = _TAKE_CHECK.temp_original
        with self.assertRaises(tts.GarbledTake):
            real("qwen", SCENES, self.narration(), quality=lambda *a: (0.4, 1.2))

    def test_no_recogniser_means_no_verdict(self):
        real = _TAKE_CHECK.temp_original
        real("qwen", SCENES, self.narration(), quality=lambda *a: (None, 0.0))

    def test_joined_respelling_for_modern_engines(self):
        self.assertEqual(tts.joined_form("Shee-kah-mah-roo"), "Sheekahmahroo")
        self.assertEqual(tts.apply_pronunciations("Shikamaru won.", {"Shikamaru": "Shee-kah-mah-roo"}, joined=True),
                         "Sheekahmahroo won.")
        self.assertEqual(tts.apply_pronunciations("Shikamaru won.", {"Shikamaru": "Shee-kah-mah-roo"}),
                         "Shee-kah-mah-roo won.")
