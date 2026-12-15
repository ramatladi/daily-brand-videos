"""Framing rules for plan_shots (Sello's review, 15 Dec 2026): crops never cut a face, and fall back to the whole
photo. Run: python3 -m unittest scripts.v3.shots_test"""
import unittest
from unittest import mock

from PIL import Image

from scripts.v3 import shots


def photo(w, h):
    return Image.new("RGB", (w, h), (120, 110, 100))


class PlaceTests(unittest.TestCase):
    def test_crop_keeps_face_inside_the_drifting_window(self):
        subject = {"keep": (900, 200, 1100, 500), "centre": (800, 150, 1200, 900), "people": [], "tight": None}
        box = shots._place(photo(1600, 1067), 600, 1067, subject, 0.5)
        self.assertIsNotNone(box)
        margin = 600 * (1 - 1 / shots.PAN)
        self.assertLessEqual(box[0] + margin, 900)
        self.assertGreaterEqual(box[2] - margin, 1100)

    def test_face_too_wide_gives_no_crop(self):
        subject = {"keep": (300, 200, 1300, 500), "centre": (300, 200, 1300, 900), "people": [], "tight": None}
        self.assertIsNone(shots._place(photo(1600, 1067), 600, 1067, subject, 0.5))


class PlanTests(unittest.TestCase):
    def test_wide_group_in_a_short_shows_whole_then_one_person_at_a_time(self):
        a = {"keep": (200, 200, 400, 450), "centre": (150, 150, 450, 900)}
        b = {"keep": (1100, 200, 1300, 450), "centre": (1050, 150, 1350, 900)}
        subject = {"keep": (200, 200, 1300, 450), "centre": (150, 150, 1350, 900), "people": [a, b],
                   "tight": {"keep": (200, 230, 1300, 420), "centre": (200, 200, 1300, 600)}}
        with mock.patch.object(shots, "subject_box", return_value=subject), \
                mock.patch.object(shots, "whole_on_backdrop", side_effect=lambda p, s, t=None: Image.new("RGB", s, (0, 0, 0))):
            out = shots.plan_shots(photo(1600, 1067), (1080, 1920), 4)
        self.assertEqual(len(out), 4)
        self.assertTrue(any(img.getpixel((5, 5)) == (0, 0, 0) for img in out), "the whole picture appears")
        self.assertTrue(any(img.getpixel((5, 5)) != (0, 0, 0) for img in out), "crops on each person appear")

    def test_no_face_landscape_in_a_short_leads_with_the_whole_picture(self):
        with mock.patch.object(shots, "subject_box", return_value=None):
            out = shots.plan_shots(photo(1600, 1067), (1080, 1920), 3)
        self.assertEqual(len(out), 3)


if __name__ == "__main__":
    unittest.main()
