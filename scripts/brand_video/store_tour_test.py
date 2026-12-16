"""The weekly store tour always covers every department and never repeats itself week to week."""

import unittest

from scripts.brand_video.editorial import verify_brand_editorial
from scripts.brand_video.store_tour import choose, plan_tour
from scripts.brand_video.store_tour_copy import ANGLES, DEPARTMENTS, SERVICES, spoken
from scripts.v3.tour import camera, chapters


def store(**extra):
    departments = [{"slug": slug, "name": name.title(), "count": 30 + 97 * n, "brands": ["HP", "Dell"],
                    "products": ["x"], "url": f"https://tenthcommerce.com/d/{slug}/"} for n, (slug, (name, _v, _s)) in enumerate(DEPARTMENTS.items())]
    return {"departments": departments, "total": sum(d["count"] for d in departments), "services": list(SERVICES), **extra}


class StoreTourTests(unittest.TestCase):
    def test_numbers(self):
        self.assertEqual(spoken(1213), "one thousand two hundred and thirteen")
        self.assertEqual(spoken(3005), "three thousand and five")
        self.assertEqual(spoken(30), "thirty")

    def test_every_week_covers_the_whole_store(self):
        seen = store()
        for week in range(105_700, 105_736):
            plan = plan_tour(seen, week)
            verify_brand_editorial(plan)
            for kind, floor, ceiling in (("video", 330, 700), ("short", 100, 330)):
                beats = plan[kind]["beats"]
                stops = [b["shot"] for b in beats if b["shot"].startswith("d:")]
                self.assertEqual(sorted(stops), sorted("d:" + slug for slug in DEPARTMENTS))
                text = " ".join(b["narration"] for b in beats)
                self.assertNotRegex(text, r"[{}\d]")
                self.assertTrue(floor <= len(text.split()) <= ceiling, (kind, week, len(text.split())))
            self.assertLessEqual(len(plan["short"]["title"]), 91)

    def test_angles_differ(self):
        for week in range(60):
            video, short = choose(week)
            self.assertNotEqual(video["key"], short["key"])
            self.assertNotEqual(video["key"], choose(week + 1)[0]["key"])
        seen = store()
        for week in range(0, 18):   # an angle that comes round again is worded differently
            a, b = plan_tour(seen, week), plan_tour(seen, week + len(ANGLES))
            self.assertNotEqual([x["narration"] for x in a["video"]["beats"]], [x["narration"] for x in b["video"]["beats"]])

    def test_new_department_and_missing_brands(self):
        seen = store()
        seen["departments"].append({"slug": "cameras", "name": "Cameras & Drones", "count": 12, "brands": [],
                                    "products": ["x"], "url": "https://tenthcommerce.com/d/cameras/"})
        for item in seen["departments"]:
            item["brands"] = []
        text = " ".join(b["narration"] for b in plan_tour(seen, 7)["video"]["beats"])
        self.assertIn("Cameras and Drones. Twelve listings", text)

    def test_camera_and_chapters(self):
        path = [camera(n / 25, 9, 1500, 4000) for n in range(225)]
        self.assertEqual(path, sorted(path))
        self.assertTrue(path[0] == 0 and path[-1] <= 4000)
        beats = [{"chapter": str(n)} for n in range(12)]
        marks = chapters(beats, [150] * 12)
        self.assertTrue(marks[0].startswith("0:00"))
        clock = [int(m.split(":")[0]) * 60 + int(m.split(":")[1][:2]) for m in marks]
        self.assertTrue(all(b - a >= 10 for a, b in zip(clock, clock[1:])))


if __name__ == "__main__":
    unittest.main()
