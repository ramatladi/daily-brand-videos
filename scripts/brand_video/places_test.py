import unittest
import urllib.error

from .places import entry, patient


def page(licence="CC BY 4.0", **meta):
    data = {"LicenseShortName": licence, "LicenseUrl": "//creativecommons.org/licenses/by/4.0", "Artist": "<a href='x'>Ana &amp; Bo</a>", **meta}
    return {"pageid": 7, "title": "File:Grand Place (Brussels) 1.jpg", "imageinfo": [{
        "width": 5000, "thumbwidth": 3840, "url": "https://upload.wikimedia.org/o.jpg", "thumburl": "https://upload.wikimedia.org/t.jpg?x=1",
        "extmetadata": {key: {"value": value} for key, value in data.items()}}]}


class PlacesTests(unittest.TestCase):
    def test_credit_and_links_are_clean(self):
        photo = entry(page())
        self.assertEqual(("Ana & Bo", "https://upload.wikimedia.org/t.jpg", "https://creativecommons.org/licenses/by/4.0"),
                         (photo["author"], photo["image"], photo["license_url"]))
        self.assertEqual("https://commons.wikimedia.org/wiki/File:Grand_Place_%28Brussels%29_1.jpg", photo["source"])

    def test_sharealike_and_non_commercial_photos_are_refused(self):
        for licence in ("CC BY-SA 4.0", "CC BY-NC 2.0", "GFDL"):
            with self.assertRaises(ValueError):
                entry(page(licence))

    def fail(self, code, times, wait="3"):
        calls = []

        def ask():
            calls.append(1)
            if len(calls) <= times:
                raise urllib.error.HTTPError("u", code, "", {"Retry-After": wait}, None)
            return "ok"
        return ask, calls

    def test_waits_as_long_as_it_is_told(self):
        ask, _ = self.fail(429, 2)
        waits = []
        self.assertEqual("ok", patient(ask, pause=waits.append))
        self.assertEqual([3, 3], waits)

    def test_gives_up_in_the_end_and_never_repeats_another_error(self):
        for code, tries in ((429, 5), (404, 1)):
            ask, calls = self.fail(code, 99, "")
            with self.assertRaises(urllib.error.HTTPError):
                patient(ask, pause=lambda seconds: None)
            self.assertEqual(tries, len(calls))


if __name__ == "__main__":
    unittest.main()
