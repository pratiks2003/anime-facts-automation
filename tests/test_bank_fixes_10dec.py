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


if __name__ == "__main__":
    unittest.main()
