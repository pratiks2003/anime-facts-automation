"""Current season, 11 Dec build: fair recap searches, Anime vs Manga, and Loved X? Watch This (all HTTP mocked)."""

import io
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from pipeline import adaptation, bridge, episodes
from pipeline.ingest import KnowledgeStore

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
AIRED = int((NOW - timedelta(days=2)).timestamp())


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def show(i, popularity, source=None, **kw):
    return {"anilist_id": 1000 + i, "name": f"Show {chr(65 + i)} Story", "aliases": [], "popularity": popularity,
            "last_episode": 10, "last_aired_at": AIRED, "next_episode": 11, "next_airing_at": AIRED + 7 * 86400,
            "source": source, "characters": [], "episodes": 12, **kw}


def store_dir():
    d = Path(tempfile.mkdtemp())
    (d / "anime_metadata.json").write_text(json.dumps({"anime": []}))
    return d


class KeyEnv(unittest.TestCase):
    def setUp(self):
        self._env = {k: os.environ.pop(k, None) for k in ("TAVILY_API_KEY", "EXA_API_KEY")}
        os.environ["TAVILY_API_KEY"] = "tvly-test"
        patcher = mock.patch("time.sleep")
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        os.environ.pop("TAVILY_API_KEY", None)
        for k, v in self._env.items():
            if v is not None:
                os.environ[k] = v


# ------------------------------------------------------------------------------------------------ 1. recap rotation

class SearchQueueTests(unittest.TestCase):
    def test_never_told_first_then_longest_ago_then_popularity(self):
        state = {"episodes": {
            "1000:9": {"facts": ["A-001"]},                                       # A was told before
            "1001:10": {"searched_at": (NOW - timedelta(hours=30)).isoformat()},  # B searched 30 h ago
        }}
        shows = [show(0, 90000), show(1, 80000), show(2, 50000), show(3, 70000)]
        queue = episodes.search_queue([(s, [(10, AIRED)]) for s in shows], state, NOW)
        # never told: D (never searched, more popular than C), C (never searched), B (searched long ago); A last
        self.assertEqual([s["name"][5] for s, _, _ in queue], ["D", "C", "B", "A"])

    def test_back_off_caps_wait_and_the_episode_before(self):
        state = {"episodes": {
            "1000:10": {"searched_at": (NOW - timedelta(hours=2)).isoformat(), "searches": 1},  # resting today
            "1001:10": {"searched_at": (NOW - timedelta(days=2)).isoformat(), "searches": 3},   # searched enough
            "1002:10": {"facts": ["C-001"]},                                                    # told
        }}
        shows = [show(0, 1), show(1, 1), show(2, 1), show(3, 1, last_aired_at=int(NOW.timestamp()) - 600)]
        cands = [(shows[0], [(10, AIRED), (9, AIRED - 7 * 86400)]), (shows[1], [(10, AIRED)]),
                 (shows[2], [(10, AIRED)]), (shows[3], [(10, int(NOW.timestamp()) - 600)])]
        queue = episodes.search_queue(cands, {"episodes": state["episodes"]}, NOW)
        # A's newest rests, so its episode 9 is searched; B is capped; C is told; D aired 10 minutes ago
        self.assertEqual([(s["name"][5], e) for s, e, _ in queue], [("A", 9)])

    def test_day_budget(self):
        state = {}
        for _ in range(episodes.SEARCHES_PER_DAY - 1):
            episodes.spend_search(state, NOW)
        self.assertEqual(episodes.search_allowance(state, NOW), 1)
        self.assertEqual(episodes.search_allowance(state, NOW + timedelta(days=1)), episodes.SEARCHES_PER_DAY)


class DeskRotationTests(KeyEnv):
    """11 Dec: 27 of 40 shows never got a search. Now every untold show is searched in turn."""

    def run_desk(self, d, now, shows, found=()):
        searched = []

        def web(s, episode, aired_at, opener=None):
            searched.append(s["name"])
            if s["name"] in found:
                return {"url": "https://example.org/r", "source": "example.org (found by Tavily)", "license": None,
                        "source_type": "news", "title": "", "text": "x" * 300}
            return None

        def ingest(llm, store, s, episode, aired_at, source):
            return [{"id": f"X-{len(searched):03d}"}]

        with mock.patch.object(episodes, "season_snapshot", return_value=[dict(s) for s in shows]), \
                mock.patch.object(episodes, "episode_source", return_value=None), \
                mock.patch.object(episodes, "web_episode", side_effect=web), \
                mock.patch.object(episodes, "ingest_episode", side_effect=ingest), \
                mock.patch.object(episodes, "fan_talk", return_value=None), \
                mock.patch.object(episodes, "_post", side_effect=OSError("offline")), \
                mock.patch("pipeline.bridge.refresh_bridges", return_value={}):
            report = episodes.run_desk(object(), KnowledgeStore(d), now=now, directory=d)
        return searched, report

    def test_every_untold_show_gets_its_turn(self):
        d = store_dir()
        shows = [show(i, 100000 - i * 1000) for i in range(10)]
        seen = []
        for run, expected in enumerate((4, 4, 2)):  # three desk runs, three hours apart; searched ones rest a day
            searched, report = self.run_desk(d, NOW + timedelta(hours=3 * run), shows)
            self.assertEqual(len(searched), expected)
            self.assertFalse(set(searched) & set(seen), "a show searched today waits for the others")
            seen += searched
        self.assertEqual(len(set(seen)), 10, "ten shows, three runs of four searches: nobody is skipped")
        state = episodes.load_state(d)
        self.assertEqual(state["search_budget"]["used"], 10)
        rec = state["episodes"]["1000:10"]
        self.assertEqual((rec["searches"], rec["search_result"]), (1, "no page that names this episode"))
        self.assertIn("searched", state["last_run"])

    def test_found_recap_is_told_and_the_day_budget_holds(self):
        d = store_dir()
        shows = [show(i, 100000 - i) for i in range(6)]
        searched, report = self.run_desk(d, NOW, shows, found={"Show A Story"})
        self.assertIn("Show A Story ep 10", report["ingested"])
        state = episodes.load_state(d)
        state["search_budget"] = {"day": NOW.date().isoformat(), "used": episodes.SEARCHES_PER_DAY}
        episodes.save_state(state, d)
        searched, _ = self.run_desk(d, NOW + timedelta(hours=3), shows)
        self.assertEqual(searched, [], "no searches left today")

    def test_no_keys_no_searches(self):
        os.environ.pop("TAVILY_API_KEY", None)
        searched, _ = self.run_desk(store_dir(), NOW, [show(0, 1)])
        self.assertEqual(searched, [])


# ------------------------------------------------------------------------------------------------ 2. anime vs manga

TR_WIKITEXT = """{{Infobox Episode
| for = the [[Tokyo卍Revengers (Manga)|manga]] chapter of the same name
| see = [[Chapter 231]]
| manga chapter = [[Chapter 229]] <br> [[Chapter 230]] <br> [[Chapter 231]]
| airdate = December 4, 2026
}}
== Summary ==
Mikey fights Kakucho.
== Manga and Anime Differences ==
* The fight between Kakucho and Mikey has been expanded compared to the manga. It now starts with Mikey dodging Kakucho's punches.
* Koko receives a kick from Mikey when he tries to stop him, where in the manga he simply watches him in horror.
== References ==
"""


class FakeWiki:
    subdomain = "tokyorevengers"


class AdaptLLM:
    calls = 0

    def json(self, system, user, **kw):
        AdaptLLM.calls += 1
        assert "manga" in system
        return {"facts": [
            {"title": "Longer fight", "content": "The anime expands the Kakucho vs Mikey fight from the manga.",
             "evidence_quote": "The fight between Kakucho and Mikey has been expanded compared to the manga",
             "characters": ["Mikey"], "category": "production", "spoiler_level": "medium", "tags": ["expanded"]},
            {"title": "Koko kicked", "content": "In the anime Mikey kicks Koko; in the manga Koko only watches.",
             "evidence_quote": "Koko receives a kick from Mikey when he tries to stop him",
             "characters": ["Koko"], "category": "production", "spoiler_level": "medium", "tags": ["changed"]},
            {"title": "Invented", "content": "The anime cut Draken's death.",
             "evidence_quote": "The anime removed the scene where Draken dies entirely",
             "characters": [], "category": "production", "spoiler_level": "high", "tags": ["cut"]}]}


class AdaptationTests(unittest.TestCase):
    TR = {"anilist_id": 777, "name": "Tokyo Revengers: War of the Three Titans Arc", "aliases": [], "source": "MANGA",
          "popularity": 43031, "last_episode": 10, "last_aired_at": AIRED, "next_episode": 11,
          "next_airing_at": AIRED + 7 * 86400, "characters": []}

    def test_reads_chapters_and_differences_from_the_episode_page(self):
        self.assertEqual(adaptation.chapters_field(TR_WIKITEXT), ("manga chapter", "Chapter 229, Chapter 230, Chapter 231"))
        self.assertEqual(adaptation.chapter_numbers("Chapter 229, Chapter 230, Chapter 231"), "chapters 229-231")
        diffs = adaptation.differences_text(TR_WIKITEXT)
        self.assertIn("expanded compared to the manga", diffs)
        self.assertNotIn("Mikey fights Kakucho", diffs, "the summary is not a comparison")
        self.assertIsNone(adaptation.source_word({"source": "ORIGINAL"}))
        self.assertEqual(adaptation.source_word({"source": "LIGHT_NOVEL"}), "light novel")

    def test_desk_stores_quote_verified_changes_and_offers_the_format(self):
        from pipeline.planner import plan_reel
        from pipeline.run_reel import spoiler_label

        d = store_dir()
        store = KnowledgeStore(d)
        state = {"episodes": {}, "shows": [dict(self.TR)]}
        AdaptLLM.calls = 0
        with mock.patch("pipeline.episodes.fan_wiki_episode_page", return_value=(FakeWiki(), "Episode 60", TR_WIKITEXT)):
            report = adaptation.run_adaptations(AdaptLLM(), store, state["shows"], state, NOW, max_calls=2)
        self.assertEqual(report["ingested"], {"Tokyo Revengers: War of the Three Titans Arc ep 10": 3})
        facts = adaptation.adaptation_facts(store, self.TR["name"])
        self.assertEqual(len(facts), 3, "chapters + two changes; the invented cut is refused")
        self.assertTrue(all(f["tags"][:3] == ["adaptation", "ep-10", f"aired-{datetime.fromtimestamp(AIRED, episodes.JST).date()}"] for f in facts))
        self.assertIn("adapts manga chapters 229-231", facts[0]["content"] + facts[1]["content"] + facts[2]["content"])
        self.assertTrue(all(f["source_url"].startswith("https://tokyorevengers.fandom.com/wiki/") for f in facts))
        self.assertEqual(state["adaptations"]["777:10"]["changes"], 2)
        line = adaptation.adaptation_summary(state, self.TR)
        self.assertEqual(line, "anime vs manga: 2 verified changes for ep 10, chapters 229-231")

        state["shows"][0]["adaptation"] = line
        episodes.save_state(state, d)
        with mock.patch.object(episodes, "run_desk", return_value={}):
            plan = plan_reel(AdaptLLM(), "Anime vs Manga", anime_hint=self.TR["name"], store=store,
                             opener=lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))
        self.assertEqual(plan.format, "Anime vs Manga")
        self.assertEqual(len([f for f in plan.facts if "adaptation" in f["tags"]]), 3)
        self.assertEqual(plan.fresh_until, AIRED + 7 * 86400)
        self.assertIn("ANIME VS MANGA", plan.context)
        script = {"anime": plan.anime, "caption": "x", "scenes": [{"narration": "x"}]}
        self.assertEqual(spoiler_label(script, "Anime vs Manga", plan.facts), "EP 10 SPOILERS")

        with mock.patch("pipeline.episodes.fan_wiki_episode_page", return_value=(FakeWiki(), "Episode 60", TR_WIKITEXT)):
            again = adaptation.run_adaptations(AdaptLLM(), store, state["shows"], state, NOW + timedelta(hours=3))
        self.assertEqual(again["ingested"], {}, "a compared episode is not fetched again")

    def test_chapters_alone_are_not_a_comparison(self):
        d = store_dir()
        store = KnowledgeStore(d)
        page = TR_WIKITEXT.split("== Manga and Anime Differences ==")[0]
        state = {"episodes": {}}
        AdaptLLM.calls = 0
        with mock.patch("pipeline.episodes.fan_wiki_episode_page", return_value=(FakeWiki(), "Episode 60", page)):
            adaptation.run_adaptations(AdaptLLM(), store, [dict(self.TR)], state, NOW)
        self.assertEqual(AdaptLLM.calls, 0)
        self.assertEqual(state["adaptations"]["777:10"]["changes"], 0)
        self.assertIsNone(adaptation.adaptation_summary(state, self.TR))
        from pipeline.planner import plan_reel

        episodes.save_state({"shows": [dict(self.TR)], "episodes": {}}, d)
        with mock.patch.object(episodes, "run_desk", return_value={}):
            with self.assertRaisesRegex(RuntimeError, "no verified anime-vs-manga changes"):
                plan_reel(AdaptLLM(), "Anime vs Manga", anime_hint=self.TR["name"], store=store,
                          opener=lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))

    def test_original_anime_are_never_compared(self):
        state = {}
        with mock.patch("pipeline.episodes.fan_wiki_episode_page") as page:
            adaptation.run_adaptations(AdaptLLM(), KnowledgeStore(store_dir()), [{**self.TR, "source": "ORIGINAL"}], state, NOW)
        page.assert_not_called()


class WebAdaptationTests(KeyEnv):
    SHOW = {"name": "Tokyo Revengers: War of the Three Titans Arc", "source": "MANGA"}

    def op(self, page):
        def opener(req, timeout=0):
            if "api.tavily.com" in req.full_url:
                q = json.loads(req.data)["query"]
                assert q == "Tokyo Revengers: War of the Three Titans Arc episode 10 anime vs manga differences", q
                return Resp(json.dumps({"results": [{"url": "https://example.org/compare", "raw_content": ""}]}).encode())
            if "api.exa.ai" in req.full_url:
                return Resp(json.dumps({"results": []}).encode())
            return Resp(page.encode())
        return opener

    def test_a_comparison_page_is_kept(self):
        page = ("<p>Tokyo Revengers War of the Three Titans episode 10 anime vs manga: the anime changed the order of "
                "two scenes and cut a short flashback that the manga had in chapter 230, and added a new shot.</p>" * 3)
        found = adaptation.web_adaptation(self.SHOW, 10, AIRED, self.op(page))
        self.assertEqual(found["url"], "https://example.org/compare")
        self.assertTrue(found["differences"])

    def test_a_plain_recap_is_not_a_comparison(self):
        page = ("<p>Tokyo Revengers War of the Three Titans episode 10 recap: Mikey fights Kakucho on the roof and "
                "Takemichi arrives just in time to see the end of the battle with everyone watching.</p>" * 3)
        self.assertIsNone(adaptation.web_adaptation(self.SHOW, 10, AIRED, self.op(page)))


# ------------------------------------------------------------------------------------------------ 3. bridge

def media(mid, english, popularity, year, status="FINISHED", studios=(), staff=(), genres=(), tags=(), recs=(),
          relations=(), description=""):
    return {"id": mid, "title": {"english": english, "romaji": english}, "synonyms": [],
            "siteUrl": f"https://anilist.co/anime/{mid}", "popularity": popularity, "status": status, "seasonYear": year,
            "format": "TV", "source": "MANGA", "description": description, "startDate": {"year": year},
            "genres": list(genres), "tags": [{"name": t, "rank": 80, "isMediaSpoiler": False} for t in tags],
            "studios": {"nodes": [{"name": s} for s in studios]},
            "staff": {"edges": [{"role": role, "node": {"id": pid, "name": {"full": name}}} for pid, name, role in staff]},
            "characters": {"nodes": []}, "nextAiringEpisode": None,
            "relations": {"edges": [{"relationType": "SEQUEL", "node": {"id": r}} for r in relations]},
            "recommendations": {"nodes": [{"rating": rating, "mediaRecommendation": {
                "id": r["id"], "title": r["title"], "popularity": r["popularity"], "status": r["status"],
                "seasonYear": r["seasonYear"], "format": "TV"}} for r, rating in recs]}}


BLEACH = media(269, "Bleach", 700000, 2004, studios=["Studio Pierrot"], staff=[(1, "Noriyuki Abe", "Director")],
               genres=["Action", "Adventure", "Supernatural"], tags=["Shounen", "Swordplay", "Demons"],
               description="Ichigo Kurosaki gains the powers of a Soul Reaper.")
NARUTO = media(20, "Naruto", 650000, 2002, studios=["Studio Pierrot"], genres=["Action", "Adventure"],
               tags=["Ninja", "Shounen"])
BC2_OLD = media(97940, "Black Clover", 500000, 2017, relations=[195604], studios=["Studio Pierrot"],
                genres=["Action", "Comedy", "Fantasy"], tags=["Magic", "Shounen"])
BC2 = media(195604, "Black Clover Season 2", 118937, 2026, status="RELEASING", studios=["Studio Pierrot"],
            staff=[(2, "Ayataka Tanemura", "Director"), (1, "Noriyuki Abe", "Chief Director")],
            genres=["Action", "Comedy", "Fantasy", "Supernatural"], tags=["Magic", "Shounen", "Demons"],
            recs=[(BC2_OLD, 300), (BLEACH, 40), (NARUTO, 12)],
            description="Asta, a boy born without magic, aims to become the Wizard King.")


def anilist(by_id, search=None):
    def opener(req, timeout=0):
        assert req.headers.get("User-agent"), "AniList refuses requests without a User-Agent"
        body = json.loads(req.data)
        if "id_in" in body["query"]:
            data = {"Page": {"media": [by_id[i] for i in body["variables"]["ids"] if i in by_id]}}
        else:
            data = {"Media": (search or {}).get(body["variables"]["search"])}
        return Resp(json.dumps({"data": data}).encode())
    return opener


class BridgeTests(unittest.TestCase):
    def test_traits_come_from_the_data(self):
        t = bridge.traits(BLEACH, BC2)
        self.assertEqual(t["recommendations"], 40)
        self.assertEqual(t["studios"], ["Studio Pierrot"])
        self.assertEqual(t["staff"], [("Noriyuki Abe", "Director", "Chief Director")])
        self.assertEqual(t["genres"], ["Action", "Supernatural"])
        self.assertEqual(t["tags"], ["Shounen", "Demons"])
        self.assertTrue(bridge.is_bridge(t))
        self.assertTrue(bridge.same_franchise(BC2_OLD, BC2), "season 1 is not a bridge to season 2")
        self.assertFalse(bridge.same_franchise(BLEACH, BC2))

    def test_desk_pairs_each_airing_show_with_its_best_older_hit(self):
        state = {"shows": [{"anilist_id": 195604, "name": "Black Clover Season 2", "aliases": []}]}
        op = anilist({195604: BC2, 269: BLEACH, 20: NARUTO, 97940: BC2_OLD})
        self.assertEqual(bridge.refresh_bridges(state, NOW, op), {"pairs": 1, "refreshed": True})
        pair = state["bridges"]["pairs"]["195604"]
        self.assertEqual(pair["old"], "Bleach")
        self.assertIn("bridge: loved Bleach? (40 AniList recommendation votes; same studio Studio Pierrot", pair["line"])
        self.assertFalse(bridge.refresh_bridges(state, NOW + timedelta(hours=2), op)["refreshed"], "once a day")
        line = episodes.airing_now({**state, "shows": [{**state["shows"][0], "popularity": 1}]}, NOW)[0]
        self.assertIn("bridge: loved Bleach?", line)

    def test_plan_from_the_airing_show_or_the_older_one(self):
        from pipeline.planner import plan_reel

        d = store_dir()
        episodes.save_state({"shows": [{"anilist_id": 195604, "name": "Black Clover Season 2", "aliases": [],
                                        "last_episode": 10, "last_aired_at": AIRED, "next_episode": 11,
                                        "next_airing_at": AIRED + 7 * 86400, "characters": []}], "episodes": {}}, d)
        op = anilist({195604: BC2, 269: BLEACH, 20: NARUTO, 97940: BC2_OLD}, search={"Bleach": BLEACH})
        for hint, topic in (("Black Clover Season 2", ""), ("", "Loved Bleach? Watch this"), ("Bleach", "")):
            plan = plan_reel(None, "Loved X? Watch This", anime_hint=hint, topic=topic, store=KnowledgeStore(d), opener=op)
            self.assertEqual(plan.anime, "Black Clover Season 2", hint or topic)
            text = " ".join(f["content"] for f in plan.facts)
            self.assertIn("40 users voted Black Clover Season 2 as a recommendation for fans of Bleach", text)
            self.assertIn("both animated by Studio Pierrot", text)
            self.assertIn("Noriyuki Abe worked on both shows: director on Bleach and chief director on Black Clover", text)
            self.assertIn("Bleach first aired in 2004", text)
            self.assertIn("Episode 11 of Black Clover Season 2 airs", text)
            self.assertEqual(len({f["id"] for f in plan.facts}), len(plan.facts))
            self.assertIn("fans of Bleach (2004) -> Black Clover Season 2", plan.context)

    def test_no_real_link_no_bridge(self):
        lonely = media(5, "Lonely Show", 30000, 2026, status="RELEASING", genres=["Drama"])
        d = store_dir()
        episodes.save_state({"shows": [{"anilist_id": 5, "name": "Lonely Show", "aliases": []}], "episodes": {}}, d)
        from pipeline.planner import plan_reel

        with self.assertRaisesRegex(RuntimeError, "no well-known older show"):
            plan_reel(None, "Loved X? Watch This", anime_hint="Lonely Show", store=KnowledgeStore(d),
                      opener=anilist({5: lonely}))


class FormatTests(unittest.TestCase):
    def test_the_writer_knows_both_formats(self):
        from pipeline.writer import FORMAT_GUIDE, guide_for

        for name in ("Anime vs Manga", "Loved X? Watch This"):
            self.assertIn(name, FORMAT_GUIDE)
            self.assertEqual(guide_for(name)["mode"], "fact")


if __name__ == "__main__":
    unittest.main()
