import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from video import pronounce
from video.tts import apply_pronunciations


class NamesSaidRightTest(unittest.TestCase):
    """9 Dec: the writer typed "YAH-mee" into the narration; captions showed it and the voice spelled out Y-A-H."""

    def script(self):
        return {"pronunciation": {"Yami": "YAH-mee", "Sukehiro": "soo-keh-HEE-roh"},
                "title": "YAH-mee the outsider",
                "scenes": [{"narration": "Before YAH-mee led the Black Bulls, he arrived in Clover.", "headline": "YAH-MEE"},
                           {"narration": "Which Black Bull do you think Yah mee understood most?"}]}

    def test_the_real_name_goes_back_everywhere(self):
        s = self.script()
        changed = pronounce.restore_names(s, respell={"Yami": "Yah-mee"})
        self.assertTrue(changed)
        self.assertEqual(s["scenes"][0]["narration"], "Before Yami led the Black Bulls, he arrived in Clover.")
        self.assertEqual(s["scenes"][0]["headline"], "Yami")
        self.assertIn("think Yami understood", s["scenes"][1]["narration"])
        self.assertEqual(s["title"], "Yami the outsider")

    def test_stress_capitals_never_reach_the_voice(self):
        self.assertEqual(pronounce.spoken_form("YAH-mee"), "Yah-mee")
        self.assertEqual(pronounce.spoken_form("san-der-SOH-nee-uh"), "San-der-soh-nee-uh")
        said = apply_pronunciations("Yami and Sandersonia", {"Yami": "YAH-mee", "Sandersonia": "san-der-SOH-nee-uh"})
        self.assertEqual(said, "Yah-mee and San-der-soh-nee-uh")

    def test_the_writers_map_is_cleaned_and_kept_for_new_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "p.json"
            f.write_text(json.dumps({"respell": {"Yami": "Yah-mee"}}))
            with mock.patch.object(pronounce, "FILE", f):
                added = pronounce.adopt(self.script())
            self.assertEqual(added, {"Sukehiro": "Soo-keh-hee-roh"})  # Yami already known: the table wins
            self.assertEqual(json.loads(f.read_text())["respell"]["Yami"], "Yah-mee")

    def test_qa_flags_a_respelling_left_in_the_narration(self):
        issues = pronounce.pronunciation_qa({"scenes": [{"narration": "Before Yah-mee led them."}]}, respell={"Yami": "Yah-mee"})
        self.assertTrue(any("instead of the name 'Yami'" in i for i in issues), issues)

    def test_the_shipped_table_has_no_stress_capitals(self):
        table = json.loads(pronounce.FILE.read_text())["respell"]
        for name, spoken in table.items():
            self.assertEqual(spoken, pronounce.spoken_form(spoken), name)


if __name__ == "__main__":
    unittest.main()
