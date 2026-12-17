import base64
import json
import os
import tempfile
import unittest
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from . import tumblr_limits as quota
from .deliver import run, upload_clip
from .http import Failure
from .routes import registry
from .test_delivery import MemoryLedger, environment


def posted(slot, seconds, when=100000):
    return dict(slot=slot, seconds=seconds, time=when)


def response(rows):
    return {"sha": "revision", "content": base64.b64encode(json.dumps(rows).encode()).decode()}


class FreePublishingTests(unittest.TestCase):
    def setUp(self):
        self.clip = SimpleNamespace(seconds=110.1, slot="gnf-v3-us-20261217-morning-short",
                                    kind="short", youtube="123456789ab", digest="ab", title_hash="cd")
        for setting in (environment(), patch("scripts.syndication.deliver.log"),
                        patch.object(quota.time, "time", return_value=100000),
                        patch.object(quota.time, "sleep")):
            setting.start()
            self.addCleanup(setting.stop)
        api = patch.object(quota, "request")
        self.api = api.start()
        self.addCleanup(api.stop)

    def test_rotation_for_every_number_of_mapped_sources(self):
        keys = list(registry())
        for n in range(1, 28):
            network = {k: {"tumblr": k.lower() if k in keys[:n] else None} for k in keys}
            counts = Counter()
            for i in range(n):
                day = date(2026, 12, 17) + timedelta(days=i)
                selected = [{k for k in keys if quota.selected(k, kind, day, network)}
                            for kind in ("short", "video")]
                for group in selected:
                    self.assertEqual(len(group), min(10, n))
                    counts.update(group)
                self.assertEqual(len(set.union(*selected)), min(20, n))
            self.assertEqual(counts, Counter({k: 2 * min(n, 10) for k in keys[:n]}))

    def test_parallel_creation_and_update_recheck_limits(self):
        for conflict in ("http-409", "http-422"):
            self.api.reset_mock()
            self.api.side_effect = [Failure("http-404") if conflict == "http-422" else response([]),
                                    Failure(conflict), response([posted(str(i), 5) for i in range(20)])]
            self.assertFalse(quota.reserve(self.clip))
            self.assertEqual([c.args[0] for c in self.api.call_args_list], ["GET", "PUT", "GET"])

    def test_account_duration_uses_rounded_seconds(self):
        self.api.side_effect = [response([posted(str(i), 300) for i in range(11)] + [posted("a", 190)])]
        self.assertFalse(quota.reserve(self.clip))
        self.api.assert_called_once()

    def test_old_capacity_expires_and_new_claim_is_minimal(self):
        self.api.side_effect = [response([posted("old", 300, 13600), posted("active", 6, 13601)]),
                                {"content": {"sha": "fresh"}}]
        self.assertTrue(quota.reserve(self.clip))
        payload = self.api.call_args.kwargs["data"]
        self.assertEqual(payload["branch"], "syndication-receipts")
        self.assertEqual(payload["sha"], "revision")
        self.assertEqual(json.loads(base64.b64decode(payload["content"])),
                         [posted("active", 6, 13601), dict(posted(self.clip.slot, 111), busy=True)])

    def test_only_one_account_upload_can_be_in_progress(self):
        pending = dict(posted("other", 35), busy=True)
        self.api.return_value = response([pending])
        self.assertFalse(quota.reserve(self.clip))
        self.assertTrue(all(c.args[0] == "GET" for c in self.api.call_args_list))
        quota.complete("unrelated")
        self.assertEqual(self.api.call_args.args[0], "GET")
        self.api.side_effect = [response([pending]), {"content": {"sha": "updated"}}]
        quota.complete("other")
        payload = self.api.call_args.kwargs["data"]
        self.assertEqual(payload["sha"], "revision")
        self.assertEqual(json.loads(base64.b64decode(payload["content"])), [posted("other", 35)])

    def test_concurrent_job_can_claim_after_previous_publication(self):
        first = posted("other", 35)
        self.api.side_effect = [response([dict(first, busy=True)]), response([first]), {"content": {"sha": "ok"}}]
        self.assertTrue(quota.reserve(self.clip))
        self.assertEqual([c.args[0] for c in self.api.call_args_list], ["GET", "GET", "PUT"])

    def test_reconciliation_releases_only_verified_video(self):
        from .deliver import reconcile
        store = MemoryLedger("US")
        blog = MagicMock(target="globalnewsflixus")
        blog.verify.side_effect = [{}, {"state": "verified"}]
        rows = [{"state": "accepted", "target": blog.target, "slot": self.clip.slot, "platform": "tumblr"}]
        with patch.object(quota, "complete") as done:
            reconcile(store, {"tumblr": blog}, rows)
            done.assert_not_called()
            reconcile(store, {"tumblr": blog}, rows)
            done.assert_called_once_with(self.clip.slot)
        blog.upload.assert_not_called()

    def test_ambiguous_writes_and_untrusted_jobs_do_not_retry(self):
        with patch.dict(os.environ, {"SYNDICATION_MODE": "check"}), self.assertRaises(Failure):
            quota.reserve(self.clip)
        self.api.assert_not_called()
        self.api.side_effect = [response([]), Failure("connection-error")]
        with self.assertRaisesRegex(Failure, "connection-error"):
            quota.reserve(self.clip)
        self.assertEqual(2, self.api.call_count)

    def test_malformed_window_and_duplicate_slot(self):
        self.api.side_effect = [response([posted("bad", -5)]), response([posted(self.clip.slot, 1)])]
        with self.assertRaises(Failure):
            quota.reserve(self.clip)
        self.assertFalse(quota.reserve(self.clip))
        self.assertEqual(2, self.api.call_count)

    def test_tumblr_account_limit_does_not_block_other_platforms(self):
        self.api.return_value = response([posted(str(i), 5) for i in range(20)])
        store = MemoryLedger("US")
        blog, page = MagicMock(target="globalnewsflixus"), MagicMock(target="44")
        page.upload.return_value, page.verify.return_value = {"id": "22"}, {}
        for _ in range(2):
            self.assertEqual(upload_clip(self.clip, store, {"tumblr": blog, "facebook": page}), 0)
        self.assertEqual([row["state"] for row in store.rows], ["held-quota", "accepted"])
        self.api.assert_called_once()
        blog.upload.assert_not_called()
        page.upload.assert_called_once()

    def test_many_vimeo_mappings_pause_only_vimeo(self):
        values = {k: {"youtube": registry()[k], "vimeo": str(i)} for i, k in enumerate(("ZA", "GB"), 1)}
        values["ZA"]["facebook"] = "43"
        with environment(SYNDICATION_ROUTES=json.dumps(values), SYNDICATION_MODE="check"), \
                patch("scripts.syndication.deliver.read_clips", return_value=[self.clip]), \
                patch("scripts.syndication.deliver.prepare", return_value={"facebook": MagicMock()}) as prep:
            self.assertEqual(0, run("ZA"))
            self.assertIsNone(prep.call_args.args[1]["vimeo"])
            self.assertEqual("43", prep.call_args.args[1]["facebook"])

    def test_live_rotation_skips_before_reserving(self):
        values = {k: {"youtube": v, "tumblr": k.lower()} for k, v in registry().items()}
        day = date(2026, 12, 17)
        key = next(k for k in values if not quota.selected(k, "short", day, values))
        with tempfile.TemporaryDirectory() as tmp, environment(SYNDICATION_ROUTES=json.dumps(values)), \
                patch("scripts.syndication.deliver.read_clips", return_value=[self.clip]), \
                patch("scripts.syndication.deliver.prepare", return_value={"tumblr": MagicMock()}), \
                patch("scripts.syndication.deliver.Ledger") as ledger:
            Path(tmp, "result.json").write_text(json.dumps({"date": day.isoformat()}))
            self.assertEqual(run(key, Path(tmp)), 0)
            ledger.assert_not_called()
            self.api.assert_not_called()
