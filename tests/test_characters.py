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
                    return {"text": json.dumps({"pass": True, "facts_ok": True, "score": 8.6})}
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
                return {"text": json.dumps({"pass": True, "facts_ok": True, "score": 8.6}) if body["task"] == "review"
                        else json.dumps(letter_json())}

        def broken(a, b):
            raise TimeoutError("wiki down")

        write_letter(SF(), {"anime": "Naruto", "facts": []}, list(FACTS), [], research=broken)
        self.assertEqual(sent, ["write", "review"])


if __name__ == "__main__":
    unittest.main()
