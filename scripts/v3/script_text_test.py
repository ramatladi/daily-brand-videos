import unittest
from datetime import date, datetime
from types import SimpleNamespace

from scripts.brand_video.demos_catalog import ROTATION, select_demo
from scripts.v3 import backfill, news
from scripts.v3.replace import article_link, story_links
from scripts.v3.script_text import HEADING, clean_credit, size, with_script

BASE = ("A summary.\n\nRead the Full Glacier Models Journal Article\nhttps://glaciermodels.com/journal/x\n\n"
        "In the journal\n• One\n\nPhoto: kaboompics / Pexels\nImage source: https://www.pexels.com/photo/1/")


class ScriptTests(unittest.TestCase):
    def test_empty_names_never_reach_a_credit(self):
        for raw, want in (("null kaboompics / Pexels", "kaboompics / Pexels"), ("Photo: null kaboompics / Pexels", "Photo: kaboompics / Pexels"),
                          ("kaboompics null / Pexels", "kaboompics / Pexels"), ("Ana Nullman / Pexels", "Ana Nullman / Pexels")):
            self.assertEqual(clean_credit(raw), want)

    def test_script_is_whole_and_the_credit_stays_last(self):
        text = with_script(BASE, ["First <line>.", "Second line."])
        self.assertIn(HEADING + "\nFirst ‹line›.\n\nSecond line.\n\nPhoto: kaboompics", text)
        self.assertEqual(article_link(text), "https://glaciermodels.com/journal/x")

    def test_optional_text_gives_way_but_the_script_never_does(self):
        room = 5000 - size(with_script(BASE, ["x"]))
        line = "w" * (room + 10)   # a little too long unless the optional block goes
        text = with_script(BASE, [line])
        self.assertNotIn("In the journal", text)
        self.assertIn(line, text)
        with self.assertRaises(ValueError):
            with_script(BASE, ["word " * 1000])

    def test_news_descriptions_hold_every_spoken_word(self):
        used = [{"id": str(n), "title": f"Story {n}", "url": f"https://globalnewsflix.com/a/{n}/s", "credit": "Photo: A",
                 "script": f"Story {n}. It happened."} for n in range(3)]
        text = news.metadata("ZA", datetime(2026, 12, 24), "short", used)["description"]
        for said in (u["script"] for u in used):
            self.assertIn(said, text)
        self.assertNotIn("This is Global Newsflix", text)   # nothing in the script that is not spoken
        self.assertIn(news.closing("ZA"), news.metadata("ZA", datetime(2026, 12, 24), "video", used)["description"])
        self.assertEqual(story_links(text), [u["url"] for u in used])

    def test_backfill_uses_only_an_exact_match(self):
        brand = "nunagaming"
        plan = select_demo(brand, date(2026, 12, 20), offering=ROTATION[brand][0])
        cut = plan["video"]
        words = sum(len(b["narration"].split()) for b in cut["beats"])
        video = {"id": "x", "snippet": {"title": cut["title"], "description": cut["description"], "publishedAt": "2026-12-20T08:00:00Z"},
                 "contentDetails": {"duration": f"PT{int(words / 2.7) + 5}S"}}
        text, changes = backfill.corrected(brand, video)
        self.assertEqual(changes, ["script"])
        self.assertTrue(all(b["narration"] in text for b in cut["beats"]))
        video["snippet"]["title"] = "Something else | Nuna Gaming"
        self.assertEqual(backfill.corrected(brand, video)[0], cut["description"])

    def test_every_demo_fits(self):
        for brand, offerings in ROTATION.items():
            for name in offerings:
                plan = select_demo(brand, date(2026, 12, 20), offering=name)
                for kind in ("short", "video"):
                    text = with_script(plan[kind]["description"], [b["narration"] for b in plan[kind]["beats"]])
                    self.assertLessEqual(size(text), 5000)


if __name__ == "__main__":
    unittest.main()
