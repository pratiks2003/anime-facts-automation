import io
import json
import unittest


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FusionTests(unittest.TestCase):
    def test_no_fame_bonus_and_youtube_counts(self):
        from research import fusion
        signals = {
            "anilist": [{"title": "Kagurabachi", "popularity": 50000}, {"title": "One Piece", "popularity": 900000}],
            "conversation": {"news": [{"title": "Kagurabachi anime announced", "summary": ""},
                                      {"title": "One Piece episode delayed", "summary": ""}]},
            "youtube": [{"title": "Kagurabachi fight edit", "tags": [], "views": 2_000_000}],
        }
        ranked = fusion.fuse(signals, {"One Piece": 40}, opener=lambda *a, **k: (_ for _ in ()).throw(OSError("no net")),
                             extra_shows=["One Piece", "Black Clover"])
        names = [r["anime"] for r in ranked]
        self.assertEqual(names[0], "Kagurabachi")  # new show with more evidence beats the famous one we know well
        self.assertIn("youtube", ranked[0]["sources"])
        self.assertNotIn("Black Clover", names)  # a show we covered before but nobody talks about is not "hot"
        self.assertNotIn("main_show", ranked[0])
        self.assertFalse(hasattr(fusion, "MAIN_SHOWS"))


class YouTubeTrendTests(unittest.TestCase):
    def test_search_with_our_sign_in(self):
        from research.run_research import youtube_signals
        calls = []

        def opener(req, timeout=30):
            calls.append(req)
            url = req.full_url
            if "/search?" in url:
                return FakeResp(json.dumps({"items": [{"id": {"videoId": "a1"}}, {"id": {"videoId": "b2"}}]}).encode())
            return FakeResp(json.dumps({"items": [
                {"id": "a1", "snippet": {"title": "Gojo edit", "channelTitle": "x", "tags": ["jjk"]}, "statistics": {"viewCount": "500"}},
                {"id": "b2", "snippet": {"title": "Luffy", "channelTitle": "y"}, "statistics": {"viewCount": "900"}}]}).encode())

        out = youtube_signals(None, opener, token="tok", queries=["anime #shorts", "anime edit #shorts"])
        self.assertEqual([v["title"] for v in out], ["Luffy", "Gojo edit"])
        self.assertEqual(len(calls), 3)  # 2 searches + 1 videos.list
        self.assertTrue(all(c.get_header("Authorization") == "Bearer tok" for c in calls))
        self.assertNotIn("key=", calls[0].full_url)
        self.assertEqual(youtube_signals(None, opener, token=""), [])


if __name__ == "__main__":
    unittest.main()
