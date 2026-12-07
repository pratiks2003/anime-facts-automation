import unittest
from datetime import datetime, timedelta, timezone


class AudienceHoursTests(unittest.TestCase):
    def test_spread_splits_by_ist_hour(self):
        from pipeline.audience_hours import spread
        start = datetime(2026, 12, 8, 3, 0, tzinfo=timezone.utc)  # 08:30 IST
        parts = spread(start, start + timedelta(hours=2))
        self.assertEqual(parts, {8: 0.5, 9: 1.0, 10: 0.5})

    def test_views_land_in_the_hours_between_readings(self):
        from pipeline.audience_hours import summary, update
        t0 = datetime(2026, 12, 8, 12, 30, tzinfo=timezone.utc)   # 18:00 IST
        old = (t0 - timedelta(days=3)).isoformat()
        new = (t0 - timedelta(hours=2)).isoformat()
        s = update(None, {"instagram": {"a": {"views": 100, "published": old}, "b": {"views": 10, "published": new}}}, t0)
        self.assertEqual(s["intervals"], {})  # first reading: nothing to compare yet
        s = update(s, {"instagram": {"a": {"views": 130, "published": old}, "b": {"views": 70, "published": new}}},
                   t0 + timedelta(hours=1))                      # 18:00-19:00 IST
        s = update(s, {"instagram": {"a": {"views": 131, "published": old}, "b": {"views": 71, "published": new}}},
                   t0 + timedelta(hours=2))                      # 19:00-20:00 IST: quiet
        self.assertEqual(s["intervals"]["instagram"], 4)
        out = summary(s)["instagram"]
        self.assertEqual(out["all"]["peak_hours_ist"][0], "18")
        self.assertEqual(out["settled"]["peak_hours_ist"][0], "18")
        self.assertGreater(out["settled"]["index_by_hour_ist"]["18"], out["settled"]["index_by_hour_ist"]["19"])
        self.assertIsNone(out["all"]["index_by_hour_ist"]["03"])  # never observed

    def test_long_gaps_and_drops_are_ignored(self):
        from pipeline.audience_hours import update
        t0 = datetime(2026, 12, 8, 0, 0, tzinfo=timezone.utc)
        s = update(None, {"youtube": {"v": {"views": 50, "published": None}}}, t0)
        s = update(s, {"youtube": {"v": {"views": 40, "published": None}}}, t0 + timedelta(hours=3))   # count went down
        s = update(s, {"youtube": {"v": {"views": 90, "published": None}}}, t0 + timedelta(hours=40))  # gap too long
        self.assertEqual(s["intervals"], {})


if __name__ == "__main__":
    unittest.main()
