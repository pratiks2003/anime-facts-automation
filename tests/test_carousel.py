import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PIL import Image

from integrations.instagram import InstagramAPIError
from pipeline import carousel
from tests.test_instagram import FakeGraph, client

FACTS = [{"id": f"OP-{i:03d}", "title": f"Fact title {i}", "content": f"Verified fact number {i}. It is true.",
          "characters": ["Monkey D. Luffy"] if i % 2 else []} for i in range(1, 9)]


class FakeLLM:
    def __init__(self, answer=None, error=None):
        self.answer, self.error, self.calls = answer, error, 0

    def json(self, system, user, max_tokens=3000, temperature=0.8):
        self.calls += 1
        if self.error:
            raise self.error
        return self.answer


class FakePicker:
    def __init__(self, picture):
        self.picture, self.hashes, self.calls = picture, [], 0

    def pick(self, subject=""):
        self.calls += 1
        return self.picture


class SlideTextTests(unittest.TestCase):
    def test_only_verified_facts_survive(self):
        draft = {"cover_headline": "Seven things you missed in One Piece today friends", "question": "Which one?",
                 "hashtags": ["onepiece", "#anime"], "slides": [
                     {"knowledge_id": "OP-001", "headline": "A", "body": "Body one."},
                     {"knowledge_id": "OP-001", "headline": "dup", "body": "Same fact twice."},
                     {"knowledge_id": "XX-999", "headline": "invented", "body": "Not in the facts."},
                     {"knowledge_id": "OP-002", "headline": "B", "body": ""},
                     "not a slide"]}
        out = carousel.clean_slides(draft, FACTS, "One Piece")
        self.assertEqual([s["knowledge_id"] for s in out["slides"]], ["OP-001", "OP-002"])
        # the slide text is the verified fact word for word, never the writer's rephrasing
        self.assertEqual(out["slides"][0]["body"], "Verified fact number 1. It is true.")
        self.assertEqual(out["slides"][0]["headline"], "Fact title 1")
        self.assertLessEqual(len(out["cover_headline"].split()), 8)
        self.assertEqual(out["hashtags"], ["#onepiece", "#anime"])

    def test_llm_slides_used_when_enough(self):
        answer = {"cover_headline": "Hook", "slides": [{"knowledge_id": f["id"], "headline": "H", "body": "B."} for f in FACTS]}
        result, source = carousel.write_slides(FakeLLM(answer), "One Piece", "Ranking", "", "", FACTS)
        self.assertEqual(source, "LLM")
        self.assertEqual(len(result["slides"]), carousel.MAX_FACT_SLIDES)

    def test_template_when_llm_fails_or_is_thin(self):
        from pipeline.llm import LLMError

        result, source = carousel.write_slides(FakeLLM(error=LLMError("down")), "One Piece", "Fact", "", "", FACTS)
        self.assertEqual(source, "Template")
        self.assertGreaterEqual(len(result["slides"]), carousel.MIN_FACT_SLIDES)
        thin = {"cover_headline": "x", "slides": [{"knowledge_id": "OP-001", "headline": "h", "body": "b"}]}
        self.assertEqual(carousel.write_slides(FakeLLM(thin), "One Piece", "Fact", "", "", FACTS)[1], "Template")

    def test_caption_names_the_show_and_asks_to_save(self):
        caption = carousel.build_caption({"cover_headline": "Hook", "caption": "Seven secrets", "hashtags": ["#anime"]},
                                         "One Piece")
        self.assertTrue(caption.splitlines()[0].endswith("One Piece"))
        self.assertIn("Save this", caption)
        self.assertTrue(caption.endswith("#anime"))


class SlideRenderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        picture = self.tmp / "art.jpg"
        img = Image.new("RGB", (900, 1200), (40, 80, 160))
        for x in range(0, 900, 30):  # not flat
            img.paste((200, 60, 60), (x, 0, x + 12, 1200))
        img.save(picture)
        self.picture = str(picture)

    def test_slides_meet_instagram_image_rules(self):
        car, _ = carousel.write_slides(None, "One Piece", "Fact", "", "", FACTS)
        paths = carousel.render_slides(car, "One Piece", FakePicker(self.picture), self.tmp / "out")
        self.assertEqual(len(paths), len(car["slides"]) + 2)  # cover + facts + closing slide
        self.assertEqual(carousel.validate_slides(paths), [])
        with Image.open(paths[0]) as im:
            self.assertEqual((im.format, im.size), ("JPEG", (1080, 1350)))

    def test_swaps_only_repick_bad_slides(self):
        car, _ = carousel.write_slides(None, "One Piece", "Fact", "", "", FACTS)
        picker = FakePicker(self.picture)
        carousel.render_slides(car, "One Piece", picker, self.tmp / "out")
        first = picker.calls
        carousel.render_slides(car, "One Piece", picker, self.tmp / "out", swaps=[2, 3])
        self.assertEqual(picker.calls - first, 2)

    def test_validation_catches_bad_images(self):
        bad = self.tmp / "bad.jpg"
        Image.new("RGB", (1080, 1920), (9, 9, 9)).save(bad)  # 9:16 is too tall for a carousel
        self.assertTrue(any("aspect ratio" in e for e in carousel.validate_slides([bad, bad])))
        self.assertTrue(any("2-20" in e for e in carousel.validate_slides([bad])))


class QualityTests(unittest.TestCase):
    def test_low_score_and_unchecked_hold(self):
        self.assertTrue(carousel.qa_issues({"score": 5, "issues": ["blurry cover"]})[0].startswith("slide quality 5/10"))
        self.assertEqual(carousel.qa_issues({"score": 9, "issues": [], "up_to_mark": True}), [])
        with mock.patch.dict("os.environ", {"GEMINI_API_KEY": "k"}):
            self.assertEqual(len(carousel.qa_issues(None)), 1)  # never post unchecked when the checker exists

    def test_checker_answer_is_sanitised(self):
        class Gem:
            def json(self, parts):
                self.parts = parts
                return {"score": "8", "issues": ["x"], "bad_slides": [2, "3", 99, "nope"], "up_to_mark": True}

        tmp = Path(tempfile.mkdtemp())
        paths = []
        for i in range(3):
            p = tmp / f"s{i}.jpg"
            Image.new("RGB", (1080, 1350), (i * 40, 20, 20)).save(p)
            paths.append(p)
        gem = Gem()
        qa = carousel.check_slides(paths, "One Piece", gem, FACTS[:2], "My caption")
        self.assertIn("Verified fact number 2", gem.parts[0]["text"])  # the checker sees the facts it judges against
        self.assertIn("My caption", gem.parts[0]["text"])
        self.assertEqual(qa["score"], 8.0)
        self.assertEqual(qa["bad_slides"], [2, 3])


class InstagramCarouselTests(unittest.TestCase):
    def test_publish_carousel_flow(self):
        graph = FakeGraph([
            ("/1789/media", {"id": "K1"}), ("/K1", {"status_code": "FINISHED"}),
            ("/1789/media", {"id": "K2"}), ("/K2", {"status_code": "FINISHED"}),
            ("/1789/media", {"id": "CA"}), ("/CA", {"status_code": "FINISHED"}),
            ("/1789/media_publish", {"id": "M9"}),
            ("/M9", {"permalink": "https://www.instagram.com/p/xyz/"}),
        ])
        result = client(graph).publish_carousel(["https://e.org/1.jpg", "https://e.org/2.jpg"], "Caption #anime")
        self.assertEqual((result.media_id, result.permalink), ("M9", "https://www.instagram.com/p/xyz/"))
        self.assertEqual(graph.calls[0][2]["image_url"], "https://e.org/1.jpg")
        self.assertEqual(graph.calls[0][2]["is_carousel_item"], "true")
        self.assertEqual(graph.calls[4][2]["media_type"], "CAROUSEL")
        self.assertEqual(graph.calls[4][2]["children"], "K1,K2")
        self.assertEqual(graph.calls[4][2]["caption"], "Caption #anime")
        self.assertEqual(graph.calls[6][2]["creation_id"], "CA")

    def test_carousel_limits(self):
        with self.assertRaises(ValueError):
            client(FakeGraph([])).publish_carousel(["https://e.org/1.jpg"])
        with self.assertRaises(ValueError):
            client(FakeGraph([])).publish_carousel(["https://e.org/1.jpg"] * 21)
        with self.assertRaises(ValueError):
            client(FakeGraph([])).publish_carousel(["http://e.org/1.jpg", "https://e.org/2.jpg"])

    def test_access_blocked_stops_at_once(self):
        from tests.test_instagram import http_error

        graph = FakeGraph([("/1789/media", http_error(400, code=200, message="API access blocked"))])
        with self.assertRaises(InstagramAPIError):
            client(graph).publish_carousel(["https://e.org/1.jpg", "https://e.org/2.jpg"])
        self.assertEqual(len(graph.calls), 1)

    def test_carousel_metrics_skip_reels_watch_time(self):
        graph = FakeGraph([
            ("/M9", {"like_count": 3, "comments_count": 1, "media_type": "CAROUSEL_ALBUM"}),
            ("/M9/insights", {"data": [{"name": "views", "values": [{"value": 120}]},
                                       {"name": "saved", "values": [{"value": 9}]}]}),
        ])
        m = client(graph).media_metrics("M9")
        self.assertNotIn("ig_reels_avg_watch_time", graph.calls[1][2]["metric"])
        self.assertEqual((m["views"], m["saves"], m["media_type"]), (120, 9, "CAROUSEL_ALBUM"))

    def test_reel_metrics_keep_watch_time(self):
        graph = FakeGraph([("/M1", {"media_type": "VIDEO"}), ("/M1/insights", {"data": []})])
        client(graph).media_metrics("M1")
        self.assertIn("ig_reels_avg_watch_time", graph.calls[1][2]["metric"])


class AudienceTests(unittest.TestCase):
    def test_follower_demographics_parsed(self):
        graph = FakeGraph([("/1789/insights", {"data": [{"name": "follower_demographics", "total_value": {"breakdowns": [
            {"dimension_keys": ["country"], "results": [{"dimension_values": ["IN"], "value": 70},
                                                          {"dimension_values": ["US"], "value": 20}]}]}}]})])
        out = client(graph).follower_demographics("country")
        self.assertEqual(out, {"IN": 70, "US": 20})
        params = graph.calls[0][2]
        self.assertEqual((params["metric"], params["breakdown"], params["metric_type"], params["period"]),
                         ("follower_demographics", "country", "total_value", "lifetime"))

    def test_sync_stores_shares_for_the_agents(self):
        from pipeline import growth

        ig = mock.Mock()
        ig.follower_demographics.side_effect = lambda b, tf: {"country": {"IN": 75, "US": 25}}.get(b, {})
        sf = mock.Mock()
        out = growth.sync_audience_demographics(ig, sf)
        self.assertEqual(out["country"][0], {"name": "IN", "followers": 75, "share": 0.75})
        stored = sf.upsert.call_args
        self.assertEqual(stored[0][2], "audience_demographics")
        ig.follower_demographics.side_effect = lambda b, tf: {}
        sf.reset_mock()
        self.assertEqual(growth.sync_audience_demographics(ig, sf), {})
        sf.upsert.assert_not_called()


class FakeSF:
    """Records Salesforce callbacks; the quality gate answer is scripted."""

    def __init__(self, gate="Auto-Approved", hold_reason=None):
        self.gate, self.hold_reason = gate, hold_reason
        self.reel, self.jobs, self.posts = {}, [], []

    def job_update(self, job, **f):
        self.jobs.append(f)

    def reel_update(self, cid, **f):
        self.reel.update(f)

    def record_post(self, cid, media_id, permalink, trial=False):
        self.posts.append(media_id)

    def query(self, soql):
        if "Approval_Status__c, Hold_Reason__c" in soql:
            return [{"Approval_Status__c": self.gate, "Hold_Reason__c": self.hold_reason, "Publish_As_Trial__c": False}]
        return []

    def request(self, *a, **k):
        return {}

    def upsert(self, *a, **k):
        return {}


class PublishPathTests(unittest.TestCase):
    def test_posting_limit_holds_instead_of_posting(self):
        from pipeline.run_reel import SpacingHold

        sf = FakeSF()
        with mock.patch("pipeline.run_reel.wait_for_posting_window", side_effect=SpacingHold("2 posts")), \
                mock.patch("integrations.instagram.client_from_env") as ig:
            self.assertEqual(carousel.post(sf, "R-1-CR", "J", ["https://a/1.jpg", "https://a/2.jpg"], "cap", "Q?"), 0)
        ig.assert_not_called()
        self.assertTrue(sf.reel["Hold_Reason__c"].startswith("Posting limit"))

    def test_post_records_and_comments(self):
        sf = FakeSF()
        fake = mock.Mock()
        fake.publish_carousel.return_value = SimpleNamespace(published=True, media_id="M9", permalink="https://p")
        with mock.patch("pipeline.run_reel.wait_for_posting_window"), \
                mock.patch("integrations.instagram.client_from_env", return_value=fake), \
                mock.patch("pipeline.run_reel.post_first_comment") as comment:
            carousel.post(sf, "R-1-CR", "J", ["https://a/1.jpg", "https://a/2.jpg"], "cap", "Which one?")
        self.assertEqual(sf.posts, ["M9"])
        self.assertEqual(sf.reel["Status__c"], "Published")
        comment.assert_called_once_with("M9", "Which one? 👇")

    def test_approved_carousel_posts_its_uploaded_slides(self):
        sf = FakeSF()
        row = {"Render_Report__c": json.dumps({"slides": ["https://a/1.jpg", "https://a/2.jpg"]}),
               "Script_JSON__c": json.dumps({"question": "Q?"}), "Caption__c": "cap", "Slot__c": "Carousel",
               "Approval_Status__c": "Approved"}
        args = SimpleNamespace(content_id="R-1-CR", job_id="J", dry_run="false")
        with mock.patch("pipeline.carousel.post", return_value=0) as post:
            carousel.publish(args, sf, row)
        self.assertEqual(post.call_args[0][3], ["https://a/1.jpg", "https://a/2.jpg"])
        with self.assertRaises(RuntimeError):
            carousel.publish(args, sf, dict(row, Render_Report__c="{}"))

    def test_unapproved_carousel_is_blocked_before_posting(self):
        sf = FakeSF()
        row = {"Render_Report__c": json.dumps({"slides": ["https://a/1.jpg", "https://a/2.jpg"]}),
               "Script_JSON__c": json.dumps({"question": "Q?"}), "Caption__c": "cap", "Slot__c": "Carousel",
               "Approval_Status__c": "Pending", "Hold_Reason__c": "Quality score 7.8"}
        args = SimpleNamespace(content_id="R-1-CR", job_id="J", dry_run="false")
        with mock.patch("pipeline.carousel.post") as post:
            carousel.publish(args, sf, row)
        post.assert_not_called()
        self.assertEqual(sf.reel["Approval_Status__c"], "Pending")
        self.assertTrue(str(sf.reel["Hold_Reason__c"]).startswith("Blocked:"))

    def test_run_reel_routes_the_carousel_slot(self):
        from pipeline import run_reel

        with mock.patch("pipeline.carousel.generate", return_value=0) as gen:
            run_reel.generate(SimpleNamespace(slot="Carousel", content_id="R-1-CR", job_id="J"), FakeSF())
        gen.assert_called_once()


if __name__ == "__main__":
    unittest.main()
