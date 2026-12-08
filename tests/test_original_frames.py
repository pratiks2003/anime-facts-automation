"""Instagram stopped recommending us to non-followers on 3 Dec 2026, when every frame we posted was fetched.

These guard the change that followed: we DRAW frames by default, and fetched art is the fallback.
"""
from __future__ import annotations

import inspect
import tempfile
import unittest
from pathlib import Path

from video.imagegen import ImageGenError, QuotaExceeded
from video.render import draw_extra_art


def script(shots_per_scene=2, scenes=3):
    return {
        "anime": "Bleach",
        "scenes": [
            {"role": "fact", "headline": "H", "narration": "n",
             "shots": [{"subject": f"Rukia {i}", "prompt": f"rukia scene {i}.{j}"} for j in range(shots_per_scene)]}
            for i in range(scenes)
        ],
    }


class FakeGenerator:
    def __init__(self, fail_after=None, quota_after=None):
        self.calls = []
        self.fail_after, self.quota_after = fail_after, quota_after

    def generate(self, prompt, cache, seed=7, character=False):
        self.calls.append((prompt, seed, character))
        n = len(self.calls)
        if self.quota_after is not None and n > self.quota_after:
            raise QuotaExceeded("daily free allocation exhausted")
        if self.fail_after is not None and n > self.fail_after:
            raise ImageGenError("flagged")
        path = Path(cache) / f"ai_{n}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
        return path, "@cf/black-forest-labs/flux-2-klein-4b"


class DrawExtraArtTests(unittest.TestCase):
    def test_it_draws_a_frame_for_each_shot_the_director_described(self):
        gen = FakeGenerator()
        with tempfile.TemporaryDirectory() as tmp:
            pool = draw_extra_art(script(), Path(tmp), gen, budget=10, quota_hit=False)
        self.assertEqual([len(p) for p in pool], [2, 2, 2])
        self.assertEqual(len(gen.calls), 6)
        self.assertIn("rukia scene 0.0", gen.calls[0][0])

    def test_the_budget_is_a_hard_stop(self):
        gen = FakeGenerator()
        with tempfile.TemporaryDirectory() as tmp:
            pool = draw_extra_art(script(), Path(tmp), gen, budget=3, quota_hit=False)
        self.assertEqual(sum(len(p) for p in pool), 3)
        self.assertEqual(len(gen.calls), 3)

    def test_a_half_drawn_reel_still_ships(self):
        """Running out mid-Reel must never fail the render: some original frames beat none, and none beats no post."""
        for kind in ("quota_after", "fail_after"):
            gen = FakeGenerator(**{kind: 2})
            with tempfile.TemporaryDirectory() as tmp:
                pool = draw_extra_art(script(), Path(tmp), gen, budget=10, quota_hit=False)
            self.assertEqual(sum(len(p) for p in pool), 2, kind)

    def test_nothing_is_drawn_without_a_budget_or_a_generator(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(draw_extra_art(script(), Path(tmp), FakeGenerator(), 0, False), [[], [], []])
            self.assertEqual(draw_extra_art(script(), Path(tmp), None, 10, False), [[], [], []])
            self.assertEqual(draw_extra_art(script(), Path(tmp), FakeGenerator(), 10, True), [[], [], []])


class DrawnBeatsFetchedTests(unittest.TestCase):
    def test_drawn_art_is_tried_before_anything_fetched(self):
        from video import shots

        body = inspect.getsource(shots.resolve_shots)
        drawn = body.index("ai_pool[i]")
        for fetched, what in ((body.index("sources.for_scene("), "fan wiki / Google"),
                              (body.index("sources.for_subject("), "wiki subject art"),
                              (body.index("for path in general:"), "AniList gallery")):
            self.assertLess(drawn, fetched, f"drawn frames must be tried before {what}")

    def test_official_art_no_longer_skips_the_generator(self):
        from video import render

        body = inspect.getsource(render.gather_media)
        official = body.index('scene.get("image_source") == "official"')
        guard = body[official:official + 260]
        self.assertIn("quota_hit or not generator", guard,
                      "fetched key art may only be used when we cannot draw")


class CarouselSlidesTests(unittest.TestCase):
    """Carousels were the weakest case we had and the posts at 0 views: every slide a fetched screenshot."""

    def picker(self, budget, gen):
        from pipeline.carousel import PicturePicker

        p = PicturePicker.__new__(PicturePicker)
        p.anime, p.cache, p.draw_budget, p.drawn, p.generator = "Bleach", Path("/tmp"), budget, 0, gen
        p.used, p.hashes = [], []
        p.inspector, p._general, p.poster, p.sources = None, [], None, None
        p._ok = lambda path, subject: True
        return p

    def test_a_slide_is_drawn_before_anything_is_fetched(self):
        gen = FakeGenerator()
        with tempfile.TemporaryDirectory() as tmp:
            p = self.picker(6, gen)
            p.cache = Path(tmp)
            self.assertIsNotNone(p.pick("Rukia"))
        self.assertEqual(len(gen.calls), 1)
        self.assertTrue(gen.calls[0][2], "slide art of a named character uses the character model")

    def test_running_out_of_quota_stops_drawing_for_the_whole_carousel(self):
        gen = FakeGenerator(quota_after=0)
        with tempfile.TemporaryDirectory() as tmp:
            p = self.picker(6, gen)
            p.cache = Path(tmp)
            self.assertIsNone(p._draw("Rukia"))
            self.assertEqual(p.draw_budget, 0)
            self.assertIsNone(p._draw("Ichigo"), "no further attempts after the allowance is gone")
        self.assertEqual(len(gen.calls), 1)

    def test_no_budget_means_no_drawing(self):
        gen = FakeGenerator()
        self.assertIsNone(self.picker(0, gen)._draw("Rukia"))
        self.assertEqual(gen.calls, [])
