import unittest
from unittest import mock

from pipeline.comments import record_posted
from pipeline.writer import hide_quiz_answer, published_quiz_title, quiz_answer_names, quiz_clue_leaks
from video.pronounce import candidate_names, is_ordinary_english, pronunciation_qa
from video.tts import apply_pronunciations


class PronunciationFilterTest(unittest.TestCase):
    """A viewer: "u definitely butchered that name". The cause was respelling words the voice already said right."""

    def test_ordinary_english_is_left_to_the_voice(self):
        for word in ("Piece", "Drop", "Pirate", "Pirates", "Celestial", "Apothecary", "Union", "Star"):
            self.assertTrue(is_ordinary_english(word), word)

    def test_real_names_still_get_respelled(self):
        for word in ("Kuchiki", "Bankai", "Rukia", "Byakuya", "Senbonzakura", "Sukuna", "Nezuko"):
            self.assertFalse(is_ordinary_english(word), word)

    def test_names_that_are_also_dictionary_words_are_kept_on_purpose(self):
        for word in ("Asta", "Maomao"):
            self.assertFalse(is_ordinary_english(word), word)

    def test_the_learner_never_asks_about_english_words(self):
        script = {"scenes": [{"narration": "One Piece is the biggest manga. Luffy is a Pirate. Kuchiki joined later."}]}
        names = candidate_names(script, {})
        self.assertIn("Kuchiki", names)
        self.assertIn("Luffy", names)
        self.assertNotIn("Piece", names)
        self.assertNotIn("Pirate", names)

    def test_the_shipped_list_no_longer_breaks_one_piece_or_tite_kubo(self):
        from video.tts import load_pronunciations
        respell = load_pronunciations()
        self.assertEqual(apply_pronunciations("One Piece is huge.", respell), "One Piece is huge.")
        spoken = apply_pronunciations("Tite Kubo designed Rukia Kuchiki.", respell)
        self.assertNotIn("Teet", spoken)
        self.assertIn("Koo-chee-kee", spoken)  # the real name is still respelled

    def test_official_dub_name_qa_accepts_verified_names(self):
        script = {"scenes": [{"narration": "Rukia Kuchiki is the answer."}]}
        respell = {"Rukia": "Roo-kee-ah", "Kuchiki": "Koo-chee-kee"}
        self.assertEqual(pronunciation_qa(script, respell), [])
        # a respelling typed into the narration is shown in captions and misread by the voice (Yami, 9 Dec)
        script = {"scenes": [{"narration": "Rukia Koo-chee-kee is the answer."}]}
        self.assertTrue(pronunciation_qa(script, respell))

    def test_official_dub_name_qa_holds_missing_and_invalid_names(self):
        script = {"scenes": [{"narration": "Sosuke and Aizen revealed the answer."}]}
        respell = {"Aizen": "Aizen"}
        issues = pronunciation_qa(script, respell)
        self.assertTrue(any("missing" in issue and "Sosuke" in issue for issue in issues), issues)
        self.assertTrue(any("invalid" in issue for issue in issues), issues)


def quiz(**over):
    script = {"title": "Guess The Kuchiki", "anime": "Bleach", "format": "Quiz", "scenes": [
        {"role": "hook", "narration": "Guess the Bleach character in 3 clues.", "headline": "GUESS THE KUCHIKI"},
        {"role": "fact", "narration": "This Kuchiki was designed before Ichigo.", "headline": "FIRST DESIGN PICK"},
        {"role": "fact", "narration": "Not meant to be the main character.", "headline": "NOT THE MAIN LEAD"},
        {"role": "twist", "narration": "The answer is Rukia Kuchiki.", "headline": "IT WAS RUKIA"},
        {"role": "outro", "narration": "Did you get it before clue 3?", "headline": "BEAT CLUE THREE"}]}
    script.update(over)
    return script


class QuizAnswerTest(unittest.TestCase):
    """A viewer: "it was written in the title of the video I think you should try harder ones"."""

    def test_the_answer_names_are_found_and_the_show_name_is_not_one(self):
        names = quiz_answer_names(quiz())
        self.assertIn("rukia", names)
        self.assertIn("kuchiki", names)
        self.assertNotIn("bleach", names)

    def test_the_title_and_on_screen_text_stop_answering_the_quiz(self):
        script = quiz()
        hidden = hide_quiz_answer(script)
        self.assertEqual(len(hidden), 2)
        self.assertEqual(script["title"], "Guess The Character")
        self.assertEqual(script["scenes"][0]["headline"], "GUESS THE CHARACTER")

    def test_published_title_returns_the_safe_title(self):
        script = quiz()
        self.assertEqual(published_quiz_title(script), "Guess The Character")
        self.assertEqual(script["title"], "Guess The Kuchiki")

    def test_published_hook_text_is_also_scrubbed(self):
        script = quiz()
        script["direction"] = {"hooks": {"text": "GUESS THE KUCHIKI"}}
        script["scenes"][0]["fx"] = [{"fx": "impact_text", "text": "GUESS THE KUCHIKI"}]
        hide_quiz_answer(script)
        self.assertEqual(script["direction"]["hooks"]["text"], "GUESS THE CHARACTER")
        self.assertEqual(script["scenes"][0]["fx"][0]["text"], "GUESS THE CHARACTER")

    def test_the_answer_scene_keeps_the_name(self):
        script = quiz()
        hide_quiz_answer(script)
        self.assertIn("Rukia Kuchiki", script["scenes"][3]["narration"])
        self.assertEqual(script["scenes"][3]["headline"], "IT WAS RUKIA")

    def test_spoken_clues_are_reported_not_mangled(self):
        script = quiz()
        leaks = quiz_clue_leaks(script)
        self.assertEqual(len(leaks), 1)
        self.assertIn("clue 1", leaks[0])
        self.assertIn("This Kuchiki was designed", script["scenes"][1]["narration"])  # untouched: the writer fixes it

    def test_a_clean_quiz_is_left_alone(self):
        script = quiz(title="Guess The Soul Reaper")
        script["scenes"][0]["headline"] = "GUESS WHO"
        script["scenes"][1]["narration"] = "This character was designed before Ichigo."
        self.assertEqual(hide_quiz_answer(script), [])
        self.assertEqual(quiz_clue_leaks(script), [])
        self.assertEqual(script["title"], "Guess The Soul Reaper")


class ReplyRecordingTest(unittest.TestCase):
    """A reply that is live must never be written down as Failed."""

    def test_a_posted_reply_is_recorded_as_posted(self):
        sf = mock.Mock()
        record_posted(sf, "c1", "Ugw123.Ae8MMQ")
        fields = sf.upsert.call_args[0][3]
        self.assertEqual(fields["Status__c"], "Posted")
        self.assertEqual(fields["Instagram_Reply_Id__c"], "Ugw123.Ae8MMQ")

    def test_an_id_that_will_not_fit_still_counts_as_posted(self):
        sf = mock.Mock()
        sf.upsert.side_effect = [Exception("STRING_TOO_LONG: data value too large"), None]
        record_posted(sf, "c1", "x" * 200)
        fields = sf.upsert.call_args[0][3]
        self.assertEqual(fields["Status__c"], "Posted")
        self.assertNotIn("Instagram_Reply_Id__c", fields)
        self.assertIn("posted", fields["Error_Message__c"])


if __name__ == "__main__":
    unittest.main()
