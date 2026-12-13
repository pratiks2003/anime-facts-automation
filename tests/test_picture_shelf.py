"""The picture shelf (video/letters/shelf.py): pictures are found and labelled before the letter is written, the writer
picks one per line, and the render only downloads those (owner, 13 Dec 2026)."""

import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw

from video.letters import shelf


def picture(folder: Path, name: str, seed: int, size=(900, 1200)) -> str:
    rnd = random.Random(seed)
    im = Image.new("RGB", size, tuple(rnd.randrange(40, 220) for _ in range(3)))
    d = ImageDraw.Draw(im)
    for _ in range(40):
        x, y = rnd.randrange(size[0]), rnd.randrange(size[1])
        d.ellipse([x, y, x + rnd.randrange(60, 300), y + rnd.randrange(60, 300)],
                  fill=tuple(rnd.randrange(256) for _ in range(3)))
    path = folder / name
    im.save(path, quality=92)
    return str(path)


class FakeFetcher:
    """Two of Ran's gallery pictures, one of Conan's, two show stills; URLs are the file paths."""

    def __init__(self, folder: Path):
        self.cache = folder
        self.anilist = {"characters": [("Ran Mouri", [], "x"), ("Conan Edogawa", [], "y")]}
        self.files = {
            "general": [(picture(folder, "g1.jpg", 1), "Shikimori"), (picture(folder, "g2.jpg", 2), "AniList")],
            "Ran Mouri": [(picture(folder, "r1.jpg", 3), "Fan wiki"), (picture(folder, "r2.jpg", 4), "AniList")],
            "Conan Edogawa": [(picture(folder, "c1.jpg", 5), "Fan wiki")],
        }
        self.asked = []

    def general(self):
        self.asked.append("general")
        return self.files["general"]

    def person(self, name):
        self.asked.append(name)
        return self.files.get(name, [])

    def episode(self, ep):
        self.asked.append(f"episode {ep['number']}")
        return []

    def url_of(self, path):
        return "file://" + path

    def references(self, people=(), limit=12):
        return {}


class FakeGemini:
    """Describes every picture; recognises nobody (like Gemini on a lesser-known show)."""

    def __init__(self):
        self.calls = 0

    def json(self, parts):
        self.calls += 1
        n = sum(1 for p in parts if isinstance(p, dict) and "inline_data" in p) or 1
        return {"pictures": [{"n": i, "characters": [], "what": f"picture {i}", "shot": "close-up", "mood": "calm",
                              "focus": [.5, .3], "quality": None} for i in range(1, 80)]}


def local_fetch(item, cache):
    return item["url"][len("file://"):]


class ShelfTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.shelves = self.dir / "shelves"
        (self.dir / "files").mkdir()
        self.fetcher = FakeFetcher(self.dir / "files")
        memory = mock.patch("video.picture_ranker.memory")
        self.mem = memory.start()
        self.addCleanup(memory.stop)
        self.known = {}
        self.mem.return_value.lookup.side_effect = lambda h: self.known.get(h)
        self.mem.return_value.save_details.side_effect = lambda h, shows, anime, d: self.known.__setitem__(h, d)
        from video import picture_catalogue as cat

        cat._INFO.clear()
        cat.FRESH.clear()
        self.addCleanup(self.tmp.cleanup)

    def stock(self, gemini, people=("Ran Mouri",)):
        return shelf.stock("Detective Conan", self.dir / "cache", gemini, people=people, fetcher=self.fetcher,
                           folder=self.shelves)

    def test_names_guessed_before_the_portraits_are_dropped_and_looked_at_again(self):
        # 13 Dec: with only a cast list Gemini called a brown-haired maid "Nia Liston" (silver hair)
        import json

        self.shelves.mkdir(parents=True, exist_ok=True)
        old = {"anime": "Detective Conan", "people": ["Ran Mouri"], "episodes": [], "general": True, "next": 3,
               "pictures": [{"id": "p1", "url": "u1", "source": "Shikimori", "h": "00ff00ff00ff00ff", "label": "",
                             "who": ["Nia Liston"], "what": "Nia Liston smiles", "described": True},
                            {"id": "p2", "url": "u2", "source": "Fan wiki", "h": "ff00ff00ff00ff00", "label": "Ran Mouri",
                             "who": ["Ran Mouri", "Kazuha Toyama"], "what": "Ran and Kazuha", "described": True}]}
        shelf.path_for("Detective Conan", self.shelves).write_text(json.dumps(old))
        s = shelf.load("Detective Conan", self.shelves)
        p1, p2 = s["pictures"]
        self.assertEqual(([], "", False), (p1["who"], p1["what"], p1["described"]))
        self.assertEqual(["Ran Mouri"], p2["who"])        # the gallery it came from still says who
        self.assertFalse(p2["described"])
        self.assertEqual(["Ran Mouri"], [m["who"][0] for m in shelf.menu(s)])   # nothing guessed reaches the writer

    def test_gemini_names_people_by_reference_portraits_never_by_guessing(self):
        from video import picture_catalogue as cat

        ref = picture(self.dir / "files", "ref.jpg", 9)
        text = cat.identify_text(["Ran Mouri", "Conan Edogawa"], {"Ran Mouri": ref})
        self.assertIn("R1 = Ran Mouri", text)
        self.assertIn("ONLY when", text)
        self.assertNotIn("name them when you see them", text)
        seen = []

        class Looking(FakeGemini):
            def json(self, parts):
                seen.extend(p.get("text", "") for p in parts if isinstance(p, dict))
                return super().json(parts)

        pic = picture(self.dir / "files", "still.jpg", 10)
        self.known[cat.fingerprint(pic)] = {"what": "an old description", "characters": ["Nia Liston"]}
        self.assertEqual(0, cat.describe([pic], Looking(), "Detective Conan", refs={"Ran Mouri": ref}))   # known
        self.assertEqual(1, cat.describe([pic], Looking(), "Detective Conan", refs={"Ran Mouri": ref}, fresh=True))
        self.assertTrue(any(t.startswith("Reference portraits (tiles") for t in seen))
        self.assertIn(pic, cat.FRESH)

    def test_the_source_says_who_even_when_gemini_does_not(self):
        s = self.stock(FakeGemini())
        ran = [x for x in s["pictures"] if x["label"] == "Ran Mouri"]
        self.assertEqual(2, len(ran))
        self.assertTrue(all(x["who"] == ["Ran Mouri"] and x["described"] for x in ran))
        self.assertEqual(4, len(s["pictures"]))   # general + Ran; Conan was not asked for yet
        self.assertTrue(shelf.path_for("Detective Conan", self.shelves).exists())

    def test_each_source_is_asked_once_ever(self):
        self.stock(FakeGemini())
        self.stock(FakeGemini())
        self.stock(FakeGemini(), people=("Ran Mouri", "Conan Edogawa"))
        self.assertEqual(["general", "Ran Mouri", "Conan Edogawa"], self.fetcher.asked)
        self.assertEqual(5, len(shelf.load("Detective Conan", self.shelves)["pictures"]))

    def test_without_gemini_labelled_pictures_still_work_and_are_described_later(self):
        s = self.stock(None)
        offered = shelf.menu(s, ["Ran Mouri"])
        self.assertEqual({"Ran Mouri"}, {m["who"][0] for m in offered})   # unlabelled stills wait for a description
        gemini = FakeGemini()
        with mock.patch.object(shelf, "fetch", local_fetch):
            s = self.stock(gemini)
        self.assertTrue(all(x["described"] for x in s["pictures"]))
        self.assertEqual(4, len(shelf.menu(s)))

    def test_the_menu_puts_the_named_people_first_and_skips_recent_pictures(self):
        s = self.stock(FakeGemini(), people=("Ran Mouri", "Conan Edogawa"))
        first = shelf.menu(s, ["Conan Edogawa"])[0]
        self.assertEqual(["Conan Edogawa"], first["who"])
        used = [x["h"] for x in s["pictures"] if x["label"] == "Conan Edogawa"]
        self.assertNotIn("Conan Edogawa", [m["who"][0] for m in shelf.menu(s, ["Conan Edogawa"], recent=used) if m["who"]])

    def test_the_render_uses_the_writers_pictures_and_never_someone_else(self):
        s = self.stock(FakeGemini(), people=("Ran Mouri", "Conan Edogawa"))
        ids = {x["label"] or x["source"]: x["id"] for x in s["pictures"]}
        ran = [x["id"] for x in s["pictures"] if x["label"] == "Ran Mouri"]
        letter = {"lines": [{"text": "Ran, I lied.", "picture": ran[1]},
                            {"text": "The city at night.", "picture": ids["Shikimori"]},
                            {"text": "I watched Heiji laugh.", "picture": "p999"}]}
        shots = [{"line": 0, "word": 0, "who": "Ran Mouri"}, {"line": 1, "word": 0, "who": ""},
                 {"line": 1, "word": 2, "who": "Heiji Hattori"},       # nobody has Heiji: the cut is dropped
                 {"line": 2, "word": 0, "who": "Ran Mouri"}]           # unknown id: Ran's other picture
        with mock.patch.object(shelf, "fetch", local_fetch):
            pics, kept = shelf.pick(letter, shots, s, self.dir / "pics")
        self.assertEqual([ran[1], ids["Shikimori"], ran[0]], [p["shelf_id"] for p in pics])
        self.assertEqual([0, 1, 2], [b["line"] for b in kept])
        self.assertEqual(["Ran Mouri", "", "Ran Mouri"], [b["who"] for b in kept])
        self.assertTrue(all(p["hash"] and p["size"][0] for p in pics))

    def test_an_empty_shelf_says_so(self):
        empty = {"anime": "X", "pictures": []}
        with self.assertRaises(LookupError):
            shelf.pick({"lines": [{"text": "a"}]}, [{"line": 0, "word": 0, "who": ""}], empty, self.dir)


class AheadOfTimeTest(unittest.TestCase):
    def test_only_shows_whose_new_episode_is_not_shelved_yet(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            season = {"shows": [
                {"name": "Old Show", "anilist_id": 1, "told_episode": 4, "last_aired_at": 10, "characters": ["A"]},
                {"name": "New Show", "anilist_id": 2, "told_episode": 7, "last_aired_at": 20,
                 "characters": ["Narrator", "Kei", "Mio"], "aliases": ["NS"]},
                {"name": "Untold", "anilist_id": 3, "told_episode": None}],
                "episodes": {"2:7": {"aired_at": 19}}}
            shelf.save(dict(shelf.load("Old Show", folder), general=True, episodes=[4]), folder)
            todo = shelf.due(season, folder)
            self.assertEqual(["New Show"], [t["anime"] for t in todo])
            self.assertEqual(["Kei", "Mio"], todo[0]["people"])
            self.assertEqual({"show": "New Show", "aliases": ["NS"], "number": 7, "aired_at": 19}, todo[0]["episode"])


class LetterKeepsThePictureTest(unittest.TestCase):
    def test_the_writers_picture_id_survives_normalising(self):
        import json

        from tests.test_letters import FACTS, letter_json
        from video.letters import spec

        d = letter_json()
        for i, ln in enumerate(d["lines"]):
            ln["picture"] = f"p{i}"
        out, _ = spec.normalise(json.dumps(d), FACTS)
        self.assertEqual([f"p{i}" for i in range(len(out["lines"]))], [ln["picture"] for ln in out["lines"]])


if __name__ == "__main__":
    unittest.main()
