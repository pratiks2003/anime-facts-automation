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
