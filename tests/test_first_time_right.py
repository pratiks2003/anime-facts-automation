"""Phase 1 "judge before you render, render once": reject list, script gate, hard-only holds."""

import json
import tempfile
import unittest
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
        short["validation"]["summary"]["duration"] = 17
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

    def test_worse_revision_is_ignored(self):
        from pipeline import run_reel

        sf = mock.Mock()
        sf.apex_post.return_value = {"script": dict(self.script), "quality": {"overall": 6.0}, "fact_check": {"pass": True}}
        with mock.patch("pipeline.writer.normalise", side_effect=lambda s, *a: s), \
                mock.patch("pipeline.writer.check_script", return_value=[]):
            self.assertIsNone(run_reel.script_gate(sf, "R", "Fact", self.plan, self.script,
                                                   {"quality": {"overall": 7.2}, "fact_check": {"pass": True}}))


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
