"""Character research before a letter (owner, 12 Dec 2026: "do a proper research ... to get the essence")."""

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

PAGES = [{"n": 1, "url": "https://x.fandom.com/wiki/Himmel", "title": "Himmel (fan wiki)",
          "text": "Himmel is narcissistic, often calling himself handsome. He wanted Frieren to remember him."},
         {"n": 2, "url": "https://anilist.co/x", "title": "Frieren (AniList)",
          "text": "Frieren regrets that she never tried to know Himmel during their ten-year journey."}]


class VerifiedTest(unittest.TestCase):
    def test_only_points_quoted_from_their_page_stay(self):
        from pipeline.characters import as_facts, verified

        reply = {"characters": [{"name": "Himmel", "voice": [
            {"point": "Jokes about his looks", "evidence": "often calling himself handsome", "page": 1},
            {"point": "Invented", "evidence": "he sings to the moon every night", "page": 1},
            {"point": "Wrong page", "evidence": "often calling himself handsome", "page": 2}]}],
            "pair": {"views": [{"point": "She wishes she had known him", "evidence": "never tried to know Himmel",
                                "page": 2}]}}
        file = verified(reply, PAGES)
        self.assertEqual([p["point"] for p in file["characters"][0]["voice"]], ["Jokes about his looks"])
        facts = as_facts(file, PAGES)
        self.assertEqual([f["id"] for f in facts], ["CHR-1", "CHR-2"])
        self.assertEqual(facts[0]["source"], "https://x.fandom.com/wiki/Himmel")


class PagesTest(unittest.TestCase):
    def test_manga_sections_and_anilist_spoilers_never_reach_the_agent(self):
        from pipeline.characters import strip_spoilers, wiki_sections

        wikitext = ("Himmel was the Hero.\n== Personality ==\nHe is kind and vain, and loved by every town he saves; he calls himself handsome in front of everyone he meets.\n"
                    "== Manga Appearance ==\nIn chapter 120 something huge is revealed about him and everyone.\n"
                    "== Gallery ==\nPictures of him in many outfits across the whole long story.\n")
        text = wiki_sections(wikitext)
        self.assertIn("Personality: He is kind and vain", text)
        self.assertNotIn("chapter 120", text)
        self.assertNotIn("Gallery", text)
        self.assertEqual(strip_spoilers("Kind. ~!He dies in the end.!~ Brave."), "Kind. Brave.")


class CacheTest(unittest.TestCase):
    def test_a_file_never_spoils_an_earlier_episode(self):
        from pipeline.characters import cached, store

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            store("Frieren", "Himmel", "Frieren", 8, {"characters": []}, PAGES, root)
            self.assertIsNotNone(cached("Frieren", "Himmel", "Frieren", 8, root))
            self.assertIsNotNone(cached("Frieren", "Himmel", "Frieren", 10, root), "a later episode may reuse it")
            self.assertIsNone(cached("Frieren", "Himmel", "Frieren", 5, root), "researched up to 8: spoils 5")
            later = datetime.now(timezone.utc) + timedelta(days=31)
            self.assertIsNone(cached("Frieren", "Himmel", "Frieren", 8, root, now=later), "older than 30 days")
            store("Frieren", "Himmel", "Frieren", None, {"characters": []}, PAGES, root)
            self.assertIsNone(cached("Frieren", "Himmel", "Frieren", 8, root), "no limit: may know more than ep 8")


class FlowTest(unittest.TestCase):
    def test_draft_research_rewrite_review(self):
        from pipeline.letter_reel import write_letter
        from tests.test_letters import FACTS, letter_json

        sent, asked = [], []

        class SF:
            def apex_post(self, path, body):
                sent.append(body)
                if body["task"] == "review":
                    return {"text": json.dumps({"pass": True, "facts_ok": True, "score": 8.6, "problems": []})}
                if body["task"] == "revise":
                    line = {"text": "You called yourself handsome so I would look.", "emotion": "dry",
                            "fact_ids": ["CHR-1"]}
                    return {"text": json.dumps(letter_json(lines=[line, line, line]))}
                return {"text": json.dumps(letter_json())}

        def research(a, b):
            asked.append((a, b))
            return {"file": {"characters": [{"name": a}]},
                    "facts": [{"id": "CHR-1", "title": "Jiraiya: how they speak", "text": "vain"}]}

        letter, review, calls = write_letter(SF(), {"anime": "Naruto", "facts": []}, list(FACTS), [], research=research)
        self.assertEqual(asked, [("Jiraiya", "Naruto")], "the pair from the first draft is researched once")
        self.assertEqual([b["task"] for b in sent], ["write", "revise", "review"], "no critic call on the draft")
        self.assertEqual(sent[1]["character_file"], {"characters": [{"name": "Jiraiya"}]})
        self.assertIn("CHR-1", [f["id"] for f in sent[1]["facts"]])
        self.assertIn("character_file", sent[2], "the critic sees it too")
        self.assertEqual(letter["lines"][0]["fact_ids"], ["CHR-1"])

    def test_no_research_found_writes_as_before(self):
        from pipeline.letter_reel import write_letter
        from tests.test_letters import FACTS, letter_json

        sent = []

        class SF:
            def apex_post(self, path, body):
                sent.append(body["task"])
                return {"text": json.dumps({"pass": True, "facts_ok": True, "score": 8.6, "problems": []}) if body["task"] == "review"
                        else json.dumps(letter_json())}

        def broken(a, b):
            raise TimeoutError("wiki down")

        write_letter(SF(), {"anime": "Naruto", "facts": []}, list(FACTS), [], research=broken)
        self.assertEqual(sent, ["write", "review"])


if __name__ == "__main__":
    unittest.main()


class StoryPicturesTest(unittest.TestCase):
    """Owner, 12 Dec: "all the pictures of the people mentioned in the letter should be there and should be shown when
    their name is said, like a story"."""

    def test_each_line_shows_who_it_is_about_and_cuts_on_a_name(self):
        from video.letters.pictures import beats

        letter = {"from": "Maomao", "to": "Lishu", "lines": [{"text": t, "character": "Maomao", "moment": "m"} for t in [
            "Fear ferments if you leave it sealed. I should have answered sooner.",
            "You asked for the truth while afraid of it.",
            "Jinshi's men watched the gate that night.",
            "His likeness and the fish allergy you share gave me a plain answer. Uryuu is your father."]]}
        shots = beats(letter, ["Maomao Hou", "Lishu", "Uryuu", "Jinshi"])
        self.assertEqual([(b["line"], b["word"], b["who"]) for b in shots],
                         [(0, 0, "Maomao"), (1, 0, "Lishu"), (2, 0, "Jinshi"), (3, 0, "Lishu"), (3, 13, "Uryuu")])
        self.assertEqual(shots[0]["moment"], "m", "the writer's wished moment stays with the writer's own shot")
        words = letter["lines"][3]["text"].split()
        self.assertEqual(words[13], "Uryuu", "the cut index is the voice's word index")


class RightPersonTest(unittest.TestCase):
    """Test Reel 12 Dec: a sharp Jinshi was shown for a line about someone else; the right person always comes first."""

    def run_choose(self, info, matched):
        from unittest import mock

        from video.letters import pictures as P

        sharp = {"jinshi.jpg": 9.0, "lahan.jpg": 2.0, "maomao.jpg": 3.0, "garden.jpg": 4.0}
        bad = mock.Mock(); bad.blocked.return_value = False
        letter = {"from": "Maomao", "to": "Lahan", "lines": [{"text": "You knew.", "character": "Lahan"},
                                                             {"text": "I hated it.", "character": "Maomao"}]}
        with mock.patch("video.picture_catalogue.harvest", return_value=list(sharp)), \
                mock.patch("video.picture_catalogue.describe", return_value=0), \
                mock.patch("video.picture_catalogue.match", return_value=matched), \
                mock.patch("video.picture_catalogue.info", side_effect=lambda p: {"characters": info.get(p, [])}), \
                mock.patch("video.reject_list.shared", return_value=bad), \
                mock.patch("video.reject_list.fingerprint", return_value=1), \
                mock.patch.object(P, "quality", side_effect=lambda p: sharp[p]), \
                mock.patch.object(P, "colourful", return_value=True), \
                mock.patch.object(P.Chooser, "fresh", lambda self, p: p not in self.used), \
                mock.patch.object(P.Chooser, "take", lambda self, p: self.used.add(p)), \
                mock.patch.object(P, "focus_of", return_value=[.5, .4]), mock.patch.object(P, "hex_hash", return_value="0"), \
                mock.patch.object(P, "size_of", return_value=(1920, 1080)):
            return [x["path"] for x in P.choose(letter, "AD", Path(tempfile.mkdtemp()), sources=object())]

    def test_a_sharp_picture_of_someone_else_never_beats_the_right_person(self):
        info = {"jinshi.jpg": ["Jinshi"], "lahan.jpg": ["Lahan"], "maomao.jpg": ["Maomao"]}
        got = self.run_choose(info, [["jinshi.jpg", "lahan.jpg"], ["jinshi.jpg", "maomao.jpg"]])
        self.assertEqual(got, ["lahan.jpg", "maomao.jpg"])

    def test_a_place_before_someone_else(self):
        info = {"jinshi.jpg": ["Jinshi"], "maomao.jpg": ["Maomao"]}
        got = self.run_choose(info, [["jinshi.jpg", "garden.jpg"], ["maomao.jpg"]])
        self.assertEqual(got[0], "garden.jpg", "no Lahan picture: a place, not Jinshi")

    def test_a_line_opening_on_you_shows_the_one_it_is_written_to(self):
        from video.letters.pictures import beats

        letter = {"from": "Maomao", "to": "Lahan", "lines": [{"text": "You are the only one who knows where my curiosity sits."}]}
        self.assertEqual(beats(letter, ["Maomao", "Lahan"])[0]["who"], "Lahan")


class HookClipTest(unittest.TestCase):
    def test_never_from_this_mac(self):
        import os
        from unittest import mock

        from video.letters.hook import find

        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": ""}):
            self.assertEqual(find("Naruto", 20, [], Path(tempfile.mkdtemp())), [])

    @unittest.skipUnless(__import__("shutil").which("ffmpeg"), "needs ffmpeg")
    def test_black_bars_are_cut_away(self):
        """Test Reel 12 Dec: a 9:16 Crunchyroll Reel with the episode between black bars made a thin strip."""
        import subprocess

        from video.letters.hook import picture_box

        d = Path(tempfile.mkdtemp())
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=720x405:d=4:r=30", "-vf",
                        "pad=720:1280:0:437:black", "-pix_fmt", "yuv420p", str(d / "bars.mp4")], check=True)
        w, h, x, y = (int(v) for v in picture_box(d / "bars.mp4", 1.0, 2.0).split(":"))
        self.assertEqual(w, 720)
        self.assertLess(abs(h - 405), 6)
        self.assertLess(abs(y - 437), 6)
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=720x1280:d=4:r=30", "-pix_fmt",
                        "yuv420p", str(d / "full.mp4")], check=True)
        self.assertIsNone(picture_box(d / "full.mp4", 1.0, 2.0), "no bars, no crop")

    def test_cut_from_the_middle(self):
        from video.letters.hook import span

        start, length = span(30.0)
        self.assertEqual(length, 2.6)
        self.assertGreaterEqual(start, 30 * .3, "not the logo at the start")
        self.assertLessEqual(start + length, 30 * .8, "not the title card at the end")
        start, length = span(4.0)
        self.assertLessEqual(start + length, 4.0)
        self.assertIsNone(span(1.5), "too short to use")
