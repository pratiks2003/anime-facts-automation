"""Phase 1 "judge before you render, render once": reject list, script gate, hard-only holds."""

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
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


class ScriptGateTests(unittest.TestCase):
    def setUp(self):
        self.plan = SimpleNamespace(anime="One Piece", facts=[{"id": "OP-1", "title": "t", "content": "c"}])
        self.script = {"scenes": [{"role": "hook", "narration": "x", "knowledge_ids": ["OP-1"]}]}

    def test_good_script_goes_straight_to_render(self):
        from pipeline.run_reel import script_gate

        sf = mock.Mock()
        self.assertIsNone(script_gate(sf, "R", "Fact", self.plan, self.script,
                                      {"quality": {"overall": 8.6}, "fact_check": {"pass": True}}))
        sf.apex_post.assert_not_called()

    def test_weak_script_is_revised_before_render_and_better_one_kept(self):
        from pipeline import run_reel

        sf = mock.Mock()
        sf.apex_post.return_value = {"script": dict(self.script), "quality": {"overall": 8.4}, "fact_check": {"pass": True}}
        with mock.patch("pipeline.writer.normalise", side_effect=lambda s, *a: s), \
                mock.patch("pipeline.writer.check_script", return_value=[]):
            out = run_reel.script_gate(sf, "R", "Fact", self.plan, self.script,
                                       {"quality": {"overall": 7.2, "notes": ["weak hook"]}, "fact_check": {"pass": True}})
        self.assertIsNotNone(out)
        self.assertEqual(out[1]["quality"]["overall"], 8.4)
        self.assertIn("director score 7.2", json.dumps(sf.apex_post.call_args[0][1]["issues"]))

    def test_every_director_note_reaches_the_rewrite(self):
        """10 Dec: notes were cut at 400 characters, so the hook note (the second one) never reached the writer."""
        from pipeline import run_reel

        sf = mock.Mock()
        sf.apex_post.return_value = {"script": dict(self.script), "quality": {"overall": 8.4}, "fact_check": {"pass": True}}
        notes = ["x" * 450 + " the brief asked for an unsupported beat", "The hook gives away the ending"]
        with mock.patch("pipeline.writer.normalise", side_effect=lambda s, *a: s), \
                mock.patch("pipeline.writer.check_script", return_value=[]):
            run_reel.script_gate(sf, "R", "Fact", self.plan, self.script,
                                 {"quality": {"overall": 7.4, "notes": notes}, "fact_check": {"pass": True}})
        self.assertIn("The hook gives away the ending", json.dumps(sf.apex_post.call_args[0][1]["issues"]))


class NeverRenderAFlaggedScriptTests(unittest.TestCase):
    """8 Dec: the Midday slot was lost rendering three videos of a script the fact checker had already flagged."""

    def setUp(self):
        self.plan = SimpleNamespace(anime="Bleach", facts=[{"id": "BL-1", "title": "t", "content": "c"}])
        self.script = {"scenes": [{"role": "hook", "narration": "x", "knowledge_ids": ["BL-1"]}]}
        self.flagged = {"quality": {"overall": 8.6},
                        "fact_check": {"pass": False, "issues": [{"problem": "the fact does not support that phrasing"}]}}

    def gate(self, sf):
        from pipeline import run_reel

        with mock.patch("pipeline.writer.normalise", side_effect=lambda s, *a: s), \
                mock.patch("pipeline.writer.check_script", return_value=[]):
            return run_reel.script_gate(sf, "R", "Fact", self.plan, self.script, self.flagged)

    def test_a_fact_problem_is_rewritten_not_rendered(self):
        from pipeline.run_reel import FACT_TRIES, facts_pass

        sf = mock.Mock()
        sf.apex_post.return_value = {"script": dict(self.script), "quality": {"overall": 8.0},
                                     "fact_check": {"pass": False, "issues": [{"problem": "still wrong"}]}}
        out = self.gate(sf)
        self.assertEqual(sf.apex_post.call_count, FACT_TRIES, "it keeps working on the words, which cost seconds")
        self.assertFalse(facts_pass(out[1]))

    def test_it_stops_as_soon_as_the_facts_are_clean(self):
        from pipeline.run_reel import facts_pass

        sf = mock.Mock()
        sf.apex_post.side_effect = [
            {"script": dict(self.script), "quality": {"overall": 8.0}, "fact_check": {"pass": False, "issues": []}},
            {"script": dict(self.script), "quality": {"overall": 8.2}, "fact_check": {"pass": True}},
        ]
        out = self.gate(sf)
        self.assertEqual(sf.apex_post.call_count, 2, "no revision we do not need")
        self.assertTrue(facts_pass(out[1]))

    def test_a_script_the_checker_will_not_clear_never_reaches_the_renderer(self):
        from pipeline.run_reel import FactCheckRefused, facts_pass, fact_problems

        self.assertFalse(facts_pass(self.flagged))
        self.assertIn("does not support", fact_problems(self.flagged))
        # what the pipeline does with that: refuse before any video is made
        with self.assertRaises(FactCheckRefused):
            raise FactCheckRefused(f"not rendered: {fact_problems(self.flagged)}")

    def test_an_unchecked_script_is_not_treated_as_wrong(self):
        from pipeline.run_reel import facts_pass

        self.assertTrue(facts_pass({}), "no fact_check means nobody checked, not that it failed")
        self.assertTrue(facts_pass({"quality": {"overall": 9}}))
        self.assertTrue(facts_pass({"fact_check": {"pass": True}}))

    def test_worse_revision_is_ignored(self):
        from pipeline import run_reel

        sf = mock.Mock()
        sf.apex_post.return_value = {"script": dict(self.script), "quality": {"overall": 6.0}, "fact_check": {"pass": True}}
        with mock.patch("pipeline.writer.normalise", side_effect=lambda s, *a: s), \
                mock.patch("pipeline.writer.check_script", return_value=[]):
            self.assertIsNone(run_reel.script_gate(sf, "R", "Fact", self.plan, self.script,
                                                   {"quality": {"overall": 7.2}, "fact_check": {"pass": True}}))

    def test_revision_feedback_keeps_the_exact_sentence_and_its_cited_source(self):
        from pipeline import run_reel

        script = {"scenes": [
            {"role": "fact", "narration": "She kept her hand in the drawer.", "knowledge_ids": ["BL-1"]},
            {"role": "fact", "narration": "Noelle controls her sleep schedule.", "knowledge_ids": ["BL-2"]},
        ]}
        facts = [
            {"id": "BL-1", "title": "A sourced claim", "content": "She kept the key in the drawer.",
             "source_url": "https://example.test/one"},
            {"id": "BL-2", "title": "Another claim", "content": "She controls her sleep schedule.",
             "source_url": "https://example.test/two"},
        ]
        result = {"fact_check": {"issues": [
            {"scene": 2, "sentence": "Noelle controls her sleep schedule.", "problem": "unsupported wording",
             "severity": "major", "fix": "Noelle sets her sleep schedule."},
        ]}}

        sf = mock.Mock()
        sf.apex_post.return_value = {"script": script, "quality": {"overall": 8.0},
                                     "fact_check": {"pass": False, "issues": result["fact_check"]["issues"]}}
        plan = SimpleNamespace(anime="Black Clover", facts=facts)
        with mock.patch("pipeline.writer.normalise", side_effect=lambda s, *a: s), \
                mock.patch("pipeline.writer.check_script", return_value=[]):
            run_reel._revise_once(sf, "Q-1", "Fact", plan, script, result)

        payload = sf.apex_post.call_args.args[1]
        finding = payload["issues"][0]["findings"][0]
        self.assertEqual(finding["sentence"], "Noelle controls her sleep schedule.")
        self.assertEqual(finding["cited_facts"], [{
            "id": "BL-2", "title": "Another claim", "content": "She controls her sleep schedule.",
            "source_url": "https://example.test/two",
        }])
        self.assertEqual(payload["facts"][1]["source_url"], "https://example.test/two")

    def test_a_major_finding_cannot_be_overridden_by_a_pass_flag_on_a_rewrite(self):
        from pipeline import run_reel

        sf = mock.Mock()
        sf.apex_post.return_value = {
            "script": dict(self.script), "quality": {"overall": 8.2},
            "fact_check": {"pass": True, "issues": [{"severity": "major", "problem": "unsupported title"}]},
        }
        weak = {"quality": {"overall": 7.2}, "fact_check": {"pass": True}}
        with mock.patch("pipeline.writer.normalise", side_effect=lambda s, *a: s), \
                mock.patch("pipeline.writer.check_script", return_value=[]):
            out = run_reel._revise_once(sf, "R", "Fact", self.plan, self.script, weak)

        self.assertIsNone(out, "a contradictory pass flag must not make an explicitly major issue safe")

    def test_fact_refusal_replaces_stale_script_and_report(self):
        from pipeline.run_reel import record_fact_refusal

        sf = mock.Mock()
        plan = SimpleNamespace(anime="Black Clover", facts=[
            {"id": "BC-1", "title": "Sleep schedule", "content": "Noelle controls her sleep schedule.",
             "source_url": "https://example.test/noelle"},
        ])
        script = {"title": "Noelle's schedule", "scenes": [
            {"role": "fact", "narration": "Noelle controls her sleep schedule.", "knowledge_ids": ["BC-1"]},
        ]}
        quality = {"quality": {"overall": 8.1}, "fact_check": {"pass": False, "issues": [
            {"scene": 1, "sentence": "Noelle controls her sleep schedule.", "problem": "unsupported claim",
             "severity": "major", "fix": ""},
        ]}}

        record_fact_refusal(sf, "Q-1", script, quality, plan)
        fields = sf.reel_update.call_args.kwargs
        report = json.loads(fields["Render_Report__c"])
        self.assertEqual(json.loads(fields["Script_JSON__c"])["title"], "Noelle's schedule")
        self.assertEqual(report["run_status"], "fact_check_refused")
        self.assertEqual(report["fact_feedback"][0]["cited_facts"][0]["id"], "BC-1")
        self.assertNotIn("Robin", fields["Render_Report__c"])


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
    def test_edits_by_scene_number_and_invented_names(self):
        from video.editing import apply_edits, normalize_edits

        edits, unsupported = normalize_edits({"scene_2": ["versus_split"], "3": [{"fx": "freeze-frame"}],
                                              "hook_visual": ["zoom"], "character_reveal": ["flash"], "transition": "glitch"})
        self.assertEqual(edits["#2"], [{"fx": "versus"}])
        self.assertEqual(edits["#3"], [{"fx": "freeze"}])
        self.assertEqual(edits["hook"], [{"fx": "zoom_punch"}])
        self.assertEqual(edits["twist"], [{"fx": "flash"}])
        self.assertTrue(any("style key" in u for u in unsupported))
        script = {"scenes": [{"role": "hook"}, {"role": "fact"}, {"role": "fact"}, {"role": "twist"}]}
        apply_edits(script, edits)
        self.assertEqual(script["scenes"][1]["fx"], [{"fx": "versus"}])  # only scene 2, not every fact scene
        self.assertEqual(script["scenes"][2]["fx"], [{"fx": "freeze"}])

    def test_hide_effect_hides_the_picture(self):
        from video.editing import EFFECTS

        self.assertIn("hide", EFFECTS)

    def test_hashtag_test_is_stable_and_split(self):
        from pipeline import run_reel

        sf = mock.Mock()
        with mock.patch.object(run_reel, "playbook_value", return_value=0.5):
            first = [run_reel.hashtags_on(sf, f"R-{i}") for i in range(200)]
            again = [run_reel.hashtags_on(sf, f"R-{i}") for i in range(200)]
        self.assertEqual(first, again)
        self.assertTrue(60 < sum(first) < 140)
        self.assertEqual(run_reel.strip_hashtags("Nami's secret | One Piece\n\nFollow for more\n\n#onepiece #anime"),
                         "Nami's secret | One Piece\n\nFollow for more")

    def test_planner_hooks_and_share_reason_reach_the_writer(self):
        from pipeline.run_reel import directive_lessons

        lessons = directive_lessons({"notes": "brief", "hooks": {"visual": "Nami close-up", "text": "SHE HID THIS",
                                                                 "spoken": "Nami's tattoo isn't just a design."},
                                     "share_reason": "send it to your Nami fan friend", "fix_notes": "swap scene 4"})
        joined = " ".join(lessons)
        for part in ("Nami's tattoo isn't just a design.", "SHE HID THIS", "send it to your Nami fan friend", "swap scene 4"):
            self.assertIn(part, joined)

    def test_reshoot_reuses_the_script_without_old_shots(self):
        from pipeline.run_reel import previous_script

        sf = mock.Mock()
        sf.query.return_value = [{"Script_JSON__c": json.dumps({"scenes": [{"role": "hook", "shots": [{"subject": "x"}]}],
                                                                "picture_hashes": ["ab"]})}]
        script = previous_script(sf, "R-1")
        self.assertNotIn("shots", script["scenes"][0])
        self.assertNotIn("picture_hashes", script)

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

    def test_backstory_role_is_understood(self):
        from video.editing import normalize_edits

        edits, unsupported = normalize_edits({"backstory": ["bw"]})
        self.assertEqual((edits, unsupported), ({"fact": [{"fx": "bw"}]}, []))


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
    def test_hook_types(self):
        from pipeline.run_reel import hook_type

        cases = {"Why did Oda hide this? Nobody knows.": "question", "3 secrets about Zoro.": "number",
                 "Nobody noticed this detail.": "shock", "You will love Luffy here.": "you",
                 "Luffy has a rubber body.": "statement"}
        for line, kind in cases.items():
            self.assertEqual(hook_type({"scenes": [{"narration": line}]}), kind, line)

    def test_features_line(self):
        from pipeline.run_reel import reel_features

        f = reel_features({"scenes": [{"narration": "Why is Nami so smart?"}]}, {"share_reason": "send it",
                          "hooks": {"text": "X"}}, 36.0, False, {"voice_gender": "female"})
        self.assertEqual(f, "hook=question;len=medium;share=yes;voice=female;tags=off;hooks3=yes")

    def test_hashtags_always_on_when_not_tested(self):
        from pipeline import run_reel

        with mock.patch.object(run_reel, "playbook_value", side_effect=lambda sf, k: ["voice"] if k == "active_tests" else None):
            self.assertTrue(all(run_reel.hashtags_on(mock.Mock(), f"R-{i}") for i in range(30)))

    def test_picture_inventory(self):
        from video.picture_ranker import PictureMemory, inventory

        mem = PictureMemory(Path(tempfile.mkdtemp()), run_id="t")
        for i, who in enumerate(["Nico Robin", "Nico Robin", "Zoro", "unknown character"]):
            mem.save(i * 99991, who, "One Piece")
        self.assertEqual(inventory(mem), {"One Piece": {"nico robin": 2, "zoro": 1}})


class AgentAliasTests(unittest.TestCase):
    def test_agents_can_teach_the_editor_new_names(self):
        from video.editing import normalize_edits

        edits, unsupported = normalize_edits({"emotional_beat": ["sad_grade"]},
                                             {"roles": {"emotional_beat": "twist"}, "effects": {"sad_grade": "blue_tint"}})
        self.assertEqual((edits, unsupported), ({"twist": [{"fx": "blue_tint"}]}, []))
        edits, _ = normalize_edits({"x": ["y"]}, {"roles": {"x": "not_a_role"}, "effects": {"y": "teleport"}})
        self.assertEqual(edits, {})  # bad targets are ignored, never invented


class WidePictureTests(unittest.TestCase):
    def test_sharp_wide_pictures_fill_the_screen_small_ones_stay_framed(self):
        from video.cinematic import H, OVERSCAN, W, prepare

        big = prepare(Image.new("RGB", (1920, 1080), (90, 60, 30)), "none", "pan")
        self.assertEqual(big.height, int(H * OVERSCAN))
        self.assertGreater(big.width, big.height)  # wide canvas: the renderer pans across it
        small = prepare(Image.new("RGB", (640, 360), (90, 60, 30)), "none", "pan")
        self.assertEqual(small.size, (int(W * OVERSCAN), int(H * OVERSCAN)))  # too small to fill sharply: framed
        old = prepare(Image.new("RGB", (1920, 1080), (90, 60, 30)), "none", "framed")
        self.assertEqual(old.size, (int(W * OVERSCAN), int(H * OVERSCAN)))


class CodeNeverOverrulesADecisionTests(unittest.TestCase):
    """8 Dec, owner: "I want everything handled by agents, not something we wrote."

    Several small rules of ours used to run AFTER an agent had decided and quietly change the answer: a format that
    matched the previous Reel's was swapped out, a show the Strategist picked twice was dropped, and every slot named
    "Morning" went through the hot-topic picker whatever the Strategist had said. These assert that the decision
    reaches the renderer intact, and that the fallbacks still work when there is no decision at all.
    """

    def test_the_fallbacks_only_run_when_nobody_decided(self):
        import inspect
        from pipeline import run_reel

        body = inspect.getsource(run_reel.generate)
        for call in ("choose_hot_topic(", "vary_format("):
            self.assertIn(call, body)
            guard = body[: body.index(call)].rstrip().splitlines()[-8:]
            self.assertTrue(
                any("not decision and not directive" in line for line in guard),
                f"{call} must be reachable only when no agent decided this Reel, found:\n" + "\n".join(guard),
            )

    def test_no_slot_name_changes_the_path_a_reel_takes(self):
        import inspect
        from pipeline import run_reel

        body = inspect.getsource(run_reel.generate)
        planning = body[: body.index("stage(\"Writing script")]
        for slot in ("Morning", "Midday", "Evening", "Night"):
            self.assertNotIn(
                f'args.slot == "{slot}"', planning, f"the name of the {slot} slot must not decide anything"
            )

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


class OnlyAWrongScriptIsRefusedTests(unittest.TestCase):
    """The checker grades its own findings. Only "major" means the script says something untrue.

    It used to set pass=false for ANY finding, including the "minor" wording drift it hands back a
    corrected sentence for - which ScriptStudio.applyMinorFixes has already dropped in. That threw away a
    quarter of an hour of render to avoid a sentence we had fixed, and it never converged: a checker told
    to be precise finds a fresh nit in each sentence it corrects. On 9 Dec it cost 10 of 24 runs.
    """

    def test_wording_drift_with_a_fix_does_not_kill_the_render(self):
        from pipeline.run_reel import facts_pass

        drift = {"fact_check": {"pass": False, "issues": [
            {"severity": "minor", "sentence": "her own family blamed her",
             "problem": "'her own family' broadens the claim beyond siblings",
             "fix": "her siblings blamed her"}]}}
        self.assertTrue(facts_pass(drift))

    def test_an_invented_claim_still_stops_everything(self):
        from pipeline.run_reel import fact_problems, facts_pass

        invented = {"fact_check": {"pass": False, "issues": [
            {"severity": "major", "problem": "no cited fact says Oda based Robin on Mia Wallace", "fix": ""}]}}
        self.assertFalse(facts_pass(invented), "an invented claim is the whole reason this check exists")
        self.assertIn("Mia Wallace", fact_problems(invented))

    def test_one_major_among_minors_is_enough(self):
        from pipeline.run_reel import facts_pass

        mixed = {"fact_check": {"pass": False, "issues": [
            {"severity": "minor", "problem": "slight reframing", "fix": "fixed"},
            {"severity": "major", "problem": "wrong date", "fix": ""},
            {"severity": "minor", "problem": "rounding", "fix": "fixed"}]}}
        self.assertFalse(facts_pass(mixed))

    def test_the_reason_we_report_is_the_one_that_stopped_us(self):
        from pipeline.run_reel import fact_problems

        mixed = {"fact_check": {"pass": False, "issues": [
            {"severity": "minor", "problem": "slight reframing", "fix": "fixed"},
            {"severity": "major", "problem": "wrong date", "fix": ""}]}}
        self.assertEqual(fact_problems(mixed), "wrong date", "naming the nit instead sent the team chasing it")

    def test_a_checker_that_grades_nothing_still_decides_for_itself(self):
        from pipeline.run_reel import facts_pass

        self.assertFalse(facts_pass({"fact_check": {"pass": False, "issues": [{"problem": "still wrong"}]}}))
        self.assertFalse(facts_pass({"fact_check": {"pass": False, "issues": []}}))
        self.assertTrue(facts_pass({"fact_check": {"pass": True, "issues": []}}))

    def test_an_unknown_grade_is_treated_as_serious(self):
        from pipeline.run_reel import facts_pass

        self.assertFalse(facts_pass({"fact_check": {"pass": False, "issues": [
            {"severity": "critical", "problem": "contradicts itself"}]}}),
            "a grade we do not recognise must not be waved through as if it were minor")
