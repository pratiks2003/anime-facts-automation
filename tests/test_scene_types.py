"""Scene types (video/webkit/types.js): every type renders cleanly in a real browser - the kit's own checks
(caption band, Senpai's corner, faces, text size, empty screen) find nothing - and a brief that breaks a limit
fails with a message that names the field."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from video import edit_director as ed
from video import web_scene as ws

FIXTURE = Path(__file__).parent / "fixtures" / "scene_type_briefs.json"
# a real scene's words (the twist of a Reel), seconds from the scene start
WORDS = [["On", 0.0, 0.3], ["the", 0.3, 0.48], ["return", 0.48, 0.74], ["trip", 0.74, 1.28], ["Ars", 1.28, 1.548],
         ["learns", 1.548, 1.978], ["Kief", 1.978, 2.3], ["is", 2.3, 2.54], ["Natasha", 2.54, 2.96], ["Varhan", 2.96, 3.62],
         ["an", 4.2, 4.25], ["assassin", 4.2, 4.54], ["in", 4.54, 4.88], ["disguise", 4.88, 5.32], ["She", 6.16, 6.21],
         ["used", 6.2, 6.46], ["Varge", 6.46, 6.7], ["for", 6.7, 6.94], ["information", 6.94, 7.32], ["and", 7.32, 7.64],
         ["arranged", 7.64, 7.96], ["the", 7.96, 8.22], ["inn", 8.22, 8.34], ["attack", 8.34, 8.54]]
DURATION = 9.15


@unittest.skipUnless(ws.available(), "playwright not installed")
class SceneTypesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        cls.pics = {}
        sizes = {"p1": (1920, 1080), "p2": (1920, 1080), "p3": (1280, 720), "p4": (1920, 1080), "p5": (900, 1200)}
        for k, (w, h) in sizes.items():  # a picture with a "face" where its focus says
            im = Image.new("RGB", (w, h), (60 + 30 * int(k[1]), 70, 110))
            ImageDraw.Draw(im).ellipse((w * 0.4, h * 0.3, w * 0.6, h * 0.6), fill=(240, 200, 170))
            im.save(cls.dir / f"{k}.jpg")
            cls.pics[k] = {"path": str(cls.dir / f"{k}.jpg"), "w": w, "h": h, "focus": [0.5, 0.45], "about": "x"}
        cls.briefs = json.loads(FIXTURE.read_text())
        cls.rec = ws.Recorder().__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.rec.__exit__(None, None, None)
        shutil.rmtree(cls.dir, ignore_errors=True)

    def spec(self, caption_y=0.5, eyes="bottom-right", last=False):
        band = ed.band_for({"caption_y": caption_y, "caption_size": 118, "outro_cta": last}, last)
        return ws.SceneSpec(index=0, duration=DURATION, words=[{"w": w, "s": s, "e": e} for w, s, e in WORDS],
                            band=band, eyes=eyes, pics=self.pics)

    def check(self, name, brief, **layout):
        frag = "<script>House.use(" + json.dumps(name) + ", " + json.dumps(brief) + ");</script>"
        words = [{"w": w, "s": s, "e": e} for w, s, e in WORDS]
        times = sorted(set(ed.key_times(words, DURATION) + [0.2, DURATION - 0.3]))
        try:
            _, notes = self.rec.inspect(frag, self.spec(**layout), times)
        except ws.SceneError as exc:
            notes = [str(exc)]
        return notes

    def test_catalogue_lists_every_type_with_fields_and_an_example(self):
        cat = self.rec.catalogue()
        names = [c["type"] for c in cat]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(set(names), set(self.briefs))  # every type has a tested brief
        for c in cat:
            self.assertTrue(c.get("good_for") and c.get("fields") and isinstance(c.get("example"), dict), c["type"])

    def test_every_type_is_clean_in_the_usual_layouts(self):
        for eyes in ("bottom-right", "top-left"):
            for name, brief in self.briefs.items():
                with self.subTest(type=name, eyes=eyes):
                    self.assertEqual(self.check(name, brief, eyes=eyes), [])

    def test_a_broken_brief_names_the_field(self):
        brief = json.loads(json.dumps(self.briefs["board"]))
        brief["cards"][1]["label"] = "A LABEL FAR TOO LONG"
        notes = self.check("board", brief)
        self.assertTrue(notes and "cards[1].label" in notes[0] and "at most 14" in notes[0], notes)
        notes = self.check("board", {"cards": [{"pic": "p9", "reveal": "natasha"}, {"pic": "p2", "reveal": "varge"}]})
        self.assertIn('"cards[0].pic" must be one of the pictures', notes[0])
        notes = self.check("versus", dict(self.briefs["versus"], stats=[{"label": "X", "left": 1, "right": 2, "at": "nope"}]))
        self.assertIn("is not a word of this scene", notes[0])
        self.assertIn("unknown scene type", self.check("nope", {})[0])

    def test_used_type_is_read_from_the_fragment(self):
        self.assertEqual(ed.used_type("<script>House.use('before_after', {});</script>"), "before_after")
        self.assertIsNone(ed.used_type("<script>House.photo('p1', {});</script>"))


if __name__ == "__main__":
    unittest.main()
