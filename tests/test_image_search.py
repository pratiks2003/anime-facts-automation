import io
import json
import os
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from video import image_search as ims


class Resp:
    def __init__(self, body, headers=None):
        self.body, self.headers = body, headers or {}

    def read(self):
        return json.dumps(self.body).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


KITE = {"results": [{"image_url": "https://k/tall.jpg", "image_width": 1000, "image_height": 1600, "link": "p"},
                    {"image_url": "https://k/wide.jpg", "image_width": 1920, "image_height": 1080, "link": "p"},
                    {"image_url": "https://k/tiny.jpg", "image_width": 200, "image_height": 200}]}
SERP = {"images_results": [{"original": "https://s/a.jpg", "original_width": 1200, "original_height": 1200}]}


def http_error(code):
    return urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(b"{}"))


class ChainTest(unittest.TestCase):
    def setUp(self):
        ims._state["searches"], ims._state["spent"] = 0, set()
        self.cache = Path(tempfile.mkdtemp()) / "cache.json"
        self.calls = []
        self.kite, self.kite_headers, self.serp = KITE, {}, SERP

    def opener(self, req, timeout=0):
        self.calls.append(req.full_url)
        if "serpkite" in req.full_url:
            if isinstance(self.kite, Exception):
                raise self.kite
            return Resp(self.kite, self.kite_headers)
        return Resp(self.serp)

    def run_search(self, q="Lorna Hermit The World's Strongest Witch anime", **env):
        with mock.patch.dict(os.environ, {"SERPKITE_API_KEY": "KITEKEY", "SERPAPI_KEY": "SERPKEY", **env}):
            return ims.search(q, self.opener, self.cache)

    def test_no_keys_skip_quietly(self):
        self.assertEqual(self.run_search(SERPKITE_API_KEY="", SERPAPI_KEY=""), [])
        self.assertEqual(self.calls, [])

    def test_first_provider_wins_portrait_large_first(self):
        self.assertEqual(self.run_search(), ["https://k/tall.jpg", "https://k/wide.jpg"])
        self.assertEqual(len(self.calls), 1)

    def test_no_key_falls_through(self):
        self.assertEqual(self.run_search(SERPKITE_API_KEY=""), ["https://s/a.jpg"])
        self.assertTrue(all("serpapi" in c for c in self.calls))

    def test_429_falls_through_and_marks_spent(self):
        self.kite = http_error(429)
        self.assertEqual(self.run_search(), ["https://s/a.jpg"])
        self.assertIn("SerpKite", ims._state["spent"])

    def test_empty_results_fall_through(self):
        self.kite = {"results": []}
        self.assertEqual(self.run_search(), ["https://s/a.jpg"])

    def test_zero_credits_left_stops_asking_that_provider(self):
        self.kite_headers = {"X-Credits-Remaining": "0"}
        self.run_search(q="one")
        self.run_search(q="two")
        self.assertEqual(sum("serpkite" in c for c in self.calls), 1)

    def test_cache_hit_within_30_days(self):
        self.run_search()
        self.run_search(q="lorna hermit  the world's strongest witch anime")
        self.assertEqual(len(self.calls), 1)
        self.assertNotIn("KITEKEY", self.cache.read_text())
        with mock.patch.dict(os.environ, {"SERPKITE_API_KEY": "KITEKEY"}):
            ims.search("Lorna Hermit The World's Strongest Witch anime", self.opener, self.cache,
                       now=datetime.now(timezone.utc) + timedelta(days=31))
        self.assertEqual(len(self.calls), 2)

    def test_cap_shared_by_all_providers(self):
        self.kite = {"results": []}  # every query costs a SerpKite AND a SerpApi search
        for i in range(10):
            self.run_search(q=f"query {i}")
        self.assertEqual(len(self.calls), ims.MAX_PER_RUN)


if __name__ == "__main__":
    unittest.main()
