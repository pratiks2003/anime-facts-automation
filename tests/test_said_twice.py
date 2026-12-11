"""A Reel must not say the same line twice, and must not lose a fact to the tidy-up.

9 Dec, the Hancock Reel, scene 2, in one breath: "Her Love-Love Fruit lets her turn anyone charmed by her
into stone. Her Love-Love Fruit lets her turn those charmed by her into stone." It was also read aloud as
"lu lu fruit", because Kokoro cannot say a hyphenated doubled name.
"""

import unittest

from video.tts import apply_pronunciations, split_doubled


class TheVoiceCanSayDevilFruitsTests(unittest.TestCase):
    def test_every_doubled_fruit_name_is_split_for_the_voice(self):
        for name in ("Love-Love", "Gum-Gum", "Flame-Flame", "Flower-Flower", "Chop-Chop", "Rumble-Rumble"):
            spoken = split_doubled(f"the {name} Fruit")
            self.assertEqual(spoken, f"the {name.split('-')[0]} {name.split('-')[1]} Fruit", name)

    def test_ordinary_hyphenated_words_are_left_alone(self):
        for phrase in ("a well-known swordsman", "his anti-magic sword", "a half-hearted punch"):
            self.assertEqual(split_doubled(phrase), phrase)

    def test_an_explicit_respelling_still_wins(self):
        out = apply_pronunciations("Luffy ate the Gum-Gum Fruit", {"Luffy": "Loo-fee"})
        self.assertIn("Loo-fee", out)
        self.assertIn("Gum Gum", out, "the dictionary runs first, then the hyphen is split")

    def test_it_is_case_insensitive(self):
        self.assertEqual(split_doubled("the LOVE-LOVE fruit"), "the LOVE LOVE fruit")
