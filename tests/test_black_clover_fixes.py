"""9 Dec Black Clover Reel: wrong character on the hook, fragment captions, a false music credit, posted short of pictures."""
import unittest

from pipeline import run_reel
from video.picture_ranker import wrong_character
from video.tts import Word, caption_chunks


def words(text):
    return [Word(x, i * 0.3, i * 0.3 + 0.25) for i, x in enumerate(text.split())]


class CaptionPhrasesTest(unittest.TestCase):
    def test_no_phrase_ends_on_a_small_word(self):
        chunks = [" ".join(w.text for w in c) for c in caption_chunks(words(
            "He arrived in Clover from the Land of the Sun. He acted as a mentor and pushed them to surpass their limits."))]
        self.assertIn("from the Land", chunks)
        self.assertIn("of the Sun.", chunks)
        self.assertNotIn("Land of the", chunks)
        for c in chunks:
            self.assertNotIn(c.split()[-1].lower(), {"the", "a", "of", "as", "to", "in"}, chunks)

    def test_never_leaves_one_word_alone_to_do_it(self):
        chunks = [[w.text for w in c] for c in caption_chunks(words("acted as a mentor"))]
        self.assertTrue(all(len(c) >= 2 for c in chunks), chunks)


class MusicCreditTest(unittest.TestCase):
    def test_the_trending_audio_cut_drops_our_library_credit(self):
        caption = 'Yami was an outsider.\n\n#anime\n\nMusic: "Everyone" by Keffy Kay (CC BY 3.0, jamendo)'
        self.assertEqual(run_reel.without_music_credit(caption), "Yami was an outsider.\n\n#anime")


class WrongCharacterTest(unittest.TestCase):
    scene = {"narration": "Before Yami led the Black Bulls, he arrived in Clover.", "image_style": "character"}

    def test_another_named_character_is_wrong(self):
        self.assertTrue(wrong_character(self.scene, "Black Bulls", "Zora Ideale"))

    def test_the_named_character_or_unknown_is_fine(self):
        self.assertFalse(wrong_character(self.scene, "Black Bulls", "Yami Sukehiro"))
        self.assertFalse(wrong_character(self.scene, "Black Bulls", "unknown character"))
        self.assertFalse(wrong_character({"narration": "He built a squad.", "image_style": "character"}, "", "Zora Ideale"))


class ShortOfPicturesTest(unittest.TestCase):
    def manifest(self, short, could_not_draw):
        return {"validation": {"summary": {"duration": 40}}, "images": [], "visual_qa": {"status": "checked"},
                "scenes_short_of_pictures": short, "could_not_draw": could_not_draw}

    def test_held_when_nothing_could_be_drawn_and_scenes_are_short(self):
        issues = run_reel.qa_review(self.manifest([2, 3], True), {"scenes": []}, {})
        self.assertTrue(any(i.startswith("pictures: scene(s) 2, 3") for i in issues), issues)

    def test_not_held_when_drawing_worked(self):
        issues = run_reel.qa_review(self.manifest([2], False), {"scenes": []}, {})
        self.assertFalse(any(i.startswith("pictures:") for i in issues), issues)


if __name__ == "__main__":
    unittest.main()
