import json
import tempfile
import unittest
from pathlib import Path

from tools.sync_knowledge import all_notes, archive_notes, archived_notes, library_documents


def note(i, lib=None, date="2026-12-01T10:00:00.000+0000", text=None):
    return {"Id": f"a0X{i}", "CreatedDate": date, "Library__c": lib, "Topic__c": "hooks", "Area__c": None,
            "Lesson__c": text or f"lesson {i}", "Recorded_By__c": "Strategist", "Source_Reel__c": None}


class NotesArchiveTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        for lib in ["Senpai_Craft", "Senpai_Learnings"]:
            (self.root / lib).mkdir()

    def test_notes_are_saved_per_library_and_survive_the_org(self):
        through = archive_notes([note(1, "Senpai_Craft"), note(2, date="2026-12-05T10:00:00.000+0000")], set(), self.root)
        self.assertEqual(through, "2026-12-05T10:00:00.000+0000")
        self.assertTrue((self.root / "Senpai_Craft" / "notes.jsonl").exists())
        self.assertTrue((self.root / "Senpai_Learnings" / "notes.jsonl").exists())  # no library -> Learnings
        # the org later deletes note 1: the library is still built with it
        docs = library_documents("Senpai_Craft", all_notes([], self.root), self.root)
        self.assertIn("lesson 1", docs["agent-notes-hooks.txt"].decode())

    def test_retired_notes_leave_the_archive(self):
        archive_notes([note(1, "Senpai_Craft"), note(3, "Senpai_Craft")], set(), self.root)
        archive_notes([note(3, "Senpai_Craft")], {"a0X1"}, self.root)
        self.assertEqual([r["Id"] for r in archived_notes(self.root)], ["a0X3"])

    def test_live_copy_wins_and_no_duplicates(self):
        archive_notes([note(1, "Senpai_Craft")], set(), self.root)
        merged = all_notes([note(1, "Senpai_Craft", text="edited")], self.root)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["Lesson__c"], "edited")

    def test_rerun_changes_nothing(self):
        archive_notes([note(1, "Senpai_Craft")], set(), self.root)
        before = (self.root / "Senpai_Craft" / "notes.jsonl").read_text()
        archive_notes([note(1, "Senpai_Craft")], set(), self.root)
        self.assertEqual(before, (self.root / "Senpai_Craft" / "notes.jsonl").read_text())
        self.assertEqual(json.loads(before.splitlines()[0])["Id"], "a0X1")


class CoveredLedgerTest(unittest.TestCase):
    def test_published_reels_are_added_once(self):
        from tools.sync_knowledge import archive_covered, covered_document

        path = Path(tempfile.mkdtemp()) / "covered.jsonl"
        rows = [{"External_Id__c": "R-1", "CreatedDate": "2026-12-01T07:40:10.000+0000", "Anime__r": {"Name": "Black Clover"},
                 "Topic__c": "Yami's origin", "Knowledge_Ids__c": "BC-012,BC-016"}]
        self.assertEqual(archive_covered(rows, path), 1)
        self.assertEqual(archive_covered(rows, path), 0)
        doc = covered_document(path).decode()
        self.assertIn("## Black Clover - already covered", doc)
        self.assertIn("2026-12-01: Yami's origin (facts BC-012, BC-016)", doc)


if __name__ == "__main__":
    unittest.main()
