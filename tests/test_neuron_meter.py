"""The day's budget has to count every Cloudflare call, not just the pictures.

On 9 Dec the ledger read 3,161 of 10,000 Neurons while Cloudflare refused further work
because the day was spent. Three redraws fell back to fetched clips mid-Reel and the
quality checker scored the result 5.0 for mixing visual languages.
"""

import unittest

from video import neuron_meter as nm


class EveryKindOfCallIsCountedTests(unittest.TestCase):
    def setUp(self):
        nm.reset()

    def tearDown(self):
        nm.reset()

    def test_the_voice_is_counted(self):
        """Aura is billed per character and is the dearest thing in a Reel."""
        nm.charge_speech("@cf/deepgram/aura-2-en", "x" * 1000)
        self.assertAlmostEqual(nm.spent(), 2727, delta=1)

    def test_a_narration_costs_more_than_the_pictures(self):
        """The fact that justifies metering it: ~800 characters beats a Reel's worth of frames."""
        nm.charge_speech("@cf/deepgram/aura-2-en", "x" * 800)
        voice = nm.spent()
        nm.reset()
        nm.charge_image(1461)   # what 9 Dec's Reel actually spent on every drawn frame
        self.assertGreater(voice, nm.spent())

    def test_vision_checks_are_counted(self):
        nm.charge_vision("@cf/meta/llama-3.2-11b-vision-instruct", "no")
        self.assertGreater(nm.spent(), 0)

    def test_text_calls_are_counted(self):
        nm.charge_text("@cf/openai/gpt-oss-120b", "a" * 4000, "b" * 4000)
        self.assertGreater(nm.spent(), 0)

    def test_images_land_in_the_same_total(self):
        nm.charge_image(142)
        self.assertEqual(nm.spent(), 142)

    def test_the_total_is_the_sum_of_every_kind(self):
        nm.charge_image(100)
        nm.charge_speech("@cf/deepgram/aura-2-en", "x" * 1000)
        nm.charge_vision("@cf/meta/llama-3.2-11b-vision-instruct", "no")
        self.assertEqual(set(nm.breakdown()), {"images", "voice", "vision"})
        self.assertEqual(nm.spent(), sum(nm.breakdown().values()))


class CloudflaresOwnNumberWinsTests(unittest.TestCase):
    def setUp(self):
        nm.reset()

    def tearDown(self):
        nm.reset()

    def test_a_reported_cost_is_used_as_given(self):
        """Chat completions report usage.neurons: that is the real number, not our arithmetic."""
        nm.charge_reported(1234)
        self.assertEqual(nm.spent(), 1234)

    def test_an_unknown_model_is_still_charged(self):
        """Erring high costs a frame; erring low costs the end of a Reel."""
        nm.charge_text("@cf/some/model-we-have-no-rate-for", "a" * 4000, "b" * 4000)
        self.assertGreater(nm.spent(), 0)

    def test_an_unpriced_voice_is_not_invented(self):
        self.assertEqual(nm.charge_speech("@cf/some/unknown-voice", "x" * 1000), 0.0)


class DrainingHandsOverTheWholeRunTests(unittest.TestCase):
    def setUp(self):
        nm.reset()

    def tearDown(self):
        nm.reset()

    def test_drain_returns_the_total_and_resets(self):
        nm.charge_image(50)
        nm.charge_speech("@cf/deepgram/aura-2-en", "x" * 100)
        total = nm.drain()
        self.assertGreater(total, 50)
        self.assertEqual(nm.spent(), 0, "draining twice would bank the same spend again")

    def test_draining_nothing_is_harmless(self):
        self.assertEqual(nm.drain(), 0)


if __name__ == "__main__":
    unittest.main()


