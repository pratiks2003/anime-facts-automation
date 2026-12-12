import io
import json
import os
import tempfile
import unittest
import urllib.parse
from datetime import date
from pathlib import Path
from unittest import mock


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class YouTubeStatsTests(unittest.TestCase):
    def setUp(self):
        self.env = {k: os.environ.pop(k, None) for k in ("YT_API_KEY", "YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN")}

    def tearDown(self):
        for k, v in self.env.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v

    def test_off_without_credentials(self):
        from integrations.youtube import video_stats
        self.assertEqual(video_stats(["a"], opener=lambda *a, **k: self.fail("no call expected")), {})

    def test_batches_50_ids_per_call_with_api_key(self):
        from integrations.youtube import video_stats
        os.environ["YT_API_KEY"] = "k"
        calls = []

        def opener(req, timeout=0):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(req.full_url).query)
            ids = q["id"][0].split(",")
            calls.append(len(ids))
            self.assertEqual(q["part"], ["statistics"])
            self.assertEqual(q["key"], ["k"])
            self.assertNotIn("maxResults", q)
            self.assertIsNone(req.get_header("Authorization"))
            items = [{"id": i, "statistics": {"viewCount": "12", "likeCount": "3", "commentCount": "1", "shareCount": "4"}} for i in ids]
            return Resp(json.dumps({"items": items}).encode())

        out = video_stats([f"v{i}" for i in range(120)] + ["v1", ""], opener=opener)
        self.assertEqual(calls, [50, 50, 20])
        self.assertEqual(out["v7"], {"views": 12, "likes": 3, "comments": 1, "shares": 4})


class FakeSF:
    def __init__(self, rows, fail=False):
        self.rows, self.fail, self.requests, self.updates = rows, fail, [], []

    def query(self, soql):
        self.soql = soql
        return self.rows

    def request(self, method, path, payload=None, **kw):
        self.requests.append((method, path, payload))

    def reel_update(self, cid, **fields):
        if self.fail:
            raise RuntimeError("HTTP 500")
        self.updates.append((cid, fields))


class YouTubeMetricsTests(unittest.TestCase):
    def test_only_changed_views_are_written_in_one_call(self):
        from pipeline.metrics import sync_youtube
        sf = FakeSF([{"Id": "a1", "YouTube_Video_Id__c": "y1", "YouTube_Views__c": 5},
                     {"Id": "a2", "YouTube_Video_Id__c": "y2", "YouTube_Views__c": 9},
                     {"Id": "a3", "YouTube_Video_Id__c": "gone", "YouTube_Views__c": None}])
        out = sync_youtube(sf, stats_fn=lambda ids: {"y1": {"views": 50}, "y2": {"views": 9}})
        self.assertIn("YouTube_Video_Id__c != null", sf.soql)
        self.assertEqual(out["youtube_updated"], 1)
        method, path, payload = sf.requests[0]
        self.assertEqual((method, path), ("PATCH", "composite/sobjects"))
        self.assertEqual(payload["records"], [{"attributes": {"type": "Anime_Content__c"}, "id": "a1", "YouTube_Views__c": 50}])

    def test_fresh_shares_and_exact_24h_snapshot_are_written(self):
        from datetime import datetime, timedelta, timezone
        from pipeline.metrics import sync_youtube
        day_old = (datetime.now(timezone.utc) - timedelta(hours=30)).strftime("%Y-%m-%dT%H:%M:%S.000+0000")
        sf = FakeSF([{"Id": "a1", "YouTube_Video_Id__c": "y1", "YouTube_Views__c": 50,
                      "YouTube_Shares__c": 1, "YouTube_Likes__c": 4, "YouTube_Comments__c": 2,
                      "YouTube_Views_24h__c": None, "YouTube_Shares_24h__c": None,
                      "YouTube_Metrics_Updated_At__c": None, "YouTube_Metrics_24h_At__c": None,
                      "Scheduled_For__c": day_old, "CreatedDate": day_old}])
        out = sync_youtube(sf, stats_fn=lambda ids: {"y1": {"views": 50, "shares": 7, "likes": 8, "comments": 3}})
        self.assertEqual(out["youtube_updated"], 1)
        record = sf.requests[0][2]["records"][0]
        self.assertEqual(record["YouTube_Shares__c"], 7)
        self.assertEqual(record["YouTube_Likes__c"], 8)
        self.assertEqual(record["YouTube_Comments__c"], 3)
        self.assertEqual(record["YouTube_Shares_24h__c"], 7)
        self.assertIn("YouTube_Metrics_24h_At__c", record)

    def test_a_24h_number_is_only_taken_near_24h(self):
        from datetime import datetime, timedelta, timezone
        from pipeline.metrics import complete_insights, snapshot_due
        now = datetime.now(timezone.utc)
        self.assertFalse(snapshot_due(now - timedelta(hours=20), now, False), "too young")
        self.assertTrue(snapshot_due(now - timedelta(hours=30), now, False))
        self.assertFalse(snapshot_due(now - timedelta(hours=70), now, False), "a lifetime total is not a 24 h number")
        self.assertFalse(snapshot_due(now - timedelta(hours=30), now, True), "taken once")
        self.assertFalse(complete_insights({"views": 0, "reach": 0, "avg_watch_ms": 13834}))
        self.assertTrue(complete_insights({"views": 136, "reach": 123, "avg_watch_ms": 14234}))

    def test_youtube_errors_never_raise(self):
        from pipeline.metrics import sync_youtube

        def boom(ids):
            raise OSError("HTTP Error 403: Forbidden")
        out = sync_youtube(FakeSF([{"Id": "a1", "YouTube_Video_Id__c": "y1"}]), stats_fn=boom)
        self.assertIn("403", out["youtube_error"])

    def test_record_youtube_goes_on_the_reel_and_never_raises(self):
        from integrations.salesforce import SalesforceClient
        sf = SalesforceClient("d", "i", "s")
        calls = []
        sf.reel_update = lambda cid, **f: calls.append((cid, f))
        sf.record_youtube("R-1", None)
        sf.record_youtube("R-1", "abc")
        self.assertEqual(calls, [("R-1", {"YouTube_Video_Id__c": "abc"})])

        def boom(cid, **f):
            raise RuntimeError("down")
        sf.reel_update = boom
        sf.record_youtube("R-1", "abc")  # no exception


def reel(show, idx, slot="Morning", verdict="Winner"):
    return {"Anime__r": {"Name": show}, "Performance_Index__c": idx, "Slot__c": slot, "Verdict__c": verdict}


class TopShowsTests(unittest.TestCase):
    def test_ranks_reels_by_average_index(self):
        from pipeline.fact_topup import top_shows
        rows = [reel("One Piece", 1.6), reel("One Piece", 1.2), reel("Naruto", 1.1), reel("Naruto", 1.3),
                reel("Bleach", 2.0), reel("Bleach", 1.0), reel("Black Clover", 3.0),  # 1 Reel only: not enough evidence
                reel("Fool Night", 0.5), reel("Fool Night", 0.6),  # loser
                reel("Anime", 4.0), reel("Anime", 4.0),  # news round-ups are not a show
                reel("Jujutsu Kaisen", 5.0, slot="Carousel"), reel("Jujutsu Kaisen", 5.0, slot="Carousel"),
                reel("Naruto", 9.0, verdict="Too young"), {"Anime__r": None, "Performance_Index__c": 2}]
        self.assertEqual([(s["show"], s["avg_index"], s["reels"]) for s in top_shows(rows, 3)],
                         [("Bleach", 1.5, 2), ("One Piece", 1.4, 2), ("Naruto", 1.2, 2)])

    def test_limit_and_empty(self):
        from pipeline.fact_topup import top_shows
        self.assertEqual(top_shows([], 3), [])
        rows = [reel(s, 1.5) for s in ("A", "A", "B", "B", "C", "C", "D", "D")]
        self.assertEqual(len(top_shows(rows, 3)), 3)

    def test_candidates_characters_then_main_then_lists(self):
        from pipeline.fact_topup import page_candidates
        groups = page_candidates({"name": "Bleach", "aliases": ["BLEACH", "ブリーチ"],
                                  "characters": [["Ichigo Kurosaki", "Kurosaki Ichigo"], ["Rukia Kuchiki"]]})
        self.assertEqual(groups[0], ["Ichigo Kurosaki", "Kurosaki Ichigo"])
        self.assertEqual(groups[2], ["Bleach", "BLEACH", "Bleach (manga)"])
        self.assertIn("List of Bleach characters", groups[3])
        self.assertTrue(any("story arcs" in t for g in groups for t in g))


class TopUpShowTests(unittest.TestCase):
    def pages(self, title, opener=None):
        texts = {"Luffy": "Monkey D. Luffy is the protagonist of the One Piece manga.",
                 "Zoro": "Roronoa Zoro is a character in the One Piece manga.",
                 "Nami": "Nami is a navigator in the One Piece anime.",
                 "Usopp": "Usopp is a sniper in the One Piece manga.",
                 "Bleach": "Bleach is a chemical."}
        return (title, f"https://en.wikipedia.org/wiki/{title}", texts[title]) if title in texts else None

    def test_skips_done_tried_and_namesakes_and_respects_budgets(self):
        from pipeline import fact_topup
        from pipeline.ingest import KnowledgeStore
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "anime_metadata.json").write_text(json.dumps({"anime": [{"name": "One Piece", "aliases": [],
                "anilist_id": 21, "knowledge_file": "one_piece.jsonl", "id_prefix": "OP", "genres": [], "active": True,
                "image_block_terms": []}]}))
            Path(tmp, "one_piece.jsonl").write_text("")
            store = KnowledgeStore(Path(tmp))
            entry = store.anime("One Piece")
            store.facts_for = lambda name: [{"source_url": "https://en.wikipedia.org/wiki/Luffy", "verified": True}]
            tried = {"https://en.wikipedia.org/wiki/Zoro": "2026-11-20"}
            ingested = []

            def fake_ingest(llm, store, entry, title, opener):
                ingested.append(title)
                return {"proposed": 6, "accepted": 4, "rejected": 2}
            anime = {"name": "One Piece", "characters": [["Luffy"], ["Zoro"], ["Bleach"], ["Missing"], ["Nami"], ["Usopp"]]}
            with mock.patch.object(fact_topup, "wiki_page", self.pages), mock.patch.object(fact_topup, "ingest_page", fake_ingest):
                budget = {"llm_calls": 6}
                out = fact_topup.top_up_show(None, store, anime, entry, None, 2, tried, date(2026, 12, 1), budget)
                self.assertEqual(ingested, ["Nami", "Usopp"])  # Luffy done, Zoro tried recently, Bleach a namesake
                self.assertEqual(out, {"pages": 2, "accepted": 8, "rejected": 4})
                self.assertEqual(budget["llm_calls"], 4)
                self.assertEqual(tried["https://en.wikipedia.org/wiki/Nami"], "2026-12-01")
                ingested.clear()
                fact_topup.top_up_show(None, store, anime, entry, None, 5, {}, date(2026, 12, 1), {"llm_calls": 1})
                self.assertEqual(ingested, ["Zoro"])  # the weekly LLM budget caps the run

    def test_dry_run_only_reads_the_scoreboard(self):
        from pipeline import fact_topup
        sf = FakeSF([reel("One Piece", 1.6), reel("One Piece", 1.4)])
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "anime_metadata.json").write_text(json.dumps({"anime": []}))
            from pipeline.ingest import KnowledgeStore
            out = fact_topup.run(sf, None, store=KnowledgeStore(Path(tmp)), dry_run=True)
        self.assertEqual(out["winners"][0]["show"], "One Piece")
        self.assertIn("Performance_Index__c != null", sf.soql)

    def test_tried_file_keeps_60_days(self):
        from pipeline.fact_topup import load_tried, save_tried
        with tempfile.TemporaryDirectory() as tmp:
            save_tried(Path(tmp), {"old": "2026-08-01", "new": "2026-11-30"}, date(2026, 12, 1))
            self.assertEqual(load_tried(Path(tmp)), {"new": "2026-11-30"})


if __name__ == "__main__":
    unittest.main()
