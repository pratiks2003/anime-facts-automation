"""One free provider running dry must not decide how good a Reel is.

On 9 Dec Cloudflare's 10,000 Neurons were gone by 19:00, spent by a Reel that rebuilt itself eleven times.
Everything after that drew nothing and was checked by nobody: the Evening Reel scored 4 for repeating its
first three shots, and every picture in it went in on basic checks alone.
"""

import unittest
from pathlib import Path
from unittest import mock

from video import official_art, shots


class PictureVettingSurvivesCloudflareTests(unittest.TestCase):
    def setUp(self):
        official_art._GEMINI_VISION.clear()
        self.addCleanup(official_art._GEMINI_VISION.clear)

    def basic_ok(self):
        return mock.patch.object(official_art, "basic_checks", return_value=None)

    def test_gemini_checks_the_picture_when_cloudflare_is_out_of_neurons(self):
        cf = mock.Mock()
        cf.check.side_effect = RuntimeError("vision model gave no usable verdict in 3 tries")
        backup = mock.Mock()
        backup.check.return_value = (False, "vision: does not show the subject")
        with self.basic_ok(), mock.patch.object(official_art, "gemini_vision", return_value=backup):
            ok, why = official_art.verify_image(Path("p.jpg"), "portrait", "Nico Robin", cf)
        self.assertFalse(ok, "a wrong-character picture must still be caught")
        self.assertIn("Gemini", why)
        self.assertIn("RuntimeError", why, "the reader can still see Cloudflare failed")

    def test_a_good_picture_still_passes_through_the_backup(self):
        cf = mock.Mock()
        cf.check.side_effect = RuntimeError("out of Neurons")
        backup = mock.Mock()
        backup.check.return_value = (True, "vision: ok")
        with self.basic_ok(), mock.patch.object(official_art, "gemini_vision", return_value=backup):
            ok, _ = official_art.verify_image(Path("p.jpg"), "portrait", "Yami", cf)
        self.assertTrue(ok)

    def test_cloudflare_is_not_called_twice_when_it_works(self):
        cf = mock.Mock()
        cf.check.return_value = (True, "vision: ok")
        backup = mock.Mock()
        with self.basic_ok(), mock.patch.object(official_art, "gemini_vision", return_value=backup):
            official_art.verify_image(Path("p.jpg"), "portrait", "Yami", cf)
        backup.check.assert_not_called()

    def test_with_both_providers_gone_it_says_so_instead_of_claiming_a_check(self):
        cf = mock.Mock()
        cf.check.side_effect = RuntimeError("out of Neurons")
        with self.basic_ok(), mock.patch.object(official_art, "gemini_vision", return_value=None):
            ok, why = official_art.verify_image(Path("p.jpg"), "portrait", "Yami", cf)
        self.assertTrue(ok, "with no checker at all, basic checks are all we have")
        self.assertIn("basic checks only", why)

    def test_a_picture_that_fails_basic_checks_never_reaches_either_model(self):
        cf, backup = mock.Mock(), mock.Mock()
        with mock.patch.object(official_art, "basic_checks", return_value="odd aspect ratio"), \
             mock.patch.object(official_art, "gemini_vision", return_value=backup):
            ok, why = official_art.verify_image(Path("p.jpg"), "poster", "Yami", cf)
        self.assertFalse(ok)
        self.assertEqual(why, "odd aspect ratio")
        cf.check.assert_not_called()
        backup.check.assert_not_called()

    def test_an_unconfirmed_flag_counts_as_no(self):
        self.assertFalse(official_art._read_verdict({})[0], "a picture we could not confirm is not confirmed")
        good = {"anime_art": True, "matches": True, "safe": True, "mostly_text": False}
        self.assertTrue(official_art._read_verdict(good)[0])
        self.assertFalse(official_art._read_verdict(dict(good, matches=False))[0])
        self.assertFalse(official_art._read_verdict(dict(good, mostly_text=True))[0])


class FetchWiderWhenNothingIsDrawnTests(unittest.TestCase):
    def test_the_fetch_doubles_when_no_frame_could_be_drawn(self):
        made = {}

        class FakeSources:
            def __init__(self, script, cache, widen=1):
                made["widen"] = widen

        with mock.patch.object(shots, "ShotSources", FakeSources), \
             mock.patch("video.image_check.Inspector.create", return_value=mock.Mock()):
            try:
                shots.resolve_shots({"anime": "Black Clover", "scenes": []}, None, {}, [], Path("/tmp"),
                                    [], ai_pool=[[], [], []])
            except Exception:
                pass
        self.assertEqual(made.get("widen"), 2, "fetched pictures must cover the shots drawing would have")

    def test_it_stays_narrow_when_frames_were_drawn(self):
        made = {}

        class FakeSources:
            def __init__(self, script, cache, widen=1):
                made["widen"] = widen

        with mock.patch.object(shots, "ShotSources", FakeSources), \
             mock.patch("video.image_check.Inspector.create", return_value=mock.Mock()):
            try:
                shots.resolve_shots({"anime": "Black Clover", "scenes": []}, None, {}, [], Path("/tmp"),
                                    [], ai_pool=[["drawn-1.png"], []])
            except Exception:
                pass
        self.assertEqual(made.get("widen"), 1, "drawing worked: no reason to fetch more of other people's art")

    def source(self, widen):
        src = shots.ShotSources.__new__(shots.ShotSources)
        src.anime, src.cache, src.widen = "Black Clover", Path("/tmp"), widen
        src._wiki, src.gallery, src.google = {}, {"characters": []}, None
        src.wiki = mock.Mock()
        src.wiki.images.return_value = []
        src.wiki.scene_images.return_value = []
        return src

    def test_a_widened_source_actually_asks_each_site_for_more(self):
        src = self.source(2)
        list(src.for_subject("Yami Sukehiro"))
        list(src.for_scene("Yami cuts through space"))
        self.assertEqual(src.wiki.images.call_args.kwargs["limit"], 16, "8 character pictures -> 16")
        self.assertEqual(src.wiki.scene_images.call_args.kwargs["limit"], 10, "5 scene pictures -> 10")

    def test_an_unwidened_source_asks_for_the_usual(self):
        src = self.source(1)
        list(src.for_subject("Yami Sukehiro"))
        list(src.for_scene("Yami cuts through space"))
        self.assertEqual(src.wiki.images.call_args.kwargs["limit"], 8)
        self.assertEqual(src.wiki.scene_images.call_args.kwargs["limit"], 5)
