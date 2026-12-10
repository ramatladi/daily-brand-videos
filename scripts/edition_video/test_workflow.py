import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from .publish import authorized_target, edition_handle
from .render import copy_for, scripts
from .source import EDITION_NAMES, EditionPage, read_story
from .staging import Staging


ID = "a1b2c3d4e5f60708"


def article(edition="US", period=90000, language="en", image="/media/story.jpg"):
    saved = json.dumps({"id": ID, "t": "A published story", "c": edition, "i": image})
    return f"""<link rel="canonical" href="https://globalnewsflix.com/a/{ID}/a-published-story">
      <meta property="og:image" content="{image}">
      <article data-article="{ID}" data-lang="{language}" data-news-until="{period}">
        <button id="saveBtn" data-save='{saved}'></button>
        <p class="dek">This article records the latest update from the local desk.</p>
        <figure><figcaption>Photo: Local Desk</figcaption></figure>
        <div class="story" id="story"><p>The event began earlier this year.</p>
        <p>Officials published the update on Monday.</p></div>
        <p class="source-reference"><a href="https://example.org/report">Report</a></p>
      </article>"""


class SourceTest(unittest.TestCase):
    def test_all_editions_generate_two_destinations(self):
        self.assertEqual(21, len(EDITION_NAMES))
        self.assertEqual("@GlobalNewsflixUK", edition_handle("GB"))
        self.assertEqual(21, len({edition_handle(code) for code in EDITION_NAMES}))

    def test_site_only_and_deduplicated_article_links(self):
        page = EditionPage()
        page.feed(f'<a href="https://other.example/a/{ID}/external">Other site</a>'
                  f'<a href="/a/{ID}/first">First</a><a href="/a/{ID}/again">Duplicate</a>')
        self.assertEqual({ID: f"https://globalnewsflix.com/a/{ID}/first"}, page.articles)

    def test_extract_original_article_and_photo(self):
        story = read_story(article(), ID, "US", 1000)
        self.assertEqual("https://globalnewsflix.com/media/story.jpg", story.image)
        self.assertEqual("Photo: Local Desk", story.credit)
        self.assertEqual(["https://example.org/report"], story.sources)
        title, synopsis, paragraphs = copy_for(story, None)
        cuts = scripts(title, synopsis, paragraphs, "United States")
        self.assertGreater(len(cuts["video"]), len(cuts["short"]))

    def test_hold_other_editions_stale_stories_and_missing_photos(self):
        self.assertIsNone(read_story(article(edition="GB"), ID, "US", 1000))
        self.assertIsNone(read_story(article(period=900), ID, "US", 1000))
        self.assertIsNone(read_story(article(image=""), ID, "US", 1000))

    def test_hold_if_english_script_belongs_to_another_story(self):
        story = read_story(article(edition="DE", language="de"), ID, "DE", 1000)
        with self.assertRaises(ValueError):
            copy_for(story, {"edition": "DE", "article_id": "another-article"})


class FakeAPI:
    def __init__(self, mine, actual):
        self.mine = mine
        self.actual = actual
        self.response = None

    def channels(self):
        return self

    def list(self, **params):
        self.response = self.mine if params.get("mine") else self.actual
        return self

    def execute(self):
        return {"items": self.response}


class PublisherTest(unittest.TestCase):
    def test_token_must_belong_to_the_exact_edition_channel(self):
        target = "UC" + "A" * 22
        channel = {"id": target, "contentDetails": {"relatedPlaylists": {"uploads": "test-playlist"}}}
        wrong = {"id": "UC" + "B" * 22}
        self.assertEqual("test-playlist", authorized_target(FakeAPI([channel], [channel]), "US", target))
        for mine in ([wrong], [channel, wrong], []):
            with self.assertRaises(ValueError):
                authorized_target(FakeAPI(mine, [channel]), "US", target)
        with self.assertRaises(ValueError):
            authorized_target(FakeAPI([channel], [wrong]), "US", target)


class MemoryStaging(Staging):
    def __init__(self):
        self.deleted = []
        self.asset = {"id": 27, "name": "test-video.mp4", "state": "uploaded", "size": 4,
                      "digest": "sha256:" + hashlib.sha256(b"test").hexdigest(),
                      "browser_download_url": "https://example.org/test-video.mp4"}

    def daily_release(self, day):
        return {"id": 25, "assets": [self.asset]}

    def request(self, url, method="GET", *args):
        if method == "DELETE":
            self.deleted.append(url)
        return self.asset


class StagingTest(unittest.TestCase):
    def test_delete_only_after_processing_on_the_correct_channel(self):
        staging = MemoryStaging()
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / "video.mp4"
            file.write_bytes(b"test")
            ticket = staging.stage("2026-12-10", "test-video.mp4", file)
        self.assertFalse(staging.remove_verified(ticket, {"snippet": {"channelId": "right"},
                         "status": {"uploadStatus": "uploaded"}}, "right"))
        self.assertFalse(staging.remove_verified(ticket, {"snippet": {"channelId": "wrong"},
                         "status": {"uploadStatus": "processed"}}, "right"))
        self.assertEqual([], staging.deleted)
        self.assertTrue(staging.remove_verified(ticket, {"snippet": {"channelId": "right"},
                        "status": {"uploadStatus": "processed"}}, "right"))
        self.assertEqual(1, len(staging.deleted))


if __name__ == "__main__":
    unittest.main()
