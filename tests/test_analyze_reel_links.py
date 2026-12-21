"""research/analyze_reel.py: a link that is not a public video is recorded as Failed and the run stays green (20 Dec 2026)."""

import unittest
from unittest import mock

from research import analyze_reel


class LinkProblemTest(unittest.TestCase):
    def test_photo_post_is_a_link_problem(self):
        exc = RuntimeError("ERROR: [Instagram] DhHluoljkhK: There is no video in this post")
        self.assertEqual("the post is a photo or carousel, not a video", analyze_reel.link_problem(exc))

    def test_network_error_is_not(self):
        self.assertIsNone(analyze_reel.link_problem(TimeoutError("The read operation timed out")))

    def run_main(self, exc):
        sent = []
        with mock.patch.object(analyze_reel, "download", side_effect=exc), \
             mock.patch.object(analyze_reel, "report", side_effect=lambda sf, rid, p: sent.append(p)), \
             mock.patch("pipeline.run_reel.salesforce", return_value=object()):
            code = analyze_reel.main(["--url", "https://x/p/1", "--reference-id", "a0X"])
        return code, sent

    def test_bad_link_reports_failed_and_exits_green(self):
        code, sent = self.run_main(RuntimeError("There is no video in this post"))
        self.assertEqual(0, code)
        self.assertEqual("Failed", sent[0]["status"])
        self.assertIn("not a usable video", sent[0]["error"])

    def test_real_breakage_still_exits_red(self):
        code, sent = self.run_main(TimeoutError("The read operation timed out"))
        self.assertEqual(1, code)
        self.assertEqual("Failed", sent[0]["status"])


if __name__ == "__main__":
    unittest.main()
