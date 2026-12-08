import io
import json
import unittest
from datetime import datetime, timezone

from pipeline.pull_requests import fetch, run


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


PRS = [
    {"number": 2, "title": "Copilot fix: YouTube comment replies failing", "html_url": "https://github.com/o/r/pull/2",
     "created_at": "2026-12-07T17:47:00Z", "draft": False, "user": {"login": "app/github-actions"},
     "body": "**Salesforce change - waits for you.** Files: ..."},
    {"number": 3, "title": "Python only", "html_url": "https://github.com/o/r/pull/3", "created_at": "2026-12-08T01:00:00Z",
     "draft": True, "user": {"login": "x"}, "body": None},
]


class PullRequestTests(unittest.TestCase):
    def test_fetch_shapes_and_sends_token(self):
        seen = {}

        def opener(req, timeout):
            if "/reviews" in req.full_url:
                body = [{"user": {"login": "o"}, "state": "CHANGES_REQUESTED"}, {"user": {"login": "o"}, "state": "APPROVED"}] \
                    if "/pulls/2/" in req.full_url else [{"user": {"login": "o"}, "state": "COMMENTED"}]
                return Resp(json.dumps(body).encode())
            seen["url"], seen["auth"] = req.full_url, req.get_header("Authorization")
            return Resp(json.dumps(PRS).encode())

        out = fetch("o/r", "tok", opener)
        self.assertIn("/repos/o/r/pulls?state=open", seen["url"])
        self.assertEqual(seen["auth"], "Bearer tok")
        self.assertEqual([p["number"] for p in out], [2, 3])
        self.assertTrue(out[0]["salesforce"])
        self.assertFalse(out[1]["salesforce"])
        self.assertTrue(out[1]["draft"])
        self.assertEqual(out[0]["review"], "approved")  # the newest review per reviewer counts
        self.assertIsNone(out[1]["review"])

    def test_review_lookup_failure_is_harmless(self):
        def opener(req, timeout):
            if "/reviews" in req.full_url:
                raise OSError("boom")
            return Resp(json.dumps(PRS[:1]).encode())

        self.assertIsNone(fetch("o/r", None, opener)[0]["review"])

    def test_run_writes_data_row(self):
        class SF:
            def upsert(s, obj, field, key, fields):
                s.call = (obj, field, key, json.loads(fields["Value__c"]))

        sf = SF()
        run(sf, "o/r", None, lambda req, timeout: Resp(b"[]"), now=datetime(2026, 12, 8, tzinfo=timezone.utc))
        obj, field, key, value = sf.call
        self.assertEqual((obj, field, key), ("Agent_Playbook__c", "Key__c", "open_prs"))
        self.assertEqual(value, {"updated_at": "2026-12-08T00:00:00Z", "repo": "o/r", "open": []})


if __name__ == "__main__":
    unittest.main()
