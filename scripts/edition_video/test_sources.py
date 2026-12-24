"""Exercise the publisher's article, image, and exact-edition source rules."""

import base64
import json
import unittest
from dataclasses import replace
from datetime import datetime, timezone
from urllib.error import HTTPError

from .source import EDITION_NAMES, SITE, get_story, get_story_by_id, iter_stories, read_story
from .translate import checked_translation, english_numbers, translated_draft


NOW = datetime(2026, 12, 10, 8, tzinfo=timezone.utc)
NOW_MS = int(NOW.timestamp() * 1000)
ID = "a1b79d3caf6380a6"
OTHER = "f1b79d3caf6380a6"
PHOTO_HASH = "ae" * 32
PHOTO = f"/media/photos/{PHOTO_HASH}.jpg"
VARIANT = f"/media/photos/{PHOTO_HASH}/w1200.webp"
BODY = (
    "The council approved the infrastructure plan on Wednesday after three public hearings. "
    "It allocated twelve million dollars to improve access to the station and repair two bridges. "
    "Construction is scheduled to begin in June after the environmental review is complete. "
    "Local buses will continue to run during the work, with detours listed on the council website. "
    "The transport committee will review progress and publish the next update in September."
)


def page(edition="US", article_id=ID, image=PHOTO, og=PHOTO, hero=VARIANT,
         expires=NOW_MS + 60000, body=BODY, credit="Photo: Publisher", language=None):
    language = language or ("zh-HK" if edition == "HK" else "en")
    canonical = f"{SITE}/a/{article_id}/the-council-plan"
    metadata = json.dumps({"id": article_id, "t": "The council plan", "c": edition, "i": image})
    return f"""<link rel="canonical" href="{canonical}">
    <meta property="og:image" content="{og}"><meta property="article:section" content="Local News">
    <article data-article="{article_id}" data-lang="{language}" data-news-until="{expires}">
    <p class="dek">The local council has approved an infrastructure plan.</p>
    <button id="saveBtn" data-save='{metadata}'></button>
    <figure class="figure"><div class="img photo"><img src="{hero}"></div><figcaption>{credit}</figcaption></figure>
    <div class="story" id="story"><p>{body}</p></div>
    <p class="source-reference"><a href="https://council.example/plan">Council plan</a></p>
    </article>"""


class EditionSourceTests(unittest.TestCase):
    def test_all_configured_editions_require_their_own_article(self):
        self.assertEqual(len(EDITION_NAMES), 21)
        for edition in EDITION_NAMES:
            with self.subTest(edition=edition):
                story = read_story(page(edition=edition), ID, edition, NOW_MS)
                self.assertEqual(story.country, edition)
                self.assertEqual(story.image, SITE + PHOTO)
                self.assertEqual(story.section, "Local News")
                self.assertEqual(story.sources, ["https://council.example/plan"])
                other = "US" if edition != "US" else "GB"
                self.assertIsNone(read_story(page(edition=edition), ID, other, NOW_MS))

    def test_detect_wrong_hero_and_brand_placeholder(self):
        self.assertIsNone(read_story(page(hero="/media/unrelated.jpg"), ID, "US", NOW_MS))
        self.assertIsNone(read_story(page(image="/brand/og.png", og="/brand/og.png", hero="/brand/og.png"), ID, "US", NOW_MS))
        no_lead = page(og="/media/unrelated.jpg").replace(f'<img src="{VARIANT}">', "")
        self.assertIsNone(read_story(no_lead, ID, "US", NOW_MS))
        self.assertIsNone(read_story(page(credit="") + "<figure><figcaption>Unrelated credit</figcaption></figure>", ID, "US", NOW_MS))

    def test_unusable_articles_are_named_with_their_reason(self):
        why = {}
        read_story(page(credit=""), ID, "US", NOW_MS, why=why)
        read_story(page(expires=NOW_MS - 1), OTHER, "US", NOW_MS, why=why)
        self.assertEqual(why, {"no credited photo on the site": {ID}, "too old": {OTHER}})
        self.assertIsNotNone(read_story(page(), ID, "US", NOW_MS, why=why))
        self.assertEqual(len(why), 2)
        why = {}
        rows = json.dumps([{"country": "LU", "id": ID, "image": None}]).encode()
        found = iter_stories("LU", lambda url: rows if "api" in url else b"", NOW, why=why)
        self.assertEqual((list(found), why), ([], {"no credited photo on the site": {ID}}))

    def test_exact_rendition_resolves_when_social_image_is_different(self):
        story = read_story(page(og="/media/unrelated.jpg"), ID, "US", NOW_MS)
        self.assertEqual(story.image, SITE + VARIANT)
        external = "https://images.publisher.example/credited.jpg?a=1"
        token = base64.urlsafe_b64encode(external.encode()).decode().rstrip("=")
        proxy = f"/img/1200/valid-signature/{token}"
        story = read_story(page(image=external, og=external, hero=proxy), ID, "US", NOW_MS)
        self.assertEqual(story.image, SITE + proxy)
        self.assertIsNone(read_story(page(image=external, og=external, hero=external), ID, "US", NOW_MS))

    def test_stale_or_future_reporting_is_held(self):
        self.assertIsNone(read_story(page(expires=NOW_MS), ID, "US", NOW_MS))
        self.assertIsNone(read_story(page(expires=NOW_MS + 49 * 3600000), ID, "US", NOW_MS))
        story = read_story(page(), ID, "US", NOW_MS)
        self.assertEqual(story.published_at, "2026-12-08T08:01:00+00:00")
        self.assertEqual(story.fresh_until, "2026-12-10T08:01:00+00:00")

    def test_candidate_failure_thin_story_and_feed_fallback(self):
        local = f"{SITE}/us/"
        invalid = f"{SITE}/a/{OTHER}/gone"
        fallback = f"{SITE}/a/{ID}/the-council-plan"
        feed = f"{SITE}/api/articles.json?country=US"
        responses = {
            local: f'<a href="{invalid}">Gone</a>',
            feed: json.dumps([{"id": ID, "country": "US", "image": PHOTO, "url": fallback,
                               "reported": "2026-12-10T07:00:00Z"}]),
            fallback: page(),
        }

        def download(url):
            if url == invalid:
                raise HTTPError(url, 404, "not found", {}, None)
            return responses[url].encode()

        self.assertEqual(get_story("US", download, NOW).id, ID)
        self.assertIsNone(get_story("US", download, NOW, exclude={ID}))
        responses[fallback] = page(body="Only a single uninformative sentence.")
        self.assertIsNone(get_story("US", download, NOW))

    def test_explicit_resume_revalidates_original_edition(self):
        def download(url):
            self.assertEqual(url, f"{SITE}/a/{ID}")
            return page().encode()

        self.assertEqual(get_story_by_id("US", ID, download, NOW).id, ID)
        self.assertIsNone(get_story_by_id("GB", ID, download, NOW))

    def test_english_candidates_keep_the_exact_edition_and_skip_known_localized_feed_items(self):
        fallback_id, foreign_id, stale_id, no_credit_id, known_localized_id = (
            character * 16 for character in "bcdef"
        )
        home = f"{SITE}/de/"
        feed = f"{SITE}/api/articles.json?country=DE"
        fallback = f"{SITE}/a/{fallback_id}/english"
        local_titles = [ID, foreign_id, stale_id, no_credit_id]
        responses = {home: "".join(f'<a href="/a/{id}/article">Report</a>' for id in local_titles),
                     f"{SITE}/a/{ID}/article": page(edition="DE", language="de"),
                     f"{SITE}/a/{foreign_id}/article": page(edition="GB", article_id=foreign_id, language="en-GB"),
                     f"{SITE}/a/{stale_id}/article": page(edition="DE", article_id=stale_id, expires=NOW_MS),
                     f"{SITE}/a/{no_credit_id}/article": page(edition="DE", article_id=no_credit_id, credit=""),
                     fallback: page(edition="DE", article_id=fallback_id, language="en-US")}
        reports = [
            {"id": known_localized_id, "url": f"{SITE}/a/{known_localized_id}/known-localized", "lang": "de-DE"},
            {"id": fallback_id, "url": fallback, "lang": "en-US"},
        ]
        responses[feed] = json.dumps([{**item, "country": "DE", "image": PHOTO,
                                       "reported": "2026-12-10T07:00:00Z"} for item in reports])
        calls = []

        def download(url):
            calls.append(url)
            return responses[url].encode()

        self.assertEqual([fallback_id], [story.id for story in iter_stories("DE", download, NOW, language="en")])
        self.assertEqual(1, calls.count(home))
        self.assertEqual(1, calls.count(feed))
        self.assertNotIn(reports[0]["url"], calls)

    def test_candidate_iterator_does_not_restart_the_edition_page(self):
        home = f"{SITE}/de/"
        responses = {home: f'<a href="/a/{ID}/first">First</a><a href="/a/{OTHER}/second">Second</a>',
                     f"{SITE}/a/{ID}/first": page(edition="DE", article_id=ID),
                     f"{SITE}/a/{OTHER}/second": page(edition="DE", article_id=OTHER)}
        calls = []

        def download(url):
            calls.append(url)
            return responses[url].encode()

        choices = iter_stories("DE", download, NOW, language="en")
        self.assertEqual(ID, next(choices).id)
        self.assertEqual(OTHER, next(choices).id)
        self.assertEqual(list(responses), calls)

    def test_numbers_copied_in_the_source_style_are_written_the_english_way(self):
        """Norway and Monaco lost stories on 23 Dec 2026 although no number was wrong."""
        for language, source, copied, english in (
                ("no", "Over 1.500 fly", "Over 1.500 flights", "Over 1,500 flights"),
                ("no", "2,5 millioner", "2,5 million", "2.5 million"),
                ("fr", "1 500 euros", "1 500 euros", "1,500 euros"),
                ("fr", "12 300,50 euros", "12 300,50 euros", "12,300.50 euros"),
                ("da", "Mødet 1.12.2026", "Meeting 1.12.2026", "Meeting 1.12.2026")):
            self.assertEqual(english_numbers(source, copied, language), english)
            self.assertEqual(checked_translation(source, copied, language, tuple), english)

    def test_another_wording_is_used_only_when_every_number_matches(self):
        good = lambda: ["Three killed", "2 killed, 15 hurt", "2 killed and 15 hurt"]
        self.assertEqual(checked_translation("2 tués, 15 blessés", "2 killed", "fr", good), "2 killed, 15 hurt")
        bad = lambda: ["3 killed, 15 hurt", ""]
        self.assertEqual(checked_translation("2 tués, 15 blessés", "2 killed", "fr", bad), "2 killed")
        self.assertEqual(checked_translation("1.500 mennesker", "1.600 people", "da", tuple), "1.600 people")

    def test_a_changed_number_is_still_refused(self):
        for source, translated in (("1.500 mennesker", "1.600 people"), ("2,5 %", "25 %"), ("Hold 3", "The team")):
            localized = replace(read_story(page(edition="DK", language="da"), ID, "DK", NOW_MS), title=source)
            draft = translated_draft(localized, lambda _, segments, t=translated: [t, *segments[1:]])
            self.assertIn(0, draft["machine_translation"]["numeric_check_segments"])

    def test_translation_draft_is_tied_to_source_and_flags_numeric_changes(self):
        story = read_story(page(edition="AE"), ID, "AE", NOW_MS)
        localized = replace(story, language="ar-AE", title="١٢ مجلس", synopsis="تصويت",
                            paragraphs=["اعتمد المجلس ٢٥ مشروعًا."])

        def translate(language, _source):
            self.assertEqual(language, "ar")
            return ["Council records 12 votes", "The council voted.", "The council adopted 15 projects."]

        result = translated_draft(localized, translate)
        self.assertEqual(result["article_id"], ID)
        self.assertEqual(result["edition"], "AE")
        self.assertEqual(result["review_status"], "required")
        self.assertEqual(result["machine_translation"]["numeric_check_segments"], [2])
        with self.assertRaisesRegex(ValueError, "all source text segments"):
            translated_draft(localized, lambda *_: ["Only one segment"])
