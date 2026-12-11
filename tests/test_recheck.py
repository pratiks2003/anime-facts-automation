import json
import unittest
import urllib.error
from unittest import mock

from video import visual_qa
from video.visual_qa import Gemini


class FakeSf:
    def __init__(self):
        self.reels, self.jobs, self.soql = [], [], []

    def reel_update(self, cid, **fields):
        self.reels.append((cid, fields))

    def job_update(self, job, **fields):
        self.jobs.append((job, fields))

    def query(self, soql):
        self.soql.append(soql)
        return [{"Script_JSON__c": json.dumps({"picture_hashes": ["h1"], "scenes": [{"role": "hook", "shots": [{"subject": "Rukia"}]}]})}]


class GeminiFailFastTest(unittest.TestCase):
    def tearDown(self):
        Gemini.down = False

    def test_after_one_full_failure_later_calls_do_not_wait_minutes(self):
        calls = []

        def busy(req, timeout=0):
            calls.append(req.full_url)
            raise urllib.error.HTTPError(req.full_url, 429, "quota", {}, None)

        g = Gemini("k", opener=busy)
        with mock.patch("video.visual_qa.time.sleep") as sleep:
            self.assertIsNone(g.json([{"text": "x"}]))
            self.assertTrue(Gemini.down)
            g2 = Gemini("k", opener=busy)
            self.assertFalse(g2.ping())
            sleep.assert_not_called()  # 429 on every model ends the loop at once; nothing sleeps
        self.assertEqual(len(calls), 2 * len(visual_qa.MODELS))

    def test_a_good_answer_clears_the_down_flag_and_counts(self):
        class Resp:
            def read(self):
                return json.dumps({"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]}).encode()

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        Gemini.down = True
        before = Gemini.total_calls
        self.assertTrue(Gemini("k", opener=lambda req, timeout=0: Resp()).ping())
        self.assertFalse(Gemini.down)
        self.assertEqual(Gemini.total_calls, before + 1)


if __name__ == "__main__":
    unittest.main()
