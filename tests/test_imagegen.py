import base64
import io
import json
import tempfile
import unittest
import urllib.error
from io import BytesIO
from pathlib import Path

from PIL import Image

from video.imagegen import DEFAULT_MODEL, SCHNELL_STEPS, CloudflareImageGenerator, ImageGenError, QuotaExceeded, build_prompt


def png_b64():
    buf = BytesIO()
    Image.new("RGB", (768, 1344), (200, 50, 50)).save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


class Resp(io.BytesIO):
    headers = {"Content-Type": "application/json"}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def http_error(code, body):
    return urllib.error.HTTPError("https://x", code, "err", {}, io.BytesIO(body.encode()))


class FakeCF:
    def __init__(self, outcomes):
        self.outcomes, self.requests = list(outcomes), []

    def __call__(self, request, timeout):
        self.requests.append(request)
        out = self.outcomes.pop(0)
        if isinstance(out, Exception):
            raise out
        return Resp(json.dumps(out).encode())


def gen(fake, model=DEFAULT_MODEL):
    return CloudflareImageGenerator("acct", "SECRET", model, opener=fake, sleep=lambda s: None)


class ImageGenTests(unittest.TestCase):
    def test_multipart_request_and_cache(self):
        fake = FakeCF([{"result": {"image": png_b64()}, "success": True}])
        with tempfile.TemporaryDirectory() as tmp:
            path, model = gen(fake).generate("a pirate", Path(tmp))
            self.assertTrue(path.exists())
            self.assertEqual(model, DEFAULT_MODEL)
            again, _ = gen(FakeCF([])).generate("a pirate", Path(tmp))  # served from cache, no request
            self.assertEqual(again, path)
        req = fake.requests[0]
        self.assertTrue(req.full_url.endswith("/accounts/acct/ai/run/" + DEFAULT_MODEL))
        self.assertEqual(req.get_header("Authorization"), "Bearer SECRET")
        self.assertTrue(req.get_header("Content-type").startswith("multipart/form-data; boundary="))
        body = req.data.decode()
        self.assertIn('name="width"\r\n\r\n768', body)
        self.assertIn('name="height"\r\n\r\n1344', body)

    def test_schnell_uses_json(self):
        fake = FakeCF([{"result": {"image": png_b64()}, "success": True}])
        with tempfile.TemporaryDirectory() as tmp:
            gen(fake, "@cf/black-forest-labs/flux-1-schnell").generate("x", Path(tmp))
        self.assertEqual(json.loads(fake.requests[0].data)["steps"], SCHNELL_STEPS)

    def test_falls_back_to_next_model(self):
        fake = FakeCF([http_error(400, '{"errors":[{"message":"bad input"}]}'),
                       {"result": {"image": png_b64()}, "success": True}])
        with tempfile.TemporaryDirectory() as tmp:
            _, model = gen(fake).generate("x", Path(tmp))
        self.assertEqual(model, "@cf/black-forest-labs/flux-1-schnell")

    def test_character_scenes_use_schnell_first(self):
        fake = FakeCF([{"result": {"image": png_b64()}, "success": True}])
        with tempfile.TemporaryDirectory() as tmp:
            _, model = gen(fake).generate("x", Path(tmp), character=True)
        self.assertEqual(model, "@cf/black-forest-labs/flux-1-schnell")

    def test_flagged_scene_falls_back(self):
        flagged = http_error(400, '{"errors":[{"message":"AiError: Your output has been flagged","code":3030}]}')
        fake = FakeCF([flagged, flagged, {"result": {"image": png_b64()}, "success": True}])
        with tempfile.TemporaryDirectory() as tmp:
            _, model = gen(fake).generate("x", Path(tmp))
        self.assertEqual(model, "@cf/black-forest-labs/flux-2-klein-9b", "the costly model is still there as a last resort")

    def test_quota_exceeded_stops_without_fallback(self):
        fake = FakeCF([http_error(429, '{"errors":[{"message":"you have used up your daily free allocation of 10,000 neurons"}]}')])
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(QuotaExceeded):
            gen(fake).generate("x", Path(tmp))
        self.assertEqual(len(fake.requests), 1)

    def test_all_models_fail(self):
        fake = FakeCF([http_error(400, "nope")] * 3)
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(ImageGenError):
            gen(fake).generate("x", Path(tmp))

    def test_requires_credentials_and_prompt_style(self):
        with self.assertRaises(ValueError):
            CloudflareImageGenerator("", "")
        prompt = build_prompt("a pirate on a ship.", "One Piece")
        self.assertIn("inspired by the anime One Piece", prompt)
        self.assertIn("no text", prompt)


if __name__ == "__main__":
    unittest.main()


class ImageBudgetTests(unittest.TestCase):
    """8 Dec: the default model was flux-2-klein-9b, ~1,364 Neurons a portrait. One ten-shot Reel would have
    spent 136% of the account's whole free day, so the pipeline fell back to fan-wiki screenshots nearly every
    time - which is what cost us Instagram's recommendations. The default has to be a model we can afford."""

    def test_a_full_reel_of_drawn_art_fits_the_free_day(self):
        from video.imagegen import DEFAULT_MODEL, FREE_NEURONS_PER_DAY, cost

        shots_per_reel, reels_per_day = 10, 6
        day = cost(DEFAULT_MODEL) * shots_per_reel * reels_per_day
        self.assertLess(day, FREE_NEURONS_PER_DAY,
                        f"{DEFAULT_MODEL} costs {cost(DEFAULT_MODEL)}/image: {day} Neurons a day, over the free {FREE_NEURONS_PER_DAY}")

    def test_the_expensive_model_is_never_the_default(self):
        from video.imagegen import DEFAULT_MODEL, FREE_NEURONS_PER_DAY, cost

        self.assertGreater(FREE_NEURONS_PER_DAY / cost(DEFAULT_MODEL), 60,
                           "the default must afford at least 60 images a day")


class ModelIsTheTeamsChoiceTests(unittest.TestCase):
    """8 Dec, owner: "are we not defining which model ot use ?" - we were. The style spec now carries
    image_model, so the Creative Strategist picks it; code only declines what the day's Neurons cannot pay for,
    and says so. That is a budget, not a rule: with Neurons to spare, whatever they ask for is what gets drawn."""

    def test_the_teams_model_is_used_even_when_it_is_the_expensive_one(self):
        from video.imagegen import FREE_NEURONS_PER_DAY

        fake = FakeCF([{"result": {"image": png_b64()}, "success": True}])
        g = CloudflareImageGenerator("acct", "SECRET", DEFAULT_MODEL, opener=fake, sleep=lambda s: None,
                                     neurons_left=FREE_NEURONS_PER_DAY)
        with tempfile.TemporaryDirectory() as tmp:
            _, used = g.generate("a duel", Path(tmp), prefer="@cf/black-forest-labs/flux-2-klein-9b")
        self.assertEqual(used, "@cf/black-forest-labs/flux-2-klein-9b")
        self.assertEqual(g.spent, 1364)

    def test_a_model_the_day_cannot_pay_for_drops_to_one_it_can(self):
        fake = FakeCF([{"result": {"image": png_b64()}, "success": True}])
        g = CloudflareImageGenerator("acct", "SECRET", DEFAULT_MODEL, opener=fake, sleep=lambda s: None,
                                     neurons_left=200)
        with tempfile.TemporaryDirectory() as tmp:
            _, used = g.generate("a duel", Path(tmp), prefer="@cf/black-forest-labs/flux-2-klein-9b")
        self.assertNotIn("klein-9b", used)
        self.assertLessEqual(g.spent, 200)

    def test_spending_the_day_stops_us_before_cloudflare_has_to(self):
        from video.imagegen import BudgetExhausted

        g = CloudflareImageGenerator("acct", "SECRET", DEFAULT_MODEL, opener=FakeCF([]), sleep=lambda s: None,
                                     neurons_left=10)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(BudgetExhausted):
                g.generate("a duel", Path(tmp))

    def test_no_ledger_means_no_budget_rather_than_no_drawing(self):
        fake = FakeCF([{"result": {"image": png_b64()}, "success": True}])
        g = CloudflareImageGenerator("acct", "SECRET", DEFAULT_MODEL, opener=fake, sleep=lambda s: None)
        with tempfile.TemporaryDirectory() as tmp:
            _, used = g.generate("a duel", Path(tmp), prefer="@cf/black-forest-labs/flux-2-klein-9b")
        self.assertEqual(used, "@cf/black-forest-labs/flux-2-klein-9b")

    def test_affordable_models_are_cheapest_first(self):
        from video.imagegen import affordable_models, cost

        models = affordable_models(600)
        self.assertEqual(models, sorted(models, key=cost))
        self.assertTrue(all(cost(m) <= 600 for m in models))
        self.assertEqual(affordable_models(1), [])


class NeuronLedgerTests(unittest.TestCase):
    class FakeSF:
        def __init__(self, used=None, broken=False):
            self.used, self.broken, self.writes = used, broken, []

        def query(self, soql):
            if self.broken:
                raise RuntimeError("no connection")
            return [{"Calls__c": self.used}] if self.used is not None else []

        def upsert(self, sobject, ext_field, ext_value, fields):
            self.writes.append((sobject, ext_value, fields))

    def test_the_day_starts_with_the_whole_free_allowance(self):
        from pipeline import neuron_ledger
        from video.imagegen import FREE_NEURONS_PER_DAY

        self.assertEqual(neuron_ledger.left_today(self.FakeSF()), FREE_NEURONS_PER_DAY)

    def test_what_earlier_reels_spent_comes_off_today(self):
        from pipeline import neuron_ledger
        from video.imagegen import FREE_NEURONS_PER_DAY

        self.assertEqual(neuron_ledger.left_today(self.FakeSF(used=3000)), FREE_NEURONS_PER_DAY - 3000)

    def test_an_unreadable_ledger_means_no_budget_not_no_drawing(self):
        from pipeline import neuron_ledger

        self.assertIsNone(neuron_ledger.left_today(self.FakeSF(broken=True)))

    def test_recording_adds_to_the_running_total(self):
        from pipeline import neuron_ledger

        sf = self.FakeSF(used=500)
        neuron_ledger.record(sf, 103)
        self.assertEqual(sf.writes[0][1], neuron_ledger.key())
        self.assertEqual(sf.writes[0][2]["Calls__c"], 603)

    def test_a_ledger_we_cannot_write_never_fails_the_reel(self):
        from pipeline import neuron_ledger

        class Broken(self.FakeSF):
            def upsert(self, *a, **k):
                raise RuntimeError("write failed")

        neuron_ledger.record(Broken(used=0), 103)  # must not raise

    def test_the_budget_is_published_in_images_the_team_can_count(self):
        from pipeline import neuron_ledger

        sf = self.FakeSF()
        neuron_ledger.publish(sf, 5000)
        value = json.loads(sf.writes[0][2]["Value__c"])
        self.assertEqual(value["neurons_left"], 5000)
        self.assertEqual(value["portraits_left"]["flux-1-schnell"], 5000 // 58)


class VisionCheckDoesNotFailOpenTests(unittest.TestCase):
    """An 11B vision model wraps its JSON in prose often enough that one parse is not a check. On 8 Dec three of
    six shots in a Reel fell through to "basic checks only (vision unavailable: JSONDecodeError)" - half the
    pictures went in unseen, and the final QA then found the wrong character on screen. Ask again instead."""

    def test_prose_around_the_json_is_tolerated(self):
        from video.official_art import _verdict

        self.assertEqual(_verdict('Sure! Here it is: {"anime_art": true, "safe": true}'),
                         {"anime_art": True, "safe": True})

    def test_a_trailing_comma_does_not_wave_a_picture_through(self):
        from video.official_art import _verdict

        self.assertEqual(_verdict('{"anime_art": true, "safe": false,}'), {"anime_art": True, "safe": False})

    def test_single_quotes_are_tolerated(self):
        from video.official_art import _verdict

        self.assertEqual(_verdict("{'anime_art': false}"), {"anime_art": False})

    def test_no_json_at_all_is_still_no_verdict(self):
        from video.official_art import _verdict

        self.assertEqual(_verdict("I cannot help with that."), {})
        self.assertEqual(_verdict(""), {})

    def test_the_token_budget_fits_a_whole_verdict(self):
        from video.official_art import MAX_TOKENS, VISION_TRIES

        self.assertGreaterEqual(MAX_TOKENS, 200, "120 truncated the JSON, which guaranteed the parse failure")
        self.assertGreaterEqual(VISION_TRIES, 2, "one failed parse must not wave a picture through")
