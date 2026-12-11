import unittest
from types import SimpleNamespace as NS

import numpy as np
from PIL import Image

from video import senpai_host as sh


class FaceTests(unittest.TestCase):
    def test_every_face_draws_closed_and_talking(self):
        for face in sh.FACES:
            for mouth in (0.0, 1.0):
                img = sh.character(face, mouth, 0.0, (0.3, -0.2), 2)
                self.assertEqual(img.size, (sh.CW, sh.CH))
                self.assertGreater(np.asarray(img.getchannel("A")).mean(), 40)

    def test_talking_changes_the_mouth(self):
        closed = np.asarray(sh.character("grin", 0.0)).astype(int)
        open_ = np.asarray(sh.character("grin", 1.0)).astype(int)
        self.assertGreater(np.abs(closed - open_).sum(), 1000)

    def test_writer_and_renderer_agree_on_faces(self):
        from pipeline.writer import SENPAI_FACES

        self.assertEqual(tuple(sh.FACES), SENPAI_FACES)
        self.assertEqual(set(sh.FACE_GUIDE), set(sh.FACES))

    def test_default_face_follows_the_line(self):
        self.assertEqual(sh.default_face("twist"), "shocked")
        self.assertEqual(sh.default_face("fact", "sad"), "sad")
        self.assertEqual(sh.default_face("hook", "hype"), "excited")
        self.assertEqual(sh.default_face("fact", "hype"), "grin")

    def test_profile_picture(self):
        self.assertEqual(sh.profile_picture(400).size, (400, 400))


class LipSyncTests(unittest.TestCase):
    def test_silence_is_closed_and_speech_opens(self):
        sr = 24000
        t = np.arange(sr * 2) / sr
        audio = np.where(t < 1, 0.0, 0.3 * np.sin(2 * np.pi * 180 * t)).astype(np.float32)
        env = sh.lip_envelope(audio, sr)
        self.assertLess(env[:25].max(), 0.05)
        self.assertGreater(env[40:55].mean(), 0.5)


class PlacementTests(unittest.TestCase):
    W, H = 1080, 1920

    def test_never_sits_on_the_face(self):
        for focus in ((0.15, 0.17), (0.85, 0.17), (0.14, 0.72), (0.5, 0.4)):
            subject = sh.subject_box(focus, "close-up", self.W, self.H)
            spot = sh.choose_spot(subject, sh.HOST_H, self.W, self.H)
            box = sh._box(sh.SPOTS[spot], sh.HOST_H, self.W, self.H)
            self.assertEqual(sh._overlap(box, subject), 0.0, f"{focus} -> {spot}")

    def test_stays_put_when_still_free(self):
        subject = sh.subject_box((0.5, 0.4), "medium", self.W, self.H)
        self.assertEqual(sh.choose_spot(subject, sh.HOST_H, self.W, self.H, previous="top_right"), "top_right")

    def test_apply_leaves_the_subject_untouched(self):
        img = Image.new("RGB", (self.W, self.H), (200, 180, 160))
        shots = [NS(start=0.0, end=10.0, focus=(0.2, 0.2), shot_type="close-up")]
        host = sh.SenpaiHost(shots, [(0.0, 10.0, "grin")], 10.0, None, 24000, (self.W, self.H), "t")
        out = np.asarray(host.apply(img.copy(), 5.0)).astype(int)
        x0, y0, x1, y1 = (int(v) for v in sh.subject_box((0.2, 0.2), "close-up", self.W, self.H))
        before = np.asarray(img).astype(int)[max(0, y0):y1, max(0, x0):x1]
        self.assertEqual(np.abs(out[max(0, y0):y1, max(0, x0):x1] - before).sum(), 0)
        self.assertGreater(np.abs(out - np.asarray(img).astype(int)).sum(), 0)  # it is drawn somewhere

    def test_faces_follow_scenes_and_twist_sound(self):
        shots = [NS(start=0.0, end=5.0, focus=None, shot_type=""), NS(start=5.0, end=10.0, focus=None, shot_type="")]
        host = sh.SenpaiHost(shots, [(0.0, 5.0, "sly"), (5.0, 10.0, "shocked")], 10.0, twist_at=5.0)
        self.assertEqual(host.face_at(1.0), "sly")
        self.assertEqual(host.face_at(6.0), "shocked")
        self.assertEqual(host.sound_times(), [0.0, 5.0])


class DetailFallbackTests(unittest.TestCase):
    def test_no_recorded_focus_avoids_the_busy_area(self):
        W, H = 1080, 1920
        img = Image.new("RGB", (W, H), (120, 120, 120))
        rng = np.random.default_rng(1)
        noise = (rng.random((420, 360, 3)) * 255).astype(np.uint8)  # a "character": lots of detail, top left
        img.paste(Image.fromarray(noise), (60, 160))
        fx, fy = sh.detail_focus(img)
        self.assertLess(fx, 0.45)
        self.assertLess(fy, 0.35)
        shots = [NS(start=2.0, end=6.0, focus=None, shot_type="")]
        host = sh.SenpaiHost(shots, [(0.0, 6.0, "grin")], 6.0, size=(W, H))
        host.apply(img, 3.0)
        self.assertNotEqual(host.spots[0], "top_left")


class WriterFaceTests(unittest.TestCase):
    def test_bad_face_is_dropped_good_kept(self):
        from pipeline import writer

        raw = {"title": "t", "scenes": [{"role": "hook", "headline": "A", "narration": "x", "face": "Shocked"},
                                         {"role": "outro", "headline": "B", "narration": "y", "face": "dancing"}]}
        out = writer.normalise(raw, "S-1", "One Piece", "Quiz")
        self.assertEqual(out["scenes"][0]["face"], "shocked")
        self.assertNotIn("face", out["scenes"][1])


class StyleTests(unittest.TestCase):
    def test_senpai_is_on_by_default(self):
        from video.style import resolve_style

        self.assertEqual(resolve_style({})["host"], "senpai")
        self.assertEqual(resolve_style({"host": "none"})["host"], "senpai")


if __name__ == "__main__":
    unittest.main()
