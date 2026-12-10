"""The local CPU drawing fallback, with the model mocked (no torch needed)."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from video.imagegen import FRAME_RULES, PORTRAIT, BudgetExhausted, ImageGenError, QuotaExceeded, build_prompt
from video.localdraw import (DRAW_SIZE, MODEL_NAME, FallbackImageGenerator, LocalImageGenerator, image_generator,
                             local_prompt)


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def fake_loader(clock, load_s=20.0, frame_s=30.0, calls=None):
    def load(model_dir):
        clock.now += load_s

        def draw(prompt, seed):
            if calls is not None:
                calls.append((prompt, seed))
            clock.now += frame_s
            return Image.new("RGB", DRAW_SIZE, (seed % 255, 80, 120))
        return draw
    return load


class FakeCloudflare:
    model = "@cf/black-forest-labs/flux-2-klein-4b"

    def __init__(self, error=None, cache=None):
        self.error = error
        self.calls = 0
        self.spent = 0
        self.neurons_left = 500
        self.cache = cache

    def generate(self, prompt, cache_dir, size=PORTRAIT, seed=7, character=False, prefer=""):
        self.calls += 1
        if self.error:
            raise self.error
        self.spent += 103
        path = Path(cache_dir) / f"cf_{seed}.jpg"
        Image.new("RGB", size).save(path)
        return path, self.model


class LocalImageGeneratorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cache = Path(self.tmp.name)
        self.clock = Clock()

    def tearDown(self):
        self.tmp.cleanup()

    def test_it_draws_a_full_size_frame_with_the_same_interface_as_cloudflare(self):
        calls = []
        gen = LocalImageGenerator(loader=fake_loader(self.clock, calls=calls), clock=self.clock)
        path, model = gen.generate(build_prompt("a stormy sea at night", "One Piece"), self.cache, seed=11)
        self.assertEqual(model, MODEL_NAME)
        with Image.open(path) as im:
            self.assertEqual(im.size, PORTRAIT)
        self.assertEqual(calls[0][1], 11)
        self.assertEqual(gen.spent, 0)

    def test_the_time_budget_stops_drawing_and_counts_the_model_load(self):
        # 20 s load + 30 s a frame against 100 s: two frames fit (80 s), a third would end at 110 s.
        gen = LocalImageGenerator(budget_seconds=100, loader=fake_loader(self.clock), clock=self.clock)
        gen.generate("a", self.cache, seed=1)
        gen.generate("b", self.cache, seed=2)
        with self.assertRaises(BudgetExhausted):
            gen.generate("c", self.cache, seed=3)
        self.assertEqual(gen.frames, 2)

    def test_a_cached_frame_costs_no_time(self):
        gen = LocalImageGenerator(budget_seconds=60, loader=fake_loader(self.clock), clock=self.clock)
        first, _ = gen.generate("a", self.cache, seed=1)
        used = gen.used_seconds
        again, _ = gen.generate("a", self.cache, seed=1)
        self.assertEqual(first, again)
        self.assertEqual(gen.used_seconds, used)

    def test_a_model_that_will_not_load_is_an_image_error_not_a_crash(self):
        def broken(model_dir):
            raise OSError("disk full")
        gen = LocalImageGenerator(loader=broken, clock=self.clock)
        with self.assertRaises(ImageGenError):
            gen.generate("a", self.cache)
        with self.assertRaises(ImageGenError):  # and it does not try again for every frame
            gen.generate("b", self.cache)

    def test_frame_rules_leave_the_prompt_because_clip_cannot_negate(self):
        prompt = local_prompt(build_prompt("a ruined chapel", "Black Clover"))
        self.assertNotIn(FRAME_RULES, prompt)
        self.assertNotIn("no text", prompt)
        self.assertTrue(prompt.startswith("a ruined chapel"))

    def test_it_is_off_unless_the_workflow_turns_it_on(self):
        with mock.patch.dict(os.environ, {"LOCAL_DRAW": ""}):
            self.assertIsNone(LocalImageGenerator.from_env())


FAKE_WORKER = r"""
import json, sys
from PIL import Image
print(json.dumps({"ready": True, "load_seconds": 0.1, "cpus": 4}), flush=True)
for line in sys.stdin:
    job = json.loads(line)
    if "explode" in job["prompt"]:
        print(json.dumps({"ok": False, "error": "RuntimeError: boom"}), flush=True)
        continue
    Image.new("RGB", (job["width"], job["height"]), (10, 20, 30)).save(job["out"])
    print(json.dumps({"ok": True, "out": job["out"], "seconds": 0.01}), flush=True)
"""


class WorkerProtocolTests(unittest.TestCase):
    """The real subprocess plumbing, with a stand-in worker instead of the model."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.worker = self.dir / "fake_worker.py"
        self.worker.write_text(FAKE_WORKER)

    def tearDown(self):
        self.tmp.cleanup()

    def test_frames_come_back_through_the_worker_and_errors_are_image_errors(self):
        import sys

        with mock.patch("video.localdraw.WORKER", self.worker):
            gen = LocalImageGenerator(self.dir, python=Path(sys.executable))
            path, model = gen.generate("a calm lake at dawn", self.dir / "cache", seed=3)
            with Image.open(path) as im:
                self.assertEqual(im.size, PORTRAIT)
            with self.assertRaises(ImageGenError):
                gen.generate("explode", self.dir / "cache", seed=4)
            gen.generate("a lighthouse", self.dir / "cache", seed=5)  # the worker keeps serving after an error
        self.assertEqual(gen.frames, 2)

    def test_from_env_needs_the_venv_and_the_prepared_model(self):
        import sys

        env = {"LOCAL_DRAW": "1", "LOCAL_DRAW_PYTHON": str(self.dir / "missing"), "LOCAL_DRAW_DIR": str(self.dir)}
        with mock.patch.dict(os.environ, env):
            self.assertIsNone(LocalImageGenerator.from_env())
        env["LOCAL_DRAW_PYTHON"] = sys.executable
        with mock.patch.dict(os.environ, env):
            self.assertIsNone(LocalImageGenerator.from_env())  # model not prepared
            (self.dir / "meinamix-lcm-ov").mkdir()
            (self.dir / "meinamix-lcm-ov" / "model_index.json").write_text("{}")
            gen = LocalImageGenerator.from_env()
        self.assertIsNotNone(gen)
        self.assertEqual(gen.budget_seconds, 600)


class FallbackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cache = Path(self.tmp.name)
        self.clock = Clock()
        self.local = LocalImageGenerator(budget_seconds=1000, loader=fake_loader(self.clock), clock=self.clock)

    def tearDown(self):
        self.tmp.cleanup()

    def test_cloudflare_draws_while_it_can(self):
        cf = FakeCloudflare()
        gen = FallbackImageGenerator(cf, self.local)
        _, model = gen.generate("a", self.cache, seed=1)
        self.assertEqual(model, cf.model)
        self.assertEqual(self.local.frames, 0)
        self.assertEqual(gen.spent, 103)

    def test_spent_neurons_move_to_the_runner_and_cloudflare_is_not_asked_again(self):
        for error in (QuotaExceeded("daily"), BudgetExhausted("ledger")):
            cf = FakeCloudflare(error)
            local = LocalImageGenerator(budget_seconds=1000, loader=fake_loader(Clock()), clock=Clock())
            gen = FallbackImageGenerator(cf, local)
            _, m1 = gen.generate("a", self.cache, seed=1)
            _, m2 = gen.generate("b", self.cache, seed=2)
            self.assertEqual((m1, m2), (MODEL_NAME, MODEL_NAME))
            self.assertEqual(cf.calls, 1)

    def test_an_outage_draws_locally_and_two_in_a_row_stop_asking(self):
        cf = FakeCloudflare(ImageGenError("all models failed: HTTP 503"))
        gen = FallbackImageGenerator(cf, self.local)
        for seed in range(3):
            self.assertEqual(gen.generate(f"p{seed}", self.cache, seed=seed)[1], MODEL_NAME)
        self.assertEqual(cf.calls, 2)

    def test_when_both_are_out_the_pipeline_sees_budget_exhausted_and_fetches(self):
        local = LocalImageGenerator(budget_seconds=10, loader=fake_loader(self.clock), clock=self.clock)
        gen = FallbackImageGenerator(FakeCloudflare(QuotaExceeded("daily")), local)
        gen.generate("a", self.cache, seed=1)  # load + one frame overshoot once, then the budget holds
        with self.assertRaises(BudgetExhausted):
            gen.generate("b", self.cache, seed=2)

    def test_no_cloudflare_credentials_still_draws_locally(self):
        gen = FallbackImageGenerator(None, self.local)
        self.assertEqual(gen.generate("a", self.cache)[1], MODEL_NAME)
        self.assertEqual(gen.spent, 0)

    def test_without_local_draw_the_reel_gets_plain_cloudflare_as_before(self):
        env = {"LOCAL_DRAW": "", "CF_ACCOUNT_ID": "acct", "CF_API_TOKEN": "tok"}
        with mock.patch.dict(os.environ, env):
            from video.imagegen import CloudflareImageGenerator
            self.assertIsInstance(image_generator(), CloudflareImageGenerator)


class DrawerUsesTheFallbackTests(unittest.TestCase):
    def test_a_reel_keeps_drawing_after_cloudflare_runs_out(self):
        from video.render import Drawer

        clock = Clock()
        local = LocalImageGenerator(budget_seconds=1000, loader=fake_loader(clock), clock=clock)
        gen = FallbackImageGenerator(FakeCloudflare(QuotaExceeded("daily")), local)
        script = {"anime": "One Piece", "scenes": [
            {"headline": "h", "shots": [{"prompt": "a stormy sea"}, {"prompt": "a lighthouse"}]},
            {"headline": "h", "shots": [{"prompt": "a ruined chapel"}]}]}
        with tempfile.TemporaryDirectory() as tmp:
            d = Drawer(script, Path(tmp), gen, 10)
            pool = [[x for x in (d(i, sh["prompt"], sh) for sh in sc["shots"]) if x]
                    for i, sc in enumerate(script["scenes"])]
        self.assertEqual(sum(len(p) for p in pool), 3)
        self.assertEqual(local.frames, 3)


if __name__ == "__main__":
    unittest.main()
