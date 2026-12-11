"""Episode desk (pipeline/episodes.py): the season, the newest episode, its quote-verified facts."""

import io
import json
import tempfile
import unittest
import urllib.error
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

from pipeline import episodes
from pipeline.ingest import KnowledgeStore

NOW = datetime(2026, 12, 11, 0, 0, tzinfo=timezone.utc)
AIRED = int(datetime(2026, 12, 4, 14, 0, tzinfo=timezone.utc).timestamp())  # 23:00 JST, 4 Dec

SUMMARY = ("Maomao learns that the mysterious man connected to the White Lady has resurfaced in the Western Capital, "
           "posing as a servant for Shaoh's foreign traders. Lahan recruits her to attend the upcoming banquets disguised "
           "as a La Clan princess. At the next banquet, Maomao and Lahan meet with the foreign emissary Aylin.")

WIKITEXT = """{{Episode list
| EpisodeNumber   = 57
| EpisodeNumber2  = 9
| Title           = Problems Accumulate
| OriginalAirDate = {{Start date|2026|11|27}}
| ShortSummary    = An older summary that is long enough to count as a summary of the episode before this one, with plenty of words in it for the check that wants two hundred characters at least, so here they are.
| LineColor       = 720058
}}
{{Episode list
| EpisodeNumber   = 58
| EpisodeNumber2  = 10
| Title           = The [[Western Capital]]
| NativeTitle     =
| OriginalAirDate = {{Start date|2026|12|4}}
| Viewers         =
| ShortSummary    = %s<ref>x</ref>
| LineColor       = 720058
}}""" % SUMMARY

MEDIA = {"id": 195516, "title": {"romaji": "Kusuriya no Hitorigoto 3", "english": "The Apothecary Diaries Season 3"},
         "synonyms": [], "siteUrl": "https://anilist.co/anime/195516", "popularity": 122156, "trending": 80,
         "averageScore": 88, "episodes": 12, "status": "RELEASING", "format": "TV", "season": "FALL", "seasonYear": 2026,
         "isAdult": False, "genres": ["Drama", "Mystery"], "nextAiringEpisode": {"episode": 11, "airingAt": AIRED + 7 * 86400},
         "characters": {"nodes": [{"name": {"full": "Maomao"}}]}}


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def opener(req, timeout=0):
    url = req.full_url
    if "anilist" in url:
        q = json.loads(req.data.decode())["query"]
        if "threadComments" in q:
            body = {"data": {"Page": {"threadComments": [
                {"likeCount": 9, "comment": "Gave her even bigger tiddies"},
                {"likeCount": 5, "comment": "Are we sure Basen is alive? I didn't see him this episode"},
                {"likeCount": 1, "comment": "ok"}]}}}
        elif "threads(" in q:
            body = {"data": {"Page": {"threads": [
                {"id": 7, "title": "[Spoilers] The Apothecary Diaries Season 3 - Episode 10 Discussion", "replyCount": 24,
                 "viewCount": 722, "createdAt": AIRED}]}}}
        elif "airingSchedules(airingAt_greater" in q:
            body = {"data": {"Page": {"pageInfo": {"hasNextPage": False},
                                      "airingSchedules": [{"episode": 10, "airingAt": AIRED, "media": MEDIA}]}}}
        elif "mediaId" in q:
            body = {"data": {"Page": {"airingSchedules": [{"episode": 10, "airingAt": AIRED},
                                                          {"episode": 9, "airingAt": AIRED - 7 * 86400}]}}}
        else:
            body = {"data": {"Page": {"media": [MEDIA]}}}
        return Resp(json.dumps(body).encode())
    if "wikipedia.org" in url:
        params = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
        if params.get("list") == "search":
            return Resp(json.dumps({"query": {"search": []}}).encode())
        if params.get("page") == "List of The Apothecary Diaries episodes":
            return Resp(json.dumps({"parse": {"title": params["page"], "wikitext": WIKITEXT}}).encode())
        return Resp(json.dumps({"error": {"code": "missingtitle"}}).encode())
    raise OSError("offline: " + url)


class FakeLLM:
    calls = 0

    def json(self, system, user, **kw):
        FakeLLM.calls += 1
        return {"facts": [
            {"title": "The man returns", "content": "The White Lady's associate resurfaces in the Western Capital.",
             "evidence_quote": "the mysterious man connected to the White Lady has resurfaced in the Western Capital",
             "characters": ["Maomao"], "category": "plot_event", "spoiler_level": "medium", "tags": []},
            {"title": "Invented", "content": "Maomao dies.", "evidence_quote": "Maomao dies in the banquet hall tonight",
             "characters": [], "category": "plot_event", "spoiler_level": "high", "tags": []}]}


class ParsingTests(unittest.TestCase):
    def test_an_empty_field_does_not_swallow_the_summary(self):
        rows = episodes.episode_rows(WIKITEXT)
        self.assertEqual([r["number"] for r in rows], [57, 58])
        self.assertTrue(rows[1]["summary"].startswith("Maomao learns"))
        self.assertNotIn("<ref>", rows[1]["summary"])
        self.assertEqual(rows[1]["title"], "The Western Capital")

    def test_row_is_matched_by_japanese_air_date(self):
        rows = episodes.episode_rows(WIKITEXT)
        self.assertEqual(episodes.pick_row(rows, 10, AIRED)["number"], 58)

    def test_base_name(self):
        self.assertEqual(episodes.base_name("The Apothecary Diaries Season 3"), ("The Apothecary Diaries", 3))
        self.assertEqual(episodes.base_name("Overgeared"), ("Overgeared", None))
        self.assertIn("Black Clover season 2", episodes.page_candidates({"name": "Black Clover Season 2", "aliases": []}))


class DeskTests(unittest.TestCase):
    def setUp(self):
        from unittest import mock

        patcher = mock.patch("time.sleep")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "anime_metadata.json").write_text(json.dumps({"anime": []}))
        FakeLLM.calls = 0

    def test_newest_episode_becomes_verified_facts_once(self):
        store = KnowledgeStore(self.dir)
        report = episodes.run_desk(FakeLLM(), store, now=NOW, opener=opener, directory=self.dir)
        self.assertEqual(report["ingested"], {"The Apothecary Diaries Season 3 ep 10": 1})  # the invented one is dropped
        fact = episodes.episode_facts(store, "The Apothecary Diaries Season 3")[0]
        self.assertTrue(fact["title"].startswith("Ep 10:"))
        self.assertEqual(fact["tags"][:3], ["episode", "ep-10", "aired-2026-12-04"])
        self.assertIn("wikipedia.org", fact["source_url"])
        episodes.run_desk(FakeLLM(), KnowledgeStore(self.dir), now=NOW, opener=opener, directory=self.dir)
        self.assertEqual(FakeLLM.calls, 1)  # told once
        talk = episodes.fan_talk_lines(episodes.load_state(self.dir))
        self.assertEqual(len(talk), 1)
        self.assertIn("Basen is alive", talk[0])
        self.assertNotIn("tiddies", talk[0])  # crude comments never reach the agents
        self.assertIn("24 replies", talk[0])
        lines = episodes.airing_now(episodes.load_state(self.dir), now=NOW)
        self.assertIn("1 verified facts for ep 10", lines[0])
        self.assertIn("ep 11 airs", lines[0])

    def test_envoy_name_is_consistent_in_episode_pack(self):
        season = json.loads((Path("knowledge") / "season.json").read_text())
        self.assertFalse(any("Ayla" in beat for show in season["shows"] for beat in show.get("beats", [])))

        fact_lines = (Path("knowledge") / "the_apothecary_diaries_season_3.jsonl").read_text().splitlines()
        facts = [json.loads(line) for line in fact_lines if line.strip()]
        envoy = [fact for fact in facts if fact["id"] in ("TADS-004", "TADS-005")]
        self.assertEqual(len(envoy), 2)
        for fact in envoy:
            packed = json.dumps(fact)
            self.assertNotIn("Ayla", packed)
            self.assertIn("Aylin", packed)


class ArticleTests(unittest.TestCase):
    def test_meta_sites_are_never_read(self):
        store = KnowledgeStore.__new__(KnowledgeStore)
        self.assertEqual(episodes.ingest_url(FakeLLM(), store, "One Piece", "https://www.instagram.com/p/x"), [])

    def test_quotes_must_be_on_the_page(self):
        d = Path(tempfile.mkdtemp())
        (d / "anime_metadata.json").write_text(json.dumps({"anime": []}))
        page = "<html><p>" + SUMMARY + " The Apothecary Diaries keeps building its Western Capital arc.</p></html>"
        facts = episodes.ingest_url(FakeLLM(), KnowledgeStore(d), "The Apothecary Diaries Season 3",
                                    "https://example.org/recap", episode=10, aired_at=AIRED,
                                    opener=lambda req, timeout=0: Resp(page.encode()))
        self.assertEqual(len(facts), 1)
        self.assertEqual(facts[0]["source_type"], "news")


if __name__ == "__main__":
    unittest.main()


class WebSearchTests(unittest.TestCase):
    """Owner, 11 Dec: Exa + Tavily find recap pages for episodes Wikipedia and the fan wiki have not written up."""

    SHOW = {"name": "The Apothecary Diaries Season 3", "anilist_id": 195516, "aliases": []}

    def _opener(self, pages):
        calls = []

        def op(req, timeout=0):
            calls.append(req.full_url)
            if "api.tavily.com" in req.full_url:
                self.assertEqual(req.headers.get("Authorization"), "Bearer tvly-test")
                return Resp(json.dumps({"results": [
                    {"url": "https://www.facebook.com/x", "content": "blocked"},
                    {"url": "https://example.org/other-show", "raw_content": "Some other show episode 10. " * 20},
                    {"url": "https://example.org/recap", "raw_content": ""}]}).encode())
            if "api.exa.ai" in req.full_url:
                return Resp(json.dumps({"results": []}).encode())
            return Resp(pages.get(req.full_url, "").encode())
        return op, calls

    def setUp(self):
        import os
        self._env = {k: os.environ.pop(k, None) for k in ("TAVILY_API_KEY", "EXA_API_KEY")}
        os.environ["TAVILY_API_KEY"] = "tvly-test"

    def tearDown(self):
        import os
        os.environ.pop("TAVILY_API_KEY", None)
        for k, v in self._env.items():
            if v is not None:
                os.environ[k] = v

    def test_finds_the_recap_and_reads_the_page_itself(self):
        page = "<html><p>The Apothecary Diaries Episode 10 recap. " + SUMMARY + "</p></html>"
        op, calls = self._opener({"https://example.org/recap": page})
        src = episodes.web_episode(self.SHOW, 10, AIRED, op)
        self.assertEqual(src["url"], "https://example.org/recap")
        self.assertIn("Tavily", src["source"])
        self.assertIn("Maomao", src["text"])
        self.assertFalse(any("facebook" in c for c in calls), "Meta's sites are never opened (rule 3)")

    def test_nothing_about_this_episode_means_no_source(self):
        page = "<html><p>The Apothecary Diaries Episode 9 recap. " + SUMMARY + "</p></html>"
        op, _ = self._opener({"https://example.org/recap": page})
        self.assertIsNone(episodes.web_episode(self.SHOW, 10, AIRED, op))

    def test_a_page_named_by_title_is_looked_up(self):
        """Salesforce turns the agents' links into URL_Redacted: they name the page, we find it."""
        notes = "Spoilers ahead. URL_Redacted source: Anime News Network - Overgeared Episode 11 review; keep it fun"
        self.assertEqual(episodes.SOURCE_RE.findall(notes), ["Anime News Network - Overgeared Episode 11 review"])
        op, _ = self._opener({})
        self.assertEqual(episodes.find_page("Anime News Network - Overgeared Episode 11 review", op),
                         "https://example.org/other-show")  # first result that is not a blocked site

    def test_the_named_site_wins_and_a_refused_page_is_read_through_exa(self):
        import os
        os.environ["EXA_API_KEY"] = "exa-test"
        try:
            def op(req, timeout=0):
                if "api.tavily.com" in req.full_url:
                    return Resp(json.dumps({"results": [
                        {"url": "https://tavily.com/knowledge/company/x"},
                        {"url": "https://www.animenewsnetwork.com/encyclopedia/anime/episodes/2026-12-04"},
                        {"url": "https://www.animenewsnetwork.com/review/the-apothecary-diaries/episode-10/.2"}]}).encode())
                if "api.exa.ai/contents" in req.full_url:
                    self.assertEqual(json.loads(req.data)["urls"], ["https://example.org/refused-recap"])
                    return Resp(json.dumps({"results": [{"text": "The Apothecary Diaries Episode 10. " + SUMMARY}]}).encode())
                raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, None)

            url = episodes.find_page("Anime News Network - The Apothecary Diaries Episode 10 review", op)
            self.assertIn("animenewsnetwork.com/", url)
            self.assertNotIn("tavily.com", url)
            d = Path(tempfile.mkdtemp())
            (d / "anime_metadata.json").write_text(json.dumps({"anime": []}))
            facts = episodes.ingest_url(FakeLLM(), KnowledgeStore(d), "The Apothecary Diaries Season 3",
                                        "https://example.org/refused-recap", episode=10, aired_at=AIRED, opener=op)
            self.assertEqual(len(facts), 1, "the page our reader was refused from is read through Exa")
        finally:
            os.environ.pop("EXA_API_KEY", None)

    def test_no_keys_no_search(self):
        import os
        os.environ.pop("TAVILY_API_KEY", None)
        self.assertFalse(episodes.search_available())
        self.assertEqual(episodes.tavily_search("x", NOW.date(), lambda *a, **k: 1 / 0), [])


class EpisodePlanTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "anime_metadata.json").write_text(json.dumps({"anime": []}))

    def store_with_three_facts(self):
        from datetime import datetime as dt

        store = KnowledgeStore(self.dir)
        episodes.run_desk(FakeLLM(), store, now=NOW, opener=opener, directory=self.dir)
        entry = store.anime("The Apothecary Diaries Season 3")
        extra = []
        for i, quote in enumerate(["Lahan recruits her to attend the upcoming banquets disguised as a La Clan princess",
                                   "Maomao and Lahan meet with the foreign emissary Aylin"]):
            extra.append({"id": "TMP-000", "anime": entry["name"], "title": f"Ep 10: beat {i}", "content": quote + ".",
                          "characters": ["Maomao"], "category": "plot_event", "canon_status": "canon",
                          "spoiler_level": "high", "source_url": "https://en.wikipedia.org/wiki/x",
                          "source_type": "encyclopedia", "verified": True, "last_reviewed": "2026-12-11",
                          "evidence_quote": quote, "tags": ["episode", "ep-10", "aired-2026-12-04", f"b{i}"]})
        store.add(entry, extra)
        return store

    def test_breakdown_uses_the_newest_episode_with_its_schedule(self):
        from pipeline.planner import plan_reel

        store = self.store_with_three_facts()
        plan = plan_reel(FakeLLM(), "Episode Breakdown", anime_hint="The Apothecary Diaries Season 3", store=store,
                         opener=opener)
        self.assertEqual(plan.anime, "The Apothecary Diaries Season 3")
        told = [f for f in plan.facts if "episode" in f["tags"]]
        self.assertEqual(len(told), 3)  # high-spoiler beats pass: they are the point of this Reel
        news = [f for f in plan.facts if f["id"].startswith("NEWS-")]
        self.assertEqual([f["id"] for f in news], ["NEWS-001", "NEWS-002"])
        self.assertIn("Episode 11", news[1]["content"])
        self.assertIn("SPOILERS for episode 10", plan.context)
        self.assertEqual(plan.fresh_until, AIRED + 7 * 86400)

    def test_a_format_the_team_invents_is_told_from_the_episode(self):
        """Owner, 11 Dec: the format can come from the material ("It Escalated" for Overgeared ep 11)."""
        from pipeline.planner import plan_reel
        from pipeline.run_reel import spoiler_label

        store = self.store_with_three_facts()
        plan = plan_reel(FakeLLM(), "It Escalated", anime_hint="The Apothecary Diaries Season 3", store=store,
                         opener=opener)
        self.assertEqual(plan.format, "It Escalated")
        self.assertEqual(len([f for f in plan.facts if "episode" in f["tags"]]), 3)
        self.assertEqual(plan.fresh_until, AIRED + 7 * 86400)
        script = {"anime": plan.anime, "caption": "x", "scenes": [{"narration": "x"}]}
        self.assertEqual(spoiler_label(script, "It Escalated", plan.facts), "EP 10 SPOILERS")
        self.assertIn("what happens: ", episodes.airing_now(episodes.load_state(self.dir), NOW)[0])

    def test_no_summary_yet_says_what_to_do(self):
        from pipeline.planner import plan_reel

        store = KnowledgeStore(self.dir)
        with self.assertRaisesRegex(RuntimeError, "recap link"):
            plan_reel(FakeLLM(), "Episode Breakdown", anime_hint="The Apothecary Diaries Season 3", store=store,
                      opener=lambda req, timeout=0: (_ for _ in ()).throw(OSError("offline")))

    def test_spoiler_label_and_caption(self):
        from pipeline.run_reel import spoiler_label

        script = {"anime": "Blue Box Season 2", "caption": "What a confession.", "scenes": [{"narration": "x"}]}
        facts = [{"tags": ["episode", "ep-9"]}, {"tags": ["episode", "ep-8"]}, {"tags": ["news"]}]
        self.assertEqual(spoiler_label(script, "Episode Breakdown", facts), "EP 9 SPOILERS")
        self.assertEqual(script["scenes"][0]["fx"], [{"fx": "label", "text": "EP 9 SPOILERS"}])
        self.assertTrue(script["caption"].startswith("⚠️ Spoilers: Blue Box Season 2 Episode 9\n"))
        self.assertIsNone(spoiler_label({"scenes": [{}]}, "Backstory", facts))


class FallbackPickTests(unittest.TestCase):
    def test_nobody_planned_means_the_newest_told_episode_not_in_the_bank(self):
        from unittest import mock

        from pipeline import run_reel

        state = {"shows": [
            {"name": "Black Clover Season 2", "latest_facts": 6, "told_episode": 10, "last_episode": 10,
             "last_aired_at": 100, "popularity": 118000},
            {"name": "Blue Box Season 2", "latest_facts": 5, "told_episode": 9, "last_episode": 9,
             "last_aired_at": 200, "popularity": 57000},
            {"name": "Overgeared", "latest_facts": 0, "told_episode": None, "last_episode": 11,
             "last_aired_at": 300, "popularity": 85000}]}
        with mock.patch("pipeline.episodes.load_state", return_value=state):
            self.assertEqual(run_reel.current_season_pick([]), "Blue Box Season 2")
            self.assertEqual(run_reel.current_season_pick(["Blue Box Season 2"]), "Black Clover Season 2")
            self.assertIsNone(run_reel.current_season_pick(["Blue Box Season 2", "Black Clover Season 2"]))
