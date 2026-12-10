"""Gemini TTS narrator (10 Dec): the whole Reel in one request, a delivery note per scene, keys tried in order.

Nothing reaches Google here: the HTTP opener and the recogniser are faked.
"""

import base64
import io
import json
import os
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from video import tts
from video.style import resolve_style
from video.tts import GEMINI_DEFAULT_DELIVERY, GeminiVoice, Narrator, gemini_keys, split_at_scenes

SR = 24000
SCENES = [{"role": "hook", "headline": "h", "narration": "Shikamaru forfeited. He walked away.",
           "delivery": "calm and low, a little puzzled"},
          {"role": "fact", "headline": "f", "narration": "And yet he was promoted."},
          {"role": "outro", "headline": "o", "narration": "Was it earned?", "delivery": "playful challenge"}]


def take(n_scenes=3, seconds=1.0, gap=0.9):
    """Fake Gemini audio: a tone per scene with a silence between turns."""
    parts = []
    for i in range(n_scenes):
        parts.append(np.sin(np.linspace(0, 2000, int(seconds * SR))).astype(np.float32) * 0.5)
        if i < n_scenes - 1:
            parts.append(np.zeros(int(gap * SR), dtype=np.float32))
    return np.concatenate(parts)


def reply(audio):
    buf = io.BytesIO()
    sf.write(buf, audio, SR, format="WAV", subtype="PCM_16")
    body = {"steps": [{"content": [{"type": "audio", "mime_type": "audio/wav",
                                     "data": base64.b64encode(buf.getvalue()).decode()}]}]}
    resp = mock.MagicMock()
    resp.__enter__.return_value.read.return_value = json.dumps(body).encode()
    return resp


def http_error(code):
    return urllib.error.HTTPError("https://example", code, "err", {}, io.BytesIO(b"{}"))


class Opener:
    """Answers each request in turn: an exception to raise, or audio to return."""

    def __init__(self, *answers):
        self.answers, self.requests = list(answers), []

    def __call__(self, req, timeout=None):
        self.requests.append(req)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return reply(answer)


def no_align(words, audio, sr):
    return None  # the silences give the scene breaks


class BodyTests(unittest.TestCase):
    def test_each_scene_is_a_turn_with_its_own_delivery_note(self):
        v = GeminiVoice(["k"], delivery="whole Reel: a gripping story")
        body = v.body(["a.", "b.", "c."], ["calm", "", "playful"], "am_fenrir")
        styles = [t["annotations"][0]["style"] for t in body["input"]]
        self.assertEqual(styles, ["calm", "whole Reel: a gripping story", "playful"])
        self.assertEqual(body["model"], tts.GEMINI_TTS_MODEL)
        self.assertEqual(body["generation_config"]["speech_config"][0]["voice"], "Fenrir")
        self.assertEqual(GeminiVoice(["k"]).body(["a."], [""], "af_heart")["input"][0]["annotations"][0]["style"],
                         GEMINI_DEFAULT_DELIVERY)

    def test_voice_keeps_the_gender_and_honours_a_valid_pick(self):
        self.assertEqual(GeminiVoice(["k"]).voice_label("af_heart"), "Kore")
        self.assertEqual(GeminiVoice(["k"], voice_name="Charon").voice_label("am_fenrir"), "Charon")
        self.assertEqual(GeminiVoice(["k"], voice_name="Charon").voice_label("af_heart"), "Kore")  # wrong gender
        self.assertEqual(resolve_style({"voice_name": "charon"})["voice_name"], "Charon")
        self.assertEqual(resolve_style({"voice_name": "Robot"})["voice_name"], "")

    def test_keys_in_order_without_blanks_or_repeats(self):
        env = {"GEMINI_API_KEY": "a", "GEMINI_API_KEY_2": "b", "GEMINI_API_KEY_3": "a", "GEMINI_API_KEY_4": " "}
        with mock.patch.dict(os.environ, env):
            self.assertEqual(gemini_keys(), ["a", "b"])
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(gemini_keys(), [])
            self.assertIsNone(GeminiVoice.from_env())


class SplitTests(unittest.TestCase):
    def test_recogniser_times_place_the_cuts_between_scenes(self):
        audio = take()
        times = [(0.0, 0.4), (0.5, 1.0), (1.9, 2.9), (3.8, 4.7)]
        pieces = split_at_scenes(["a b", "c", "d"], audio, SR, align=lambda w, a, s: times)
        self.assertEqual(len(pieces), 3)
        self.assertAlmostEqual(len(pieces[0]) / SR, 1.45, places=2)
        self.assertEqual(sum(len(p) for p in pieces), len(audio))

    def test_without_the_recogniser_the_longest_silences_are_the_breaks(self):
        pieces = split_at_scenes(["a b", "c", "d"], take(), SR, align=no_align)
        self.assertEqual(len(pieces), 3)
        self.assertTrue(all(0.9 < len(p) / SR < 2.0 for p in pieces))

    def test_missing_breaks_refuse_the_take(self):
        with self.assertRaises(RuntimeError):
            split_at_scenes(["a", "b", "c"], take(n_scenes=1, seconds=3.0), SR, align=no_align)


class NarrateTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(tts, "check_take", lambda *a, **k: None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def narrator(self, gemini, **kw):
        n = Narrator(gemini=gemini, **kw)
        n._model_file = n._voices_file = Path(__file__)
        n._kokoro = mock.Mock(create=mock.Mock(return_value=(np.ones(4800, dtype=np.float32) * 0.3, SR)),
                              tokenizer=mock.Mock(phonemize=lambda t, lang: t))
        return n

    def test_one_request_voices_the_whole_reel(self):
        opener = Opener(take())
        n = self.narrator(GeminiVoice(["k1"], opener=opener, align=no_align))
        narration = n.narrate(SCENES, voice="am_fenrir")
        self.assertEqual(n.backend, "gemini")
        self.assertEqual(n.voice_used, "Fenrir")
        self.assertEqual(len(opener.requests), 1)
        sent = json.loads(opener.requests[0].data)
        self.assertEqual([t["text"].strip() for t in sent["input"]], [s["narration"] for s in SCENES])
        self.assertEqual(sent["input"][0]["annotations"][0]["style"], "calm and low, a little puzzled")
        self.assertEqual(opener.requests[0].get_header("X-goog-api-key"), "k1")
        self.assertEqual(len(narration.scenes), 3)
        n._kokoro.create.assert_not_called()

    def test_a_refused_key_moves_to_the_next_key(self):
        opener = Opener(http_error(403), take())
        v = GeminiVoice(["k1", "k2"], opener=opener, align=no_align, sleep=lambda s: None)
        n = self.narrator(v)
        n.narrate(SCENES, voice="am_fenrir")
        self.assertEqual(n.backend, "gemini")
        self.assertEqual(v.key_used, 2)
        self.assertEqual(opener.requests[1].get_header("X-goog-api-key"), "k2")

    def test_every_key_rate_limited_waits_once_then_tries_again(self):
        waits = []
        opener = Opener(http_error(429), http_error(429), take())
        v = GeminiVoice(["k1", "k2"], opener=opener, align=no_align, sleep=waits.append)
        self.narrator(v).narrate(SCENES, voice="am_fenrir")
        self.assertEqual(waits, [tts.GEMINI_RETRY_WAIT])
        self.assertEqual(v.key_used, 1)

    def test_when_every_key_fails_the_reel_moves_to_the_next_voice(self):
        opener = Opener(http_error(500), http_error(500))
        n = self.narrator(GeminiVoice(["k1", "k2"], opener=opener, align=no_align, sleep=lambda s: None))
        n.narrate(SCENES, voice="am_fenrir")
        self.assertEqual(n.backend, "kokoro")
        self.assertTrue(any(s.startswith("gemini:") for s in n.skipped))
        self.assertEqual(len(opener.requests), 2)  # no wait: nothing was rate-limited


if __name__ == "__main__":
    unittest.main()
