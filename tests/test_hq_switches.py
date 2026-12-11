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


