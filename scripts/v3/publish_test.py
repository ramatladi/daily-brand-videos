import unittest

from scripts.v3.publish import shortfall


class ShortfallTests(unittest.TestCase):
    def test_only_repeats_is_an_error_a_partial_run_a_warning_and_a_full_run_silent(self):
        both = {"short": {}, "video": {}}
        self.assertEqual("error", shortfall(both, {}, {"short": "'A' repeats x", "video": "'B' repeats y"})[0])
        level, message = shortfall(both, {"video": "u"}, {"short": "'A' repeats x"})
        self.assertEqual("warning", level)
        self.assertIn("'A' repeats x", message)
        self.assertIsNone(shortfall(both, {"video": "u", "short": "u"}, {}))

    def test_a_quiet_news_day_says_why(self):
        self.assertEqual(("warning", "Nothing uploaded: 1 illustrated story(ies), too few for a round-up"),
                         shortfall({"skipped": "1 illustrated story(ies), too few for a round-up"}, {}, {}))


if __name__ == "__main__":
    unittest.main()
