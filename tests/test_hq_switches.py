import unittest

from pipeline import run_reel


class FakeSf:
    def __init__(self):
        self.reels, self.jobs = [], []

    def reel_update(self, cid, **fields):
        self.reels.append((cid, fields))

    def job_update(self, job, **fields):
        self.jobs.append((job, fields))


class PostingSwitchesTest(unittest.TestCase):
    def test_missing_switches_mean_on(self):
        self.assertEqual(run_reel.platforms_on({}), {"instagram": True, "youtube": True, "facebook": True})

    def test_a_switch_set_to_false_is_off(self):
        on = run_reel.platforms_on({"instagram": False, "youtube": True})
        self.assertFalse(on["instagram"])
        self.assertTrue(on["youtube"])
        self.assertTrue(on["facebook"])

    def test_a_bank_reel_goes_back_in_the_bank(self):
        sf = FakeSf()
        self.assertEqual(run_reel.back_to_bank(sf, "Q-1", "job", "Evening"), 0)
        cid, fields = sf.reels[0]
        self.assertEqual(fields["Slot__c"], "Queue")
        self.assertIsNone(fields["Scheduled_For__c"])
        self.assertEqual(fields["Approval_Status__c"], "Pending")
        self.assertEqual(sf.jobs[0][1]["Status__c"], "Succeeded")

    def test_a_carousel_is_held_not_banked(self):
        sf = FakeSf()
        run_reel.back_to_bank(sf, "R-1-CR", "job", "Carousel")
        self.assertNotIn("Slot__c", sf.reels[0][1])
        self.assertIn("Instagram posting is off", sf.reels[0][1]["Hold_Reason__c"])


if __name__ == "__main__":
    unittest.main()


class RepeatTopicTest(unittest.TestCase):
    class Sf:
        def __init__(self, rows):
            self.rows = rows

        def query(self, soql):
            self.soql = soql
            return self.rows

    def test_same_facts_as_a_recent_reel_is_a_repeat(self):
        sf = self.Sf([{"External_Id__c": "R-20261201-MD", "Topic__c": "Black Bulls: Rejects to Heroes",
                       "Knowledge_Ids__c": "BC-018,BC-016,BC-012", "CreatedDate": "2026-12-01T07:40:10.000+0000"}])
        hit = run_reel.covered_before(sf, "Q-1", ["BC-012", "BC-016", "BC-099"])
        self.assertEqual(hit["id"], "R-20261201-MD")
        self.assertEqual(hit["shared"], ["BC-012", "BC-016"])
        self.assertIn(f"LAST_N_DAYS:{run_reel.REPEAT_DAYS}", sf.soql)

    def test_the_repo_ledger_remembers_after_the_org_forgot(self):
        import json, tempfile
        from datetime import datetime, timezone
        from pathlib import Path

        ledger = Path(tempfile.mkdtemp()) / "covered.jsonl"
        recent = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        ledger.write_text(json.dumps({"id": "R-OLD", "date": recent, "show": "Black Clover", "topic": "Yami's origin",
                                      "facts": ["BC-012", "BC-016"]}) + "\n" +
                          json.dumps({"id": "R-ANCIENT", "date": "2020-01-01", "show": "Naruto", "topic": "x",
                                      "facts": ["NA-1", "NA-2"]}) + "\n")
        hit = run_reel.covered_before(self.Sf([]), "Q-1", ["BC-012", "BC-016"], ledger_path=ledger)
        self.assertEqual(hit["id"], "R-OLD")
        self.assertIsNone(run_reel.covered_before(self.Sf([]), "Q-1", ["NA-1", "NA-2"], ledger_path=ledger))  # past a year

    def test_one_shared_fact_is_not_a_repeat(self):
        sf = self.Sf([{"External_Id__c": "R-1", "Topic__c": "x", "Knowledge_Ids__c": "BC-012,BC-020"}])
        self.assertIsNone(run_reel.covered_before(sf, "Q-1", ["BC-012", "BC-030"]))

    def test_script_fact_ids_in_order(self):
        script = {"scenes": [{"knowledge_ids": ["A", "B"]}, {"knowledge_ids": ["B", "C"]}, {}]}
        self.assertEqual(run_reel.script_fact_ids(script), ["A", "B", "C"])
