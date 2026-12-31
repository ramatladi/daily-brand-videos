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
    @patch.object(news, "elsewhere")
    @patch.object(news, "iter_stories")
    def test_one_good_english_story_does_not_block_other_candidates(self, feed, others, photo):
        def story(i, title):
            return SimpleNamespace(id=i, canonical=f"https://example.org/{i}", title=title, image="image")
        feed.side_effect = [[story(1, "Alpha wins the race"), story(2, "Already covered story")], []]
        others.side_effect = [[story(3, "Alpha wins the race"), story(4, "Bravo opens a school")], []]
        result = news.pick_stories("HK", None, 2, [], {"titles": ["already covered story"], "urls": []})
        self.assertEqual([s.id for s, _ in result], [1, 4])
        self.assertEqual(2, photo.call_count)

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
    def test_a_dropped_connection_is_read_again_and_never_ends_the_edition(self, fetch, sleep):
        read = news.source_reader()
        fetch.side_effect = [URLError(ConnectionResetError(104, "reset")), b"front page", ConnectionResetError(), b"story"]
        self.assertEqual(read("https://globalnewsflix.com/sg/"), b"front page")
        self.assertEqual(read("https://globalnewsflix.com/a/" + "c" * 16), b"story")
        fetch.side_effect = URLError(ConnectionResetError(104, "reset"))
        self.assertEqual(read("https://globalnewsflix.com/a/" + "d" * 16), b"")
        with self.assertRaises(URLError):
            read("https://globalnewsflix.com/ie/")
        fetch.side_effect = URLError("certificate verify failed")
        calls = fetch.call_count
        with self.assertRaises(URLError):
            read("https://globalnewsflix.com/a/" + "e" * 16)
        self.assertEqual(fetch.call_count, calls + 1)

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

    def test_verification_rejects_mixed_modes_and_duplicate_ids(self):
        order = self.folder / "order.json"
        pair = {"short": "a"*11, "video": "b"*11}
        data = {"date": DAY.isoformat(), "verify": {"IL": pair}}
        order.write_text(json.dumps(data))
        self.assertEqual(recheck.request_for(DAY, order), (["IL"], {"IL": pair}))
        order.write_text(json.dumps({**data, "editions": ["IL"]}))
        with self.assertRaises(Failure):
            recheck.request_for(DAY, order)
        pair["video"] = pair["short"]
        order.write_text(json.dumps(data))
        with self.assertRaises(Failure):
            recheck.request_for(DAY, order)

    @patch.dict(os.environ, {"GITHUB_REPOSITORY": "ramatladi/daily-brand-videos",
                            "GITHUB_EVENT_NAME": "push", "GITHUB_REF": "refs/heads/main", "EDITION": "IL"})
    @patch.object(recheck, "request_for", return_value=(["IL"], {"IL": {}}))
    @patch.object(recheck, "check_public")
    @patch.object(recheck, "output")
    @patch.object(recheck.subprocess, "run")
    def test_verification_cannot_render_or_upload(self, run, output, check, manifest):
        with patch("sys.argv", ["recheck", "history"]):
            recheck.main()
        check.assert_called_once()
        with patch("sys.argv", ["recheck", "publish"]), self.assertRaises(Failure):
            recheck.main()
        output.assert_not_called()
        run.assert_not_called()

    @patch.object(recheck, "log")
    @patch.object(recheck, "signed_in")
    def test_only_exact_processed_public_pair_confirmed(self, login, log):
        api = Mock()
        login.return_value = (api, registry()["IL"])
        pair = {"short": "a"*11, "video": "b"*11}
        items = [{"id": uid, "snippet": {"channelId": registry()["IL"],
                  "tags": ["gnf-v3-il-20261216-evening-" + kind]},
                  "status": {"privacyStatus": "public", "uploadStatus": "processed"},
                  "contentDetails": {"duration": "PT1M22S"}} for kind, uid in pair.items()]
        api.videos.return_value.list.return_value.execute.return_value = {"items": items}
        recheck.check_public("IL", DAY, pair)
        self.assertEqual(log.call_count, 2)
        items[0]["status"]["privacyStatus"] = "private"
        with self.assertRaises(Failure):
            recheck.check_public("IL", DAY, pair)
        self.assertNotIn(pair["short"], str(log.call_args_list[2]))
        items[1]["snippet"]["channelId"] = registry()["US"]
        with self.assertRaises(Failure):
            recheck.check_public("IL", DAY, pair)
        api.videos.return_value.insert.assert_not_called()
        api.videos.return_value.update.assert_not_called()
