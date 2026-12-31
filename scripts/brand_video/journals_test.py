import io
import json
import tempfile
import unittest
from unittest import mock
from datetime import date
from pathlib import Path

from PIL import Image

from .editorial import verify_brand_editorial
from scripts.v3.quality import item_faults

from .journals_editorial import episode_cuts
from .journals import (CLIP_POOL, COVER_THEN_POOL, IMAGE_HOSTS, JournalImageUnavailable, PLACES, SITES, capture_journal, clips_shown, fetch_clip,
                       parse_page, select_journal)


DAY = date(2026, 12, 10)
no_download = mock.patch("scripts.brand_video.journals.fetch_clip", side_effect=lambda url, path: path.write_bytes(b"clip"))


def setUpModule():
    no_download.start()


def tearDownModule():
    no_download.stop()

SITE = SITES["mutualchapter"]
ARTICLE = SITE.origin + "/dating-tips/when-to-say-i-love-you/"
IMAGE = SITE.origin + "/articles/first-declaration-of-love.webp"


def page(*, visible_image=IMAGE, social_image=IMAGE, canonical=ARTICLE, published="2026-12-10"):
    return f'''<!doctype html><html><head>
      <link rel="canonical" href="{canonical}"><meta name="description" content="How to decide when to express love.">
      <meta property="og:image" content="{social_image}"><meta property="article:published_time" content="{published}">
    </head><body><main><article class="tip">
    <h1>When to say I love you: timing, nerves and hearing it back</h1>
    <figure class="article-cover"><img src="{visible_image}" alt="Two people talking by a window"></figure>
    <h2>Timing and readiness</h2><p>Pay attention to the ordinary moments that tell you how you work together.</p>
    <h2>How to say it</h2><p>Make time for an honest conversation when you are both comfortable.</p>
    </article></main></body></html>'''.encode()


def image_bytes(color="navy"):
    with io.BytesIO() as buffer:
        Image.new("RGB", (720, 720), color).save(buffer, format="WEBP")
        return buffer.getvalue()


class JournalsTests(unittest.TestCase):
    def test_exact_original_image_and_distinct_cuts(self):
        bytes_ = image_bytes()

        def reader(url, *, media=False):
            self.assertEqual(url, IMAGE if media else ARTICLE)
            return bytes_ if media else page()

        plan = select_journal("mutualchapter", DAY, article_url=ARTICLE, reader=reader)
        verify_brand_editorial(plan)
        self.assertTrue(plan["qa"]["exact_article_image"])
        self.assertIn("10.1177/02654075221075264", plan["video"]["description"])
        self.assertNotEqual(plan["video"]["beats"][0]["narration"], plan["short"]["beats"][0]["narration"])
        with tempfile.TemporaryDirectory() as directory:
            captured = capture_journal(plan, directory, reader=reader)
            self.assertEqual(Path(captured["image"]).read_bytes(), bytes_)
            self.assertEqual(captured["sha256"], plan["source"]["image_details"]["sha256"])

    @mock.patch.dict("scripts.brand_video.journals.VIDEO_ONLY_POOLS", clear=True)
    def test_generic_site_card_is_not_article_art(self):
        generic = SITE.origin + "/og-image.png"

        def reader(url, *, media=False):
            self.assertFalse(media, "Generic brand imagery must never be downloaded as a thumbnail")
            return page(visible_image=generic, social_image=generic)

        with self.assertRaises(JournalImageUnavailable):
            select_journal("mutualchapter", DAY, article_url=ARTICLE, reader=reader)

    def test_licensed_cover_keeps_attribution_in_both_descriptions(self):
        attributed = page().replace(
            b'<figure class="article-cover">',
            b'<figure class="article-cover" data-image-credit="freestocks.org" '
            b'data-image-source="https://commons.wikimedia.org/wiki/File:Example.jpg" '
            b'data-image-license="https://creativecommons.org/publicdomain/zero/1.0/">',
        )
        original = image_bytes()
        plan = select_journal("mutualchapter", DAY, article_url=ARTICLE,
                              reader=lambda url, media=False: original if media else attributed)
        for kind in ("video", "short"):
            self.assertIn("Photo: freestocks.org", plan[kind]["description"])
            self.assertIn("https://creativecommons.org/publicdomain/zero/1.0/", plan[kind]["description"])
        with tempfile.TemporaryDirectory() as directory, self.assertRaises(JournalImageUnavailable):
            capture_journal(plan, directory, reader=lambda url, media=False: original if media else page())

    @mock.patch.dict("scripts.brand_video.journals.VIDEO_ONLY_POOLS", clear=True)
    def test_social_image_without_article_image_is_rejected(self):
        with self.assertRaises(JournalImageUnavailable):
            select_journal("mutualchapter", DAY, article_url=ARTICLE, reader=lambda url: page(visible_image=""))

    @mock.patch.dict("scripts.brand_video.journals.VIDEO_ONLY_POOLS", clear=True)
    def test_private_images_cannot_be_used(self):
        private = SITE.origin + "/app/profiles/photo.webp"
        with self.assertRaises(JournalImageUnavailable):
            select_journal("mutualchapter", DAY, article_url=ARTICLE, reader=lambda url: page(visible_image=private, social_image=private))

    def test_future_or_mismatched_article_fails(self):
        for invalid_page in (page(published="2026-12-11"), page(canonical=SITE.origin + "/dating-tips/another-article/")):
            with self.subTest(page=invalid_page), self.assertRaises(ValueError):
                select_journal("mutualchapter", DAY, article_url=ARTICLE, reader=lambda url: invalid_page)

    def test_changed_image_digest_holds_capture(self):
        plan = select_journal("mutualchapter", DAY, article_url=ARTICLE, reader=lambda url, media=False: image_bytes() if media else page())
        with tempfile.TemporaryDirectory() as directory, self.assertRaises(JournalImageUnavailable):
            capture_journal(plan, directory, reader=lambda url, media=False: image_bytes("red") if media else page())

    def test_edited_article_holds_capture_even_with_the_same_picture(self):
        plan = select_journal("mutualchapter", DAY, article_url=ARTICLE, reader=lambda url, media=False: image_bytes() if media else page())
        updated = page().replace(b"honest conversation", b"open conversation")
        with tempfile.TemporaryDirectory() as directory, self.assertRaises(JournalImageUnavailable):
            capture_journal(plan, directory, reader=lambda url, media=False: image_bytes() if media else updated)

class PicturesTests(unittest.TestCase):
    """Sello, 31 Dec 2026: several pictures in every video that uses a picture, and free videos where they fit."""

    COVER = SITES["glaciermodels"].origin + "/covers/casting.webp"
    URL = SITES["glaciermodels"].origin + "/journal/first-casting"

    def glacier(self, url, *, media=False):
        return image_bytes() if media else page(canonical=self.URL, visible_image=self.COVER, social_image=self.COVER)

    def setUp(self):
        cuts = lambda *_: tuple({"title": kind, "description": "A summary.", "framing": {"brand": "Glacier Models"}} for kind in ("video", "short"))
        for patch in (mock.patch("scripts.brand_video.journals_editorial.episode_cuts", side_effect=cuts),):
            patch.start()
            self.addCleanup(patch.stop)

    def test_glacier_models_opens_on_its_own_cover_and_then_changes_picture(self):
        source = select_journal("glaciermodels", DAY, article_url=self.URL, reader=self.glacier)["source"]
        self.assertEqual(self.COVER, source["gallery"][0]["image"])
        self.assertEqual(7, len({photo["image"] for photo in source["gallery"]}))

    def test_the_description_credits_what_each_format_shows(self):
        plan = select_journal("glaciermodels", DAY, article_url=self.URL, reader=self.glacier)
        for kind in ("video", "short"):
            shown = clips_shown(plan["source"]["clips"], kind)
            self.assertTrue(0 < len(shown) <= 3)
            for item in [*plan["source"]["gallery"][1:], *plan["source"]["clips"]]:
                there = item["attribution"]["source"] in plan[kind]["description"]
                self.assertEqual(there, "image" in item or item in shown)

    def test_a_missing_clip_does_not_cost_the_video(self):
        plan = select_journal("glaciermodels", DAY, article_url=self.URL, reader=self.glacier)
        with tempfile.TemporaryDirectory() as folder, mock.patch("scripts.brand_video.journals.fetch_clip", side_effect=OSError("404")):
            proof = capture_journal(plan, folder, reader=self.glacier)
        self.assertEqual(([], 7), (proof["clips"], len(proof["gallery"])))

    def test_every_pool_entry_is_credited_and_from_a_reviewed_host(self):
        for photo in json.loads(COVER_THEN_POOL["glaciermodels"].read_text(encoding="utf-8"))["photos"]:
            self.assertTrue(photo["photographer"] and photo["alt"])
        for brand, clips in json.loads(CLIP_POOL.read_text(encoding="utf-8"))["brands"].items():
            for kind in ("video", "short"):
                self.assertGreaterEqual(sum(kind in clip["formats"] for clip in clips), 3, brand)
            for clip in clips:
                self.assertTrue(clip["photographer"] and clip["url"].startswith("https://cdn.pixabay.com/video/"))

    def test_only_the_reviewed_host_is_downloaded_from(self):
        with self.assertRaises(ValueError):
            fetch_clip("https://example.com/a.mp4", Path("x"))


class NothingLeftTests(unittest.TestCase):
    """Glacier Models, 25 Dec 2026: the log named one article without a photo and not that the rest was posted or unsearched."""

    BASE = SITES["glaciermodels"].origin + "/journal/"

    def choose(self, *, older=(), **pages):
        def reader(url, *, media=False):
            if media:
                return image_bytes()
            slug = url.removeprefix(self.BASE)
            if url.endswith("/sitemap.xml"):
                if older is None:
                    raise OSError("unavailable")
                rows = "".join(f"<url><loc>{link}</loc></url>" for link in older)
                return f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{rows}</urlset>'.encode()
            if slug == url:
                return "".join(f'<a href="/journal/{name}">x</a>' for name in ("posted", "no-photo", "no-search", *pages)).encode()
            return pages.get(slug) or self.article(slug, "" if slug == "no-photo" else "photo")

        return select_journal("glaciermodels", DAY, used_urls=(self.BASE + "posted",), reader=reader,
                              demand=lambda title, about: None if "no-search" in title else "saying no")

    def article(self, slug, photo):
        picture = SITES["glaciermodels"].origin + f"/{photo}.webp" if photo else ""
        return page(canonical=self.BASE + slug, visible_image=picture, social_image=picture).replace(b"When to say I love you", slug.encode())

    def test_the_failure_says_what_became_of_every_article(self):
        with self.assertRaises(JournalImageUnavailable) as caught:
            self.choose()
        for part in ("3 listed, 1 already posted", "1 without a real search", "/journal/no-photo: No unambiguous article-specific image"):
            self.assertIn(part, str(caught.exception))

    def test_an_article_without_a_photo_does_not_block_the_next_one(self):
        with mock.patch("scripts.brand_video.journals.episode_plan", return_value={"video": {"title": "a", "framing": {"brand": "b"}}, "short": {"title": "c"}}) as planned, \
                mock.patch("scripts.brand_video.demand.lead_with"):
            self.choose(ready=self.article("ready", "photo"))
        self.assertEqual(self.BASE + "ready", planned.call_args.args[1]["url"])

    def test_an_older_article_is_found_through_the_sitemap(self):
        site = SITES["glaciermodels"]
        with mock.patch("scripts.brand_video.journals.episode_plan", return_value={"video": {"title": "a", "framing": {"brand": "b"}}, "short": {"title": "c"}}) as planned, \
                mock.patch("scripts.brand_video.demand.lead_with"):
            self.choose(older=(site.origin + "/about", self.BASE + "posted", self.BASE + "old"))
        self.assertEqual(self.BASE + "old", planned.call_args.args[1]["url"])

    def test_an_unreadable_sitemap_leaves_the_listed_articles(self):
        with self.assertRaises(JournalImageUnavailable) as caught:
            self.choose(older=None)
        self.assertIn("3 listed", str(caught.exception))


class ShortTests(unittest.TestCase):
    SOURCE = {"title": "How to play Codebreaker: rules, controls and tips", "url": "https://nunagaming.com/articles/codebreaker", "published": "2026-12-20",
              "synopsis": "Learn Codebreaker: crack a hidden four-digit code before your guesses run out."}
    SECTIONS = {"The goal": ["Find the four-digit code before you run out of guesses. Each digit is between 0 and 5, and digits can repeat freely."],
                "Reading the clues": ["Exact counts digits that are correct and in the correct position. Misplaced counts the other digits that appear."],
                "Play it offline with Flight mode": ["Play Codebreaker on a plane once you have saved it. The game is then stored on your device for offline use."]}

    def cuts(self, focus):
        return episode_cuts("nunagaming", self.SOURCE, self.SECTIONS, focus)

    def test_the_subject_comes_first_and_no_greeting(self):
        video, short = self.cuts("how to play codebreaker")
        self.assertTrue(video["beats"][0]["narration"].startswith("Learn Codebreaker"))
        self.assertEqual("How to play Codebreaker.", short["beats"][0]["narration"])
        self.assertIn("Find the four-digit code", short["beats"][1]["narration"])   # the preview told "Flight mode" instead
        for cut in (video, short):
            self.assertEqual([], item_faults(cut, [beat["narration"] for beat in cut["beats"]]))

    def test_an_article_that_does_not_answer_the_search_is_passed_over(self):
        with self.assertRaises(ValueError):
            self.cuts("independence day timor leste")

    def test_fragments_of_a_list_are_not_narrated(self):
        page = parse_page(b"<article><h2>Monday</h2><ul><li>Azerbaijan: State Flag Day<a href='/x'>Azerbaijan 5-day workweek holiday dates 2026</a></li></ul></article>")
        self.assertEqual(["Azerbaijan: State Flag Day Azerbaijan 5-day workweek holiday dates 2026"], page.sections["Monday"])
        with self.assertRaises(ValueError):
            episode_cuts("nunagaming", self.SOURCE, {name: page.sections["Monday"] for name in "abc"})


class VideoOnlyPoolTests(unittest.TestCase):
    def test_imageless_mutualchapter_article_uses_a_credited_pool_photo(self):
        generic = SITE.origin + "/og-image.png"
        original = image_bytes()

        def reader(url, *, media=False):
            if media:
                self.assertTrue(url.startswith("https://images.pexels.com/photos/"), url)
                return original
            return page(visible_image=generic, social_image=generic)

        plan = select_journal("mutualchapter", DAY, article_url=ARTICLE, reader=reader)
        self.assertEqual(plan["source"]["image_origin"], "video-only pool")
        for kind in ("video", "short"):
            self.assertIn("/ Pexels", plan[kind]["description"])
            self.assertIn("https://www.pexels.com/license/", plan[kind]["description"])
        again = select_journal("mutualchapter", DAY, article_url=ARTICLE, reader=reader)
        self.assertEqual(plan["source"]["image"], again["source"]["image"])   # stable for capture's recheck

    def country_page(self):
        links = "".join(f'<a href="/dating/belgium/{city}/">{city}</a>' for city in ("brussels", "ghent", "antwerp"))
        return page(visible_image="", social_image="").replace(b"Make time for", f"Meet in {links}. Make time for".encode())

    def test_a_country_story_shows_its_own_places_between_the_people(self):
        reader = lambda url, media=False: image_bytes() if media else self.country_page()
        plan = select_journal("mutualchapter", DAY, article_url=ARTICLE, reader=reader)
        gallery = plan["source"]["gallery"]
        self.assertEqual([], plan["source"]["clips"])   # a sunset from anywhere is not that country
        hosts = ["wikimedia" in photo["image"] for photo in gallery]
        self.assertEqual([True, False, True, False, True, False, True], hosts)
        self.assertEqual(len(gallery), len({photo["image"] for photo in gallery}))
        places = json.loads(PLACES["mutualchapter"].read_text(encoding="utf-8"))["countries"]["belgium"]
        self.assertEqual([photo["image"] for photo in places], [photo["image"] for photo in gallery if "wikimedia" in photo["image"]])
        for kind in ("video", "short"):
            for photo in gallery:
                self.assertIn(photo["attribution"]["source"], plan[kind]["description"])
                self.assertIn(photo["attribution"]["license"], plan[kind]["description"])
        verify_brand_editorial(plan)

    def test_a_country_without_photos_never_borrows_another_countrys(self):
        reader = lambda url, media=False: image_bytes() if media else self.country_page().replace(b"/dating/belgium/", b"/dating/atlantis/")
        gallery = select_journal("mutualchapter", DAY, article_url=ARTICLE, reader=reader)["source"]["gallery"]
        self.assertTrue(all("pexels" in photo["image"] for photo in gallery))
        self.assertEqual(7, len({photo["image"] for photo in gallery}))

    def test_a_missing_extra_photo_does_not_cost_the_video(self):
        def reader(url, *, media=False):
            if media and "pexels" in url:
                raise OSError("404")
            return image_bytes() if media else self.country_page()

        plan = select_journal("mutualchapter", DAY, article_url=ARTICLE, reader=reader)
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(4, len(capture_journal(plan, directory, reader=reader)["gallery"]))

    def test_every_listed_place_is_credited_and_free_to_use(self):
        countries = json.loads(PLACES["mutualchapter"].read_text(encoding="utf-8"))["countries"]
        self.assertGreater(len(countries), 60)
        for slug, photos in countries.items():
            self.assertTrue(photos, slug)
            for photo in photos:
                self.assertRegex(photo["image"], r"^https://(?:upload|thumb)\.wikimedia\.org/wikipedia/commons/")
                self.assertIn(photo["image"].split("/")[2], IMAGE_HOSTS)   # or the download would refuse it
                self.assertTrue(photo["source"].startswith("https://commons.wikimedia.org/wiki/File:"))
                self.assertRegex(photo["license"], r"^(?:CC0|Public domain|CC BY \d)")   # never ShareAlike or non-commercial
                self.assertTrue(photo["author"] and photo["license_url"].startswith("https://"), photo)
                self.assertNotRegex(photo["source"], r"\s")

