import unittest

from pipeline.run_reel import is_question, speakable


class SpeakableTest(unittest.TestCase):
    def test_questions_get_a_question_mark(self):
        s = {"scenes": [{"narration": "Which Black Bull do you think Yami understood most. Do you agree."}]}
        speakable(s)
        self.assertEqual(s["scenes"][0]["narration"], "Which Black Bull do you think Yami understood most? Do you agree?")

    def test_question_after_a_spoken_lead_in(self):
        """10 Dec Shikamaru outro: "So was that promotion fair, or was it shaped by a plan that changed." read flat."""
        for line in ["So was that promotion fair, or was it shaped by a plan that changed.", "And who would win.",
                     "Well, do you agree."]:
            self.assertTrue(is_question(line), line)
        for line in ["So Ichigo won.", "But he did it anyway.", "Then the plan changed.", "Now this is the strange part."]:
            self.assertFalse(is_question(line), line)

    def test_sign_offs_leave_the_caption(self):
        from pipeline.run_reel import drop_sign_offs
        s = {"caption": "Shikamaru lost and still got the vest.\nThanks for reading. Was that promotion fair?"}
        self.assertEqual(drop_sign_offs(s), ["Thanks for reading."])
        self.assertEqual(s["caption"], "Shikamaru lost and still got the vest.\nWas that promotion fair?")
        clean = {"caption": "Thanks to Temari, he lost. Fair?"}
        self.assertEqual(drop_sign_offs(clean), [])

    def test_statements_stay_statements(self):
        for line in ["When Ichigo arrived, everything changed.", "How he did it is unknown.",
                     "What makes it scary is the silence.", "Where Rukia goes, winter follows.", "Will Smith is here."]:
            self.assertFalse(is_question(line), line)

    def test_contractions(self):
        s = {"scenes": [{"narration": "Rukia does not rush the strike. That is why it stands out. It cannot be stopped."}]}
        speakable(s)
        self.assertEqual(s["scenes"][0]["narration"], "Rukia doesn't rush the strike. That's why it stands out. It can't be stopped.")

    def test_untouched_line_reports_nothing(self):
        s = {"scenes": [{"narration": "White steel. Clean lines!"}]}
        self.assertEqual(speakable(s), [])


if __name__ == "__main__":
    unittest.main()
