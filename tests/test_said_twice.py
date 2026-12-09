"""A Reel must not say the same line twice, and must not lose a fact to the tidy-up.

9 Dec, the Hancock Reel, scene 2, in one breath: "Her Love-Love Fruit lets her turn anyone charmed by her
into stone. Her Love-Love Fruit lets her turn those charmed by her into stone." It was also read aloud as
"lu lu fruit", because Kokoro cannot say a hyphenated doubled name.
"""

import unittest

from pipeline.run_reel import drop_repeated_sentences, is_name, same_line, say_key
from video.tts import apply_pronunciations, split_doubled


class TheReelSaidItTwiceTests(unittest.TestCase):
    def dropped(self, *narrations):
        script = {"scenes": [{"narration": n} for n in narrations]}
        return drop_repeated_sentences(script), script

    def test_the_hancock_line(self):
        dropped, script = self.dropped(
            "Her Love-Love Fruit lets her turn anyone charmed by her into stone. "
            "Her Love-Love Fruit lets her turn those charmed by her into stone.")
        self.assertEqual(dropped, ["Her Love-Love Fruit lets her turn those charmed by her into stone."])
        self.assertEqual(script["scenes"][0]["narration"],
                         "Her Love-Love Fruit lets her turn anyone charmed by her into stone.")

    def test_a_word_for_word_repeat_in_a_later_scene_goes(self):
        dropped, _ = self.dropped("He simply lacks interest in her.", "He simply lacks interest in her.")
        self.assertEqual(len(dropped), 1)

    def test_two_facts_that_differ_by_a_name_both_stay(self):
        dropped, _ = self.dropped("Portgas D. Ace finally died in battle at the gates of Marineford.",
                                  "Portgas D. Sabo finally died in battle at the gates of Marineford.")
        self.assertEqual(dropped, [], "dropping a repeat is a tidy-up; dropping a fact is a lie")

    def test_two_facts_that_differ_by_a_number_both_stay(self):
        dropped, _ = self.dropped("The crew sailed for 2 years before the war at the gates.",
                                  "The crew sailed for 5 years before the war at the gates.")
        self.assertEqual(dropped, [])

    def test_two_facts_that_differ_by_a_place_both_stay(self):
        dropped, _ = self.dropped("The Straw Hats finally made their way towards the island of Wano.",
                                  "The Straw Hats finally made their way towards the island of Dressrosa.")
        self.assertEqual(dropped, [])

    def test_a_three_word_line_is_left_alone_either_way(self):
        self.assertEqual(self.dropped("Ace died there.", "Sabo died there.")[0], [],
                         "a swapped name in a short line is the fact, not a rewording")
        self.assertEqual(self.dropped("Ace died there.", "Ace died there.")[0], [],
                         "our splitter makes fragments this short; it is not safe to call one a repeat")

    def test_a_repeat_of_four_words_or_more_does_go(self):
        dropped, _ = self.dropped("Hancock turns them to stone.", "Hancock turns them to stone.")
        self.assertEqual(len(dropped), 1)

    def test_a_scene_is_never_left_with_nothing_to_say(self):
        dropped, script = self.dropped("Boa Hancock can turn anyone who is charmed into solid stone.",
                                       "Boa Hancock can turn anyone who is charmed into solid stone.")
        self.assertTrue(script["scenes"][1]["narration"], "an empty scene is worse than a repeated one")

    def test_punctuation_and_case_do_not_hide_a_repeat(self):
        self.assertEqual(say_key("Her Love-Love Fruit, truly!"), "her love love fruit truly")

    def test_is_name_reads_the_sentence_as_written(self):
        self.assertTrue(is_name("wano", "towards the island of Wano."))
        self.assertFalse(is_name("those", "lets her turn those charmed into stone."))

    def test_same_line_needs_equal_length(self):
        self.assertFalse(same_line(["a", "b"], "A b.", ["a", "b", "c"], "A b c."))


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
