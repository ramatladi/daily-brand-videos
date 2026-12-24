import unittest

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


if __name__ == "__main__":
    unittest.main()
