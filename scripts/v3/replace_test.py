import unittest

from scripts.v3.replace import article_link, plan_for, story_links

NEWS = """Global Newsflix United Kingdom, 15 December 2026.

In this Short
1. First story
   https://globalnewsflix.com/a/0123456789abcdef/first
2. Second story
   https://globalnewsflix.com/a/fedcba9876543210/second

Read more United Kingdom news on Global Newsflix:
https://globalnewsflix.com/gb

Image credits
1. Someone / Agency"""

BRAND = """How UP Diliman students can meet modelling work through a phone.

Read the Full Glacier Models Journal Article
https://glaciermodels.com/journal/sixty-seconds

Browse the Glacier Models Journal
https://glaciermodels.com/journal"""


class ReplaceTests(unittest.TestCase):
    def test_news_links_in_order(self):
        self.assertEqual(story_links(NEWS), ["https://globalnewsflix.com/a/0123456789abcdef/first",
                                             "https://globalnewsflix.com/a/fedcba9876543210/second"])

    def test_news_kind(self):
        plan = plan_for({"id": "x", "snippet": {"title": "t", "description": NEWS}}, brand=False)
        self.assertEqual(plan["kind"], "short")
        plan = plan_for({"id": "x", "snippet": {"title": "t", "description": NEWS.replace("In this Short", "In this bulletin")}}, brand=False)
        self.assertEqual(plan["kind"], "video")

    def test_brand_article_and_kind(self):
        self.assertEqual(article_link(BRAND), "https://glaciermodels.com/journal/sixty-seconds")
        plan = plan_for({"id": "y", "snippet": {"title": "A | Glacier Models #shorts", "description": BRAND}}, brand=True)
        self.assertEqual((plan["kind"], plan["urls"]), ("short", ["https://glaciermodels.com/journal/sixty-seconds"]))


if __name__ == "__main__":
    unittest.main()
