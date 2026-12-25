import unittest

from scripts.v3.evidence import key_words


class EvidenceTests(unittest.TestCase):
    def test_thumbnail_words_are_a_piece_of_the_headline(self):
        for title, words in (("Russia's pre-Christmas barrage on Ukraine kills at least 19 as ceasefire nears", "kills at least 19"),
                             ("Lightning kills six during football match in Limpopo", "Lightning kills six"),
                             ("How to fix subtitles that are out of sync | Contifield", "fix subtitles"),
                             ("Johannesburg cuts power and water to Nigerian consulate over R8.1m debt", "consulate over R8.1m debt")):
            self.assertEqual(words, key_words(title))
            self.assertIn(words, title)


if __name__ == "__main__":
    unittest.main()
