"""The house look must behave like a look, not like a lottery."""

import unittest

import numpy as np
from PIL import Image

from video import house_style as hs
from video.cinematic import grade
from video.style import resolve_style


def _frame(seed: int = 0, dark: bool = False) -> Image.Image:
    rng = np.random.default_rng(seed)
    a = rng.integers(0, 90 if dark else 255, (64, 48, 3), dtype=np.uint8)
    return Image.fromarray(a, "RGB")


class EveryPictureGetsTheSameLookTests(unittest.TestCase):
    """The whole point: one funnel, so a fetched frame and a drawn shot cannot differ."""

    def test_grade_routes_the_house_looks(self):
        img = _frame()
        for look in hs.LOOKS:
            with self.subTest(look=look):
                self.assertNotEqual(grade(img, look).tobytes(), img.tobytes(),
                                    f"{look} left the picture untouched")

    def test_the_plain_grades_still_work(self):
        img = _frame()
        for mode in ("none", "dark", "vivid"):
            self.assertEqual(grade(img, mode).size, img.size)

    def test_an_unknown_look_is_not_an_error(self):
        """A style the renderer does not know must never fail a Reel."""
        img = _frame()
        self.assertEqual(hs.apply(img, "no-such-look").tobytes(), img.tobytes())


class TheLookIsTheTeamsToChooseTests(unittest.TestCase):
    def test_agents_can_select_every_house_look(self):
        for look in hs.LOOKS:
            with self.subTest(look=look):
                self.assertEqual(resolve_style({"grading": look})["grading"], look)

    def test_a_nonsense_look_falls_back_rather_than_breaking(self):
        self.assertIn(resolve_style({"grading": "chartreuse"})["grading"],
                      ("none", "dark", "vivid", *hs.LOOKS))


class ARerenderMustNotChangeTheLookTests(unittest.TestCase):
    def test_the_looks_are_deterministic(self):
        """Grain is seeded: a remake of the same Reel has to come out identical."""
        img = _frame(3)
        for look in hs.LOOKS:
            with self.subTest(look=look):
                self.assertEqual(hs.apply(img, look).tobytes(),
                                 hs.apply(img, look).tobytes())


class ADarkSceneMustStayReadableTests(unittest.TestCase):
    """The first version crushed a night shot onto one ink and the figure vanished."""

    def test_duotone_uses_the_whole_range_on_a_dark_frame(self):
        out = np.asarray(hs.duotone(_frame(1, dark=True)).convert("L"), dtype=float)
        self.assertGreater(out.max() - out.min(), 120,
                           "a dark frame collapsed onto one ink instead of auto-levelling")

    def test_autolevel_leaves_a_flat_frame_alone(self):
        flat = np.full((16, 16), 0.5)
        self.assertTrue(np.allclose(hs._autolevel(flat), flat))


class TheInkIsSampledNotLookedUpTests(unittest.TestCase):
    """A per-show colour table covered two shows; everything else wore a default nobody chose."""

    def test_a_strong_colour_is_picked_up(self):
        img = Image.new("RGB", (64, 64), (200, 40, 40))
        r, g, b = hs.accent_from(img)
        self.assertGreater(r, g + 40)
        self.assertGreater(r, b + 40)

    def test_a_greyscale_frame_falls_back(self):
        img = Image.new("RGB", (64, 64), (128, 128, 128))
        self.assertEqual(hs.accent_from(img, fallback=(1, 2, 3)), (1, 2, 3))


if __name__ == "__main__":
    unittest.main()


class TheQualityGateMustSeeTheVisualVerdictTests(unittest.TestCase):
    """9 Dec: the checker scored a Reel 5.0 with up_to_mark false and it posted anyway.

    The score lived only inside Render_Report__c - a LongTextArea the gate cannot read -
    so the Flow's hold rule never had anything to test.
    """

    def test_a_low_score_reaches_the_field(self):
        from pipeline.run_reel import edit_score
        self.assertEqual(edit_score({"visual_qa": {"edit_score": 5.0, "up_to_mark": False}}), 5.0)

    def test_a_good_score_reaches_the_field(self):
        from pipeline.run_reel import edit_score
        self.assertEqual(edit_score({"visual_qa": {"edit_score": 8.5, "up_to_mark": True}}), 8.5)

    def test_not_up_to_mark_without_a_number_still_fails(self):
        from pipeline.run_reel import edit_score
        self.assertEqual(edit_score({"visual_qa": {"up_to_mark": False}}), 0.0)

    def test_a_checker_that_did_not_run_leaves_it_blank(self):
        """Blank, not zero: a Reel nobody judged must not be held as though it failed."""
        from pipeline.run_reel import edit_score
        self.assertIsNone(edit_score({"visual_qa": {"status": "skipped"}}))
        self.assertIsNone(edit_score({}))

    def test_nonsense_is_blank_rather_than_an_error(self):
        from pipeline.run_reel import edit_score
        self.assertIsNone(edit_score({"visual_qa": {"edit_score": "n/a"}}))


class EveryShowGetsItsOwnPaletteTests(unittest.TestCase):
    """THEMES listed two shows. Everything else - Black Clover, Bleach, and even
    "Naruto: Shippuden", whose key never matched the "Naruto" entry - shared one purple
    default that no agent chose and none could override."""

    def test_a_listed_show_keeps_its_palette(self):
        from video.visuals import theme_for, THEMES
        self.assertEqual(theme_for("One Piece"), THEMES["One Piece"])

    def test_an_unlisted_show_uses_its_own_pictures(self):
        from video.visuals import theme_for, THEMES
        theme = theme_for("Black Clover", (70, 190, 120))
        self.assertNotEqual(theme, THEMES["_default"])
        self.assertGreater(theme.accent[1], theme.accent[2], "a green sample should give a green accent")

    def test_shippuden_no_longer_falls_to_the_default(self):
        from video.visuals import theme_for, THEMES
        self.assertNotEqual(theme_for("Naruto: Shippuden", (255, 140, 26)), THEMES["_default"])

    def test_without_a_sample_the_default_still_applies(self):
        from video.visuals import theme_for, THEMES
        self.assertEqual(theme_for("Some Show We Cannot Sample"), THEMES["_default"])

    def test_no_pictures_means_no_accent_rather_than_a_crash(self):
        from video.cinematic import sampled_accent
        self.assertIsNone(sampled_accent([]))
        self.assertIsNone(sampled_accent([["/no/such/file.jpg"]]))


class FloorGradeTests(unittest.TestCase):
    """Fetched frames get a little edit; drawn frames keep the team's choice."""

    def test_an_all_fetched_reel_with_no_grade_gets_the_gentle_look(self):
        from video.house_style import FLOOR, floor_grade

        self.assertEqual(floor_grade("none", drew_anything=False), FLOOR)
        self.assertEqual(floor_grade("", drew_anything=False), FLOOR)

    def test_the_teams_own_grade_is_never_replaced(self):
        from video.house_style import floor_grade

        for chosen in ("dark", "vivid", "duotone", "screentone"):
            self.assertEqual(floor_grade(chosen, drew_anything=False), chosen)

    def test_a_reel_we_drew_may_be_left_ungraded_on_purpose(self):
        from video.house_style import floor_grade

        self.assertEqual(floor_grade("none", drew_anything=True), "none",
                         "art we drew ourselves is already ours; a flat look can be a real choice there")

    def test_the_floor_is_the_gentlest_house_look(self):
        from video.house_style import FLOOR, LOOKS

        self.assertIn(FLOOR, LOOKS)
        self.assertEqual(FLOOR, "cinematic",
                         "duotone and screentone push the art far enough to disfigure a face")


class PaleSkinSurvivesTests(unittest.TestCase):
    """10 Dec: the house art + cinematic grade turned Temari's face into flat white (Shikamaru Reel)."""

    def test_pale_skin_keeps_its_colour(self):
        from PIL import Image, ImageDraw
        from video import house_style

        img = Image.new("RGB", (360, 640), (40, 60, 90))
        d = ImageDraw.Draw(img)
        d.ellipse((80, 120, 280, 360), fill=(250, 226, 208))      # a pale anime face
        d.rectangle((0, 500, 360, 640), fill=(245, 245, 245))     # a white shirt
        out = house_style.cinematic(house_style.senpai(img))
        r, g, b = out.crop((150, 200, 210, 280)).resize((1, 1), Image.BOX).getpixel((0, 0))
        self.assertLess(min(r, g, b), 235, "the face washed out to white")
        self.assertGreater(r - b, 12, "the skin lost its warmth")

