import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from video import more_art


class Resp:
    def __init__(self, body):
        self.body = body

    def read(self):
        return json.dumps(self.body).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def fake_opener(routes, seen=None):
    def opener(req, timeout=0):
        url = req.full_url
        if seen is not None:
            seen.append((url, dict(req.header_items())))
        for part, body in routes:
            if part in url:
                if isinstance(body, Exception):
                    raise body
                return Resp(body)
        raise OSError("no route " + url)
    return opener


ROUTES = [
    ("/v4/anime?", {"data": [{"mal_id": 64084}]}),
    ("/v4/anime/64084/pictures", {"data": [{"images": {"jpg": {"image_url": "https://cdn.myanimelist.net/a.jpg",
                                                                "large_image_url": "https://cdn.myanimelist.net/a_l.jpg"}}}]}),
    ("/v4/anime/64084/characters", {"data": [
        {"role": "Supporting", "character": {"mal_id": 2, "name": "Elhaur", "images": {"jpg": {"image_url": "e.jpg"}}}},
        {"role": "Main", "character": {"mal_id": 1, "name": "Hermit, Lorna", "images": {"jpg": {"image_url": "l.jpg"}}}}]}),
    ("/v4/characters/1/pictures", {"data": [{"image_url": "l1.jpg", "large_image_url": "l1_l.jpg"}]}),
    ("kitsu.io/api/edge/anime?", {"data": [{"id": "50697", "attributes": {"coverImage": {"original": "https://media.kitsu.app/c.jpg"}}}]}),
    ("kitsu.io/api/edge/anime/50697/episodes", {"data": [{"attributes": {"thumbnail": {"original": "https://media.kitsu.app/e1.jpg"}}},
                                                         {"attributes": {"thumbnail": None}}]}),
]


class MoreArtTest(unittest.TestCase):
    def setUp(self):
        more_art._CACHE.clear()
        self.sleep = mock.patch("video.more_art.time.sleep")
        self.sleep.start()
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        cache = mock.patch("video.shikimori_bangumi.CACHE_FILE", Path(tmp) / "cache.json")  # never the repo's file
        cache.start()
        self.addCleanup(cache.stop)

    def tearDown(self):
        self.sleep.stop()

    def test_jikan_and_kitsu_pictures_are_merged(self):
        with mock.patch.dict(os.environ, {"TMDB_API_KEY": ""}):
            g = more_art.more_gallery("The World's Strongest Witch", opener=fake_opener(ROUTES))
        self.assertEqual(g["scenes"], ["https://cdn.myanimelist.net/a_l.jpg", "https://media.kitsu.app/c.jpg",
                                       "https://media.kitsu.app/e1.jpg"])
        self.assertEqual(g["characters"][0]["name"], "Hermit, Lorna")  # main roles first

    def test_one_source_down_never_costs_the_others(self):
        routes = [r for r in ROUTES if "kitsu" not in r[0]] + [("kitsu.io", OSError("down"))]
        with mock.patch.dict(os.environ, {"TMDB_API_KEY": ""}):
            g = more_art.more_gallery("X", opener=fake_opener(routes))
        self.assertEqual(g["counts"], {"MyAnimeList": 1, "Shikimori": 0, "Kitsu": 0, "Bangumi": 0})

    def test_character_pictures_match_the_named_character_only(self):
        with mock.patch.dict(os.environ, {"TMDB_API_KEY": ""}):
            g = more_art.more_gallery("The World's Strongest Witch", opener=fake_opener(ROUTES))
        pics = more_art.character_pictures(g, "Lorna Hermit", opener=fake_opener(ROUTES))
        self.assertEqual(pics, ["l.jpg", "l1_l.jpg"])
        self.assertEqual(more_art.character_pictures(g, "Zariche", opener=fake_opener(ROUTES)), [])

    def test_tmdb_only_with_a_key_and_with_bearer_auth(self):
        seen = []
        routes = ROUTES + [
            ("/3/search/tv", {"results": [{"id": 9, "genre_ids": [16]}]}),
            ("/3/tv/9/images", {"backdrops": [{"file_path": "/b.jpg"}]}),
            ("/3/tv/9/season/1/episode/1/images", {"stills": [{"file_path": "/s1.jpg"}]}),
            ("/3/tv/9/season/1/episode/2/images", OSError("404")),
        ]
        with mock.patch.dict(os.environ, {"TMDB_API_KEY": "tok"}):
            g = more_art.more_gallery("Overgeared", opener=fake_opener(routes, seen))
        self.assertIn("https://image.tmdb.org/t/p/original/b.jpg", g["scenes"])
        self.assertIn("https://image.tmdb.org/t/p/original/s1.jpg", g["scenes"])
        tmdb_calls = [h for u, h in seen if "themoviedb" in u]
        self.assertTrue(tmdb_calls and all(h.get("Authorization") == "Bearer tok" for h in tmdb_calls))

    def test_no_tmdb_call_without_a_key(self):
        seen = []
        with mock.patch.dict(os.environ, {"TMDB_API_KEY": ""}):
            more_art.more_gallery("Y", opener=fake_opener(ROUTES, seen))
        self.assertFalse([u for u, _ in seen if "themoviedb" in u])


if __name__ == "__main__":
    unittest.main()
