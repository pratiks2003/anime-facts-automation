"""Shikimori screenshots and Bangumi character art (video/shikimori_bangumi.py), all HTTP mocked."""

import json
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from video import anibg, more_art, shots
from video import shikimori_bangumi as sb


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
    """routes: [(substring of the URL, body | Exception)]; the first match answers."""
    def opener(req, timeout=0):
        url = req.full_url
        if seen is not None:
            body = json.loads(req.data.decode()) if req.data else None
            seen.append((url, dict(req.header_items()), body))
        for part, body in routes:
            if part in url:
                if isinstance(body, Exception):
                    raise body
                return Resp(body)
        raise OSError("no route " + url)
    return opener


OVERGEARED = {"titles": {"romaji": "Tempal: Item no Chikara", "english": "Overgeared", "native": "テムパル～アイテムの力～"},
              "year": 2026, "idMal": 64340,
              "native_names": [("Grid", "グリード"), ("Yura", "ユラ")]}
WITCH = {"titles": {"romaji": "Sekai Saikyou no Majo, Hajimemashita", "english": "The World's Strongest Witch",
                    "native": "世界最強の魔女、始めました"}, "year": 2026, "idMal": None, "native_names": []}

SHIKI_SCREENS = [{"original": "/system/screenshots/original/a.jpg", "preview": "/system/screenshots/x332/a.jpg"},
                 {"original": "/system/screenshots/original/b.jpg", "preview": "/system/screenshots/x332/b.jpg"}]

BGM_CAST = [
    {"id": 2, "name": "ユーフェミア", "relation": "配角", "images": {"large": "https://lain.bgm.tv/pic/crt/l/e.jpg"}},
    {"id": 1, "name": "グリード", "relation": "主角", "images": {"large": "https://lain.bgm.tv/pic/crt/l/g.jpg"}},
    {"id": 3, "name": "ユラ", "relation": "主角", "images": {"large": "https://lain.bgm.tv/pic/crt/l/y.jpg"}},
    {"id": 4, "name": "名無し", "relation": "配角", "images": {}},  # no picture: dropped
]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.cache = self.tmp / "cache.json"
        for p in (mock.patch("video.shikimori_bangumi.time.sleep"),
                  mock.patch("video.shikimori_bangumi.CACHE_FILE", self.cache)):
            p.start()
            self.addCleanup(p.stop)
        more_art._CACHE.clear()

    def memory(self, now=None):
        return sb.Memory(self.cache, now)


class ShikimoriTests(Base):
    def test_a_myanimelist_id_is_looked_up_directly_never_searched(self):
        seen = []
        routes = [("/api/animes/64340/screenshots", SHIKI_SCREENS), ("/api/animes/64340", {"id": 64340})]
        info = sb.show_info("Overgeared", OVERGEARED)
        urls = sb.shikimori_pictures(info, fake_opener(routes, seen), self.memory())
        self.assertEqual(urls, ["https://shikimori.io/system/screenshots/original/a.jpg",
                                "https://shikimori.io/system/screenshots/original/b.jpg"])
        self.assertFalse([u for u, _, _ in seen if "search=" in u])
        self.assertTrue(all(u.startswith("https://shikimori.io/") for u, _, _ in seen), "shikimori.one returns 403")
        self.assertTrue(all(h.get("User-agent") == sb.SHIKI_UA for _, h, _ in seen))

    def test_search_takes_the_hit_with_our_title_not_the_first_one(self):
        routes = [("/api/animes?", [{"id": 1, "name": "Sekai Saikyou no Ou", "aired_on": "2026-01-01"},
                                    {"id": 64084, "name": "Sekai Saikyou no Majo, Hajimemashita", "aired_on": "2026-10-03"}]),
                  ("/api/animes/64084/screenshots", SHIKI_SCREENS)]
        info = sb.show_info("The World's Strongest Witch", WITCH)
        self.assertEqual(sb.shikimori_id(info, fake_opener(routes)), 64084)

    def test_an_english_only_title_is_confirmed_on_the_hit_page(self):
        routes = [("/api/animes?", [{"id": 64340, "name": "Tempal: Item no Chikara", "aired_on": "2026-10-02"}]),
                  ("/api/animes/64340", {"id": 64340, "name": "Tempal: Item no Chikara", "english": ["Overgeared"],
                                         "japanese": [], "aired_on": "2026-10-02"})]
        self.assertEqual(sb.shikimori_id(sb.show_info("Overgeared"), fake_opener(routes)), 64340)

    def test_no_matching_hit_means_no_show(self):
        routes = [("/api/animes?", [{"id": 9, "name": "Something Else", "aired_on": "2010-01-01"}]),
                  ("/api/animes/9", {"id": 9, "name": "Something Else", "english": ["Other"], "aired_on": "2010-01-01"})]
        self.assertIsNone(sb.shikimori_id(sb.show_info("Overgeared"), fake_opener(routes)))


class BangumiSearchTests(Base):
    def test_the_japanese_title_finds_the_subject_and_skips_the_lookalike(self):
        seen = []
        routes = [("/v0/search/subjects", {"data": [
            {"id": 111, "type": 2, "name": "最強の王様、二度目の人生は何をする？", "name_cn": "", "date": "2026-01-07"},
            {"id": 646154, "type": 2, "name": "世界最強の魔女、始めました", "name_cn": "", "date": "2026-10-03"}]})]
        info = sb.show_info("The World's Strongest Witch", WITCH)
        self.assertEqual(sb.bangumi_subject(info, fake_opener(routes, seen)), 646154)
        url, headers, body = seen[0]
        self.assertIn("api.bgm.tv/v0/search/subjects?limit=5", url)
        self.assertEqual(body, {"keyword": "世界最強の魔女、始めました", "filter": {"type": [2]}})
        self.assertEqual(headers.get("User-agent"), sb.BGM_UA)

    def test_wrong_show_guard(self):
        self.assertFalse(sb.same_show(["最強の王様"], ["最強の魔女"], "2026-10-01", 2026))
        self.assertFalse(sb.same_show(["Overgeared"], ["Overgeared"], "2015-01-01", 2026), "remake years apart")
        self.assertTrue(sb.same_show(["テムパル ~アイテムの力~"], ["テムパル～アイテムの力～"]), "width / spacing ignored")
        self.assertTrue(sb.same_show(["テムパル～アイテムの力～ 第1期"], ["テムパル～アイテムの力～"], "2026-10-02", 2026))
        self.assertFalse(sb.same_show(["テムパル～アイテムの力～ 第1期"], ["テムパル～アイテムの力～"]),
                         "containment alone, without the same year, is not enough")

    def test_english_alias_in_the_infobox_counts(self):
        routes = [("/v0/search/subjects", {"data": [
            {"id": 657656, "type": 2, "name": "テムパル～アイテムの力～", "date": "2026-10-02",
             "infobox": [{"key": "别名", "value": [{"k": "英文名", "v": "Overgeared"}]}]}]})]
        self.assertEqual(sb.bangumi_subject(sb.show_info("Overgeared"), fake_opener(routes)), 657656)

    def test_cast_is_main_first_and_drops_characters_without_art(self):
        routes = [("/v0/search/subjects", {"data": [{"id": 657656, "type": 2, "name": "テムパル～アイテムの力～",
                                                      "date": "2026-10-02"}]}),
                  ("/v0/subjects/657656/characters", BGM_CAST)]
        cast = sb.bangumi_cast(sb.show_info("Overgeared", OVERGEARED), fake_opener(routes), self.memory())
        self.assertEqual([c["name"] for c in cast], ["グリード", "ユラ", "ユーフェミア"])


class NameMatchTests(Base):
    CAST = [{"id": 1, "name": "グリード", "image": "g.jpg"}, {"id": 3, "name": "ユラ", "image": "y.jpg"},
            {"id": 2, "name": "ユーフェミア", "image": "e.jpg"}]

    def details(self, extra=()):
        return [("/v0/characters/1", {"name": "グリード", "infobox": [{"key": "简体中文名", "value": "格里德"},
                 {"key": "别名", "value": [{"k": "罗马字", "v": "Nagamine Takumi"}]}]}),
                ("/v0/characters/3", {"name": "ユラ", "infobox": [{"key": "别名", "value": [{"k": "罗马字", "v": "Yura"}]}]}),
                ("/v0/characters/2", {"name": "ユーフェミア", "infobox": []}), *extra]

    def test_anilist_native_name_is_a_confident_match(self):
        info = sb.show_info("Overgeared", OVERGEARED)
        seen = []
        ch = sb.match_character("Grid", info, self.CAST, fake_opener(self.details(), seen), self.memory())
        self.assertEqual(ch["image"], "g.jpg")
        self.assertFalse(seen, "the native name matched the cast list: no character page needed")

    def test_romaji_alias_on_the_character_page_is_a_confident_match(self):
        info = sb.show_info("Overgeared")  # no AniList data
        ch = sb.match_character("Takumi Nagamine", info, self.CAST, fake_opener(self.details()), self.memory())
        self.assertEqual(ch["id"], 1)

    def test_no_shared_name_is_not_a_match(self):
        info = sb.show_info("Overgeared")
        self.assertIsNone(sb.match_character("Lauel", info, self.CAST, fake_opener(self.details()), self.memory()))

    def test_a_tie_is_not_confident(self):
        cast = [{"id": 5, "name": "A", "image": "a.jpg"}, {"id": 6, "name": "B", "image": "b.jpg"}]
        routes = [("/v0/characters/5", {"name": "A", "infobox": [{"key": "别名", "value": [{"v": "Hermit Lorna"}]}]}),
                  ("/v0/characters/6", {"name": "B", "infobox": [{"key": "别名", "value": [{"v": "Hermit Zariche"}]}]})]
        self.assertIsNone(sb.match_character("Hermit", sb.show_info("X"), cast, fake_opener(routes), self.memory()))

    def test_an_unconfident_match_is_never_offered_for_a_named_character(self):
        gallery = {"characters": [], "bangumi": self.CAST, "info": sb.show_info("Overgeared"), "_memory": self.memory()}
        self.assertEqual(more_art.character_pictures(gallery, "Lauel", opener=fake_opener(self.details())), [])
        gallery = dict(gallery, info=sb.show_info("Overgeared", OVERGEARED))
        self.assertEqual(more_art.character_pictures(gallery, "Grid", opener=fake_opener(self.details())), ["g.jpg"])


class CacheTests(Base):
    ROUTES = [("/api/animes/64340/screenshots", SHIKI_SCREENS), ("/api/animes/64340", {"id": 64340})]

    def test_a_second_render_does_not_call_the_api(self):
        info = sb.show_info("Overgeared", OVERGEARED)
        first = sb.shikimori_pictures(info, fake_opener(self.ROUTES), self.memory())
        seen = []
        again = sb.shikimori_pictures(info, fake_opener([], seen), self.memory())  # fresh Memory read from disk
        self.assertEqual(first, again)
        self.assertFalse(seen)

    def test_stale_lists_are_refreshed_but_the_id_is_kept(self):
        info = sb.show_info("Overgeared", dict(OVERGEARED, idMal=None))
        routes = [("/api/animes?", [{"id": 64340, "name": "Tempal: Item no Chikara", "aired_on": "2026-10-02"}]),
                  *self.ROUTES]
        sb.shikimori_pictures(info, fake_opener(routes), self.memory())
        seen = []
        later = datetime.now(timezone.utc) + timedelta(days=sb.REUSE_DAYS + 1)
        sb.shikimori_pictures(info, fake_opener(routes, seen), self.memory(later))
        self.assertEqual([u for u, _, _ in seen], ["https://shikimori.io/api/animes/64340/screenshots"])

    def test_an_unknown_show_is_remembered_but_a_network_error_is_not(self):
        info = sb.show_info("Nothing", None)
        sb.bangumi_cast(info, fake_opener([("/v0/search/subjects", {"data": []})]), self.memory())
        seen = []
        self.assertEqual(sb.bangumi_cast(info, fake_opener([], seen), self.memory()), [])
        self.assertFalse(seen, "not searched again within REUSE_DAYS")
        other = sb.show_info("Down", None)
        with self.assertRaises(OSError):
            sb.bangumi_cast(other, fake_opener([("/v0/", OSError("down"))]), self.memory())
        self.assertNotIn(sb.norm("Down"), json.loads(self.cache.read_text()))


class OrderTests(Base):
    def test_free_sources_fill_the_gallery_in_order_with_bangumi_last(self):
        routes = [("/v4/anime/64340/pictures", {"data": [{"images": {"jpg": {"image_url": "mal.jpg"}}}]}),
                  ("/v4/anime/64340/characters", {"data": []}),
                  ("/api/animes/64340/screenshots", SHIKI_SCREENS), ("/api/animes/64340", {"id": 64340}),
                  ("kitsu.io/api/edge/anime?", {"data": []}),
                  ("/v0/search/subjects", {"data": [{"id": 657656, "type": 2, "name": "テムパル～アイテムの力～",
                                                      "date": "2026-10-02"}]}),
                  ("/v0/subjects/657656/characters", BGM_CAST)]
        with mock.patch.dict("os.environ", {"TMDB_API_KEY": ""}), mock.patch("video.more_art.time.sleep"):
            g = more_art.more_gallery("Overgeared", opener=fake_opener(routes), anilist=OVERGEARED)
        self.assertEqual(g["scenes"], ["mal.jpg", "https://shikimori.io/system/screenshots/original/a.jpg",
                                       "https://shikimori.io/system/screenshots/original/b.jpg",
                                       "https://lain.bgm.tv/pic/crt/l/g.jpg", "https://lain.bgm.tv/pic/crt/l/y.jpg",
                                       "https://lain.bgm.tv/pic/crt/l/e.jpg"])
        self.assertEqual(g["counts"], {"MyAnimeList": 1, "Shikimori": 2, "Kitsu": 0, "Bangumi": 3})

    def test_shot_sources_hand_anilist_ids_to_the_free_sources(self):
        src = shots.ShotSources.__new__(shots.ShotSources)
        src.anime, src._more, src.gallery = "Overgeared", None, dict(OVERGEARED)
        with mock.patch("video.more_art.more_gallery", return_value={"scenes": []}) as more:
            src.more()
        self.assertEqual(more.call_args.kwargs["mal_id"], 64340)
        self.assertIs(more.call_args.kwargs["anilist"], src.gallery)

    def resolve(self, free_count):
        events = []

        class FakeSources:
            def __init__(self, script, cache, widen=1):
                pass

            def for_scene(self, scene, subject=""):
                return iter(())

            def for_subject(self, subject):
                return iter(())

            def general(self):
                for n in range(free_count):
                    events.append("free")
                    yield f"/tmp/shikimori_{n}.jpg"

            def last_resort(self, subject):
                events.append("google")
                yield "/tmp/google.jpg"

        inspector = mock.Mock(accepted=0)
        inspector.inspect.return_value = SimpleNamespace(ok=True, full_bleed=True, reason="")
        script = {"anime": "Overgeared", "scenes": [{"narration": "Grid forges a sword."}]}
        narration = SimpleNamespace(scenes=[SimpleNamespace(start=0.0, end=6.0)])
        with mock.patch.object(shots, "ShotSources", FakeSources), \
                mock.patch.object(shots, "image_search_available", return_value=True):
            rows = shots.resolve_shots(script, narration, {"image_interval": 2.0}, [None], self.tmp, [],
                                       inspector=inspector, ai_pool=[["drawn.png"]])
        return events, rows[0]

    def test_google_is_not_asked_when_the_free_sources_are_enough(self):
        events, row = self.resolve(free_count=5)
        self.assertNotIn("google", events)
        self.assertNotIn("/tmp/google.jpg", row)

    def test_google_comes_only_after_every_free_picture(self):
        events, row = self.resolve(free_count=1)
        self.assertEqual(events, ["free", "google"])
        self.assertEqual(row[-1], "/tmp/google.jpg")


class AniBGTests(Base):
    BODY = {"query": {"place": "forest", "time": None},
            "results": [{"id": "bg-465", "image": {"url": "https://anibg.com/i/s/bg-465/day-1920.jpg"}},
                        {"id": "bg-127", "image": {"url": "https://anibg.com/i/s/bg-127/day-1920.jpg"}}]}

    def setUp(self):
        super().setUp()
        anibg._state["searches"] = 0

    def test_backdrops_only_for_a_recognised_place_and_cached(self):
        seen = []
        cache = self.tmp / "anibg.json"
        urls = anibg.backdrops("Lorna walks through the dark forest", fake_opener([("anibg.com/api/v1/search", self.BODY)], seen),
                               cache_file=cache)
        self.assertEqual(urls, ["https://anibg.com/i/s/bg-465/day-1920.jpg", "https://anibg.com/i/s/bg-127/day-1920.jpg"])
        self.assertEqual(seen[0][1].get("User-agent"), anibg.UA)
        again = anibg.backdrops("Lorna walks through the dark forest", fake_opener([], seen), cache_file=cache)
        self.assertEqual((again, len(seen)), (urls, 1), "the second ask comes from the cache")
        no_place = dict(self.BODY, query={"place": None, "time": "night"})
        self.assertEqual(anibg.backdrops("Grid levels up fast", fake_opener([("anibg.com", no_place)]), cache_file=cache), [])
        self.assertNotIn("bg-465/day-1920.jpg", json.dumps({k: v for k, v in json.loads(cache.read_text()).items()
                                                             if "levels" in k}))

    def order(self, characters):
        events = []

        class FakeSources:
            def __init__(self, script, cache, widen=1):
                pass

            def for_scene(self, scene, subject=""):
                return iter(())

            def for_subject(self, subject):
                return iter(())

            def general(self):
                return iter(())

            def last_resort(self, subject):
                events.append("google")
                return iter(())

            def backdrops(self, setting):
                events.append("anibg")
                return iter(())

        inspector = mock.Mock(accepted=0)
        script = {"anime": "Overgeared", "scenes": [{"narration": "Grid walks into the forest."}]}
        narration = SimpleNamespace(scenes=[SimpleNamespace(start=0.0, end=6.0)])
        with mock.patch.object(shots, "ShotSources", FakeSources), \
                mock.patch.object(shots, "record_characters", return_value=characters), \
                mock.patch.object(shots, "image_search_available", return_value=True):
            shots.resolve_shots(script, narration, {"image_interval": 2.0}, [None], self.tmp, [],
                                inspector=inspector, ai_pool=[["drawn.png"]])
        return events

    def test_setting_scenes_ask_anibg_before_google_and_character_scenes_the_reverse(self):
        self.assertEqual(self.order([]), ["anibg", "google"])
        self.assertEqual(self.order(["Grid"]), ["google", "anibg"])


if __name__ == "__main__":
    unittest.main()
