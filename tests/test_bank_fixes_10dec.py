import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from pipeline import run_reel
from pipeline.writer import FORMAT_GUIDE, guide_for


class Sf:
    def __init__(self, rows):
        self.rows = rows
        self.queries = []

    def query(self, soql):
        self.queries.append(soql)
        return self.rows


class RepeatCheckTest(unittest.TestCase):
    def setUp(self):
        self.ledger = Path(tempfile.mkdtemp()) / "covered.jsonl"
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        self.ledger.write_text(json.dumps({"id": "R-OP", "date": today, "show": "One Piece", "topic": "Straw hat",
                                           "facts": ["NEWS-001", "NEWS-004", "OP-012", "OP-013"]}) + "\n")

    def test_news_numbers_are_not_facts(self):
        # 10 Dec: an Apothecary Diaries script was a "repeat" of a One Piece Reel because both had NEWS-001/NEWS-004
        self.assertIsNone(run_reel.covered_before(Sf([]), "Q-1", ["NEWS-001", "NEWS-004"], ledger_path=self.ledger,
                                                  show="The Apothecary Diaries Season 3"))

    def test_other_shows_never_count(self):
        self.assertIsNone(run_reel.covered_before(Sf([]), "Q-1", ["OP-012", "OP-013"], ledger_path=self.ledger, show="Bleach"))

    def test_same_show_same_facts_still_blocked(self):
        hit = run_reel.covered_before(Sf([]), "Q-1", ["OP-012", "OP-013"], ledger_path=self.ledger, show="One Piece")
        self.assertEqual(hit["id"], "R-OP")

    def test_salesforce_rows_compare_by_show(self):
        sf = Sf([{"External_Id__c": "R-AD", "Topic__c": "x", "Knowledge_Ids__c": "AD-1,AD-2",
                  "Anime__r": {"Name": "The Apothecary Diaries Season 3"}, "CreatedDate": "2026-12-06T00:00:00.000+0000"}])
        self.assertIsNone(run_reel.covered_before(sf, "Q-1", ["AD-1", "AD-2"], ledger_path=self.ledger, show="Naruto"))
        self.assertIsNotNone(run_reel.covered_before(sf, "Q-1", ["AD-1", "AD-2"], ledger_path=self.ledger,
                                                     show="The Apothecary Diaries"))

    def test_recent_usage_reads_the_full_30_day_fact_window(self):
        rows = [{"Knowledge_Ids__c": "OP-020,OP-024", "Anime__r": {"Name": "One Piece"}}]
        sf = Sf(rows)
        ids, shows = run_reel.recent_usage(sf, exclude="Q-current")
        self.assertEqual(ids, {"OP-020", "OP-024"})
        self.assertEqual(shows, ["One Piece"])
        self.assertIn("CreatedDate = LAST_N_DAYS:30", sf.queries[0])
        self.assertIn("External_Id__c != 'Q-current'", sf.queries[0])
        self.assertIn("LIMIT 500", sf.queries[0])

    def test_recent_usage_fails_closed_when_coverage_cannot_be_read(self):
        class BrokenSf:
            def query(self, soql):
                raise OSError("Salesforce unavailable")

        with self.assertRaisesRegex(RuntimeError, "30-day fact coverage"):
            run_reel.recent_usage(BrokenSf())


class FormatGuideTest(unittest.TestCase):
    def test_invented_format_does_not_crash(self):
        g = guide_for("Character Study")
        self.assertEqual(g["mode"], "fact")
        self.assertIn("Character Study", g["shape"])

    def test_no_fixed_scene_order(self):
        for name, g in FORMAT_GUIDE.items():
            self.assertNotIn("->", g["shape"], name)


class EnoughPicturesTest(unittest.TestCase):
    def test_captions_on_empty_background_stop_before_render(self):
        from video.render import NotEnoughPictures, check_enough_pictures
        with self.assertRaises(NotEnoughPictures) as ctx:
            check_enough_pictures({"anime": "The World's Strongest Witch"}, [["a.jpg"], [], [], []], True, 5)
        self.assertIn("only 1 of 4 scenes", str(ctx.exception))
        check_enough_pictures({"anime": "Naruto"}, [["a.jpg"], ["b.jpg"], [], []], True, 0)  # half is enough


if __name__ == "__main__":
    unittest.main()
