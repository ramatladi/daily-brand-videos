import json
import os
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

import yaml

from scripts.v3 import news
from . import recheck
from .deliver import prepare
from .http import Failure
from .routes import registry


DAY = date(2026, 12, 16)


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def test_order_requires_unique_editions_and_exact_date(self):
        order = self.folder / "order.json"
        for keys in ([], ["XX"], ["contifield"], ["HK", "HK"], ["HK"]):
            order.write_text(json.dumps({"date": DAY.isoformat(), "editions": keys}))
            if keys == ["HK"]:
                self.assertEqual(keys, recheck.plan(DAY, order))
                for offset in (-1, 1):
                    self.assertEqual([], recheck.plan(DAY + timedelta(days=offset), order))
            else:
                with self.assertRaises(Failure):
                    recheck.plan(DAY, order)

    def test_either_format_blocks_both_time_slots(self):
        for tag in ("morning-short", "evening-video"):
            videos = [{"snippet": {"tags": ["gnf-v3-hk-20261216-" + tag]}}]
            self.assertTrue(recheck.occupied(videos, "HK", DAY))
            self.assertFalse(recheck.occupied(videos, "IL", DAY))
            self.assertFalse(recheck.occupied(videos, "HK", DAY + timedelta(days=1)))

    @patch.dict(os.environ, {"YT_CHANNEL_ID": ""})
    @patch.object(recheck, "recent_uploads")
    @patch.object(recheck, "load_api")
    def test_owner_and_history_required(self, api, uploads):
        read = api.return_value.channels.return_value.list.return_value.execute
        read.return_value = {"items": [{"id": registry()["GB"]}]}
        with self.assertRaises(Failure):
            recheck.history("HK", DAY)
        uploads.assert_not_called()
        read.return_value = {"items": [{"id": registry()["HK"]}]}
        uploads.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            recheck.history("HK", DAY)

    def test_skips_missing_and_rejects_replacement(self):
        data = {"edition": "HK", "date": DAY.isoformat(), "skipped": "one story"}
        result = self.folder / "result.json"
        result.write_text(json.dumps(data))
        self.assertFalse(recheck.validate(self.folder, "HK", DAY))
        with self.assertRaises(Failure):
            recheck.validate(self.folder, "AE", DAY)
        del data["skipped"]
        data["short"] = {"file": "short.mp4", "replaces": "old"}
        result.write_text(json.dumps(data))
        self.assertFalse(recheck.validate(self.folder, "HK", DAY))
        data["video"] = {}
        result.write_text(json.dumps(data))
        with self.assertRaises(Failure):
            recheck.validate(self.folder, "HK", DAY)

    def test_no_unrelated_credential_or_cleanup(self):
        root = Path(__file__).resolve().parents[2] / ".github/workflows"
        for name in ["v3-news", "v3-daily", "syndication-recheck"]:
            raw = (root / (name + ".yml")).read_text()
            self.assertNotIn("OPENAI_API_KEY", raw)
            self.assertNotIn("ANTHROPIC_API_KEY", raw)
        flow = yaml.safe_load(raw)
        triggers = flow[True] if True in flow else flow["on"]
        self.assertEqual({"push": {"branches": ["main"], "paths": [
            "scripts/syndication/edition-recheck.json"]}}, triggers)
        self.assertEqual({"contents": "read"}, flow["permissions"])
        self.assertNotIn("retire", raw)
        for step in flow["jobs"]["render"]["steps"]:
            if "secrets." in str(step):
                self.assertIn(step["run"].split()[-1], ("history", "publish"))
                self.assertTrue(all(name.startswith("YT_") for name in step["env"]))

    @patch("scripts.syndication.deliver.log")
    def test_prevent_swapping_registered_rumble_targets(self, log):
        with patch.dict("scripts.syndication.deliver.PROVIDERS", {"rumble": Mock()}) as clients:
            self.assertEqual(prepare("HK", {"rumble": "8003774"}), {})
            clients["rumble"].assert_not_called()

    @patch.object(news, "load_photo", return_value=object())
    @patch.object(news, "english_story", side_effect=lambda story: story)
    @patch.object(news, "iter_stories")
    def test_one_good_english_story_does_not_block_local_candidates(self, feed, english, photo):
        def story(i, title):
            return SimpleNamespace(id=i, canonical=f"https://example.org/{i}", title=title, image="image")
        feed.side_effect = [[story(1, "Alpha"), story(2, "Already covered")],
                            [story(3, "Alpha"), story(4, "Bravo")]]
        result = news.pick_stories("HK", None, 2, [], {"titles": ["already covered"], "urls": []})
        self.assertEqual([s.id for s, _ in result], [1, 4])
        self.assertEqual(2, photo.call_count)
        self.assertEqual(2, english.call_count)

    @patch.object(news.time, "sleep")
    @patch.object(news, "fetch")
    def test_slow_article_is_retried_then_skipped_and_cached_once(self, fetch, sleep):
        read = news.source_reader()
        url = "https://globalnewsflix.com/a/" + "a" * 16
        fetch.side_effect = [TimeoutError(), URLError(TimeoutError()), b"valid"]
        self.assertEqual(read(url), b"")
        self.assertEqual(read(url), b"")
        self.assertEqual(read(url + "/other"), b"valid")
        self.assertEqual(fetch.call_count, 3)
        sleep.assert_called_once()

    @patch.object(news.time, "sleep")
    @patch.object(news, "fetch")
    def test_feed_unavailable_and_access_denied_remain_errors(self, fetch, sleep):
        read = news.source_reader()
        fetch.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            read("https://globalnewsflix.com/ae/")
        url = "https://globalnewsflix.com/a/" + "b" * 16
        fetch.side_effect = HTTPError(url, 403, "Denied", {}, None)
        with self.assertRaises(HTTPError):
            read(url)
        self.assertEqual(fetch.call_count, 3)
