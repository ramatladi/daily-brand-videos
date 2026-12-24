import sys
import unittest
from unittest.mock import MagicMock, patch

from scripts.v3 import shortlinks as s

LONG = "https://glaciermodels.com/journal/working-with-stylists"


class Service:
    def __init__(self, fail=False):
        self.links, self.fail, self.calls = {}, fail, 0

    def __call__(self, page, **q):
        self.calls += 1
        if self.fail:
            return {"errorcode": 3, "errormessage": "Rate limit"}
        if page == "forward.php":
            return {"url": self.links[q["shorturl"]]}
        if q["shorturl"] in self.links:
            return {"errorcode": 2, "errormessage": "taken"}
        self.links[q["shorturl"]] = q["url"]
        return {"shorturl": s.API + q["shorturl"]}


class ShortLinkTests(unittest.TestCase):
    def run_it(self, text, service, **more):
        return s.shorten(text, ask=service, pause=0, cache={}, **more)

    def test_long_links_only(self):
        service = Service()
        text = self.run_it(f"Read\n{LONG}\nhttps://globalnewsflix.com/\nhttps://www.youtube.com/watch?v=abcdefghijk\nAgain {LONG}.", service)
        self.assertEqual(text.count(s.short(LONG)), 2)
        self.assertNotIn(LONG, text)
        self.assertIn("https://globalnewsflix.com/\nhttps://www.youtube.com/watch?v=abcdefghijk", text)
        self.assertTrue(text.endswith(s.short(LONG) + "."))
        self.assertLessEqual(len(s.short(LONG)), 25)
        self.assertEqual(s.expand(s.short(LONG), service), LONG)

    def test_a_second_run_reuses_the_link_and_a_stranger_is_refused(self):
        service = Service()
        self.run_it(LONG, service)
        self.assertEqual(self.run_it(LONG, service), s.short(LONG))
        service.links[s.alias(LONG)] = "https://example.com/other"
        self.assertEqual(self.run_it(LONG, service), LONG)

    def test_an_outage_keeps_the_full_links(self):
        service = Service(fail=True)
        self.assertEqual(self.run_it(f"{LONG}\n{LONG}-2", service), f"{LONG}\n{LONG}-2")
        self.assertEqual(service.calls, 1)

    def test_pickers_recognise_a_shortened_story(self):
        self.assertTrue(s.posted(LONG, {s.short(LONG + "/")}))
        self.assertFalse(s.posted(LONG + "-2", {s.short(LONG)}))

    def test_the_store_picker_skips_a_product_posted_with_a_short_link(self):
        from scripts.brand_video import commerce as c
        links = [f"https://tenthcommerce.com/p/item-{n}" for n in range(3)]
        fake = MagicMock(TimeoutError=TimeoutError)
        with (patch.dict(sys.modules, {"playwright": MagicMock(), "playwright.sync_api": fake}),
              patch.object(c, "product_url", lambda url: url if "/p/" in url else None),
              patch.object(c, "device_links", lambda page: list(links)),
              patch.object(c, "product_detail_at", lambda page, url: {"url": url}),
              patch.object(c, "fits", lambda *a: {}), patch.object(c, "walk_of", lambda cut: []),
              patch.object(c, "unposted_cut", lambda theme, source, kind, extras, titles: {"title": source["url"]})):
            plan = c.select_commerce("2026-12-24", used_urls=(s.short(links[0]), links[1]), used_titles=("Old title",))
        self.assertEqual({plan["short"]["title"], plan["video"]["title"]}, {links[2]})


if __name__ == "__main__":
    unittest.main()
