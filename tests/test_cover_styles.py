import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from pipeline.run_reel import cover_style_for, reel_features
from video.cover import COVER_STYLES, design, grid_view, normalise_style


class FakeSF:
    """Enough of the client for the playbook read (not NullSalesforce, which swallows everything)."""

    def __init__(self, experiments=None):
        self.experiments = experiments

    def query(self, soql):
        if "Agent_Playbook__c" in soql and "experiments" in soql:
            import json

            return [{"Value__c": json.dumps(self.experiments)}] if self.experiments is not None else []
        return []


class CoverStyleChoiceTest(unittest.TestCase):
    def test_our_usual_look_until_a_test_is_declared(self):
        self.assertEqual(cover_style_for(FakeSF(), "R-1", {}), "bottom")

    def test_the_planners_own_choice_wins(self):
        sf = FakeSF([{"name": "cover", "hypothesis": "h", "decide_after_n": 6}])
        self.assertEqual(cover_style_for(sf, "R-1", {"cover_style": "BLOCK"}), "block")

    def test_a_layout_we_cannot_build_falls_back(self):
        self.assertEqual(cover_style_for(FakeSF(), "R-1", {"cover_style": "neon"}), "bottom")

    def test_a_declared_test_fills_its_arms_evenly(self):
        sf = FakeSF([{"name": "cover", "hypothesis": "block gets the tap", "decide_after_n": 6,
                      "arms": ["bottom", "block"]}])
        picks = [cover_style_for(sf, f"R-2026120{i}-AM", {}) for i in range(40)]
        self.assertEqual(set(picks), {"bottom", "block"})
        self.assertTrue(12 <= picks.count("block") <= 28, picks.count("block"))

    def test_the_same_reel_always_gets_the_same_arm(self):
        sf = FakeSF([{"name": "cover", "hypothesis": "h", "decide_after_n": 6}])
        self.assertEqual(cover_style_for(sf, "R-7", {}), cover_style_for(sf, "R-7", {}))

    def test_an_experiment_about_something_else_leaves_covers_alone(self):
        sf = FakeSF([{"name": "hook", "hypothesis": "h", "decide_after_n": 6}])
        self.assertEqual(cover_style_for(sf, "R-1", {}), "bottom")

    def test_arms_we_cannot_build_are_normalised_not_trusted(self):
        sf = FakeSF([{"name": "cover", "hypothesis": "h", "decide_after_n": 6, "arms": ["neon", "top"]}])
        self.assertTrue(set(cover_style_for(sf, f"R-{i}", {}) for i in range(20)) <= set(COVER_STYLES))


class CoverFeatureTagTest(unittest.TestCase):
    def test_the_cover_and_the_title_shape_reach_the_scoreboard(self):
        tags = reel_features({"scenes": [{"narration": "Nobody noticed this."}]},
                             {"youtube": {"title": "Why did Zoro hide it?"}}, 38, True, {}, "block")
        self.assertIn("cover=block", tags)
        self.assertIn("yttitle=question", tags)

    def test_nothing_is_tagged_when_there_is_nothing_to_compare(self):
        tags = reel_features({"scenes": [{"narration": "Zoro lost his eye."}]}, {}, 38, True, {}, "")
        self.assertNotIn("cover=", tags)
        self.assertNotIn("yttitle=", tags)


class CoverLayoutTest(unittest.TestCase):
    """The layouts must differ, and none may clip our own title out of the 3:4 grid band."""

    def test_every_layout_renders_and_differs(self):
        with TemporaryDirectory() as tmp:
            pic = Path(tmp) / "a.jpg"
            Image.new("RGB", (1000, 1400), (40, 90, 160)).save(pic)
            script = {"anime": "One Piece", "scenes": [{"headline": "LUFFY'S HIDDEN POWER"}]}
            views = {}
            for style in COVER_STYLES:
                img = design(str(pic), "LUFFY'S HIDDEN POWER", script, "@handle", style)
                self.assertEqual(img.size, (1080, 1920))
                views[style] = grid_view(img).tobytes()
            self.assertEqual(len(set(views.values())), len(COVER_STYLES))

    def test_unknown_styles_never_reach_the_renderer(self):
        self.assertEqual(normalise_style(None), "bottom")
        self.assertEqual(normalise_style(" Top "), "top")
        self.assertEqual(normalise_style("neon"), "bottom")


if __name__ == "__main__":
    unittest.main()
