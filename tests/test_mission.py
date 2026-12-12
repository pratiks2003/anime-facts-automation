import io
import json
import unittest
import urllib.parse
from datetime import date, datetime, timezone

from pipeline import mission


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def opener_for(responses, seen):
    def opener(req, timeout=30):
        url = req.full_url
        seen.append(url)
        for needle, body in responses:
            if needle(url):
                if isinstance(body, Exception):
                    raise body
                return FakeResp(json.dumps(body).encode())
        raise AssertionError(f"unexpected call {url}")
    return opener


def q(url):
    return dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))


class FakeSF:
    def __init__(self, posts=None, reels=None, stored=None):
        self.posts, self.reels, self.stored, self.put = posts or [], reels or [], stored, None

    def request(self, method, path, payload):
        self.patched = payload["records"]

    def query(self, soql):
        if "Agent_Playbook__c" in soql:
            return [{"Value__c": json.dumps(self.stored)}] if self.stored else []
        if "Social_Post__c" in soql:
            return self.posts
        return self.reels

    def upsert(self, sobject, field, key, fields):
        self.put = (key, json.loads(fields["Value__c"]))


class FakeIG:
    user_id = "1784"

    def __init__(self):
        self.calls = []

    def _request(self, method, path, params=None):
        self.calls.append((method, path, params))
        return {"followers_count": 321, "media_count": 70, "id": "1784"}


class MissionTest(unittest.TestCase):
    def test_youtube_parts_and_shorts_split(self):
        seen = []
        responses = [
            (lambda u: "channels" in u, {"items": [{"statistics": {"subscriberCount": "42", "viewCount": "9000", "videoCount": "22"}}]}),
            (lambda u: q(u).get("dimensions") == "creatorContentType", {
                "columnHeaders": [{"name": "creatorContentType"}, {"name": "views"}, {"name": "engagedViews"}],
                "rows": [["shorts", 8000, 6000.0], ["videoOnDemand", 10, 9]]}),
            (lambda u: q(u).get("dimensions") == "day", {
                "columnHeaders": [{"name": "day"}, {"name": "views"}], "rows": [["2026-12-05", 600]]}),
            (lambda u: q(u).get("dimensions") == "video", {
                "columnHeaders": [{"name": "video"}, {"name": "views"}, {"name": "averageViewPercentage"}],
                "rows": [["xKLoqdQnnOc", 620, 71.456]]}),
        ]
        out = mission.youtube_progress("t", date(2026, 12, 7), opener_for(responses, seen))
        self.assertEqual(out["channel"]["subscriberCount"], 42)
        self.assertEqual(out["last_90_days"]["shorts"], {"views": 8000, "engagedViews": 6000})
        self.assertIn("videoondemand", out["last_90_days"])
        self.assertEqual(out["videos_30d"]["xKLoqdQnnOc"]["averageViewPercentage"], 71.46)
        video_q = [q(u) for u in seen if q(u).get("dimensions") == "video"][0]
        self.assertEqual((video_q["sort"], video_q["maxResults"], video_q["ids"]), ("-views", "50", "channel==MINE"))
        self.assertNotIn("errors", out)

    def test_one_failing_part_does_not_stop_the_rest(self):
        responses = [(lambda u: "channels" in u, {"items": [{"statistics": {"subscriberCount": "5"}}]}),
                     (lambda u: "youtubeanalytics" in u, RuntimeError("403"))]
        out = mission.youtube_progress("t", date(2026, 12, 7), opener_for(responses, []))
        self.assertEqual(out["channel"], {"subscriberCount": 5})
        self.assertIn("daily", out["errors"])

    def test_sync_merges_history_and_links_reels(self):
        sf = FakeSF(posts=[{"Published_At__c": "2026-12-06T20:00:00.000+0000", "Views__c": 130, "Reach__c": 100,
                            "Shares__c": 1, "Content__r": {"Slot__c": "Night"}},
                           {"Published_At__c": "2026-12-06T15:30:00.000+0000", "Views__c": 0,
                            "Content__r": {"Slot__c": "Carousel"}}],
                    reels=[{"Id": "a01", "External_Id__c": "R-20261205-MD", "YouTube_Video_Id__c": "xKLoqdQnnOc"}],
                    stored={"history": [{"day": "2026-12-06", "yt_subscribers": 40}, {"day": "2026-12-07", "yt_subscribers": 1}]})
        ig = FakeIG()
        responses = [(lambda u: "channels" in u, {"items": [{"statistics": {"subscriberCount": "42"}}]}),
                     (lambda u: q(u).get("dimensions") == "video",
                      {"columnHeaders": [{"name": "video"}, {"name": "views"}, {"name": "averageViewPercentage"},
                                         {"name": "averageViewDuration"}], "rows": [["xKLoqdQnnOc", 620, 61.5, 24]]}),
                     (lambda u: "youtubeanalytics" in u, {"columnHeaders": [], "rows": []})]
        now = datetime(2026, 12, 7, 6, 0, tzinfo=timezone.utc)
        mission.sync(sf, ig, "t", opener_for(responses, []), now)
        key, value = sf.put
        self.assertEqual(key, "mission_progress")
        self.assertEqual([h["day"] for h in value["history"]], ["2026-12-06", "2026-12-07"])
        self.assertEqual(value["history"][-1]["yt_subscribers"], 42)  # today's point replaced, not duplicated
        self.assertEqual(value["history"][-1]["ig_followers"], 321)
        self.assertEqual(value["youtube"]["videos_30d"]["xKLoqdQnnOc"]["reel"], "R-20261205-MD")
        days = {d["day"]: d for d in value["instagram_daily"]}  # IST days: 20:00 UTC = 01:30 IST next day
        self.assertEqual((days["2026-12-07"]["reels"], days["2026-12-07"]["views"]), (1, 130))
        self.assertEqual(days["2026-12-06"]["carousels"], 1)
        self.assertEqual(len(ig.calls), 1)  # exactly one Instagram call
        self.assertEqual(sf.patched, [{"attributes": {"type": "Anime_Content__c"}, "id": "a01",
                                       "YouTube_Avg_View_Pct__c": 61.5, "YouTube_Avg_View_Seconds__c": 24}])

    def test_fit_keeps_json_inside_the_field(self):
        big = {"history": [{"day": f"d{i}", "x": "y" * 300} for i in range(120)], "youtube": {}, "instagram_daily": []}
        out = mission.fit(big)
        self.assertLessEqual(len(json.dumps(out)), mission.MAX_CHARS)
        self.assertEqual(out["history"][-1]["day"], "d119")  # newest kept

    def test_youtube_reel_lookup_bypasses_the_recent_cap(self):
        class LookupSF:
            def __init__(self):
                self.soql = None

            def query(self, soql):
                self.soql = soql
                return [{"YouTube_Video_Id__c": "vid-old", "External_Id__c": "Q-20261211-230504"}]

        sf = LookupSF()
        rows = mission.youtube_reels(sf, "Q-20261211-230504")
        self.assertIn("External_Id__c = 'Q-20261211-230504'", sf.soql)
        self.assertIn("LIMIT 1", sf.soql)
        self.assertEqual(rows["vid-old"]["External_Id__c"], "Q-20261211-230504")


if __name__ == "__main__":
    unittest.main()
