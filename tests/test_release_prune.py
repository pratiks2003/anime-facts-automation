import json
import unittest
from datetime import datetime, timedelta, timezone

from pipeline.github_release import ReleaseStore


class FakeResp:
    def __init__(self, body):
        self.body = body

    def read(self):
        return json.dumps(self.body).encode() if self.body is not None else b""

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class PruneTest(unittest.TestCase):
    def test_old_and_surplus_assets_go_newest_stay(self):
        now = datetime.now(timezone.utc)
        assets = [{"id": i, "name": f"a{i}.mp4", "created_at": (now - timedelta(hours=i)).isoformat().replace("+00:00", "Z")}
                  for i in range(250)]
        assets.append({"id": 999, "name": "old.mp4", "created_at": (now - timedelta(days=60)).isoformat().replace("+00:00", "Z")})
        deleted = []

        def opener(req, timeout=0):
            url = req.full_url
            if req.get_method() == "DELETE":
                deleted.append(int(url.rsplit("/", 1)[1]))
                return FakeResp(None)
            if "/releases/tags/" in url:
                return FakeResp({"id": 7, "assets": []})
            page = int(url.rsplit("page=", 1)[1])
            return FakeResp(assets[(page - 1) * 100: page * 100])

        store = ReleaseStore("o/r", "t", opener=opener)
        removed = store.prune(keep_days=45, max_assets=200)
        self.assertEqual(removed, 51)
        self.assertIn(999, deleted)
        self.assertNotIn(0, deleted)          # the newest stays
        self.assertIn(249, deleted)           # past the cap


if __name__ == "__main__":
    unittest.main()
