"""10 Dec night: two Reels the new picture library could not save, because the story itself was off."""

import unittest

from pipeline.run_reel import process_talk, story_changed

SAKURA_PLAN = {"topic": "Sakura's three-minute antidote and Chiyo's final dose against Sasori",
               "hooks": {"spoken": "Sakura had three minutes of protection against Sasori's poison.",
                         "text": "THREE MINUTES TO FIGHT"}}


def script(title, *lines, anime="Naruto: Shippuden", caption="", ids=("NS-001",)):
    return {"title": title, "anime": anime, "caption": caption,
            "scenes": [{"narration": n, "knowledge_ids": list(ids)} for n in lines]}


class ProcessTalkTests(unittest.TestCase):
    def test_the_usopp_reel_is_refused(self):
        s = script("This Usopp Claim Is Not Verified In This Pack",
                   "We checked the fact pack. This Usopp scene isn't verified here.",
                   "OP-038 confirms Kaya studies to become a doctor after Usopp leaves Syrup Village.",
                   "Send the exact episode and timestamp. We will verify the frame before this reel goes live.",
                   anime="One Piece", caption="our source pack does not back it up", ids=("OP-038",))
        found = " ".join(process_talk(s))
        for where in ("title", "caption", "scene 1", "scene 2", "scene 3"):
            self.assertIn(where, found)
        self.assertIn("OP-038", found)

    def test_a_story_passes(self):
        s = script("Naruto's Hidden Burden", "Naruto grew up unaware that the Nine-Tails was sealed inside him.",
                   "A village-wide decree forbade people from mentioning it.", "Evangelion fans know EVA-01 too.")
        self.assertEqual(process_talk(s), [])


class StoryChangedTests(unittest.TestCase):
    def test_writer_switched_to_a_story_the_facts_carry(self):
        s = script("Naruto's Hidden Burden", "Naruto grew up unaware that the Nine-Tails was sealed inside him.",
                   "So Naruto grew up without knowing why the village treated him differently.")
        self.assertTrue(story_changed(s, SAKURA_PLAN))

    def test_same_story_kept(self):
        s = script("Three Minutes", "Sakura had three minutes before Sasori's poison won.", "Chiyo gave her last dose.")
        self.assertFalse(story_changed(s, SAKURA_PLAN))

    def test_a_plan_without_names_never_counts_as_changed(self):
        s = script("Anything", "Some line.")
        self.assertFalse(story_changed(s, {"topic": "the three rules nobody follows", "hooks": {}}))
        self.assertFalse(story_changed(s, {}))

    def test_show_name_alone_is_not_a_match(self):
        plan = {"topic": "Naruto: Shippuden's Sasori puppet secret"}
        s = script("Naruto's Hidden Burden", "Naruto grew up alone.")
        self.assertTrue(story_changed(s, plan))


if __name__ == "__main__":
    unittest.main()
