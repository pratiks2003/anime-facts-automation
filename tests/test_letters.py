"""The Unsent letter Reel: spec checks, form catalogue, songs, the writer/critic loop, timing, pictures, and every
form + layout built in a real browser (skipped where no browser is installed)."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
FACTS = ["NAR-001", "NAR-002", "NAR-003"]


def letter_json(**over):
    d = {"title": "The letter Jiraiya never sent", "from": "Jiraiya", "to": "Naruto", "signature": "— Jiraiya",
         "kind": "unsent", "form": "letter", "layout": 1,
         "lines": [{"text": "Dear Naruto,", "emotion": "warm", "character": "Jiraiya", "moment": "Jiraiya smiling",
                    "fact_ids": []},
                   {"text": "Your name came from the hero of my first book.", "say": "Your name came from <sigh> the hero of my first book.",
                    "emotion": "quiet", "character": "Naruto Uzumaki", "moment": "young Naruto", "fact_ids": ["NAR-001"]},
                   {"text": "He is. He's you.", "emotion": "proud, breaking", "fact_ids": ["NAR-002"]}],
         "voice": {"gender": "male", "age": "older", "pitch": "low", "accent": "any", "words": "gravelly warm"},
         "songs": [{"title": "Blue Bird", "artist": "Ikimono-gakari"}], "music_mood": "bittersweet",
         "caption": "Jiraiya's letter to Naruto\nWhat would you say back?", "hashtags": ["naruto", "#jiraiya"],
         "first_comment": "He knew all along.", "youtube_title": "The letter Jiraiya never sent | Naruto"}
    d.update(over)
    return d


class SpecTest(unittest.TestCase):
    def test_only_a_letter_too_long_even_read_fast_is_sent_back(self):
        """Owner, 13 Dec: no word limit as long as it is fast-paced; only past a minute even at the fastest read."""
        from video.letters.spec import LetterError, normalise

        long_line = {"text": "I kept every word you said that night and I still do not know what to do with them.",
                     "emotion": "quiet", "fact_ids": []}
        with self.assertRaises(LetterError) as ctx:
            normalise(json.dumps(letter_json(lines=[dict(long_line, fact_ids=["NAR-001"])] * 8)), FACTS)
        self.assertIn("past a minute", str(ctx.exception))
        letter, _ = normalise(json.dumps(letter_json(lines=[dict(long_line, fact_ids=["NAR-001"])] * 6)), FACTS)
        self.assertGreater(len(letter["lines"]), 5, "~120 words: usable, read faster")

    def test_a_long_letter_the_critic_passes_is_used_as_it_is(self):
        """Owner, 13 Dec: "I don't care [about the word limit] as long as the reel is a little fast-paced": length alone
        never sends a letter back (it is read faster); the critic judges the pace."""
        from pipeline.letter_reel import write_letter

        line = {"text": "I kept every word you said that night and I still do not know what to do with them.",
                "emotion": "quiet", "fact_ids": ["NAR-001"]}
        sent = []

        drafts = [letter_json(lines=[line] * 6), letter_json()]

        class SF:
            n = 0

            def apex_post(self, path, body):
                sent.append(body)
                if body["task"] == "review":
                    return {"text": json.dumps({"pass": True, "facts_ok": True, "score": 8.5, "problems": []})}
                draft = drafts[min(self.n, len(drafts) - 1)]
                self.n += 1
                return {"text": json.dumps(draft)}

        letter, review, calls = write_letter(SF(), {"anime": "Naruto", "facts": []}, FACTS, [])
        self.assertEqual(len(letter["lines"]), 6, "the long letter the critic passed")
        self.assertEqual(review["attempts"], {"writer": 1, "critic": 1, "revisions": 0})

    def test_a_good_letter_reads_clean(self):
        from video.letters.spec import brief_of, caption_text, normalise

        letter, notes = normalise(json.dumps(letter_json()), FACTS)
        self.assertEqual(notes, [])
        self.assertEqual(letter["form"], "letter")
        self.assertEqual(letter["lines"][1]["say"], "Your name came from <sigh> the hero of my first book.")
        self.assertEqual(letter["hashtags"], ["#naruto", "#jiraiya"])
        self.assertIn("#naruto #jiraiya", caption_text(letter))
        brief = brief_of(letter)
        self.assertEqual((brief["gender"], brief["pitch"]), ("male", "low"))
        self.assertEqual(brief["character"], "Jiraiya", "the name goes to the one-time voice design (owner, 12 Dec)")
        self.assertNotIn("Jiraiya", brief["words"], "never in the library words or the per-line style")

    def test_refuses_what_would_be_wrong_on_screen_or_untrue(self):
        from video.letters.spec import LetterError, normalise

        cases = {
            "cites facts": letter_json(lines=[dict(l, fact_ids=["NAR-999"]) for l in letter_json()["lines"]]),
            "no line cites": letter_json(lines=[dict(l, fact_ids=[]) for l in letter_json()["lines"]]),
            "characters; at most": letter_json(lines=letter_json()["lines"][:2] + [{"text": "x " * 70, "fact_ids": ["NAR-001"]}]),
            "not one the editor": letter_json(form="hologram"),
            "title is": letter_json(title="A title far far too long to read in one single second on a phone"),
            "lines; a letter": letter_json(lines=letter_json()["lines"][:2]),
            "signature": letter_json(signature=""),
        }
        for why, d in cases.items():
            with self.assertRaises(LetterError, msg=why) as ctx:
                normalise(d, FACTS)
            self.assertIn(why, str(ctx.exception))

    def test_mechanical_repairs(self):
        from video.letters.spec import normalise

        d = letter_json(layout=7, lines=[dict(l, kind="system") for l in letter_json()["lines"]])
        d["lines"][2]["say"] = "Something else entirely <whisper>"
        letter, notes = normalise(d, FACTS)
        self.assertEqual(letter["layout"], 1)                       # 7 % 3
        self.assertTrue(all(l["kind"] == "" for l in letter["lines"]), "system popups only in the system form")
        self.assertEqual(letter["lines"][2]["say"], "He is. He's you.", "the voice says what the screen shows")
        letter, notes = normalise(letter_json(layout=1), FACTS, avoid_frames=["letter/1"])
        self.assertEqual(letter["layout"], 0)
        self.assertTrue(any("last Reel" in n for n in notes))

    def test_recent_frames(self):
        from video.letters.spec import recent_frames

        rows = [{"Script_JSON__c": json.dumps({"form": "ema", "layout": 2})}, {"Script_JSON__c": "{}"}, {"Script_JSON__c": "x"}]
        self.assertEqual(recent_frames(rows), ["ema/2"])


class NotATemplateTest(unittest.TestCase):
    """Owner, 12 Dec plan: every Reel clearly different (YouTube reviews the channel as a whole), Kon's own line."""

    def test_every_kind_is_explained_to_the_writer(self):
        from video.letters.catalog import KIND_NOTES, KINDS

        self.assertEqual(set(KINDS), set(KIND_NOTES))
        for k in ("apology", "warning", "goodbye", "future self", "thank you"):
            self.assertIn(k, KINDS)
        self.assertTrue(all(len(k) <= 20 for k in KINDS), "spec keeps 20 characters of kind")

    def test_kon_line_is_kept_short(self):
        from video.letters.spec import KON_CHARS, normalise

        letter, _ = normalise(json.dumps(letter_json(kon="This one was heavier than it looks. " * 4)), FACTS)
        self.assertLessEqual(len(letter["kon"]), KON_CHARS)
        letter, _ = normalise(json.dumps(letter_json()), FACTS)
        self.assertEqual(letter["kon"], "", "optional")

    def test_kon_line_reaches_the_page(self):
        from video.letters.preview import fake_voice
        from video.letters.render import page_config, plan_timing

        letter = dict(letter_json(kon="He'll write another."), anime="Naruto")
        letter["lines"] = [dict(l, pic=0) for l in letter["lines"]]
        v = fake_voice(letter, 3.0)
        cfg = page_config(letter, [{"path": "/tmp/x.jpg", "size": [100, 100]}], v, plan_timing(letter, v), seed=1)
        self.assertEqual(cfg["kon"], "He'll write another.")
        self.assertIn("cfg.kon", (ROOT / "video/letters/kon.js").read_text())

    def test_writer_and_critic_see_how_recent_letters_opened_and_ended(self):
        from pipeline.letter_reel import recent_letters

        script = {"from": "Lishu", "to": "Maomao", "kind": "unsent", "form": "ema", "layout": 1, "anime": "AD",
                  "opening": "From The Apothecary Diaries: Lishu wrote this.", "kon": "Heavy one.",
                  "lines": [{"text": "The lion was not the worst part.", "emotion": "shaky"},
                            {"text": "Thank you.", "emotion": "soft"}]}

        class SF:
            def query(self, q):
                self.q = q
                return [{"External_Id__c": "Q-1", "Script_JSON__c": json.dumps(script), "Status__c": "Published"}]

        sf = SF()
        r = recent_letters(sf)[0]
        self.assertIn("LIMIT 11", sf.q, "the last 10")
        self.assertEqual((r["first_line"], r["last_line"], r["kon"]), ("The lion was not the worst part.", "Thank you.", "Heavy one."))
        self.assertEqual(r["feelings"], ["shaky", "soft"])
        self.assertTrue(r["opening"])

    def test_prompts_ask_for_a_letter_unlike_recent(self):
        w = (ROOT / "force-app/main/default/genAiPromptTemplates/Insta_Letter_Writer.genAiPromptTemplate-meta.xml").read_text()
        c = (ROOT / "force-app/main/default/genAiPromptTemplates/Insta_Letter_Critic.genAiPromptTemplate-meta.xml").read_text()
        self.assertIn("NOT A TEMPLATE", w)
        self.assertIn("&quot;kon&quot;: str", w)
        self.assertIn("- fresh:", c)


class LetterMusicTest(unittest.TestCase):
    """Owner, 12 Dec: "make sure the bg music is nice and gives the feel"; 9 letters went out silent when every
    emotional track had been used lately."""

    def test_a_used_up_mood_falls_to_the_nearest_feeling(self):
        from unittest import mock

        from pipeline import letter_reel

        index = {"music_release": "music-library", "music": [
            {"id": "t1", "key": "tender", "title": "Soft One", "file": "a.mp3"},
            {"id": "w1", "key": "warm", "title": "Warm One", "file": "b.mp3"},
            {"id": "b1", "key": "battle", "title": "Drums", "file": "c.mp3"}]}
        with mock.patch("video.audio_library.load_index", return_value=index), \
                mock.patch("video.audio_library.fetch", side_effect=lambda e, tag, cache: Path("/tmp") / e["file"]):
            got = letter_reel.library_music("tender", "seed", Path("/tmp"), ["Soft One - x"])
            self.assertEqual(got.title, "Warm One", "a fresh warm track, not the tender one heard last week")
            got = letter_reel.library_music("romantic", "seed", Path("/tmp"), [])
            self.assertEqual(got.title, "Soft One", "romantic is played as tender")

    def test_the_writer_is_offered_letter_moods(self):
        from pipeline.letter_reel import LIBRARY_MOODS, NEAR_MOODS

        for m in ("tender", "bittersweet", "sad", "warm", "nostalgic", "hopeful", "tense"):
            self.assertIn(m, LIBRARY_MOODS)
        self.assertNotIn("phonk", LIBRARY_MOODS, "no trap beat under a letter")
        self.assertTrue(all(n in LIBRARY_MOODS for v in NEAR_MOODS.values() for n in v))


class StudioRetryTest(unittest.TestCase):
    def test_a_template_being_deployed_is_waited_out(self):
        """13 Dec: a Reel failed because it called the writer while its prompt was being deployed."""
        from unittest import mock

        from pipeline import letter_reel

        class SF:
            calls = 0

            def apex_post(self, path, body):
                self.calls += 1
                if self.calls < 3:
                    raise RuntimeError('HTTP 500 {"error":"ConnectApi.ConnectApiException: No active template version"}')
                return {"text": "ok"}

        sf = SF()
        with mock.patch.object(letter_reel, "STUDIO_WAIT", 0):
            self.assertEqual("ok", letter_reel.studio(sf, {}))
        self.assertEqual(3, sf.calls)

        class Down:
            def apex_post(self, path, body):
                raise RuntimeError("HTTP 500 something else")

        with self.assertRaises(RuntimeError):
            letter_reel.studio(Down(), {})


class FallbackLengthTest(unittest.TestCase):
    def test_the_best_scored_letter_wins_whatever_its_length(self):
        """Owner, 13 Dec: length is not judged, only pace (the critic's score)."""
        from pipeline.letter_reel import write_letter

        long_line = {"text": "I kept every word you said that night and I still do not know what to do with them.",
                     "emotion": "quiet", "fact_ids": ["NAR-001"]}
        drafts = [letter_json(lines=[long_line] * 6), letter_json()]
        scores = [6.5, 6.4]

        class SF:
            n = 0

            def apex_post(self, path, body):
                if body["task"] == "review":
                    sc = scores[min(self.n - 1, 1)]
                    return {"text": json.dumps({"pass": False, "facts_ok": True, "score": sc, "problems": []})}
                d = drafts[min(self.n, 1)]
                self.n += 1
                return {"text": json.dumps(d)}

        letter, review, calls = write_letter(SF(), {"anime": "Naruto", "facts": []}, FACTS, [])
        self.assertEqual(len(letter["lines"]), 6, "the long letter scored 6.5 beats the short one at 6.4")


class SearchWordsTest(unittest.TestCase):
    """Owner, 12 Dec: "in description are we using the seo keywords?"."""

    def test_youtube_gets_the_writers_description_tags_and_three_hashtags(self):
        from pipeline.letter_reel import youtube_meta
        from video.letters.spec import normalise

        letter, _ = normalise(json.dumps(letter_json(
            hashtags=["#naruto", "#jiraiya", "#narutoshippuden", "#anime"],
            youtube_description="Naruto Shippuden: the letter Jiraiya never sent Naruto.",
            keywords=["naruto shippuden", "jiraiya", "jiraiya naruto letter"])), FACTS)
        meta = youtube_meta(letter)
        self.assertTrue(meta["description"].startswith("Naruto Shippuden: the letter"))
        self.assertTrue(meta["description"].endswith("#naruto #jiraiya #narutoshippuden"), "three hashtags by the title")
        self.assertEqual(meta["tags"], ["naruto shippuden", "jiraiya", "jiraiya naruto letter"])
        from integrations.youtube import shorts_metadata

        snippet = shorts_metadata("caption", "Naruto", meta)["snippet"]
        self.assertEqual(snippet["tags"], meta["tags"])
        self.assertIn("Jiraiya never sent", snippet["description"])

    def test_without_them_the_caption_is_used_as_before(self):
        from pipeline.letter_reel import youtube_meta
        from video.letters.spec import normalise

        letter, _ = normalise(json.dumps(letter_json()), FACTS)
        self.assertEqual(set(youtube_meta(letter)), {"title"})

    def test_kon_signature_is_not_doubled(self):
        from video.letters.spec import normalise

        letter, _ = normalise(json.dumps(letter_json(kon="Same fish on the plate. Different table, I hope. — Kon")), FACTS)
        self.assertEqual(letter["kon"], "Same fish on the plate. Different table, I hope.")


class CatalogTest(unittest.TestCase):
    def test_catalogue_matches_the_page(self):
        from video.letters import catalog

        js = (ROOT / "video/letters/forms.js").read_text() + (ROOT / "video/letters/forms_more.js").read_text()
        layouts = catalog.page_layouts()
        self.assertEqual(len(layouts), 23, "the owner's 23 forms (12 Dec)")
        self.assertEqual(layouts, {f["name"]: f["layouts"] for f in catalog.FORMS})
        self.assertEqual(set(catalog.INTRO), set(layouts))
        for name in layouts:
            self.assertRegex(js, rf"\n  {name}\(stage, C\)", f"forms.js builds {name}")

    def test_prompt_templates_exist_and_take_the_request(self):
        for name in ("Insta_Letter_Writer", "Insta_Letter_Critic", "Insta_Song_Scout"):
            xml = (ROOT / f"force-app/main/default/genAiPromptTemplates/{name}.genAiPromptTemplate-meta.xml").read_text()
            self.assertIn("{!$Input:request}", xml)
            self.assertRegex(xml, "Claude55Sonnet|DefaultGPT54", "a model the org has: Claude or GPT (writer, 12 Dec)")
        perm = (ROOT / "force-app/main/default/permissionsets/InstaAgent_Integration.permissionset-meta.xml").read_text()
        self.assertIn("<apexClass>LetterStudioResource</apexClass>", perm)


class SongsTest(unittest.TestCase):
    PAGES = [{"n": 1, "url": "https://x", "title": "Top edit songs", "text": "This month edits use Blue Bird by Ikimono-gakari "
                                                                             "and Die With A Smile by Lady Gaga and Bruno Mars."}]

    def test_only_songs_the_page_names_survive(self):
        from pipeline.songs import verified

        rows = [{"title": "Blue Bird", "artist": "Ikimono-gakari", "moods": ["nostalgic", "jazz"], "page": 1},
                {"title": "Die With A Smile", "artist": "Lady Gaga", "page": 1},
                {"title": "Unravel", "artist": "TK", "page": 1},                 # not on the page: invented
                {"title": "Blue Bird", "artist": "Ikimono-gakari", "page": 1}]   # duplicate
        out = verified(rows, self.PAGES)
        self.assertEqual([s["title"] for s in out], ["Blue Bird", "Die With A Smile"])
        self.assertEqual(out[0]["moods"], ["nostalgic"])

    def test_instagram_match_is_exact(self):
        from pipeline.songs import exact, licensed

        self.assertTrue(exact({"title": "Blue Bird", "display_artist": "Ikimono-gakari"}, "Blue Bird", "Ikimono-gakari"))
        self.assertTrue(exact({"title": "Blue Bird (Slowed)", "display_artist": "ikimono gakari"}, "Blue Bird", "Ikimono-gakari"))
        self.assertFalse(exact({"title": "Blue Birds Fly", "display_artist": "Someone"}, "Blue Bird", "Ikimono-gakari"))
        self.assertFalse(exact({"title": "Blue Bird", "display_artist": "Cover Band"}, "Blue Bird", "Ikimono-gakari"))

        class IG:
            calls = []

            def search_audio(self, q, audio_type="music"):
                self.calls.append(q)
                if audio_type != "music":
                    return []
                if q == "LiSA":   # the artist search finds the song the title search missed
                    return [{"audio_id": "7", "title": "Gurenge", "display_artist": "LiSA", "duration_in_ms": 200000}]
                return [{"audio_id": "9", "title": "Die With A Smile", "display_artist": "Lady Gaga, Bruno Mars",
                         "duration_in_ms": 250000}] if "Smile" in q else []

        ig = IG()
        hit = licensed(ig, [{"title": "Gurenge", "artist": "LiSA"}, {"title": "Die With A Smile", "artist": "Lady Gaga"}])
        self.assertEqual(hit["audio_id"], "9")
        self.assertEqual(ig.calls, ["Gurenge LiSA", "Gurenge", "Die With A Smile Lady Gaga"],
                         "each of the writer's songs by title + artist, then title; stops at the first the writer picked")

        ig = IG(); ig.calls = []
        hit = licensed(ig, [{"title": "Gurenge", "artist": "LiSA"}])
        self.assertEqual(hit["audio_id"], "7", "the artist search finds the song the title searches missed")
        self.assertEqual(ig.calls, ["Gurenge LiSA", "Gurenge", "LiSA"])

        ig = IG(); ig.calls = []
        hit = licensed(ig, [{"title": "Blue Bird", "artist": "Ikimono-gakari"}], [{"title": "Die With A Smile", "artist": "Lady Gaga"}])
        self.assertEqual(hit["audio_id"], "9", "the scout's other songs are searched when the writer's pick is missing")
        self.assertEqual(ig.calls[:3], ["Blue Bird Ikimono-gakari", "Blue Bird", "Ikimono-gakari"])

        ig = IG(); ig.calls = []
        self.assertIsNone(licensed(ig, [{"title": "Blue Bird", "artist": "Ikimono-gakari"}], max_searches=2))
        self.assertEqual(len(ig.calls), 3, "2 licensed searches, then one fan-upload search")

    def test_licensed_cover_before_a_fan_upload(self):
        from pipeline.songs import is_cover, licensed

        self.assertTrue(is_cover({"title": "Shinunoga E-Wa (Piano Version)", "duration_in_ms": 120000}, "Shinunoga E-Wa", "Fujii Kaze"))
        self.assertFalse(is_cover({"title": "Iris", "duration_in_ms": 120000}, "Iris", "The Goo Goo Dolls"), "same title only")
        self.assertFalse(is_cover({"title": "Iris Morning Light", "duration_in_ms": 120000}, "Iris", "The Goo Goo Dolls"))
        self.assertFalse(is_cover({"title": "Shinunoga E-Wa Piano", "duration_in_ms": 20000}, "Shinunoga E-Wa", "Fujii Kaze"))

        class IG:
            fan = 0

            def search_audio(self, q, audio_type="music"):
                if audio_type != "music":
                    self.fan += 1
                    return [{"audio_id": "f", "title": q, "duration_in_ms": 60000}]
                if "Shinunoga" in q:
                    return [{"audio_id": "c", "title": "Shinunoga E-Wa (Piano Cover)", "display_artist": "Piano Tribute",
                             "duration_in_ms": 150000}]
                return []

        ig = IG()
        hit = licensed(ig, [{"title": "Iris", "artist": "The Goo Goo Dolls"}, {"title": "Shinunoga E-Wa", "artist": "Fujii Kaze"}])
        self.assertEqual(hit["audio_id"], "c")
        self.assertEqual(hit["cover_of"], "Shinunoga E-Wa")
        self.assertEqual(ig.fan, 0, "a licensed cover needs no fan-upload search")

    def test_a_fan_clip_must_be_the_song(self):
        """Test Reel, 12 Dec: "KING CHVSE - Nebula and Iris" was taken for "Iris" by The Goo Goo Dolls."""
        from pipeline.songs import is_fan_clip

        self.assertFalse(is_fan_clip({"title": "KING CHVSE - Nebula and Iris"}, "Iris", "The Goo Goo Dolls"))
        self.assertTrue(is_fan_clip({"title": "Iris (slowed)"}, "Iris", "The Goo Goo Dolls"))
        self.assertTrue(is_fan_clip({"title": "sad edit - Iris - Goo Goo Dolls"}, "Iris", "The Goo Goo Dolls"))
        self.assertTrue(is_fan_clip({"title": "Shinunoga E-Wa | Fujii Kaze | lyrics"}, "Shinunoga E-Wa", "Fujii Kaze"))
        self.assertFalse(is_fan_clip({"title": "washing machine heart without Music 🎀"}, "Washing Machine Heart", "Mitski"))
        self.assertFalse(is_fan_clip({"title": "IRIS in ITALIANO"}, "Iris", "The Goo Goo Dolls"))
        self.assertFalse(is_fan_clip({"title": "Iris acapella"}, "Iris", "The Goo Goo Dolls"))

    def test_fan_upload_of_30_seconds_when_not_licensed(self):
        """Owner, 12 Dec: "use fan uploads if 30s+, else licensed ... out of 6 if any are 30s or longer"."""
        from pipeline.songs import licensed

        class IG:
            def search_audio(self, q, audio_type="music"):
                if audio_type == "music":
                    return [{"audio_id": "1", "title": "With You", "display_artist": "Asian Sound Machine", "duration_in_ms": 90000}]
                if q == "Shinunoga E-Wa":
                    return [{"audio_id": "2", "title": "Shinunoga E-Wa (Acapella)", "duration_in_ms": 12700, "ig_username": "a"},
                            {"audio_id": "3", "title": "Shinunoga E-Wa | Fujii Kaze | lyrics", "duration_in_ms": 34000, "ig_username": "b"}]
                if q == "Iris":
                    return [{"audio_id": "4", "title": "Iris edit", "duration_in_ms": 60000, "ig_username": "c"}]
                return []

        picks = [{"title": "Shinunoga E-Wa", "artist": "Fujii Kaze"}, {"title": "Iris", "artist": "The Goo Goo Dolls"}]
        hit = licensed(IG(), picks)
        self.assertEqual(hit["audio_id"], "3", "the first pick's clip of 30 s or longer, never the 13 s one")
        self.assertEqual(hit["fan_upload"], "b")
        hit = licensed(IG(), [{"title": "Shinunoga E-Wa", "artist": "Fujii Kaze"}][:0] + [{"title": "Washing Machine Heart", "artist": "Mitski"}])
        self.assertIsNone(hit, "no fan clip and nothing licensed: the Reel keeps its library music")

    def test_scout_keeps_a_fresh_list_and_stores_proven_songs(self):
        from datetime import datetime, timezone

        from pipeline import songs

        class SF:
            def __init__(self, stored=None):
                self.stored, self.put, self.posts = stored, None, []

            def query(self, q):
                return [{"Value__c": json.dumps(self.stored)}] if self.stored else []

            def upsert(self, obj, key, val, fields):
                self.put = json.loads(fields["Value__c"])

            def apex_post(self, path, body):
                self.posts.append(body)
                return {"text": json.dumps({"songs": [{"title": "Blue Bird", "artist": "Ikimono-gakari", "page": 1}]})}

        fresh = SF({"fetched_at": datetime.now(timezone.utc).isoformat(), "songs": [{"title": "A"}]})
        self.assertEqual(songs.scout(fresh, engines=[lambda q, s: 1 / 0]), [{"title": "A"}])
        self.assertEqual(fresh.posts, [])
        old = SF()
        engine = lambda q, since: [{"url": "https://x", "title": "t", "text": self.PAGES[0]["text"] * 3}]
        out = songs.scout(old, engines=[engine])
        self.assertEqual(out[0]["title"], "Blue Bird")
        self.assertEqual(old.posts[0]["task"], "songs")
        self.assertEqual(old.put["songs"][0]["artist"], "Ikimono-gakari")


class WriterLoopTest(unittest.TestCase):
    def test_writes_reviews_revises(self):
        from pipeline.letter_reel import write_letter

        replies = [json.dumps(letter_json(title="")),                                   # unusable: revised
                   json.dumps(letter_json()),
                   json.dumps({"pass": False, "facts_ok": True, "score": 6.5, "problems": [{"line": 2, "issue": "flat"}]}),
                   json.dumps(letter_json(title="What Jiraiya never told Naruto")),
                   json.dumps({"pass": True, "facts_ok": True, "score": 8.4, "problems": []})]
        sent = []

        class SF:
            def apex_post(self, path, body):
                sent.append(body)
                return {"text": replies.pop(0)}

        letter, review, calls = write_letter(SF(), {"anime": "Naruto", "facts": []}, FACTS, [])
        self.assertEqual(letter["title"], "What Jiraiya never told Naruto")
        self.assertEqual(review["score"], 8.4)
        self.assertEqual([b["task"] for b in sent], ["write", "revise", "review", "revise", "review"])
        self.assertEqual(sent[3]["notes"]["problems"][0]["issue"], "flat", "the critic's notes reach the writer")

    def test_a_hung_revision_keeps_the_best_letter(self):
        """Actions, 12 Dec: Salesforce did not answer the 4th call for 600 s and the whole Reel failed, with a usable
        letter (facts confirmed, 7.4) already in hand."""
        from pipeline.letter_reel import write_letter

        replies = [json.dumps(letter_json()), json.dumps({"pass": False, "facts_ok": True, "score": 7.4, "problems": []})]

        class SF:
            def apex_post(self, path, body):
                if not replies:
                    raise TimeoutError("The read operation timed out")
                return {"text": replies.pop(0)}

        letter, review, calls = write_letter(SF(), {"anime": "Naruto", "facts": []}, FACTS, [])
        self.assertEqual(review["score"], 7.4)
        self.assertEqual(calls, 2)

        class Down:
            def apex_post(self, path, body):
                raise TimeoutError("The read operation timed out")

        with self.assertRaises(TimeoutError, msg="no letter at all: the run fails as before"):
            write_letter(Down(), {"anime": "Naruto", "facts": []}, FACTS, [])

    def test_never_ships_unconfirmed_facts(self):
        from pipeline.letter_reel import write_letter

        class SF:
            def apex_post(self, path, body):
                return {"text": json.dumps(letter_json()) if body["task"] != "review" else
                        json.dumps({"pass": False, "facts_ok": False, "score": 9, "problems": []})}

        with self.assertRaises(RuntimeError):
            write_letter(SF(), {"anime": "Naruto", "facts": []}, FACTS, [])

        class Quoted(SF):
            def apex_post(self, path, body):
                return {"text": json.dumps(letter_json()) if body["task"] != "review" else json.dumps(
                    {"pass": True, "facts_ok": True, "score": 9, "problems": [
                        {"line": 2, "kind": "fact", "unsupported": "in the rain", "issue": "not in the facts"}]})}

        with self.assertRaises(RuntimeError, msg="quoted unsupported words block the letter, whatever facts_ok says"):
            write_letter(Quoted(), {"anime": "Naruto", "facts": []}, FACTS, [])

    def test_a_fact_note_that_quotes_nothing_does_not_block(self):
        from pipeline.letter_reel import write_letter

        class SF:
            def apex_post(self, path, body):
                return {"text": json.dumps(letter_json()) if body["task"] != "review" else json.dumps(
                    {"pass": True, "facts_ok": False, "score": 8.2, "problems": [
                        {"line": 4, "kind": "fact", "issue": "BCS-001 supports this, so the fact holds"},
                        {"line": 2, "kind": "fact", "unsupported": "kept their distance", "severity": "stretch",
                         "issue": "the facts say unsettled"}]})}

        letter, review, calls = write_letter(SF(), {"anime": "Naruto", "facts": []}, FACTS, [])
        self.assertTrue(review["facts_ok"])
        self.assertTrue(review["pass"])
        self.assertEqual(calls, 2, "passes at once: true facts, score 8.2")

    def test_invented_quote_overrules_facts_ok_and_full_feedback_is_kept(self):
        from pipeline.letter_reel import LetterReviewError, write_letter

        raw = {"pass": True, "facts_ok": True, "score": 9.5, "problems": [
            {"line": 2, "kind": "fact", "claim_type": "fact", "unsupported": "he waited in the hospital",
             "severity": "invented", "issue": "the supplied facts do not show this"}]}

        class SF:
            def apex_post(self, path, body):
                return {"text": json.dumps(letter_json()) if body["task"] != "review" else json.dumps(raw)}

        with self.assertRaises(LetterReviewError) as ctx:
            write_letter(SF(), {"anime": "Naruto", "facts": []}, FACTS, [])
        report = ctx.exception.report
        self.assertEqual(report["attempts"], {"writer": 4, "critic": 4, "revisions": 3})
        self.assertEqual(len(report["history"]), 4)
        self.assertTrue(report["history"][0]["feedback"]["facts_ok"], "the original critic response is preserved")
        self.assertIn("he waited in the hospital", report["history"][0]["raw"])

    def test_feelings_and_stretches_do_not_become_invented_facts(self):
        from pipeline.letter_reel import critic_facts_ok

        self.assertFalse(critic_facts_ok({"facts_ok": True}), "a missing problems array is unchecked")
        self.assertTrue(critic_facts_ok({"facts_ok": False, "problems": [
            {"kind": "fact", "claim_type": "feeling", "unsupported": "I missed you", "severity": "invented"}]}))
        self.assertTrue(critic_facts_ok({"facts_ok": False, "problems": [
            {"kind": "fact", "claim_type": "fact", "unsupported": "in a hospital bed", "severity": "stretch"}]}))
        self.assertFalse(critic_facts_ok({"facts_ok": True, "problems": [
            {"kind": "fact", "unsupported": "", "issue": "this detail is not supported by the facts"}]}))

    def test_critic_false_is_not_overridden_by_a_high_score(self):
        from pipeline.letter_reel import write_letter

        class SF:
            def apex_post(self, path, body):
                return {"text": json.dumps(letter_json()) if body["task"] != "review" else
                        json.dumps({"pass": False, "facts_ok": True, "score": 9.5, "problems": []})}

        letter, review, calls = write_letter(SF(), {"anime": "Naruto", "facts": []}, FACTS, [])
        self.assertFalse(review["pass"])
        self.assertEqual(review["score"], 9.5)
        self.assertEqual(review["attempts"]["critic"], 4)


class LastResortTest(unittest.TestCase):
    def test_only_the_invented_lines_are_cut(self):
        from pipeline.letter_reel import drop_invented_lines

        letter = letter_json(lines=letter_json()["lines"] + [
            {"text": "You fell asleep on my shoulder in the rain.", "emotion": "soft", "fact_ids": ["NAR-003"]},
            {"text": "I kept every page.", "emotion": "quiet", "fact_ids": []}])
        review = {"problems": [{"line": 4, "kind": "fact", "unsupported": "fell asleep on my shoulder", "severity": "invented"},
                               {"line": 2, "kind": "fact", "unsupported": "the hero", "severity": "stretch"}]}
        kept = drop_invented_lines(letter, review)
        self.assertEqual([l["text"] for l in kept["lines"]],
                         ["Dear Naruto,", "Your name came from the hero of my first book.", "He is. He's you.", "I kept every page."])
        self.assertIsNone(drop_invented_lines(letter, {"problems": [{"line": 0, "kind": "fact", "unsupported": "x"}]}),
                          "a wrong caption cannot be fixed by cutting lines")
        self.assertIsNone(drop_invented_lines(letter_json(), {"problems": [
            {"line": 3, "kind": "fact", "unsupported": "He's you", "severity": "invented"}]}), "never fewer than 3 lines")


class LetterGateReportTest(unittest.TestCase):
    def test_auto_release_requires_both_explicit_gates(self):
        from pipeline.letter_reel import LOOK_PROMPT, quality_gates, visual_gate

        review = {"pass": True, "facts_ok": True, "attempts": {"writer": 2, "critic": 1}}
        self.assertIn("must not", LOOK_PROMPT)
        self.assertIn("ghosted imagery", LOOK_PROMPT)
        self.assertTrue(quality_gates(review, {"ok": True, "score": 9, "problems": []})["passed"])
        # 13 Dec: holding every Reel with any note stopped posting; small notes are kept, serious ones hold
        self.assertTrue(quality_gates(review, {"ok": False, "score": 7,
                                               "problems": [{"kind": "text", "issue": "cropped text"}]})["passed"])
        for kind in ("wrong_character", "not_anime", "branded"):
            self.assertFalse(quality_gates(review, {"ok": True, "score": 8,
                                                    "problems": [{"kind": kind, "issue": "x"}]})["passed"], kind)
        self.assertFalse(quality_gates(review, {"ok": False, "score": 3, "problems": []})["passed"], "a very low score")
        self.assertFalse(visual_gate(None)["passed"])
        self.assertFalse(visual_gate({"ok": True, "score": 9})["passed"], "missing problems array is unchecked")
        self.assertFalse(quality_gates(dict(review, facts_ok=False),
                                       {"ok": True, "score": 9, "problems": []})["passed"])

    def test_a_long_hold_reason_fits_the_field(self):
        from pipeline.letter_reel import hold_text

        self.assertLessEqual(len(hold_text("Quality gates: " + "x " * 600)), 255)
        self.assertEqual(hold_text("short"), "short")

    def test_the_live_critics_supported_notes_do_not_block(self):
        """13 Dec: 14 Reels failed "no critic-confirmed factual version" on notes like "TADS-002 supports ..."."""
        from pipeline.letter_reel import critic_facts_ok

        self.assertTrue(critic_facts_ok({"facts_ok": False, "problems": [
            {"kind": "fact", "issue": "TADS-002 and CHR-21 support Lahan recruiting Maomao; close to the facts."}]}))

    def test_report_exposes_each_shots_image_and_verified_fact_sources(self):
        from pipeline.letter_reel import shot_report
        from video.picture_catalogue import remember_source

        path = "/tmp/letter-shot.jpg"
        image_url = "https://cdn.example.org/official-still.jpg"
        remember_source(path, image_url, "official")
        line = {"fact_ids": ["NAR-001"]}
        report = shot_report([{"line": 0, "word": 0, "who": "Naruto"}], [{"path": path}],
                             {"lines": [line]}, [{"id": "NAR-001", "title": "Naruto detail",
                                                  "source_type": "encyclopedia", "source_url": "https://example.org/fact",
                                                  "verified": True}])
        self.assertEqual(report[0]["picture_source"], {"provider": "official", "url": image_url})
        self.assertEqual(report[0]["verified_facts"][0]["source_url"], "https://example.org/fact")

    def test_writer_and_critic_prompts_judge_pace_and_verified_context(self):
        writer = (ROOT / "force-app/main/default/genAiPromptTemplates/Insta_Letter_Writer.genAiPromptTemplate-meta.xml").read_text()
        critic = (ROOT / "force-app/main/default/genAiPromptTemplates/Insta_Letter_Critic.genAiPromptTemplate-meta.xml").read_text()
        self.assertIn("there is no word limit", writer)   # owner, 13 Dec: pace, not length
        self.assertIn("event or reason stated in the letter must also be supported by a cited fact", writer)
        self.assertIn("word count is NOT judged", critic)
        self.assertIn("pass must be false", critic)
        self.assertIn("who is absent", critic)
        self.assertIn("claim_type", critic)


class CastingTest(unittest.TestCase):
    def test_a_classic_expressive_voice_is_cast(self):
        from video.letters.voice import cast

        v = cast({"gender": "male", "pitch": "medium", "accent": "any", "words": "bright energetic upbeat",
                  "design": "A loud, bright young man, fast and grinning."})
        self.assertEqual(v["id"], v["name"].lower(), "a classic voice (Puck, Fenrir...), never an extended persona")
        self.assertNotRegex(v["persona"].lower(), "support|tutor|commerce|advisor")
        f = cast({"gender": "female", "pitch": "high", "accent": "any", "words": "youthful vibrant"})
        self.assertEqual(f["g"], "female")
        self.assertEqual(f["id"], f["name"].lower())


class NarratorTest(unittest.TestCase):
    def test_one_narrator_per_gender_chosen_once_and_kept(self):
        from unittest import mock

        from pipeline import letter_reel
        from video.letters.voice import cast, classic_voices

        ids = {v["id"] for v in classic_voices()}
        self.assertIn("puck", ids)
        self.assertNotIn("en-us-concierge-11", ids, "only the expressive classic voices are offered")
        self.assertEqual(cast({"gender": "male", "voice_id": "Leda"})["id"], "leda", "the agent's pick wins")
        self.assertNotEqual(cast({"gender": "male", "voice_id": "en-us-concierge-11"})["id"], "en-us-concierge-11")

        box = {}
        with mock.patch("pipeline.growth._get", side_effect=lambda sf, k: box.get(k)), \
                mock.patch("pipeline.growth._put", side_effect=lambda sf, k, v: box.__setitem__(k, json.loads(json.dumps(v)))):
            letter_reel.keep_narrator(None, "male", "puck")
            letter_reel.keep_narrator(None, "female", "leda")
            letter_reel.keep_narrator(None, "neutral", "x")
            self.assertEqual(letter_reel.narrators(None), {"male": "puck", "female": "leda"})

    def test_the_opening_is_spoken_not_written(self):
        from unittest import mock

        import numpy as np

        from video.letters import voice as V
        from video.letters.spec import normalise, spoken_words

        letter, _ = normalise(json.dumps(letter_json(opening={"text": "Jiraiya wrote this to Naruto. He never sent it.",
                                                              "emotion": "warm"},
                                                     closing="He never got the chance.")), FACTS)
        self.assertEqual(letter["opening"]["text"], "Jiraiya wrote this to Naruto. He never sent it.")
        self.assertEqual(letter["closing"]["text"], "He never got the chance.")
        self.assertGreater(spoken_words(letter), sum(len(ln["text"].split()) for ln in letter["lines"]))

        seen = {}

        def take(spoken, voice, delivery):
            seen["spoken"] = spoken
            return np.zeros(V.SR * 20, dtype=np.float32)

        def timed(spoken, audio):
            t, out = 0.0, []
            for ln in spoken:
                out.append([{"w": w, "s": t + i * .3, "e": t + i * .3 + .25} for i, w in enumerate(ln["text"].split())])
                t += len(ln["text"].split()) * .3 + .5
            return out

        with mock.patch.object(V, "_gemini_take", take), mock.patch.object(V, "time_words", timed), \
                mock.patch.object(V, "tighten", lambda a, w: a), mock.patch.object(V, "check_take", lambda *a: None), \
                mock.patch("video.tts.speech_span", lambda a, sr: (0, len(a))), mock.patch.dict("os.environ", {"LETTER_VOICE": ""}):
            import tempfile

            with tempfile.TemporaryDirectory() as tmp:
                track = V.voice_letter(letter["lines"], {"gender": "male"}, 1.0, tmp, opening=letter["opening"],
                                       closing=letter["closing"])
        self.assertEqual(seen["spoken"][0]["role"], "narrator")
        self.assertEqual(seen["spoken"][1]["role"], "letter")
        self.assertEqual(len(track.lines), len(letter["lines"]), "only the letter's lines are drawn")
        self.assertEqual(track.opening[0]["w"], "Jiraiya")
        self.assertGreaterEqual(track.lines[0][0]["s"], 1.0, "the writing starts after the form's opening")
        self.assertEqual(track.closing[-1]["w"], "chance.")


class TakeTest(unittest.TestCase):
    def test_a_pause_after_a_word_is_not_a_dragged_word(self):
        import numpy as np

        from video.letters.voice import SR, trim_pauses

        audio = np.zeros(SR * 4, dtype=np.float32)
        audio[SR:int(1.5 * SR)] = .3 * np.sin(np.arange(int(.5 * SR), dtype=np.float32) * .1)
        words = [[{"w": "Twenty-two", "s": 1.0, "e": 2.8}]]
        trim_pauses(words, audio)
        self.assertLess(words[0][0]["e"], 1.7)
        audio[SR:int(2.8 * SR)] = .3
        words = [[{"w": "dragged", "s": 1.0, "e": 2.8}]]
        trim_pauses(words, audio)
        self.assertEqual(words[0][0]["e"], 2.8, "a word that really sounds that long stays long (and is refused)")


class TimingAndPicturesTest(unittest.TestCase):
    def test_signed_before_kon_takes_it(self):
        from video.letters.render import plan_timing

        voice = SimpleNamespace(lines=[[{"w": "a", "s": 1.0, "e": 1.4}], [{"w": "b", "s": 2.0, "e": 9.0}]])
        t = plan_timing({"signature": "— Jiraiya"}, voice)
        self.assertGreater(t["sign_at"][0], 9.0)
        self.assertGreaterEqual(t["take"], t["sign_at"][1] + 1.0)

    def test_every_frame_moment_is_available_for_render_checks(self):
        from video.letters.render import frame_times

        times = frame_times({"take": 13.02}, fps=30)
        self.assertEqual(len(times), 391)
        self.assertEqual(times[0], 0.0)
        self.assertEqual(times[-1], 13.0)
        self.assertGreater(len(times), 13 * 30)

    def test_chooser_ranks_fit_then_quality_and_never_repeats(self):
        from PIL import Image

        from video.letters.pictures import Chooser, hex_hash

        with tempfile.TemporaryDirectory() as d:
            paths = []
            for i, size in enumerate([(960, 540), (1920, 1080), (1920, 1080)]):
                import numpy as np

                noise = np.random.default_rng(i).integers(0, 255, (9, 16, 3), dtype=np.uint8)  # distinct fingerprints
                im = Image.fromarray(noise).resize(size)
                p = Path(d) / f"p{i}.jpg"
                im.save(p)
                paths.append(str(p))
            pick = Chooser(recent=[hex_hash(paths[2])])
            self.assertEqual(pick.best(paths), paths[1], "a sharper picture one place lower wins; a recent one never")
            pick.take(paths[1])
            self.assertEqual(pick.best(paths), paths[0])


class PagesBuildTest(unittest.TestCase):
    """Every form and layout builds in Chromium and passes its own checks (words in the safe area, fonts, pictures)."""

    def test_every_layout(self):
        try:
            from playwright.sync_api import sync_playwright

            from video.letters.render import browser_channel

            with sync_playwright() as p:
                p.chromium.launch(channel=browser_channel()).close()
        except Exception as exc:
            self.skipTest(f"no browser here ({type(exc).__name__})")
        from PIL import Image

        from video.letters.preview import run

        with tempfile.TemporaryDirectory() as d:
            for i, size in enumerate([(1280, 720), (1080, 1350), (1920, 1080), (900, 900), (1280, 720)]):
                Image.new("RGB", size, (40 * i, 90, 160)).save(Path(d) / f"p{i}.jpg")
            report = run(pics_dir=Path(d), out=Path(d) / "out")
        self.assertTrue(report)
        bad = {k: v for k, v in report.items() if v}
        self.assertEqual(bad, {})

    def test_long_letter_with_the_reveal(self):
        """Real letters run 80-140 words and open with the narrator's reveal: every kind of container stays visible
        and the long text stays in the safe area (12 Dec: 3 Reels failed that the short sample never caught)."""
        try:
            from playwright.sync_api import sync_playwright

            from video.letters.render import browser_channel

            with sync_playwright() as p:
                p.chromium.launch(channel=browser_channel()).close()
        except Exception as exc:
            self.skipTest(f"no browser here ({type(exc).__name__})")
        from PIL import Image

        from video.letters.preview import fake_voice
        from video.letters.render import browser_channel, check_times, frame_stats, page_config, plan_timing, write_page

        lines = ["Dear Licita,",
                 "I saw him again today, the one who took you, and my hands would not stop shaking even after he was gone.",
                 "You always said I was too loud for my own good, and maybe you were right, because I screamed until my throat bled.",
                 "The others think I am strong now, that the devil inside me is just a weapon I carry and swing.",
                 "They do not know that every night I still hear you humming that song you never finished teaching me.",
                 "We were too late at the second gate, and if I had been faster you would still be here.",
                 "So I am going to be faster, the loudest and most stubborn devil this world has seen.",
                 "Wait for me a little longer. I will bring the song back to you."]
        problems = {}
        with tempfile.TemporaryDirectory() as d, sync_playwright() as p:
            for i, size in enumerate([(1280, 720), (1080, 1350), (1920, 1080), (900, 900), (1280, 720)]):
                Image.new("RGB", size, (40 * i, 90, 160)).save(Path(d) / f"p{i}.jpg")
            pictures = [{"path": str(Path(d) / f"p{i}.jpg"), "focus": [.5, .4]} for i in range(5)]
            b = p.chromium.launch(channel=browser_channel())
            for form in ("letter", "phone", "scroll", "typewriter", "bottle", "diary", "wanted", "system", "window", "ema"):
                for layout in (0, 2):
                    letter = {"title": "The letter Liebe never sent", "to": "Licita", "signature": "— Liebe", "form": form,
                              "layout": layout, "lines": [{"text": t, "pic": k % 5} for k, t in enumerate(lines)]}
                    voice = fake_voice(letter, 4.0)
                    voice.opening, voice.closing = [{"w": "Liebe", "s": .3, "e": .6}], []
                    config = page_config(letter, pictures, voice, plan_timing(letter, voice), seed=layout * 7 + 3)
                    (Path(d) / f"{form}{layout}").mkdir()
                    page = write_page(config, Path(d) / f"{form}{layout}")
                    pg = b.new_page(viewport={"width": 540, "height": 960}, device_scale_factor=1)
                    pg.goto(page.as_uri())
                    found = [] if pg.evaluate("window.ready") else ["did not build"]
                    for t in check_times(config):
                        found += pg.evaluate(f"window.audit({t})")
                    t = 0.0
                    while t < config["reveal"] + .5:
                        pg.evaluate(f"window.draw({t})")
                        if frame_stats(pg.screenshot(type="jpeg", quality=80))[1] < 6:
                            found.append(f"blank at {t:.2f}s")
                        t += .25
                    pg.close()
                    if found:
                        problems[f"{form}/{layout}"] = found[:3]
            b.close()
        self.assertEqual(problems, {})


if __name__ == "__main__":
    unittest.main()


class BadPictureTest(unittest.TestCase):
    def test_a_photo_the_visual_check_caught_is_never_used_again(self):
        from unittest import mock

        from pipeline import letter_reel

        added = []

        class Rejects:
            def add(self, path, reason="", anime=""):
                added.append((path, reason))
                return {"ok": 1}

        checked = {"problems": [{"frame": 2, "kind": "not_anime", "issue": "cosplay photo"},
                                {"frame": 1, "kind": "wrong_character", "issue": "Usopp"},
                                {"frame": 9, "kind": "branded", "issue": "out of range"}]}
        with mock.patch("video.reject_list.shared", return_value=Rejects()):
            n = letter_reel.remember_bad_pictures(checked, [{"path": "a.jpg"}, {"path": "b.jpg"}], "One Piece")
        self.assertEqual(n, 1)
        self.assertEqual(added[0][0], "b.jpg")
        self.assertIn("not an anime still", added[0][1])


class MangaLastTest(unittest.TestCase):
    """Owner, 12 Dec: "manga picture should be our last resort"."""

    def test_black_and_white_is_told_from_colour(self):
        import numpy as np
        from PIL import Image

        from video.letters.pictures import colourful

        with tempfile.TemporaryDirectory() as d:
            rnd = np.random.default_rng(1)
            grey = rnd.integers(0, 255, (300, 200), dtype=np.uint8)
            Image.fromarray(np.stack([grey] * 3, 2)).save(f"{d}/manga.jpg")
            sheet = np.full((300, 200, 3), 255, np.uint8)          # a character sheet: colour figure on white
            sheet[100:200, 80:120] = (200, 120, 90)
            Image.fromarray(sheet).save(f"{d}/sheet.jpg")
            self.assertFalse(colourful(f"{d}/manga.jpg"))
            self.assertTrue(colourful(f"{d}/sheet.jpg"))


class LookMomentTest(unittest.TestCase):
    """The visual check's frame for a line is never inside a picture fade (13 Dec: false "ghosted imagery" fails)."""

    def lines(self):
        w = lambda s, e: {"w": "x", "s": s, "e": e}
        return [{"words": [w(1.0, 1.4), w(1.5, 3.0)], "cuts": []},
                {"words": [w(3.2, 3.6), w(3.7, 4.0), w(4.1, 5.0)], "cuts": [{"pic": 2, "at": 2}]},
                {"words": [w(8.0, 9.0)], "cuts": []}]

    def test_the_frame_is_taken_before_the_next_line_fades_in(self):
        from pipeline.letter_reel import FADE, NEXT_LEAD, look_moment

        lines = self.lines()
        lines[1]["words"] = [dict(w, s=w["s"] + .6, e=w["e"] + .6) for w in lines[1]["words"]]   # a 0.8 s pause
        t = look_moment(lines, 0, 30)
        self.assertLess(t, 3.8 - NEXT_LEAD)                       # line 2's picture starts fading at 3.55
        self.assertGreaterEqual(t, 3.1)                           # line 1 is fully on screen
        self.assertGreaterEqual(t, 1.0 - NEXT_LEAD + FADE)        # and its picture is fully in

    def test_the_whole_line_is_on_screen_even_when_the_next_starts_at_once(self):
        from pipeline.letter_reel import look_moment

        self.assertGreaterEqual(look_moment(self.lines(), 0, 30), 3.1)   # 13 Dec: "cut off mid-word"

    def test_a_mid_line_cut_has_faded_in_before_the_frame(self):
        from pipeline.letter_reel import CUT_LEAD, FADE, look_moment

        t = look_moment(self.lines(), 1, 30)
        self.assertGreaterEqual(t, 4.1 - CUT_LEAD + FADE)
        self.assertAlmostEqual(5.35, look_moment(self.lines(), 1, 30))   # a long pause: just after the line, as before
        self.assertAlmostEqual(9.35, look_moment(self.lines(), 2, 30))
        self.assertAlmostEqual(7.7, look_moment(self.lines(), 2, 10))    # before Kon walks in


class QualityStopTest(unittest.TestCase):
    """A letter the critic would not confirm is marked Failed in Salesforce, but the GitHub run stays green."""

    def test_quality_stop_is_green_and_breakage_is_red(self):
        from pipeline import run_reel
        from pipeline.letter_reel import LetterReviewError

        self.assertIn(LetterReviewError.__name__, run_reel.QUALITY_STOPS)
        self.assertNotIn("RuntimeError", run_reel.QUALITY_STOPS)


class SplitLongLineTest(unittest.TestCase):
    def test_a_line_slightly_too_long_is_split_at_a_pause_not_thrown_away(self):
        from video.letters import spec

        notes = []
        raw = [{"text": "You kept me from losing myself in that fight, and I hated how calmly you did it, as if it cost "
                        "you nothing at all, Lent.", "picture": "p3", "fact_ids": ["A"]}, {"text": "Short."}]
        out = spec.split_long(raw, notes)
        self.assertEqual(3, len(out))
        self.assertTrue(all(len(x["text"]) <= spec.MAX_LINE for x in out))
        self.assertEqual(["A"], out[1]["fact_ids"])
        self.assertTrue(out[1]["text"][0].islower())   # a clause break keeps its small letter
        self.assertEqual(1, len(notes))

    def test_no_split_when_the_letter_is_full(self):
        from video.letters import spec

        raw = [{"text": "x " * 70}] + [{"text": "ok"}] * (spec.MAX_LINES - 1)
        self.assertEqual(spec.MAX_LINES, len(spec.split_long(raw, [])))


class PosterCoverTest(unittest.TestCase):
    """Owner, 13 Dec: "we are not setting a cover". The cover is a poster (the picture, the title big), not the signed
    letter; the video frames after it are unchanged."""

    def test_the_cover_is_the_poster_and_the_page_draws_on_after_it(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("playwright not installed")
        from PIL import Image

        from video.letters.preview import fake_voice, sample_letter
        from video.letters.render import browser_channel, page_config, plan_timing, write_page

        with tempfile.TemporaryDirectory() as d, sync_playwright() as p:
            pic = Path(d) / "p.jpg"
            Image.new("RGB", (1280, 720), (40, 90, 160)).save(pic)
            letter = sample_letter("letter", 0)
            letter["anime"] = "Black Clover"
            pics = [{"path": str(pic), "focus": [.5, .3], "size": [1280, 720]}]
            for line in letter["lines"]:
                line["pic"] = 0
            v = fake_voice(letter, 4.0)
            v.opening, v.closing = [], []
            page = write_page(page_config(letter, pics, v, plan_timing(letter, v), seed=1), Path(d))
            try:
                b = p.chromium.launch(channel=browser_channel(), args=["--allow-file-access-from-files"])
            except Exception as exc:
                self.skipTest(f"no browser ({type(exc).__name__})")
            pg = b.new_page(viewport={"width": 540, "height": 960})
            pg.goto(page.as_uri())
            self.assertTrue(pg.evaluate("window.ready"))
            self.assertTrue(pg.evaluate("window.drawPoster()"))
            svg = pg.evaluate("document.getElementById('reveal').innerHTML")
            self.assertIn(letter["title"].split()[0], svg)
            self.assertIn("BLACK CLOVER", svg)
            self.assertEqual("0", pg.evaluate("document.getElementById('stage').style.opacity"))
            pg.evaluate("window.draw(30)")
            self.assertNotEqual("0", pg.evaluate("document.getElementById('stage').style.opacity"))
            b.close()


class RestingFormTest(unittest.TestCase):
    def test_a_resting_form_is_not_offered_and_a_draft_using_it_moves_to_its_stand_in(self):
        from video.letters import catalog, spec

        self.assertNotIn("sticky", [f["name"] for f in catalog.offered()])
        self.assertIn("sticky", catalog.names())          # the page still builds it
        d = {"title": "T", "from": "A", "to": "B", "signature": "- A", "form": "sticky", "layout": 2, "caption": "c",
             "lines": [{"text": "One line.", "fact_ids": ["F1"]}, {"text": "Two."}, {"text": "Three."}]}
        letter, notes = spec.normalise(json.dumps(d), ["F1"])
        self.assertEqual("notes", letter["form"])
        self.assertTrue(any("resting" in n for n in notes))
