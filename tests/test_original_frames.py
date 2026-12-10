"""Owner, 9-10 Dec 2026: "the drawn pictures are not up to the mark. We use real pictures, add our edits, and use
Cloudflare where at the end necessary."

These guard that order: real (fetched) pictures first; a frame is drawn only for a shot nothing real covers.
"""
from __future__ import annotations

import inspect
import tempfile
import unittest
from pathlib import Path

from video.imagegen import ImageGenError, QuotaExceeded
from video.render import Drawer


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


def draw_all(s, cache, gen, budget, quota_hit=False, look="", model="", character_names=()):
    """Ask the Drawer for every shot prompt, the way resolve_shots does for scenes that are short."""
    d = Drawer(s, cache, gen, budget, quota_hit, look, model, character_names)
    pool = [[] for _ in s["scenes"]]
    for i, scene in enumerate(s["scenes"]):
        for shot in scene.get("shots") or []:
            path = d(i, shot.get("prompt"), shot)
            if path:
                pool[i].append(path)
    return pool


class DrawerTests(unittest.TestCase):
    def test_it_draws_what_it_is_asked_for(self):
        gen = FakeGenerator()
        with tempfile.TemporaryDirectory() as tmp:
            pool = draw_all(script(), Path(tmp), gen, budget=10)
        self.assertEqual([len(p) for p in pool], [2, 2, 2])
        self.assertIn("rukia scene 0.0", gen.calls[0][0])

    def test_a_repeat_ask_reuses_the_drawing(self):
        """resolve_shots runs several times per Reel (ranking pool, vet, every QA re-pick): one drawing, one spend."""
        gen = FakeGenerator()
        with tempfile.TemporaryDirectory() as tmp:
            d = Drawer(script(), Path(tmp), gen, 10)
            first = d(0, "a stormy harbour")
            self.assertEqual(d(0, "a stormy harbour"), first)
        self.assertEqual((len(gen.calls), d.spent), (1, 1))

    def test_the_budget_is_a_hard_stop(self):
        gen = FakeGenerator()
        with tempfile.TemporaryDirectory() as tmp:
            pool = draw_all(script(), Path(tmp), gen, budget=3)
        self.assertEqual(sum(len(p) for p in pool), 3)
        self.assertEqual(len(gen.calls), 3)

    def test_running_out_stops_drawing_and_a_refusal_skips_one(self):
        gen = FakeGenerator(quota_after=2)
        with tempfile.TemporaryDirectory() as tmp:
            pool = draw_all(script(), Path(tmp), gen, budget=10)
        self.assertEqual(sum(len(p) for p in pool), 2)
        self.assertEqual(len(gen.calls), 3, "no further attempts once the allowance is gone")
        gen = FakeGenerator(fail_after=2)
        with tempfile.TemporaryDirectory() as tmp:
            pool = draw_all(script(), Path(tmp), gen, budget=10)
        self.assertEqual(sum(len(p) for p in pool), 2)
        self.assertEqual(len(gen.calls), 6, "one refused prompt does not stop the next")

    def test_nothing_is_drawn_without_a_budget_or_a_generator(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(draw_all(script(), Path(tmp), FakeGenerator(), 0), [[], [], []])
            self.assertEqual(draw_all(script(), Path(tmp), None, 10), [[], [], []])
            self.assertEqual(draw_all(script(), Path(tmp), FakeGenerator(), 10, quota_hit=True), [[], [], []])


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

    def test_no_drawing_when_fetched_pictures_cover_everything(self):
        gen = FakeGenerator()
        asked = []
        with tempfile.TemporaryDirectory() as tmp:
            d = Drawer({"anime": "Bleach", "scenes": [{}, {}]}, Path(tmp), gen, 10)
            rows, _ = self.run_shots(pictures=20, draw_for=lambda *a: asked.append(a) or d(*a))
        self.assertEqual(asked, [])
        self.assertEqual(gen.calls, [], "the generator is never called when real pictures are enough")
        self.assertTrue(all(len(r) == 3 for r in rows))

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

    def test_a_character_scene_is_never_drawn(self):
        gen = FakeGenerator()
        sc = {"anime": "Bleach", "scenes": [{"image_style": "character"}, {"image_style": "character"}]}
        with tempfile.TemporaryDirectory() as tmp:
            d = Drawer(sc, Path(tmp), gen, 10)
            self.run_shots(pictures=0, draw_for=d, scene_extra={"image_style": "character"})
        self.assertEqual(gen.calls, [])

    def test_the_budget_holds_across_the_reel(self):
        gen = FakeGenerator()
        with tempfile.TemporaryDirectory() as tmp:
            d = Drawer({"anime": "Bleach", "scenes": [{}, {}]}, Path(tmp), gen, 2)
            self.run_shots(pictures=0, draw_for=d)
            self.run_shots(pictures=0, draw_for=d)  # a re-pick reuses, never re-spends
        self.assertEqual(len(gen.calls), 2)
        self.assertEqual(d.spent, 2)

    def test_the_ranking_pool_does_not_draw_extra_candidates(self):
        """pool=3 asks for 3x candidates to rank; drawing fills only what a scene NEEDS, not the ranking pool."""
        asked = []
        self.run_shots(pictures=12, pool=3, draw_for=lambda *a: asked.append(a) or None)  # 9 + 3
        self.assertEqual(asked, [])


class GatherMediaDrawsNothingUpFrontTests(unittest.TestCase):
    def gather(self, draw_primaries, found):
        from unittest import mock

        from video import render
        from video.media import MediaAsset

        gen = FakeGenerator()
        s = {"id": "t", "anime": "Bleach", "scenes": [
            {"headline": "a", "image_prompt": "a frozen harbour", "visual_queries": ["harbour"]},
            {"headline": "b", "image_prompt": "a moonlit gate", "visual_queries": ["gate"]}]}
        stock = iter([MediaAsset("image", "/tmp/photo.jpg", "x", "", "CC", "", "openverse", "o1")] if found else [])
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(render, "Openverse"), \
                mock.patch.object(render, "blocklist_terms", return_value=([], [])), \
                mock.patch.object(render, "character_names", return_value=[]), \
                mock.patch.object(render, "image_generator", return_value=gen), \
                mock.patch.object(render.VisionChecker, "from_env", return_value=None), \
                mock.patch.object(render, "find_image", side_effect=lambda *a, **k: next(stock, None)), \
                mock.patch.object(render, "pick_music", return_value=None):
            assets, _, _, drawer = render.gather_media(s, Path(tmp), True, False, ai_budget=10,
                                                       draw_primaries=draw_primaries)
        return gen, assets, drawer

    def test_the_cinematic_layout_draws_nothing_before_the_fetched_sources_run(self):
        gen, assets, drawer = self.gather(draw_primaries=False, found=False)
        self.assertEqual(gen.calls, [])
        self.assertEqual(assets, [None, None])
        self.assertIsInstance(drawer, Drawer)

    def test_classic_draws_only_the_scene_with_no_real_picture(self):
        gen, assets, _ = self.gather(draw_primaries=True, found=True)
        self.assertEqual([a.kind for a in assets], ["image", "ai_image"])
        self.assertEqual(len(gen.calls), 1)
        self.assertIn("moonlit gate", gen.calls[0][0])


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

    def test_the_styles_model_reaches_every_drawing(self):
        gen = FakeGenerator()
        with tempfile.TemporaryDirectory() as tmp:
            draw_all(script(), Path(tmp), gen, budget=2, look="watercolour", model="@cf/black-forest-labs/flux-2-dev")
        self.assertTrue(gen.calls)
        for prompt, _seed, _character, prefer in gen.calls:
            self.assertEqual(prefer, "@cf/black-forest-labs/flux-2-dev")
            self.assertIn("watercolour", prompt)

    def test_no_chosen_model_leaves_the_generator_to_its_default(self):
        gen = FakeGenerator()
        with tempfile.TemporaryDirectory() as tmp:
            draw_all(script(), Path(tmp), gen, budget=1)
        self.assertEqual(gen.calls[0][3], "")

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


class RepairFetchesFirstTests(unittest.TestCase):
    """The editor's "show this instead" note goes to the re-pick as a fetched search first (owner, 10 Dec: real
    pictures first). It also carries the note as the shot's prompt, so if every fetched source leaves the scene
    short, that is what gets drawn."""

    WANTED = "a cracked grimoire on a stone floor"

    def _qa(self):
        from unittest import mock

        from video import render as R
        from video import visual_qa

        out = script()
        rounds = {"n": 0}
        clean = {"bad": [], "weak": [], "cheap": [], "issues": [], "bad_sources": [], "edit_score": 9,
                 "up_to_mark": True, "edit_notes": [], "summary": "ok", "on_screen": {}}

        def review(*a, **k):
            rounds["n"] += 1
            if rounds["n"] > 1:
                return clean
            return {**clean, "weak": [(0, self.WANTED)], "edit_score": 5, "up_to_mark": False}

        shot = type("Shot", (), {"start": 0.0, "source": "/tmp/wiki_old.jpg"})()
        renderer = type("R", (), {"shots": [shot]})()
        narration = type("N", (), {"scenes": [type("S", (), {"start": 0.0, "end": 99.0})()]})()
        with mock.patch.object(visual_qa, "review", review), \
                mock.patch.object(R, "CinematicRenderer", return_value=renderer):
            R.run_visual_qa(out, narration, {}, renderer, type("G", (), {"calls": 0})(), {}, [],
                            lambda banned: [[]], rounds=1)
        return out

    def test_the_editors_note_is_fetched_first_and_drawable_last(self):
        first = self._qa()["scenes"][0]["shots"][0]
        self.assertEqual(first["source"], "wiki")
        self.assertEqual((first["subject"], first["scene"], first["prompt"]), (self.WANTED,) * 3)

    def test_qa_no_longer_draws_on_its_own(self):
        from video import render as R

        self.assertNotIn("redraw", inspect.signature(R.run_visual_qa).parameters)


class DrawingDoesNotOverruleAnOfficialRequestTests(unittest.TestCase):
    """Every shot carries a prompt now, so "draw anything with a prompt" would quietly draw over the shots the
    Visual Director deliberately marked "official" - the ones that only work if they are the real thing, like a
    specific famous moment or a real person's likeness. It asked; we listen, and the Neurons go elsewhere."""

    def test_an_official_shot_is_left_for_the_fetcher(self):
        gen = FakeGenerator()
        s = script()
        for scene in s["scenes"]:
            scene["shots"] = [{"subject": "a misty dojo", "prompt": "a green-haired swordsman", "source": "ai"},
                              {"subject": "a temple gate", "prompt": "a stern samurai", "source": "official"}]
        with tempfile.TemporaryDirectory() as tmp:
            pool = draw_all(s, Path(tmp), gen, budget=99)
        drawn = [p for prompt, *_ in gen.calls for p in [prompt]]
        self.assertTrue(any("green-haired swordsman" in p for p in drawn))
        self.assertFalse(any("stern samurai" in p for p in drawn),
                         "the Director asked for official art here; drawing it overrules them and wastes Neurons")
        self.assertTrue(all(len(scene_pool) <= 1 for scene_pool in pool))


class CharactersAreFetchedNotDrawnTests(unittest.TestCase):
    """Owner, 9 Dec: we draw characters badly, so Neurons go on what the models are good at."""

    def test_a_shot_of_a_named_character_is_not_drawn_even_in_a_scenery_scene(self):
        """Owner, 10 Dec: drawn characters never look like the character - draw only generic shots."""
        gen = FakeGenerator()
        s = script(shots_per_scene=2, scenes=1)
        s["scenes"][0]["shots"] = [{"subject": "Yami Sukehiro", "prompt": "a tall man with black hair"},
                                   {"subject": "a stormy harbour", "prompt": "waves crashing on a pier"}]
        with tempfile.TemporaryDirectory() as tmp:
            draw_all(s, Path(tmp), gen, budget=9)
        drawn = [c[0] for c in gen.calls]
        self.assertTrue(any("waves crashing" in p for p in drawn))
        self.assertFalse(any("tall man" in p for p in drawn))

    def test_a_scene_marked_as_a_character_is_never_drawn(self):
        from video.render import shows_a_character

        self.assertTrue(shows_a_character({"image_style": "character"}, []))

    def test_a_named_character_in_the_subject_is_recognised(self):
        from video.render import shows_a_character

        cast = ["Nico Robin", "Roronoa Zoro", "Monkey D. Luffy"]
        self.assertTrue(shows_a_character({"image_subject": "Nico Robin reading a poneglyph"}, cast))
        self.assertTrue(shows_a_character({"image_subject": "close-up of roronoa zoro"}, cast))

    def test_places_objects_and_moods_are_still_drawn(self):
        from video.render import shows_a_character

        cast = ["Nico Robin", "Roronoa Zoro"]
        for subject in ("the Thousand Sunny at sea", "a storm over Elbaf", "an empty kitchen at dawn", ""):
            self.assertFalse(shows_a_character({"image_subject": subject}, cast), subject)

    def test_no_cast_means_no_false_positives(self):
        from video.render import shows_a_character

        self.assertFalse(shows_a_character({"image_subject": "Nico Robin"}, []),
                         "an AniList lookup that failed must not stop us drawing anything at all")

    def test_character_scenes_are_never_drawn(self):

        drawn = []

        class Gen:
            spent = 0

            def generate(self, prompt, cache, seed=0, prefer="", character=False):
                drawn.append(prompt)
                return (f"/tmp/{len(drawn)}.png", "model")

        script = {"anime": "One Piece", "scenes": [
            {"image_subject": "Nico Robin", "shots": [{"prompt": "a woman with black hair"}]},
            {"image_subject": "the Thousand Sunny at sea", "shots": [{"prompt": "a ship in a storm"}]},
        ]}
        pool = draw_all(script, None, Gen(), budget=10, character_names=["Nico Robin"])
        self.assertEqual(len(drawn), 1, "only the ship should have been drawn")
        self.assertIn("ship", drawn[0])
        self.assertEqual(pool[0], [], "the character scene gets real art instead")
        self.assertEqual(len(pool[1]), 1)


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

    def test_the_handle_fans_use_is_matched_as_well_as_the_full_name(self):
        from video.official_art import match_terms
        from video.render import shows_a_character

        # AniList really returns these in this order, family name last
        cast = ["Luffy Monkey", "Zoro Roronoa", "Robin Nico", "Toshirou Kamiya"]
        for handle in ("Luffy", "Zoro", "Robin", "Toshirou", "Kamiya"):
            self.assertIn(handle, match_terms(cast), "either half of a name may be the one fans use")
        self.assertTrue(shows_a_character({"image_subject": "Zoro at the helm"}, cast))
        self.assertTrue(shows_a_character({"image_subject": "Luffy close-up"}, cast))
        self.assertTrue(shows_a_character({"image_subject": "Luffy holding his straw hat"}, cast))
        self.assertFalse(shows_a_character({"image_subject": "the straw hat resting on the deck"}, cast),
                         "the hat on its own is an object, and an object is ours to draw")

    def test_names_shorter_than_four_letters_are_left_out(self):
        from video.official_art import match_terms

        terms = match_terms(["Portgas D. Ace"])
        self.assertNotIn("Ace", terms,
                         "three letters inside ordinary prose costs more than the one scene it catches")
        self.assertIn("Portgas D. Ace", terms)

    def test_a_name_inside_another_word_is_not_a_match(self):
        from video.render import shows_a_character

        cast = ["Portgas D. Ace", "Ivy Blackwood"]
        self.assertFalse(shows_a_character({"image_subject": "a palace at sunset"}, cast))
        self.assertFalse(shows_a_character({"image_subject": "ivy-covered stone walls"}, cast))
        self.assertTrue(shows_a_character({"image_subject": "Blackwood smiling"}, cast))


class KeepTheBestQaRoundTests(unittest.TestCase):
    """10 Dec: swapping shots often made the edit worse (8 -> 4 -> 7 -> 5) and the LAST round was kept, so a Reel that
    had met the bar went to the gate below it and was remade. The best round wins now."""

    def test_a_worse_last_round_does_not_replace_a_better_one(self):
        from unittest import mock

        from video import render as R
        from video import visual_qa

        scores = iter([8, 4, 5])
        base = {"bad": [], "weak": [], "issues": [], "bad_sources": [], "up_to_mark": True, "edit_notes": [],
                "summary": "ok", "on_screen": {}}

        def review(*a, **k):
            s = next(scores)
            return {**base, "edit_score": s, "cheap": [(0, "filler", "something better", "")]}

        first = type("R", (), {"shots": [type("Shot", (), {"start": 0.0, "source": "/tmp/wiki_a.jpg"})()]})()
        later = [type("R", (), {"shots": [type("Shot", (), {"start": 0.0, "source": f"/tmp/wiki_{n}.jpg"})()]})()
                 for n in "bc"]
        narration = type("N", (), {"scenes": [type("S", (), {"start": 0.0, "end": 99.0})()]})()
        with mock.patch.object(visual_qa, "review", review), mock.patch.object(R, "CinematicRenderer", side_effect=later):
            report = R.run_visual_qa(script(), narration, {}, first, type("G", (), {"calls": 0})(), {}, [],
                                     lambda banned: [[]], rounds=2)
        self.assertEqual(report["edit_score"], 8)
        self.assertIs(report["renderer"], first)
        self.assertTrue(report.get("kept_best_round"))
