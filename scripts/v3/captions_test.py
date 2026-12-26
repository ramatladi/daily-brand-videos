import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from scripts.v3 import brand, captions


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

    def test_a_paragraph_is_cut_at_its_sentences_not_at_initials(self):
        text = "Ask J. Smith first. Is it open? Dates in the U.S. start late."
        found = captions.spread(0.0, 6.0, text)
        self.assertEqual(["Ask J. Smith first.", "Is it open?", "Dates in the U.S. start late."], [line for _, _, line in found])
        self.assertEqual((0.0, 6.0), (found[0][0], round(found[-1][1], 6)))


class BrandCaptionTests(unittest.TestCase):
    def test_an_article_photo_gets_captions_and_a_screenshot_does_not(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            shot = folder / "shot.png"
            Image.new("RGB", (400, 300), "navy").save(shot)
            voice = mock.Mock()
            voice.create.return_value = ([0.0] * 2400, 24000)
            cut = {"beats": [{"narration": "Trust grows slowly. Ask one thing."}, {"narration": "Tap the blue button."}]}
            with mock.patch.dict("sys.modules", {"soundfile": mock.Mock()}), mock.patch.object(brand, "encode_sequence") as encode, \
                    mock.patch.object(brand, "run"), mock.patch.object(brand, "seconds_of", return_value=30.0), mock.patch.object(brand, "MIN_SECONDS", 1):
                brand.render("short", cut, (None, [None, str(shot)], shot), folder, voice)
            photo, screenshot = (call.kwargs["words"] for call in encode.call_args_list)
            self.assertIn("Trust grows slowly.", photo.read_text())
            self.assertIsNone(screenshot)


if __name__ == "__main__":
    unittest.main()
