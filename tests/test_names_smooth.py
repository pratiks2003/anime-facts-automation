import unittest

from video.tts import kokoro_phonemes, one_stress


class OneStressTest(unittest.TestCase):
    def test_respelled_name_becomes_one_word(self):
        self.assertEqual(one_stress("ɹˈuːkˈiːˈɑː"), "ɹˈukiɑ")
        self.assertEqual(one_stress("kˈuːtʃˈiːkˈiː"), "kˈutʃiki")

    def test_each_word_keeps_its_own_stress(self):
        self.assertEqual(one_stress("flˈaʊ ɚ flˈaʊ ɚ"), "flˈaʊ ɚ flˈaʊ ɚ")


class KokoroPhonemesTest(unittest.TestCase):
    def setUp(self):
        try:
            from kokoro_onnx.tokenizer import Tokenizer
        except ImportError:
            self.skipTest("kokoro_onnx not installed")
        self.ph = Tokenizer().phonemize

    def test_name_is_smoothed_inside_the_sentence(self):
        out = kokoro_phonemes("Rukia froze the street.", {"Rukia": "Roo-kee-ah"}, self.ph)
        self.assertTrue(out.startswith("ɹˈukiɑ "), out)
        self.assertEqual(out.count("ˈ"), self.ph("froze the street.").count("ˈ") + 1)

    def test_sentence_without_names_is_untouched(self):
        self.assertEqual(kokoro_phonemes("The street froze.", {"Rukia": "Roo-kee-ah"}, self.ph), self.ph("The street froze."))


if __name__ == "__main__":
    unittest.main()
