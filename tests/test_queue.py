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


class DrawReportingTests(unittest.TestCase):
    """A Reel made entirely of fetched pictures must say so, not look like bad editing."""

    def test_the_report_carries_what_we_drew_and_whether_we_could(self):
        from pipeline.run_reel import render_report

        manifest = {"frames_drawn": 0, "could_not_draw": True, "visual_qa": {"edit_score": 4.0},
                    "validation": {"summary": {"duration": 32.4}}}
        report = render_report(manifest, {}, [])
        self.assertEqual(report["frames_drawn"], 0)
        self.assertTrue(report["could_not_draw"],
                        "an edit score of 4 means something different when nothing could be drawn")

    def test_a_normal_render_reports_what_it_drew(self):
        from pipeline.run_reel import render_report

        report = render_report({"frames_drawn": 9, "could_not_draw": False, "validation": {"summary": {}}}, {}, [])
        self.assertEqual(report["frames_drawn"], 9)
        self.assertFalse(report["could_not_draw"])

    def test_the_report_exposes_the_final_public_assets(self):
        from pipeline.run_reel import render_report

        manifest = {
            "video": "/tmp/output/video.mp4",
            "cover": "/tmp/output/cover.jpg",
            "manifest": "/tmp/output/manifest.json",
            "final_shots": [{"shot": 1, "layout": "full_bleed", "source": "/tmp/a.jpg"}],
            "shots": [1],
            "shots_boxed": 0,
        }
        report = render_report(manifest, {}, [], {"video": "https://example.org/final.mp4",
                                                   "cover": "https://example.org/cover.jpg"})
        self.assertEqual(report["final_assets"]["public"]["video"], "https://example.org/final.mp4")
        self.assertEqual(report["video_asset"], "/tmp/output/video.mp4")
        self.assertEqual(report["shots_per_scene"], [1])
        self.assertEqual(report["shots_boxed"], 0)
        self.assertEqual(report["final_shots"][0]["layout"], "full_bleed")
