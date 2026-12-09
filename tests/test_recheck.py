import json
import unittest
import urllib.error
from unittest import mock

from pipeline import run_reel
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


class RecheckTest(unittest.TestCase):
    def test_checker_still_down_puts_the_reel_back_exactly_as_it_was(self):
        sf = FakeSf()
        hold = "QA issues: " + run_reel.UNCHECKED
        self.assertEqual(run_reel.checker_still_down(sf, "Q-1", "J-1", {"mode": "recheck", "held_reason": hold}), 0)
        cid, fields = sf.reels[-1]
        self.assertEqual(fields, {"Status__c": "Rendered", "Approval_Status__c": "Pending", "Hold_Reason__c": hold})
        self.assertEqual(sf.jobs[-1][1]["Status__c"], "Succeeded")

    def test_a_recheck_keeps_its_own_pictures_and_shots(self):
        sf = FakeSf()
        run_reel.recent_pictures(sf, exclude="Q-1")
        self.assertIn("External_Id__c != 'Q-1'", sf.soql[-1])
        script = run_reel.previous_script(sf, "Q-1", keep_shots=True)
        self.assertEqual(script["scenes"][0]["shots"], [{"subject": "Rukia"}])
        self.assertNotIn("shots", run_reel.previous_script(sf, "Q-1")["scenes"][0])  # a reshoot still picks again

    def test_no_key_means_nothing_to_wait_for(self):
        with mock.patch.dict("os.environ", {"GEMINI_API_KEY": ""}):
            self.assertTrue(run_reel.checker_available())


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
