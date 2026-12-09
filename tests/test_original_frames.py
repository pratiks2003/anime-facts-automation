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

    def test_the_writers_explicit_choice_is_honoured(self):
        """When the Writer asks for official art because the fan must recognise the character, it gets it.
        An instruction of ours that the code then ignores is worse than none. Since 9 Dec a character scene
        gets it whether or not the Writer remembered to ask."""
        from video import render

        body = inspect.getsource(render.gather_media)
        asked = body.index('scene.get("image_source") == "official" or shows_a_character')
        drew = body.index("if asset is None and generator")
        self.assertLess(asked, drew, "an explicit request for official art must be answered before we draw")
        self.assertNotIn("quota_hit", body[asked:drew], "the Writer's choice must not be conditional on our budget")

    def test_drawing_is_what_happens_when_nobody_asked_for_anything_else(self):
        from video import render

        body = inspect.getsource(render.gather_media)
        drew = body.index("if asset is None and generator")
        fetched = body.index("if asset is None and images and queries:")
        self.assertLess(drew, fetched, "with no explicit request, we draw before falling back to stock photos")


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
    a field that does nothing. draw_extra_art passes it as `prefer`; the budget in the generator may overrule it,
    but nothing in the editor does."""

    def test_the_styles_model_reaches_every_drawing(self):
        gen = FakeGenerator()
        with tempfile.TemporaryDirectory() as tmp:
            draw_extra_art(script(), Path(tmp), gen, budget=2, quota_hit=False,
                           look="watercolour", model="@cf/black-forest-labs/flux-2-dev")
        self.assertTrue(gen.calls)
        for prompt, _seed, _character, prefer in gen.calls:
            self.assertEqual(prefer, "@cf/black-forest-labs/flux-2-dev")
            self.assertIn("watercolour", prompt)

    def test_no_chosen_model_leaves_the_generator_to_its_default(self):
        gen = FakeGenerator()
        with tempfile.TemporaryDirectory() as tmp:
            draw_extra_art(script(), Path(tmp), gen, budget=1, quota_hit=False)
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


class RepairDrawsRatherThanFetchesTests(unittest.TestCase):
    """Every repair round used to swap a frame we drew for one we fetched: the editor's "show this instead" note
    was inserted as {"source": "wiki"}. On 8 Dec the QA ran three rounds on every Reel, so the originality fix
    was undoing itself in the same render that applied it. The editor's note is already a shot description, so
    it makes a better prompt than a search term. Fetching stays as the fallback."""

    WANTED = "Asta inside his grimoire talking to Liebe"

    def _qa(self, redraw):
        """One QA round that asks for a better shot on scene 1, then passes. Returns the script it left behind."""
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

        shot = type("Shot", (), {"start": 0.0, "source": None})()
        renderer = type("R", (), {"shots": [shot]})()
        narration = type("N", (), {"scenes": [type("S", (), {"start": 0.0, "end": 99.0})()]})()
        old = visual_qa.review
        visual_qa.review = review
        try:
            R.run_visual_qa(out, narration, {}, renderer, type("G", (), {"calls": 0})(), {}, [], lambda banned: [[]],
                            rounds=1, redraw=redraw)
        finally:
            visual_qa.review = old
        return out

    @staticmethod
    def _fetches(out):
        return [sh for sh in (out["scenes"][0].get("shots") or []) if sh.get("source") == "wiki"]

    def test_the_editors_note_is_drawn_when_we_can_draw(self):
        asked = []
        out = self._qa(lambda i, text: asked.append((i, text)) or True)
        self.assertEqual(asked, [(0, self.WANTED)])
        self.assertEqual(self._fetches(out), [], "drawing it must not also queue a fetch for it")

    def test_fetching_is_still_the_fallback_when_drawing_is_not_possible(self):
        out = self._qa(lambda i, text: False)
        fetched = self._fetches(out)
        self.assertTrue(fetched, "with no drawing available we must still go and fetch something")
        self.assertEqual(fetched[0]["subject"], self.WANTED)

    def test_no_redraw_at_all_behaves_as_before(self):
        self.assertTrue(self._fetches(self._qa(None)))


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
            pool = draw_extra_art(s, Path(tmp), gen, budget=99, quota_hit=False)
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
            draw_extra_art(s, Path(tmp), gen, budget=9, quota_hit=False)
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

    def test_character_scenes_are_skipped_when_drawing_extra_art(self):
        from video.render import draw_extra_art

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
        pool = draw_extra_art(script, None, Gen(), budget=10, quota_hit=False,
                              character_names=["Nico Robin"])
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
