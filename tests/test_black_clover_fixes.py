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


class NoRepeatsTest(unittest.TestCase):
    def test_the_second_ranked_picture_comes_before_any_repeat(self):
        from video.picture_ranker import assign

        scored = {0: [(9, "a.jpg"), (7, "b.jpg")], 1: [(8, "a.jpg"), (3, "bad.jpg")], 2: [(6, "ai_sky.jpg")]}
        out = assign([["a.jpg", "b.jpg"], ["a.jpg", "bad.jpg"], ["ai_sky.jpg"]], [2, 1, 1], scored)
        self.assertEqual(out[0], ["a.jpg", "b.jpg"])
        flat = [p for row in out for p in row]
        self.assertNotIn("bad.jpg", flat)
        self.assertEqual(out[1], ["ai_sky.jpg"], "an unused drawn frame beats repeating a.jpg")


class HouseArtTest(unittest.TestCase):
    def test_fetched_pictures_change_and_keep_their_size_drawn_ones_are_ours(self):
        from PIL import Image
        import numpy as np
        from video.house_style import is_line_art, is_ours, senpai

        rng = np.random.default_rng(1)
        img = Image.fromarray(rng.integers(0, 255, (300, 200, 3), dtype=np.uint8))
        out = senpai(img)
        self.assertEqual(out.size, img.size)
        self.assertGreater(np.abs(np.asarray(out, float) - np.asarray(img, float)).mean(), 5)
        self.assertTrue(is_ours("cache/ai_123.jpg"))
        self.assertFalse(is_ours("cache/wiki_123.jpg"))
        self.assertTrue(is_line_art(Image.new("RGB", (50, 50), (120, 120, 120))))


class LooksArsenalTest(unittest.TestCase):
    def test_every_look_runs_keeps_the_size_and_is_described_for_the_agents(self):
        from PIL import Image
        import numpy as np
        from video import house_style as hs
        from video.style import _CHOICES, style_limits

        img = Image.fromarray(np.random.default_rng(2).integers(0, 255, (160, 90, 3), dtype=np.uint8))
        for look in hs.LOOKS:
            out = hs.apply(img, look)
            self.assertEqual(out.size, img.size, look)
            self.assertIn(look, hs.LOOK_GUIDE, look)
            self.assertIn(look, _CHOICES["grading"], look)
        self.assertEqual(set(style_limits()["looks"]), set(hs.LOOK_GUIDE))

    def test_scene_looks_keep_only_real_looks(self):
        from video.style import resolve_style

        style = resolve_style({"grading": "cinematic", "scene_looks": {"hook": "neon", "scene_3": "noir", "4": "sparkle"}})
        self.assertEqual(style["scene_looks"], {"hook": "neon", "3": "noir"})

    def test_the_owners_pick_skips_the_posting_limit(self):
        self.assertEqual(run_reel.OWNER_PICK_SLOT, "Manual")
