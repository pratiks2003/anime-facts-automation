"""Owner, 9-10 Dec 2026: "the drawn pictures are not up to the mark. We use real pictures, add our edits, and use
Cloudflare where at the end necessary."

These guard that order: real (fetched) pictures first; a frame is drawn only for a shot nothing real covers.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from video.imagegen import ImageGenError, QuotaExceeded


def script(shots_per_scene=2, scenes=3):
    return {
        "anime": "Bleach",
        "scenes": [
            {"role": "fact", "headline": "H", "narration": "n",
             "shots": [{"subject": f"the frozen courtyard {i}", "prompt": f"rukia scene {i}.{j}"} for j in range(shots_per_scene)]}
            for i in range(scenes)
        ],
    }


class FakeGenerator:
    def __init__(self, fail_after=None, quota_after=None):
        self.calls = []
        self.fail_after, self.quota_after = fail_after, quota_after

    def generate(self, prompt, cache, seed=7, character=False, prefer=""):
        self.calls.append((prompt, seed, character, prefer))
        n = len(self.calls)
        if self.quota_after is not None and n > self.quota_after:
            raise QuotaExceeded("daily free allocation exhausted")
        if self.fail_after is not None and n > self.fail_after:
            raise ImageGenError("flagged")
        path = Path(cache) / f"ai_{n}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
        return path, "@cf/black-forest-labs/flux-2-klein-4b"


class FakeSources:
    """ShotSources stand-in: `pictures` real pictures from the show gallery, nothing else."""
    events: list = []
    pictures = 0

    def __init__(self, script, cache, widen=1):
        pass

    def for_scene(self, scene, subject=""):
        return iter(())

    def for_subject(self, subject):
        return iter(())

    def general(self):
        for n in range(type(self).pictures):
            type(self).events.append("fetched")
            yield f"/tmp/wiki_{n}.jpg"

    def last_resort(self, subject):
        type(self).events.append("google")
        return iter(())

    def backdrops(self, setting):
        type(self).events.append("anibg")
        return iter(())


class FetchedFirstTests(unittest.TestCase):
    """resolve_shots: every real source first; draw_for only for a scene still short after all of them."""

    def run_shots(self, pictures, scenes=2, draw_for=None, scene_extra=None, pool=1):
        from types import SimpleNamespace
        from unittest import mock

        from video import shots

        FakeSources.events, FakeSources.pictures = [], pictures
        inspector = mock.Mock(accepted=0, seen=set())
        inspector.inspect.return_value = SimpleNamespace(ok=True, full_bleed=True, reason="")
        sc = [dict({"narration": "The harbour freezes over.", "image_prompt": f"a frozen harbour {i}",
                    "shots": [{"subject": "the harbour", "prompt": f"ice on the pier {i}"}]}, **(scene_extra or {}))
              for i in range(scenes)]
        narration = SimpleNamespace(scenes=[SimpleNamespace(start=i * 6.0, end=(i + 1) * 6.0) for i in range(scenes)])
        with mock.patch.object(shots, "ShotSources", FakeSources), \
                mock.patch.object(shots, "image_search_available", return_value=True), \
                mock.patch.object(shots, "record_characters", return_value=[]):
            rows = shots.resolve_shots({"anime": "Bleach", "scenes": sc}, narration, {"image_interval": 2.0},
                                       [None] * scenes, Path("/tmp"), [], inspector=inspector, draw_for=draw_for,
                                       pool=pool)
        return rows, inspector

    def test_a_short_scene_is_drawn_only_after_every_fetched_source(self):
        asked = []

        def draw_for(i, prompt, shot):
            FakeSources.events.append("draw")
            asked.append((i, prompt))
            return f"/tmp/ai_{i}_{len(asked)}.jpg"

        rows, inspector = self.run_shots(pictures=4, draw_for=draw_for)  # scene 1 gets 3, scene 2 only 1
        self.assertEqual({i for i, _ in asked}, {1}, "only the short scene draws")
        last_fetch = max(k for k, e in enumerate(FakeSources.events) if e != "draw")
        self.assertLess(last_fetch, FakeSources.events.index("draw"), "drawing comes after every fetched source")
        self.assertEqual(asked[0][1], "ice on the pier 1", "the Director's shot prompt goes first")
        self.assertEqual(rows[1][0], "/tmp/wiki_3.jpg", "the real picture leads, drawn frames follow")
        self.assertEqual(len(rows[1]), 3)
        kinds = [c.args[2] for c in inspector.inspect.call_args_list if "ai_" in str(c.args[0])]
        self.assertEqual(set(kinds), {"scene"}, "drawn frames are inspected as drawn scenes (lettering rule)")

    def test_the_ranking_pool_does_not_draw_extra_candidates(self):
        """pool=3 asks for 3x candidates to rank; drawing fills only what a scene NEEDS, not the ranking pool."""
        asked = []
        self.run_shots(pictures=12, pool=3, draw_for=lambda *a: asked.append(a) or None)  # 9 + 3
        self.assertEqual(asked, [])


class CarouselSlidesTests(unittest.TestCase):
    """Carousels were the weakest case we had and the posts at 0 views: every slide a fetched screenshot."""

    def picker(self, budget, gen):
        from pipeline.carousel import PicturePicker

        p = PicturePicker.__new__(PicturePicker)
        p.anime, p.cache, p.draw_budget, p.drawn, p.generator = "Bleach", Path("/tmp"), budget, 0, gen
        p.used, p.hashes = [], []
        p.inspector, p._general, p.poster, p.sources, p.look = None, [], None, None, ""
        p._ok = lambda path, subject: True
        return p

    def test_a_fetched_slide_picture_comes_before_drawing(self):
        gen = FakeGenerator()
        p = self.picker(6, gen)
        p.sources = type("S", (), {"for_subject": lambda self, subject: iter(["/tmp/wiki_rukia.jpg"])})()
        self.assertEqual(p.pick("Rukia"), "/tmp/wiki_rukia.jpg")
        self.assertEqual(gen.calls, [])

    def test_a_slide_is_drawn_only_when_nothing_real_is_left(self):
        gen = FakeGenerator()
        with tempfile.TemporaryDirectory() as tmp:
            p = self.picker(6, gen)
            p.cache = Path(tmp)
            self.assertIsNotNone(p.pick("Rukia"))
        self.assertEqual(len(gen.calls), 1)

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


class ArtDirectionIsTheirsTests(unittest.TestCase):
    """Since 8 Dec every frame we post is drawn, so one art-direction constant in code would be the whole channel's
    look forever - and a feed where every frame looks identical is the mass-produced feel that costs reach."""

    def test_the_look_is_a_style_key_the_agents_set(self):
        from video.style import DEFAULT_STYLE, resolve_style, style_limits

        self.assertIn("art_direction", DEFAULT_STYLE)
        mine = "gritty 90s OVA cel animation, muted film grain"
        self.assertEqual(resolve_style({"art_direction": mine})["art_direction"], mine)
        self.assertIn("art_direction", style_limits()["text"], "the Strategist must be told it can set this")

    def test_the_chosen_look_reaches_the_image_model(self):
        from video.imagegen import DEFAULT_LOOK, build_prompt

        mine = "stark monochrome ink wash"
        self.assertIn(mine, build_prompt("Rukia", "Bleach", mine))
        self.assertNotIn(DEFAULT_LOOK, build_prompt("Rukia", "Bleach", mine), "their look replaces ours, not adds to it")
        self.assertIn(DEFAULT_LOOK, build_prompt("Rukia", "Bleach"), "silence falls back to the house look")

    def test_frame_rules_are_not_theirs_to_drop(self):
        from video.imagegen import FRAME_RULES, build_prompt

        # a frame with a speech bubble or a logo is unusable whatever the art direction
        for look in ("", "stark monochrome ink wash", "anything at all"):
            for rule in FRAME_RULES.split(", "):
                self.assertIn(rule, build_prompt("Rukia", "Bleach", look))


class StyleCarriesTheModelTests(unittest.TestCase):
    """The model the Creative Strategist names in the style spec has to reach the generator, or image_model is
    a field that does nothing. The Drawer passes it as `prefer`; the budget in the generator may overrule it,
    but nothing in the editor does."""

    def test_style_spec_accepts_a_real_model_and_refuses_a_made_up_one(self):
        from video.imagegen import NEURONS
        from video.style import resolve_style

        good = sorted(NEURONS)[0]  # the team names it plainly; the full Cloudflare path is code's problem
        self.assertTrue(resolve_style({"image_model": good}).get("image_model", "").endswith(good))
        self.assertEqual(resolve_style({"image_model": "dall-e-9"}).get("image_model"), "")


class VisualQAJudgesDrawnFramesFairlyTests(unittest.TestCase):
    """Every frame is drawn now, so the editor's brief had to stop treating that as a defect. On 8 Dec the brief
    said "the same artwork style over and over ... make it look cheap" - true when frames were scraped from a
    dozen places, backwards once one art direction is the channel's identity. The two Reels before this change
    scored edit 5.0/10 with the editor writing "non-canon/AI artwork instead of official anime scenes" as the
    problem. The bar does not move: soft, off-model or wrong frames must still fail."""

    def test_a_consistent_style_is_not_counted_as_cheap(self):
        from video.visual_qa import PROMPT

        self.assertNotIn("the same artwork style over and over", PROMPT)
        self.assertIn("not cheap", PROMPT)

    def test_being_drawn_is_never_itself_the_fault(self):
        from video.visual_qa import PROMPT

        self.assertIn("a frame being drawn is never itself the fault", PROMPT.lower())

    def test_the_quality_bar_is_unchanged(self):
        from video.visual_qa import PROMPT

        for fail in ["rough sketches", "another creator's watermark", "very low quality",
                     "off-model", "a different anime"]:
            self.assertIn(fail, PROMPT, f"the editor must still fail {fail!r}")
        self.assertIn("up_to_mark = edit_score >= 7", PROMPT)

    def test_the_fix_for_a_weak_shot_is_not_pinned_to_a_wiki_search(self):
        from video.visual_qa import PROMPT

        self.assertNotIn("fan-wiki-style search phrase", PROMPT)


class CastSourcesTests(unittest.TestCase):
    """One source for the cast is one outage away from drawing every character again."""

    def setUp(self):
        from video import official_art

        official_art._CAST.clear()

    def _sources(self, **by_label):
        from video import official_art

        def fake(label):
            def go(anime, opener):
                value = by_label.get(label)
                if isinstance(value, Exception):
                    raise value
                return value or []
            return go

        return tuple((label, fake(label)) for label in ("AniList", "fan wiki", "MyAnimeList"))

    def test_the_sources_are_merged_not_raced(self):
        from unittest import mock

        from video import official_art

        with mock.patch.object(official_art, "CAST_SOURCES",
                               self._sources(**{"AniList": ["Nico Robin"], "fan wiki": ["Jinbe"],
                                                "MyAnimeList": ["Franky"]})):
            names = official_art.character_names("One Piece")
        self.assertEqual(sorted(names), ["Franky", "Jinbe", "Nico Robin"],
                         "a show AniList knows three characters for often has a wiki with ninety")

    def test_a_dead_source_does_not_empty_the_cast(self):
        from unittest import mock

        from video import official_art

        with mock.patch.object(official_art, "CAST_SOURCES",
                               self._sources(**{"AniList": RuntimeError("AniList down"),
                                                "fan wiki": ["Asta", "Yuno"], "MyAnimeList": []})):
            names = official_art.character_names("Black Clover")
        self.assertEqual(sorted(names), ["Asta", "Yuno"])

    def test_every_source_failing_is_survivable(self):
        from unittest import mock

        from video import official_art

        with mock.patch.object(official_art, "CAST_SOURCES",
                               self._sources(**{k: RuntimeError("down") for k in
                                                ("AniList", "fan wiki", "MyAnimeList")})):
            self.assertEqual(official_art.character_names("Some Show"), [],
                             "an empty cast must not stop the render; it only stops the character rule")

    def test_the_answer_is_cached_per_show(self):
        from unittest import mock

        from video import official_art

        calls = []

        def counting(anime, opener):
            calls.append(anime)
            return ["Monkey D. Luffy"]

        with mock.patch.object(official_art, "CAST_SOURCES", (("AniList", counting),)):
            official_art.character_names("One Piece")
            official_art.character_names("One Piece")
        self.assertEqual(len(calls), 1, "every scene asks; the network must be asked once")


class CastNoiseTests(unittest.TestCase):
    """AniList lists "Straw" and "Straw Hat" as names for Luffy. A hat is not a character."""

    def setUp(self):
        from video import official_art

        official_art._CAST.clear()

    def test_the_alias_list_never_becomes_the_cast(self):
        """Asking AniList for full names only is what keeps "Straw" out, rather than filtering it later."""
        import inspect

        from video import official_art

        body = inspect.getsource(official_art._anilist_cast)
        self.assertIn("for full, _aliases, _url in", body)
        self.assertNotIn("aliases or []", body, "the alias list is where the noise lives")

    def test_a_reading_in_brackets_is_stripped(self):
        from unittest import mock

        from video import official_art

        with mock.patch.object(official_art, "CAST_SOURCES",
                               (("AniList", lambda a, o: ["Mugi (麦)", "Nico Robin"]),)):
            names = official_art.character_names("One Piece")
        self.assertIn("Mugi", names)
        self.assertNotIn("Mugi (麦)", names)

    def test_names_shorter_than_four_letters_are_left_out(self):
        from video.official_art import match_terms

        terms = match_terms(["Portgas D. Ace"])
        self.assertNotIn("Ace", terms,
                         "three letters inside ordinary prose costs more than the one scene it catches")
        self.assertIn("Portgas D. Ace", terms)

