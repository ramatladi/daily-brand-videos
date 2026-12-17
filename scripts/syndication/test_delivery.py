import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import yaml

from scripts.v3.publish import record_new
from .deliver import Clip, SA, read_clips, upload_clip, reconcile, run, verification_months, error_code
from .http import Failure
from .ledger import Ledger
from .providers import PROVIDERS
from .routes import DESTINATIONS, registry


def environment(**kw):
    return patch.dict(os.environ, {"GITHUB_REPOSITORY": "ramatladi/daily-brand-videos",
                                   "GITHUB_REF": "refs/heads/main", "GITHUB_EVENT_NAME": "schedule",
                                   "GITHUB_RUN_ID": "123", "GITHUB_RUN_ATTEMPT": "1",
                                   "SYNDICATION_HANDOFF": "true", "GH_TOKEN": "fake",
                                   "SYNDICATION_MODE": "live", **kw}, clear=False)


class MemoryLedger(Ledger):
    def __init__(self, key="ZA"):
        self.rows = []
        self.snapshots = []
        self.key = key

    def save(self):
        self.snapshots.append(json.loads(json.dumps(self.rows)))


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.store = MemoryLedger()
        self.clip = Clip(Path("short.mp4"), None, "short", "test-slot", 5, "a1234567890",
                         "Test Short", "Description", "ab" * 32)
        self.client = MagicMock(target="101")
        self.client.upload.return_value = {"id": "987"}
        self.client.verify.return_value = {"state": "verified"}
        self.clients = {"facebook": self.client}
        self.quiet = patch("scripts.syndication.deliver.log")
        self.quiet.start()
        self.addCleanup(self.quiet.stop)

    def test_claim_before_send_preserves_duplicate_barrier(self):
        self.assertEqual(upload_clip(self.clip, self.store, self.clients), 0)
        self.assertEqual([snapshot[0]["state"] for snapshot in self.store.snapshots],
                         ["reserved", "accepted", "verified"])
        for second in (self.clip, replace(self.clip, slot="other", youtube="b" * 11),
                       replace(self.clip, slot="different", digest="ef"), replace(self.clip, youtube="c" * 11, digest="cd")):
            upload_clip(second, self.store, self.clients)
        self.client.upload.assert_called_once()
        self.assertNotIn("Description", json.dumps(self.store.rows))

    def test_no_publication_if_claim_fails(self):
        self.store.save = MagicMock(side_effect=Failure("http-403"))
        with self.assertRaises(Failure):
            upload_clip(self.clip, self.store, self.clients)
        self.client.upload.assert_not_called()

    def test_provider_failure_isolated_no_repeat_on_timeout(self):
        bad = MagicMock(target="102")
        bad.upload.side_effect = TimeoutError("a sensitive URL")
        clients = {"peertube": bad, **self.clients}
        self.assertEqual(1, upload_clip(self.clip, self.store, clients))
        self.assertEqual([r["state"] for r in self.store.rows], ["review", "verified"])
        self.assertNotIn("sensitive", json.dumps(self.store.rows))
        upload_clip(self.clip, self.store, clients)
        bad.upload.assert_called_once()
        self.client.upload.assert_called_once()

    def test_reconcile_does_not_post(self):
        self.client.verify.return_value = {}
        upload_clip(self.clip, self.store, self.clients)
        self.assertEqual("accepted", self.store.rows[0]["state"])
        self.client.verify.return_value = {"state": "verified"}
        reconcile(self.store, self.clients, self.store.rows)
        self.client.upload.assert_called_once()
        self.assertEqual("verified", self.store.rows[0]["state"])
        self.assertEqual(verification_months(date(2027, 1, 2)), ["2026-12", "2027-01"])

    def test_identity_changes_do_not_verify_previous_video(self):
        self.client.verify.return_value = {}
        upload_clip(self.clip, self.store, self.clients)
        self.client.target = "999"
        reconcile(self.store, self.clients, self.store.rows)
        self.client.verify.assert_called_once()

    def test_untrusted_events_blocked(self):
        for bad in ({"GITHUB_REF": "refs/heads/lookalike"}, {"GITHUB_EVENT_NAME": "pull_request"},
                    {"GITHUB_REPOSITORY": "someone/fork"}):
            with environment(**bad), self.assertRaises(Failure):
                run("ZA", verify=True)

    def test_blank_and_check_settings_cannot_send(self):
        with patch("scripts.syndication.deliver.Ledger") as ledger:
            with environment(SYNDICATION_ROUTES="{}"):
                self.assertEqual(0, run("ZA"))
            mapping = {"ZA": {"youtube": registry()["ZA"], "facebook": "42"}}
            with environment(SYNDICATION_ROUTES=json.dumps(mapping), SYNDICATION_MODE="check"), \
                    patch("scripts.syndication.deliver.prepare", return_value=self.clients):
                self.assertEqual(0, run("ZA", verify=True))
            ledger.assert_not_called()
            self.client.upload.assert_not_called()

    @patch("scripts.syndication.tumblr_limits.reserve", return_value=True)
    def test_simulated_27_by_14_matrix_two_shorts_and_full_video(self, capacity):
        self.assertEqual(set(DESTINATIONS), set(PROVIDERS))
        count = uploads = 0
        for i, key in enumerate(registry()):
            store = MemoryLedger(key)
            clients = {p: MagicMock(target=str(100 + i)) for p in DESTINATIONS}
            for api in clients.values():
                api.upload.return_value = {"id": "99"}
                api.verify.return_value = {}
            for j, kind in enumerate(("short", "video", "short")):
                clip = replace(self.clip, kind=kind, slot=f"{key}-{j}", digest=str(j), youtube=f"{i:08}{j:03}")
                upload_clip(clip, store, clients)
                upload_clip(clip, store, clients)
            clients["odysee"].upload.assert_not_called()
            clients["pinterest"].upload.assert_not_called()
            self.assertFalse(any(row["platform"] == "pinterest" for row in store.rows))
            count += len(store.rows)
            uploads += sum(api.upload.call_count for api in clients.values())
        # 27 sources, 3 clips, 13 unattended routes including one read-only watcher.
        self.assertEqual((count, uploads), (1053, 972))
        # Duplicate replays must never spend additional account capacity.
        self.assertEqual(capacity.call_count, 81)

    def test_pinterest_cannot_reach_shared_public_receipts(self):
        upload_clip(self.clip, self.store, {"pinterest": self.client})
        self.assertEqual(self.store.snapshots, [])
        self.client.upload.assert_not_called()
        reconcile(self.store, {"pinterest": self.client},
                  [{"platform": "pinterest", "target": "101", "state": "accepted"}])
        self.client.verify.assert_not_called()

    def test_secrets_do_not_leak(self):
        self.assertEqual(error_code(ValueError("token=redacted")), "validation-error")


class LedgerTests(unittest.TestCase):
    @patch("scripts.syndication.ledger.time.sleep")
    @patch("scripts.syndication.ledger.request")
    def test_stale_writer_stops(self, request, sleep):
        with environment():
            request.side_effect = [Failure("http-404"), Failure("http-409")]
            repo = Ledger("ZA", "2026-12")
            with patch.object(repo, "load", return_value=("newer", [])), self.assertRaisesRegex(Failure, "concurrent"):
                repo.save()

    @patch("scripts.syndication.ledger.request")
    def test_read_back(self, request):
        with environment():
            request.side_effect = [Failure("http-404"), {"content": {"sha": "123"}}]
            ledger = Ledger("ZA", "2026-12")
            ledger.rows.append({"state": "reserved"})
            ledger.save()
            payload = request.call_args.kwargs["data"]
            self.assertEqual("syndication-receipts", payload["branch"])
            request.side_effect = None
            request.return_value = {**payload, "sha": "123"}
            self.assertEqual(ledger.rows, Ledger("ZA", "2026-12").rows)
            with self.assertRaises(Failure):
                Ledger("GB", "2026-12")


class MediaTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.day = datetime.now(SA).date()
        self.key = "ZA"
        self.yt = registry()[self.key]

    def fixture(self, kind="short", key="ZA", public=True):
        brand = len(key) != 2
        prefix = "brand-v3-" if brand else "gnf-v3-"
        slot = prefix + key.lower() + self.day.strftime("-%Y%m%d-morning-") + kind
        meta = {"tags": [slot], "title": "QA", "description": "Test item", "file": kind + ".mp4", "seconds": 0.4}
        response = {"id": "abc12345678", "snippet": {"channelId": registry()[key], "tags": [slot]},
                    "status": {"uploadStatus": "uploaded", "privacyStatus": "public" if public else "private"}}
        result = {"brand" if brand else "edition": key, "date": self.day.isoformat(), kind: meta}
        (self.folder / "result.json").write_text(json.dumps(result))
        return meta, response

    def test_real_media_and_modified_render(self):
        with environment():
            for key, kind, dims in (("ZA", "short", "2160x3840"), ("nunagaming", "video", "3840x2160")):
                meta, response = self.fixture(kind, key)
                src = self.folder / meta["file"]
                subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i",
                                "color=black:s=" + dims + ":r=25", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                                "-t", "0.4", "-c:v", "libx264", "-threads", "2", "-preset", "ultrafast",
                                "-c:a", "aac", str(src)], check=True, timeout=30)
                record_new(self.folder, key, registry()[key], kind, meta, response)
                clip = read_clips(key, self.folder)[0]
                self.assertEqual(clip.source, key)
                self.assertEqual((clip.kind, clip.youtube), (kind, response["id"]))
                with src.open("ab") as fp:
                    fp.write(b"changed")
                with self.assertRaisesRegex(Failure, "render-changed"):
                    read_clips(key, self.folder)
                (self.folder / "syndication.json").unlink()

    def test_full_handoff_dispatch_and_replay_with_mock_page(self):
        mapping = json.dumps({"ZA": {"youtube": self.yt, "facebook": "501"}})
        store = MemoryLedger()
        probe = {"streams": [{"codec_type": "video", "codec_name": "h264", "width": 2160, "height": 3840},
                             {"codec_type": "audio", "codec_name": "aac"}], "format": {"duration": "0.4"}}
        with environment(SYNDICATION_ROUTES=mapping, SYNDICATION_FACEBOOK_TOKEN="test"), \
                patch("scripts.syndication.deliver.subprocess.check_output", return_value=json.dumps(probe)), \
                patch("scripts.syndication.deliver.Ledger", return_value=store), \
                patch("scripts.syndication.providers.request") as web, contextlib.redirect_stdout(io.StringIO()):
            web.side_effect = [{"id": "501"}, {"id": "77"},
                               {"id": "77", "from": {"id": "501"}, "status": {"video_status": "ready",
                                "publishing_phase": {"status": "complete"}}}, {"id": "501"}]
            meta, response = self.fixture()
            (self.folder / "short.mp4").write_bytes(b"qa")
            record_new(self.folder, self.key, self.yt, "short", meta, response)
            self.assertEqual(run(self.key, self.folder), 0)
            self.assertEqual(run(self.key, self.folder), 0)
            self.assertEqual([c.args[0] for c in web.call_args_list], ["GET", "POST", "GET", "GET"])
            self.assertEqual([r["state"] for r in store.rows], ["verified"])

    def test_private_wrong_channel_and_replacement_never_handed_off(self):
        (self.folder / "short.mp4").write_bytes(b"test")
        with environment(), contextlib.redirect_stdout(io.StringIO()):
            meta, response = self.fixture(public=False)
            record_new(self.folder, "ZA", self.yt, "short", meta, response)
            meta, response = self.fixture()
            record_new(self.folder, "ZA", registry()["GB"], "short", meta, response)
            record_new(self.folder, "ZA", self.yt, "short", {**meta, "replaces": "abc"}, response)
            self.assertEqual(read_clips("ZA", self.folder), [])
            record_new(self.folder, "ZA", self.yt, "short", meta, response)
            with self.assertRaises(Failure):
                read_clips("GB", self.folder)
            with environment(GITHUB_RUN_ATTEMPT="2"), self.assertRaises(Failure):
                read_clips("ZA", self.folder)


class WorkflowTests(unittest.TestCase):
    def test_all_three_publishers(self):
        for name in ("v3-brands", "v3-daily", "v3-news"):
            workflow = yaml.safe_load(Path(f".github/workflows/{name}.yml").read_text())
            steps = workflow["jobs"]["render"]["steps"]
            pub = next(i for i, step in enumerate(steps) if step.get("name") == "Publish")
            run = steps[pub + 1]
            self.assertIn("scripts.syndication.deliver", run["run"])
            self.assertTrue(run["continue-on-error"])
            self.assertIn("refs/heads/main", run["if"])
            self.assertIn("SYNDICATION_MODE == 'live'", run["if"])
            self.assertIn("inputs.replace == ''", run["if"])
            self.assertFalse(any(v.startswith("YT_") for v in run["env"]))
            self.assertIn("SYNDICATION_HANDOFF", steps[pub]["env"])
            if name != "v3-daily":
                self.assertIn("publish", run["if"])
        verify = yaml.safe_load(Path(".github/workflows/syndication-reconcile.yml").read_text())
        step = verify["jobs"]["reconcile"]["steps"][-1]
        self.assertIn("--verify", step["run"])
        self.assertNotIn("--folder", step["run"])
