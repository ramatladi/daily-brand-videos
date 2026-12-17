import unittest
from dataclasses import replace
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .attribution import BRANDS, bluesky_text, destination, tumblr_link, vimeo_description
from .deliver import Clip
from .http import Failure
from .routes import DURATION_LIMITS, registry


class AttributionTests(unittest.TestCase):
    clip = Clip(Path("video.mp4"), None, "video", "slot", 300, "abc123_x-45",
                "News 🌍 – São Paulo", "Image credits", "a" * 64, "WW")

    def test_all_27_sources_are_distinct_on_each_platform_and_format(self):
        all_urls = set()
        self.assertEqual(set(BRANDS), {key for key in registry() if len(key) > 2})
        self.assertEqual(DURATION_LIMITS["bluesky"], (1, 300))
        for key in registry():
            for service in ("bluesky", "tumblr", "vimeo"):
                for kind in ("video", "short"):
                    _, url = destination(replace(self.clip, source=key, kind=kind), service)
                    parsed = urlsplit(url)
                    self.assertEqual(parsed.scheme, "https")
                    self.assertEqual(parsed.netloc, (key if key in BRANDS else "globalnewsflix") + ".com")
                    query = parse_qs(parsed.query)
                    self.assertEqual(query["utm_source"], [service])
                    self.assertEqual(query["utm_medium"], ["social"])
                    self.assertEqual(query["utm_content"], [kind + "-" + self.clip.youtube])
                    self.assertEqual(query["utm_campaign"], [key if key in BRANDS else "globalnewsflix-" + key.lower()])
                    if key == "WW":
                        self.assertEqual(query["global"], ["1"])
                    elif key not in BRANDS:
                        self.assertEqual(parsed.path, "/" + key.lower() + "/")
                    all_urls.add(url)
        self.assertEqual(len(all_urls), 162)

    def test_only_public_paths_on_matching_sites(self):
        for brand, path in {"tenthcommerce": "/p/example-123/", "mutualchapter": "/dating-tips/first/",
                            "glaciermodels": "/journal/example", "contifield": "/tools/json-flatten",
                            "frontier36": "/qr-code-generator", "nunagaming": "/games/pulse-orchard/"}.items():
            site = f"https://{brand}.com"
            for suffix in (".invalid" + path, "@other.example" + path, path + "?email=test", path + "#account",
                           "/admin", "/p/../secret", path + "%2Fprivate"):
                clip = replace(self.clip, source=brand, description=site + suffix)
                self.assertEqual(urlsplit(destination(clip, "vimeo")[1]).path, "/")
            clip = replace(self.clip, source=brand, description="https://unrelated.example\n" + site + path)
            self.assertEqual(urlsplit(destination(clip, "tumblr")[1]).path, path)

    def test_clickable_text_and_public_credits(self):
        body = bluesky_text(self.clip)
        self.assertTrue(body["text"].startswith(self.clip.title))
        first, second = body["facets"]
        for facet, label in [(first, "Visit GlobalNewsflix"), (second, "YouTube and credits")]:
            pos = facet["index"]
            self.assertEqual(body["text"].encode()[pos["byteStart"]:pos["byteEnd"]].decode(), label)
        self.assertIn(self.clip.youtube, second["features"][0]["uri"])
        block = tumblr_link(self.clip)
        self.assertEqual(block["formatting"][0]["end"], len(block["text"]))
        self.assertEqual(block["formatting"][0]["type"], "link")
        self.assertIn("Image credits", vimeo_description(self.clip))
        long_copy = vimeo_description(replace(self.clip, description="X" * 5000))
        self.assertLessEqual(len(long_copy), 5000)
        self.assertIn("youtube.com/watch?v=" + self.clip.youtube, long_copy)

    def test_fail_closed_for_unrecognised_or_untrusted_values(self):
        for change in ({"source": "QQ"}, {"source": ""}, {"youtube": "id&data=123"}, {"kind": "sponsored"}):
            with self.assertRaises(Failure):
                destination(replace(self.clip, **change), "tumblr")
        with self.assertRaises(Failure):
            destination(self.clip, "ads")
