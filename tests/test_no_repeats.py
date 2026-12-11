"""No picture twice in one Reel (owner, 11 Dec: "I don't want repeated shots")."""

import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from video.picture_catalogue import no_repeats


def picture(d: Path, name: str, seed: int, size=(400, 600)) -> str:
    img = Image.new("RGB", size, (20, 20, 20))
    draw = ImageDraw.Draw(img)
    for i in range(12):
        x = (seed * 37 + i * 53) % size[0]
        y = (seed * 91 + i * 29) % size[1]
        draw.rectangle([x, y, x + 60 + seed * 7 % 50, y + 90], fill=((seed * 40 + i * 20) % 255, 200 - i * 10, 90))
    path = d / name
    img.save(path)
    return str(path)


class NoRepeatTests(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())

    def test_the_same_art_from_another_site_is_not_shown_again(self):
        a = picture(self.d, "villain_site1.png", 1)
        copy = str(self.d / "villain_site2.jpg")
        Image.open(a).resize((800, 1200)).save(copy, quality=85)  # re-saved, resized: still the same picture
        b = picture(self.d, "castle.png", 2)
        c = picture(self.d, "asta.png", 3)
        out = no_repeats([[a, b], [copy, c], [a]], spares=[picture(self.d, "spare.png", 4)])
        flat = [p for row in out for p in row]
        self.assertEqual(out[0], [a, b])
        self.assertEqual(out[1], [c], "the resized copy of the villain is dropped")
        self.assertTrue(out[2][0].endswith("spare.png"), "an emptied scene takes an unused spare")
        self.assertEqual(len(flat), len(set(flat)))

    def test_a_scene_keeps_one_repeat_only_when_nothing_else_exists(self):
        a = picture(self.d, "only.png", 5)
        self.assertEqual(no_repeats([[a], [a]]), [[a], [a]])


if __name__ == "__main__":
    unittest.main()
