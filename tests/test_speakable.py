import unittest

from pipeline.run_reel import is_question, speakable


class SpeakableTest(unittest.TestCase):
    def test_questions_get_a_question_mark(self):
        s = {"scenes": [{"narration": "Which Black Bull do you think Yami understood most. Do you agree."}]}
        speakable(s)
        self.assertEqual(s["scenes"][0]["narration"], "Which Black Bull do you think Yami understood most? Do you agree?")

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
