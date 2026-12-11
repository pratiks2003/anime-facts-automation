"""Phase 1 "judge before you render, render once": reject list, script gate, hard-only holds."""

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw

from video.reject_list import RejectList, fingerprint, scope_for


def picture(path: Path, seed: int, size=(400, 300)) -> Path:
    img = Image.new("RGB", size, (20, 20, 20))
    d = ImageDraw.Draw(img)
    for k in range(12):
        x = (k * 37 + seed * 53) % size[0]
        d.rectangle([x, (k * 23 + seed * 17) % size[1], x + 60, (k * 23 + seed * 17) % size[1] + 40],
                    fill=((seed * 70 + k * 20) % 255, (k * 40) % 255, (seed * 30) % 255))
    img.save(path)
    return path


class RejectListTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.a = picture(self.dir / "a.png", 1)
        self.b = picture(self.dir / "b.png", 2)

    def test_same_picture_from_another_source_is_recognised(self):
        rl = RejectList(self.dir / "rejects", run_id="run1")
        rl.add(self.a, "manga volume cover with big title")
        copy = self.dir / "copy.jpg"  # resized + recompressed = different bytes, same picture
        with Image.open(self.a) as im:
            im.resize((800, 600)).save(copy, quality=70)
        self.assertNotEqual(self.a.read_bytes(), copy.read_bytes())
        self.assertIsNotNone(rl.blocked(fingerprint(copy), "Luffy"))
        self.assertIsNone(rl.blocked(fingerprint(self.b), "Luffy"))

    def test_wrong_character_is_only_blocked_for_that_character(self):
        rl = RejectList(self.dir / "rejects", run_id="run1")
        rl.add(self.a, "shows a different main character", subject="Zoro", shows="Nami")
        h = fingerprint(self.a)
        self.assertIsNotNone(rl.blocked(h, "Zoro"))
        self.assertIsNone(rl.blocked(h, "Nami"))  # still fine for a Nami scene
        self.assertEqual(rl.known_to_show(h), ["nami"])

    def test_list_survives_runs(self):
        RejectList(self.dir / "rejects", run_id="run1").add(self.a, "live action photo")
        later = RejectList(self.dir / "rejects", run_id="run2")
        self.assertEqual(len(later), 1)
        self.assertIsNotNone(later.blocked(fingerprint(self.a)))

    def test_scopes(self):
        self.assertEqual(scope_for("book cover with title", "Zoro"), "global")
        self.assertEqual(scope_for("different main character", "Monkey D. Luffy"), "monkey d luffy")
        self.assertEqual(scope_for("small framed picture", "Zoro"), "zoro")  # layout is not a property of the picture


class HardOnlyHoldTests(unittest.TestCase):
    def manifest(self, **visual):
        return {"validation": {"summary": {"duration": 38}}, "images": [], "visual_qa": dict({"status": "checked"}, **visual)}

    def test_low_edit_score_is_advisory(self):
        from pipeline.run_reel import qa_review

        issues = qa_review(self.manifest(edit_score=5, up_to_mark=False, issues=[]), {"scenes": []}, {})
        self.assertEqual(issues, [])

    def test_hard_problems_still_hold(self):
        from pipeline.run_reel import qa_review

        issues = qa_review(self.manifest(issues=["shot 2: wrong show"]), {"scenes": []},
                           {"fact_check": {"pass": False, "issues": [{"problem": "made-up claim"}]}})
        self.assertTrue(any(i.startswith("visual QA") for i in issues))
        self.assertTrue(any("fact checker flagged" in i for i in issues))
        short = self.manifest()
        short["validation"]["summary"]["duration"] = 9  # under the 12 s floor (length follows the material, 10 Dec)
        self.assertTrue(any("too short" in i for i in qa_review(short, {"scenes": []}, {})))


class PictureRuleTests(unittest.TestCase):
    def test_wiki_skips_covers_and_chapter_pages(self):
        from video.wiki_art import SKIP

        for name in ("File:Volume 105.png", "Chapter 1044.png", "One Piece Magazine Vol 3.jpg"):
            self.assertTrue(SKIP.search(name), name)
        for name in ("Nami Anime Infobox.png", "Zoro jumping.png", "Episode 1015.png"):
            self.assertFalse(SKIP.search(name), name)

    def test_vet_rejections_are_remembered(self):
        from video import visual_qa

        tmp = Path(tempfile.mkdtemp())
        pic = picture(tmp / "p.png", 3)
        gem = mock.Mock()
        gem.json.return_value = {"reject": [{"picture": 1, "reason": "manga volume cover", "shows": ""}]}
        with mock.patch("video.visual_qa.remember") as remember:
            bad = visual_qa.vet_pictures({"anime": "One Piece", "scenes": [{"narration": "Luffy",
                                                                          "shots": [{"subject": "Luffy"}]}]}, [[str(pic)]], gem)
        self.assertEqual(bad, {str(pic)})
        remember.assert_called_once()
        self.assertEqual(remember.call_args[0][2], "Luffy")


if __name__ == "__main__":
    unittest.main()


class Phase2Tests(unittest.TestCase):
    def test_female_voice_is_a_style_choice(self):
        from video.style import resolve_style

        self.assertEqual(resolve_style({"voice_gender": "female"})["voice_gender"], "female")
        self.assertEqual(resolve_style({"voice_gender": "robot"})["voice_gender"], "male")


NOW = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S%z")


class CompetitorTests(unittest.TestCase):
    def test_views_decide_a_breakout_when_meta_reports_them(self):
        """We grow on views: a post that travelled far beats one the page's own followers merely liked."""
        from research.run_research import breakouts

        posts = [{"likes": 10, "comments": 0, "views": 1000, "at": NOW, "caption": "travelled"},
                 {"likes": 500, "comments": 99, "views": 100, "at": NOW, "caption": "liked by regulars"},
                 {"likes": 10, "comments": 0, "views": 90, "at": NOW, "caption": "normal"},
                 {"likes": 10, "comments": 0, "views": 110, "at": NOW, "caption": "normal too"}]
        page = breakouts({"username": "a", "posts": posts})
        self.assertEqual(page["measured_on"], "views")
        self.assertEqual(page["top_posts"][0]["caption"], "travelled")
        self.assertGreater(page["top_posts"][0]["ratio"], 4)

    def test_engagement_still_scores_when_views_are_hidden(self):
        """Owners can hide views, and older media report none: the page must still be read."""
        from research.run_research import breakouts

        posts = [{"likes": 900, "comments": 10, "views": None, "at": NOW, "caption": "big"},
                 {"likes": 10, "comments": 0, "views": None, "at": NOW, "caption": "small"},
                 {"likes": 12, "comments": 1, "views": None, "at": NOW, "caption": "small too"}]
        page = breakouts({"username": "a", "posts": posts})
        self.assertEqual(page["measured_on"], "likes+comments")
        self.assertEqual(page["top_posts"][0]["caption"], "big")

    def test_discovery_retries_without_fields_meta_refuses(self):
        """A field Meta rejects must not cost us the whole competitor read (we cannot test Meta calls locally)."""
        from integrations.instagram import InstagramAPIError, InstagramClient

        tried = []

        class Client(InstagramClient):
            def __init__(self):
                pass

            user_id = "1"

            def _request(self, method, path, params=None, **kw):
                tried.append(params["fields"])
                if "view_count" in params["fields"]:
                    raise InstagramAPIError("(#100) field view_count")
                return {"business_discovery": {"username": "x", "followers_count": 5,
                                               "media": {"data": [{"like_count": 3, "comments_count": 1}]}}}

        page = Client().discover("x", posts=3)
        self.assertEqual(len(tried), 2)
        self.assertNotIn("view_count", tried[1])
        self.assertFalse(page["has_views"])
        self.assertEqual(page["posts"][0]["likes"], 3)

    def test_agents_own_who_we_study(self):
        """The watchlist is theirs: the playbook list wins, the owner's setting is only the fallback."""
        from research.run_research import watchlist

        self.assertEqual(watchlist(None, {"watchlist": ["ownerpage"], "playbook": {"watchlist": ["@TheirPick", "two"]}}),
                         ["theirpick", "two"])
        self.assertEqual(watchlist(None, {"watchlist": ["ownerpage"], "playbook": {"watchlist": []}}), ["ownerpage"])

    def test_only_breakouts_reach_the_planner(self):
        from research.run_research import competitor_top_posts

        pages = [{"username": "a", "top_posts": [{"caption": "Nobody noticed this. Look", "ratio": 3.0, "likes": 9},
                                                 {"caption": "normal post", "ratio": 1.0}]},
                 {"username": "b", "top_posts": [{"caption": "Top 5 saddest deaths", "ratio": 5.5}]}]
        out = competitor_top_posts(pages)
        self.assertEqual([r["page"] for r in out], ["b", "a"])
        self.assertEqual(out[1]["hook"], "Nobody noticed this")


class PostingJobTests(unittest.TestCase):
    def test_carousel_posting_works_without_the_image_library(self):
        """publish.yml installs no packages: posting an approved carousel must not need PIL (30 Nov failure)."""
        import subprocess
        import sys

        code = ("import sys; sys.modules['PIL'] = None\n"
                "from pipeline import carousel, run_reel\n"
                "assert callable(carousel.publish) and callable(carousel.post)\n")
        out = subprocess.run([sys.executable, "-c", code], cwd=str(Path(__file__).resolve().parent.parent),
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr[-600:])

class RankThenPickTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.pics = [str(picture(self.dir / f"p{i}.png", i + 10)) for i in range(6)]
        self.script = {"anime": "One Piece", "scenes": [
            {"narration": "Nico Robin can sprout arms anywhere.", "shots": [{"subject": "Nico Robin"}]},
            {"narration": "The Straw Hats sail on.", "shots": [{"subject": "Straw Hats"}]}]}

    def ranked(self, answer, pools, wanted=(1, 1)):
        from video import picture_ranker

        gem = mock.Mock()
        gem.json.return_value = answer
        mem = picture_ranker.PictureMemory(self.dir / "memory", run_id="t")
        with mock.patch.object(picture_ranker, "memory", return_value=mem), \
                mock.patch("video.reject_list.shared") as rejects:
            out = picture_ranker.rank_pictures(self.script, pools, list(wanted), gem)
        return out, mem, rejects, gem

    def test_best_match_wins_and_wrong_character_is_never_shown(self):
        pools = [self.pics[0:3], self.pics[3:6]]
        answer = {"pictures": [
            {"n": 1, "shows": "Vivi", "fit": 1}, {"n": 2, "shows": "Nico Robin", "fit": 9}, {"n": 3, "shows": "Zoro", "fit": 2},
            {"n": 4, "shows": "the Straw Hats", "fit": 8}, {"n": 5, "shows": "a ship", "fit": 5},
            {"n": 6, "shows": "magazine", "fit": 9, "cheap": "cover"}]}
        out, mem, rejects, gem = self.ranked(answer, pools)
        self.assertEqual(out, [[self.pics[1]], [self.pics[3]]])
        self.assertEqual(len(gem.json.call_args[0][0]), 1 + 2)  # one call: prompt + one contact sheet
        rejected = [c.args[1] for c in rejects.return_value.add.call_args_list]
        self.assertTrue(any("Vivi" in r for r in rejected) and any("cover" in r for r in rejected))
        from video.image_check import dhash
        from PIL import Image
        with Image.open(self.pics[1]) as im:
            self.assertEqual(mem.lookup(dhash(im.convert("RGB")))["shows"], "Nico Robin")

    def test_scene_without_a_fitting_picture_reuses_a_good_one(self):
        pools = [self.pics[0:2], self.pics[2:4]]
        answer = {"pictures": [{"n": 1, "shows": "Nico Robin", "fit": 9}, {"n": 2, "shows": "Robin", "fit": 7},
                               {"n": 3, "shows": "Vivi", "fit": 1}, {"n": 4, "shows": "Buggy", "fit": 0}]}
        out, *_ = self.ranked(answer, pools)
        self.assertEqual(out[0], [self.pics[0]])
        self.assertEqual(out[1], [self.pics[1]])  # never Vivi / Buggy: a good earlier-ranked picture instead

    def test_busy_checker_falls_back(self):
        out, *_ = self.ranked(None, [self.pics[0:2], self.pics[2:4]])
        self.assertIsNone(out)

    def test_clips_are_kept(self):
        from video.picture_ranker import assign

        clip = str(self.dir / "clipdir")
        Path(clip).mkdir()
        out = assign([[clip, self.pics[0]], [self.pics[1]]], [2, 1], {0: [(8, self.pics[0])], 1: [(7, self.pics[1])]})
        self.assertEqual(out, [[clip, self.pics[0]], [self.pics[1]]])

    def test_no_fit_scene_reuses_a_good_picture_not_shown_just_before(self):
        from video.picture_ranker import assign

        out = assign([[self.pics[0]], [self.pics[1]], [self.pics[2]]], [1, 1, 1],
                     {0: [(8, self.pics[0])], 1: [(2, self.pics[1])], 2: [(7, self.pics[2])]})
        self.assertNotEqual(out[1], [self.pics[1]])
        self.assertIn(out[1][0], [self.pics[0], self.pics[2]])
        self.assertNotEqual(out[1][0], out[0][-1])


class WhyItWonTests(unittest.TestCase):
    def test_picture_inventory(self):
        from video.picture_ranker import PictureMemory, inventory

        mem = PictureMemory(Path(tempfile.mkdtemp()), run_id="t")
        for i, who in enumerate(["Nico Robin", "Nico Robin", "Zoro", "unknown character"]):
            mem.save(i * 99991, who, "One Piece")
        self.assertEqual(inventory(mem), {"One Piece": {"nico robin": 2, "zoro": 1}})


class CodeNeverOverrulesADecisionTests(unittest.TestCase):
    """8 Dec, owner: "I want everything handled by agents, not something we wrote."

    Several small rules of ours used to run AFTER an agent had decided and quietly change the answer: a format that
    matched the previous Reel's was swapped out, a show the Strategist picked twice was dropped, and every slot named
    "Morning" went through the hot-topic picker whatever the Strategist had said. These assert that the decision
    reaches the renderer intact, and that the fallbacks still work when there is no decision at all.
    """

    def test_a_repeated_format_is_left_alone_when_it_was_chosen(self):
        from pipeline.run_reel import vary_format

        # the fallback's own choice still varies...
        self.assertNotEqual(vary_format("Quiz", "Quiz", "seed"), "Quiz")
        # ...and leaves anything else untouched
        self.assertEqual(vary_format("Quiz", "Fact", "seed"), "Quiz")


class TheTeamsShowChoiceSurvivesTests(unittest.TestCase):
    """9 Dec, owner: an end-to-end test should have found the gaps in the SCENARIOS, not just the code. This is
    the one that bit us. The Strategist angled a Reel at "why Chopper matters to live-action One Piece season 2";
    the planner threw the show away, fetched a general trending roundup, and the fact checker refused the script
    three rewrites running - the slot was lost without a frame being rendered.

    Two places dropped their choice: a news format ignored anime_hint entirely, and a show our 194-fact library
    barely covers was silently swapped for a better-covered one. Both mattered for the same reason: the team is
    meant to be able to pick an underdog show, and AniList knows every show there is."""

    @staticmethod
    def _planner():
        from pipeline import planner

        calls = {"live": [], "roundup": 0, "switched": 0}

        def fake_hot_news_plan(format_name, hot_topic, opener=None):
            calls["live"].append((format_name, hot_topic.get("anime"), hot_topic.get("topic")))
            return planner.Plan(format_name, str(hot_topic.get("anime")), None,
                                [{"id": "L1", "content": "live"}], "live context")

        def fake_news_facts(format_name, opener=None):
            calls["roundup"] += 1
            return {"facts": [{"id": "N1"}], "shows": ["Something Else"], "headline_context": "", "media": [{}]}

        return planner, calls, fake_hot_news_plan, fake_news_facts

    def test_a_news_format_keeps_the_show_the_team_named(self):
        planner, calls, hot, news = self._planner()
        old_hot, old_news = planner.hot_news_plan, planner.news_facts
        planner.hot_news_plan, planner.news_facts = hot, news
        try:
            plan = planner.plan_reel(None, "Why It's Trending", anime_hint="Fool Night",
                                     topic="the underdog nobody is talking about")
        finally:
            planner.hot_news_plan, planner.news_facts = old_hot, old_news
        self.assertEqual(calls["roundup"], 0, "their show must not be replaced by a general roundup")
        self.assertEqual(calls["live"][0][1], "Fool Night")
        self.assertEqual(plan.anime, "Fool Night")

    def test_a_news_format_still_falls_back_when_nobody_named_a_show(self):
        planner, calls, hot, news = self._planner()
        old_hot, old_news = planner.hot_news_plan, planner.news_facts
        planner.hot_news_plan, planner.news_facts = hot, news
        try:
            planner.plan_reel(None, "Why It's Trending")
        finally:
            planner.hot_news_plan, planner.news_facts = old_hot, old_news
        self.assertEqual(calls["roundup"], 1, "with no show named, the general roundup is still right")

    def test_a_show_anilist_does_not_know_still_falls_back(self):
        planner, calls, _, news = self._planner()

        def explodes(*a, **k):
            raise RuntimeError("AniList has no show matching 'Not An Anime'")

        old_hot, old_news = planner.hot_news_plan, planner.news_facts
        planner.hot_news_plan, planner.news_facts = explodes, news
        try:
            planner.plan_reel(None, "Why It's Trending", anime_hint="Not An Anime")
        finally:
            planner.hot_news_plan, planner.news_facts = old_hot, old_news
        self.assertEqual(calls["roundup"], 1, "a show nobody can research must not fail the slot")


    def test_another_shows_hot_topic_never_replaces_the_named_show(self):
        """11 Dec test Reel: Black Clover Season 2 was named, the Strategist's One Piece hot topic became the Reel."""
        planner, calls, hot, news = self._planner()
        live = []

        def fake_live_plan(format_name, anime, topic, opener=None):
            live.append(anime)
            return planner.Plan(format_name, anime, None, [{"id": "L1", "content": "live"}], "")

        saved = planner.hot_news_plan, planner.news_facts, planner.live_plan, planner.top_up
        planner.hot_news_plan, planner.news_facts, planner.live_plan = hot, news, fake_live_plan
        planner.top_up = lambda *a, **k: {}
        try:
            plan = planner.plan_reel(None, "Fact", anime_hint="Black Clover Season 2", strict_anime=True,
                                     hot_topic={"anime": "ONE PIECE", "topic": "Luffy's grandmother", "heat": 9})
        finally:
            planner.hot_news_plan, planner.news_facts, planner.live_plan, planner.top_up = saved
        self.assertEqual(calls["live"], [], "One Piece's hot topic must not be told on a Black Clover Reel")
        self.assertIn("Black Clover", plan.anime)

    def test_same_name_is_loose_about_seasons_and_case(self):
        from pipeline.planner import same_name

        self.assertTrue(same_name("ONE PIECE", "One Piece"))
        self.assertTrue(same_name("Black Clover", "Black Clover Season 2"))
        self.assertFalse(same_name("ONE PIECE", "Black Clover Season 2"))


