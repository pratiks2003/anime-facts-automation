import unittest

from pipeline import youtube_covers


class FakeSF:
    def __init__(self, rows):
        self.rows = rows
        self.soql = []
        self.updates = []

    def query(self, soql):
        self.soql.append(soql)
        return self.rows

    def reel_update(self, content_id, **fields):
        self.updates.append((content_id, fields))


def reel(n, **over):
    row = {
        "Id": f"a0{n}",
        "External_Id__c": f"R-{n}",
        "YouTube_Video_Id__c": f"vid{n}",
        "Cover_URL__c": f"https://example.com/{n}.jpg",
    }
    row.update(over)
    return row


class CoverBackfillTest(unittest.TestCase):
    def test_only_asks_for_shorts_whose_cover_was_never_applied(self):
        sf = FakeSF([])
        youtube_covers.pending(sf, limit=3)
        soql = sf.soql[0]
        self.assertIn("YouTube_Cover_Set__c = false", soql)
        self.assertIn("YouTube_Video_Id__c != null", soql)
        self.assertIn("Cover_URL__c != null", soql)
        self.assertIn("ORDER BY CreatedDate DESC", soql)
        self.assertIn("LIMIT 3", soql)

    def test_sets_the_cover_and_marks_the_reel(self):
        sf = FakeSF([reel(1), reel(2)])
        calls = []

        def setter(video_id, cover):
            calls.append((video_id, cover))
            return "set"

        out = youtube_covers.run(sf, limit=2, setter=setter)
        self.assertEqual(calls, [("vid1", "https://example.com/1.jpg"), ("vid2", "https://example.com/2.jpg")])
        self.assertEqual(out, {"tried": 2, "set": 2, "stopped": None})
        self.assertEqual(sf.updates, [("R-1", {"YouTube_Cover_Set__c": True}), ("R-2", {"YouTube_Cover_Set__c": True})])

    def test_a_skipped_short_is_not_marked_so_it_is_retried(self):
        sf = FakeSF([reel(1)])
        out = youtube_covers.run(sf, setter=lambda v, c: "skipped: still processing")
        self.assertEqual(out["set"], 0)
        self.assertEqual(sf.updates, [])

    def test_stops_at_the_daily_thumbnail_limit(self):
        sf = FakeSF([reel(1), reel(2), reel(3)])
        tried = []

        def setter(video_id, cover):
            tried.append(video_id)
            return "failed: 429 daily thumbnail limit for this channel"

        out = youtube_covers.run(sf, limit=3, setter=setter)
        self.assertEqual(tried, ["vid1"])
        self.assertEqual(out["tried"], 1)
        self.assertIn("429", out["stopped"])

    def test_a_failed_write_back_does_not_stop_the_run(self):
        sf = FakeSF([reel(1), reel(2)])

        def boom(content_id, **fields):
            raise RuntimeError("no connection")

        sf.reel_update = boom
        out = youtube_covers.run(sf, limit=2, setter=lambda v, c: "set")
        self.assertEqual(out["set"], 2)


class MarkTest(unittest.TestCase):
    def test_a_publish_time_cover_is_recorded(self):
        sf = FakeSF([])
        self.assertEqual(youtube_covers.mark(sf, "R-9", "set"), "set")
        self.assertEqual(sf.updates, [("R-9", {"YouTube_Cover_Set__c": True})])

    def test_a_cover_that_did_not_land_is_left_for_the_backfill(self):
        sf = FakeSF([])
        youtube_covers.mark(sf, "R-9", "skipped: still processing")
        self.assertEqual(sf.updates, [])


if __name__ == "__main__":
    unittest.main()
