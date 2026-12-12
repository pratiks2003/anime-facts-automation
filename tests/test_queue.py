"""The queue: a Reel made ahead of time is banked, never posted."""

import unittest


class FakeSalesforce:
    def __init__(self):
        self.reel = {}
        self.job = {}

    def reel_update(self, content_id, **fields):
        self.reel.setdefault(content_id, {}).update(fields)

    def job_update(self, job_id, **fields):
        self.job.setdefault(job_id, {}).update(fields)


class BankInQueueTests(unittest.TestCase):
    def test_a_banked_reel_is_ready_to_be_drawn_and_never_approved(self):
        from pipeline.run_reel import bank_in_queue

        sf = FakeSalesforce()
        self.assertEqual(bank_in_queue(sf, "Q-20261209-101500", "job-1"), 0)

        reel = sf.reel["Q-20261209-101500"]
        self.assertEqual(reel["Status__c"], "Rendered")
        self.assertEqual(reel["Approval_Status__c"], "Pending",
                         "Approved or Auto-Approved would publish it the moment it finished rendering")
        self.assertIsNone(reel["Hold_Reason__c"], "a cleared hold is what marks it ready for a slot")
        self.assertEqual(sf.job["job-1"]["Status__c"], "Succeeded")
        self.assertEqual(sf.job["job-1"]["Stage__c"], "Banked in the queue")

    def test_publish_gate_blocks_a_pending_reel(self):
        from pipeline.run_reel import require_approved

        class PublishGateSalesforce(FakeSalesforce):
            def reel_update(self, content_id, **fields):
                super().reel_update(content_id, **fields)

            def query(self, soql):
                return [{"Status__c": "Rendered", "Approval_Status__c": "Pending",
                         "Hold_Reason__c": "Quality score 7.8"}]

        sf = PublishGateSalesforce()
        self.assertFalse(require_approved(sf, "R-HELD", "job-held"))
        self.assertTrue(str(sf.reel["R-HELD"]["Hold_Reason__c"]).startswith("Blocked:"))
        self.assertEqual(sf.job["job-held"]["Stage__c"], "Blocked: approval required")

    def test_the_queue_slot_name_matches_salesforce(self):
        """ReelQueue.SLOT in Apex and QUEUE_SLOT here are the same string or nothing is ever banked."""
        import pathlib
        import re

        from pipeline.run_reel import QUEUE_SLOT

        apex = pathlib.Path("force-app/main/default/classes/ReelQueue.cls").read_text()
        match = re.search(r"String SLOT = '([^']+)'", apex)
        self.assertIsNotNone(match, "ReelQueue.SLOT is gone or renamed")
        self.assertEqual(QUEUE_SLOT, match.group(1))

    def test_the_queue_slot_is_a_real_picklist_value(self):
        import pathlib

        from pipeline.run_reel import QUEUE_SLOT

        field = pathlib.Path(
            "force-app/main/default/objects/Anime_Content__c/fields/Slot__c.field-meta.xml").read_text()
        self.assertIn(f"<fullName>{QUEUE_SLOT}</fullName>", field,
                      "a restricted picklist rejects the value, so banking would fail at insert")


if __name__ == "__main__":
    unittest.main()


