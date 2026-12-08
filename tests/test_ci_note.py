"""The guard's note to HQ when a merged change needs a Salesforce deploy."""

import tempfile
import unittest
from pathlib import Path

from pipeline.ci_note import main, summary


class CiNoteTests(unittest.TestCase):
    def test_summary_names_what_changed(self):
        out = summary(["force-app/main/default/classes/Playbook.cls",
                       "force-app/main/default/lwc/senpaiHq/senpaiHq.js"], "abc1234", "o/r")
        self.assertIn("Apex", out)
        self.assertIn("the HQ page", out)
        self.assertIn("https://github.com/o/r/commit/abc1234", out)
        self.assertIn("sf project deploy start", out)

    def test_no_salesforce_files_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp) / "files.txt"
            empty.write_text("\n")
            self.assertEqual(main([str(empty), "sha"]), 0)

    def test_a_missing_list_is_not_an_error(self):
        self.assertEqual(main(["/nope/files.txt", "sha"]), 0)


if __name__ == "__main__":
    unittest.main()
