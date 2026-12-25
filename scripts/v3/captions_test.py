import unittest

from scripts.v3 import captions


class CaptionTests(unittest.TestCase):
    def test_every_word_is_shown_in_order_and_on_time(self):
        line = "Engineers replaced eleven timber piles on Friday, and Auckland Transport will add two evening sailings until the end of January."
        found = captions.cues([(1.0, 9.0, line), (9.2, 10.0, "It opens Monday.")], 44)
        self.assertEqual(line + " It opens Monday.", " ".join(text for _, _, text in found))
        self.assertTrue(all(len(text) <= 44 for _, _, text in found))
        self.assertEqual(1.0, found[0][0])
        self.assertAlmostEqual(9.0, found[-2][1])
        self.assertTrue(all(start < end for start, end, _ in found))
        self.assertTrue(all(one[1] <= other[0] + 1e-6 for one, other in zip(found, found[1:])))

    def test_text_cannot_carry_styling_commands(self):
        text = captions.ass("short", [(0, 61.5, r"A {\b0} bracket\N here")])
        event = next(line for line in text.splitlines() if line.startswith("Dialogue"))
        self.assertIn("0:00:00.00,0:01:01.50", event)
        self.assertNotIn("{", event)
        self.assertNotIn("\\", event)


if __name__ == "__main__":
    unittest.main()
