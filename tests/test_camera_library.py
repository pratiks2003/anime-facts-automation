"""The picture library (every source, described by looking) and the motivated camera (owner, 10 Dec 2026)."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw

from video import camera
from video.visuals import H, W


def dot_picture(size, focus, colour=(255, 0, 0)):
    img = Image.new("RGB", size, (40, 60, 90))
    d = ImageDraw.Draw(img)
    x, y = focus[0] * size[0], focus[1] * size[1]
    r = max(6, min(size) // 25)
    d.ellipse((x - r, y - r, x + r, y + r), fill=colour)
    return img


class CameraTests(unittest.TestCase):
    def test_every_move_stays_inside_the_picture(self):
        for size in [(1252, 2227), (3959, 2227), (1300, 2227)]:
            for move in camera.MOVES:
                for focus in [(0, 0), (1, 1), (0.5, 0.4), (0.9, 0.1)]:
                    for p in (0, 0.1, 0.5, 0.9, 1):
                        left, top, right, bottom, _ = camera.window(size, (W, H), move, focus, p, 1.0)
                        self.assertGreaterEqual(left, -0.01, (size, move, focus, p))
                        self.assertGreaterEqual(top, -0.01)
                        self.assertLessEqual(right, size[0] + 0.01)
                        self.assertLessEqual(bottom, size[1] + 0.01)

    def test_a_push_in_ends_on_the_subject(self):
        size, focus = (1252, 2227), (0.45, 0.5)  # room to centre on it (nearer an edge the window stops at the edge)
        left, top, right, bottom, z = camera.window(size, (W, H), "push_in", focus, 1.0, 1.0)
        self.assertGreater(z, 1.2)
        self.assertAlmostEqual((left + right) / 2, focus[0] * size[0], delta=2)
        self.assertAlmostEqual((top + bottom) / 2, focus[1] * size[1], delta=2)

    def test_a_pan_lands_on_the_subject_not_the_far_corner(self):
        size, focus = (3959, 2227), (0.3, 0.4)
        start = camera.window(size, (W, H), "pan_to", focus, 0.0, 0.7)
        end = camera.window(size, (W, H), "pan_to", focus, 1.0, 0.7)
        self.assertGreater((start[0] + start[2]) / 2, size[0] / 2, "starts on the far side")
        self.assertAlmostEqual((end[0] + end[2]) / 2, focus[0] * size[0], delta=size[0] * 0.02)

    def test_moves_never_repeat_back_to_back_and_the_hook_pushes_in(self):
        shots = [type("S", (), {"image": Image.new("RGB", (1252, 2227)), "clip": None, "shot_type": t, "mood": "",
                                "focus": (0.5, 0.4)})() for t in ["close-up"] * 6 + ["wide"] * 3]
        camera.plan(shots)
        moves = [s.move for s in shots]
        self.assertIn(moves[0], ("push_in", "snap_in"))
        for a, b in zip(moves, moves[1:]):
            self.assertNotEqual(a, b, moves)

    def test_render_and_transitions_keep_the_frame_size(self):
        big = Image.new("RGB", (1252, 2227), (90, 90, 90))
        for move in camera.MOVES:
            self.assertEqual(camera.render(big, (W, H), move, (0.5, 0.4), 0.5, 0.7, roll=True).size, (W, H))
        frame = Image.new("RGB", (W, H), (200, 10, 10))
        self.assertEqual(camera.whip(frame, 0.8, 1).size, (W, H))
        self.assertEqual(camera.zoom_burst(frame, 0.8).size, (W, H))


class FramingTests(unittest.TestCase):
    """The subject's position must survive every layout, or the camera aims at nothing."""

    def check(self, size, focus):
        from video.cinematic import prepare_framed

        canvas, mapped = prepare_framed(dot_picture(size, focus), "none", "pan", focus)
        x, y = int(mapped[0] * canvas.width), int(mapped[1] * canvas.height)
        r, g, b = canvas.getpixel((min(canvas.width - 1, x), min(canvas.height - 1, y)))
        self.assertGreater(r, 180, f"{size} focus {focus}: mapped to {mapped}, pixel {(r, g, b)}")
        self.assertLess(g, 90)

    def test_wide_panned(self):
        self.check((1920, 1080), (0.2, 0.3))

    def test_reel_shaped(self):
        self.check((720, 1280), (0.5, 0.15))

    def test_tall_face_at_the_top_is_not_cropped_away(self):
        self.check((800, 2200), (0.5, 0.06))

    def test_small_portrait_framed(self):
        self.check((300, 600), (0.7, 0.2))

    def test_small_wide_boxed(self):
        self.check((900, 500), (0.85, 0.5))


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        from video import picture_catalogue, picture_ranker

        self.mem = picture_ranker.PictureMemory(root / "mem", run_id="test")
        self.patch = mock.patch.object(picture_ranker, "memory", return_value=self.mem)
        self.patch.start()
        picture_catalogue._INFO.clear()
        self.paths = []
        for k in range(5):
            p = root / f"wiki_{k}.jpg"
            img = Image.new("RGB", (800, 600), (k * 40, 255 - k * 40, (k * 90) % 255))
            ImageDraw.Draw(img).rectangle((k * 100, 50, k * 100 + 200, 400), fill=(255, k * 50, 0))
            ImageDraw.Draw(img).ellipse((500 - k * 60, 300, 700 - k * 60, 550), fill=(0, 0, 255 - k * 30))
            img.save(p)
            self.paths.append(str(p))

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_round_robin_takes_from_every_source_and_survives_a_broken_one(self):
        from video.picture_catalogue import round_robin

        def broken():
            yield "b1"
            raise RuntimeError("site down")

        got = list(round_robin([iter(["a1", "a2", "a3"]), broken(), iter(["c1"])]))
        self.assertEqual(got[:3], ["a1", "b1", "c1"])
        self.assertIn("a3", got)

    def test_pictures_are_described_once_and_remembered(self):
        from video import picture_catalogue

        gemini = mock.Mock()
        gemini.json.return_value = {"pictures": [
            {"n": n + 1, "characters": ["Itachi Uchiha"], "what": f"picture {n}", "period": "Shippuden",
             "shot": "close-up", "mood": "tense", "focus": [0.3, 0.2], "quality": None} for n in range(5)]}
        self.assertEqual(picture_catalogue.describe(self.paths, gemini, "Naruto"), 5)
        picture_catalogue._INFO.clear()
        self.assertEqual(picture_catalogue.describe(self.paths, gemini, "Naruto"), 0, "known pictures cost nothing")
        self.assertEqual(gemini.json.call_count, 1)
        self.assertEqual(picture_catalogue.info(self.paths[0])["focus"], [0.3, 0.2])

    def test_match_gives_each_scene_its_pictures_and_never_one_picture_twice(self):
        from video import picture_catalogue

        for k, p in enumerate(self.paths):
            self.mem.save_details(picture_catalogue.fingerprint(p), "x", "Naruto",
                                  picture_catalogue.clean({"what": f"p{k}", "shot": "wide", "characters": []}))
        gemini = mock.Mock()
        gemini.json.return_value = {"scenes": [{"scene": 1, "pictures": [{"p": 2, "fit": 9}, {"p": 1, "fit": 5}]},
                                               {"scene": 2, "pictures": [{"p": 2, "fit": 8}, {"p": "P3", "fit": 7}]}]}
        script = {"anime": "Naruto", "scenes": [{"narration": "one"}, {"narration": "two"}]}
        rows = picture_catalogue.match(script, self.paths, gemini, [1, 1])
        self.assertEqual(rows[0], [self.paths[1]], "fit 5 is below the bar")
        self.assertEqual(rows[1], [self.paths[2]], "picture 2 already went to scene 1")

    def test_the_library_never_breaks_a_reel(self):
        from video import picture_catalogue

        with mock.patch.object(picture_catalogue, "harvest", side_effect=RuntimeError("boom")):
            self.assertIsNone(picture_catalogue.build({"anime": "X", "scenes": []}, None, None, []))


class GeminiKeysTests(unittest.TestCase):
    def test_a_spent_key_hands_over_to_the_next(self):
        import urllib.error

        from video.visual_qa import Gemini

        used = []

        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps({"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]}).encode()

        def opener(req, timeout=0):
            key = req.headers.get("X-goog-api-key")
            used.append(key)
            if key == "k1":
                raise urllib.error.HTTPError(req.full_url, 429, "quota", {}, None)
            return Resp()

        g = Gemini(["k1", "k2", "k3"], opener=opener)
        self.assertEqual(g.json([{"text": "hi"}]), {"ok": True})
        self.assertEqual(used, ["k1", "k2"], "the best model on the next key, before a weaker model")

    def test_from_env_reads_all_three_keys(self):
        from video.visual_qa import Gemini

        with mock.patch.dict("os.environ", {"GEMINI_API_KEY": "a", "GEMINI_API_KEY_2": "b", "GEMINI_API_KEY_3": "c"}):
            self.assertEqual(Gemini.from_env().keys, ["a", "b", "c"])


if __name__ == "__main__":
    unittest.main()


class FalseHoldTests(unittest.TestCase):
    """10 Dec Overgeared test: an edit scored 9 was re-rendered (and came back at 5) for two false alarms."""

    def test_a_correct_name_is_not_its_own_respelling(self):
        from video.pronounce import pronunciation_qa

        table = {"Saenal": "Sae-nal", "Grid": "grid"}
        self.assertEqual(pronunciation_qa({"scenes": [{"narration": "Grid works for Saenal now."}]}, table), [])
        self.assertTrue(pronunciation_qa({"scenes": [{"narration": "Grid works for Sae-nal now."}]}, table))

    def test_an_equal_picture_that_fills_the_screen_beats_a_boxed_one(self):
        from video import picture_ranker

        with tempfile.TemporaryDirectory() as d:
            small, big = Path(d) / "small.png", Path(d) / "big.png"
            Image.new("RGB", (500, 400)).save(small)
            Image.new("RGB", (1080, 1920)).save(big)
            out = picture_ranker.assign([[str(small), str(big)]], [1], {0: [(8.0, str(small)), (7.5, str(big))]})
            self.assertEqual(out, [[str(big)]])
            out = picture_ranker.assign([[str(small), str(big)]], [1], {0: [(9.5, str(small)), (7.0, str(big))]})
            self.assertEqual(out, [[str(small)]], "a clearly better fit still plays, boxed")
