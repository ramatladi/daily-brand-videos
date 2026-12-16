import hashlib
import json
import os
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import yaml

from . import pin_editor as editor
from .deliver import Clip, SA
from .http import Failure
from .routes import PINTEREST_ACCOUNT, registered_pinterest, registry
from .test_delivery import MemoryLedger, environment


def board(uid, name):
    return {"id": str(uid), "name": name, "owner": {"username": PINTEREST_ACCOUNT}, "privacy": "PUBLIC"}


class PinSelectionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.day = datetime.now(SA).date()
        self.slot = f"gnf-v3-za-{self.day:%Y%m%d}-morning-short"
        self.thumb = self.folder / "short-thumb.jpg"
        self.thumb.write_bytes(b"cover")
        self.clip = Clip(self.folder / "short.mp4", self.thumb, "short", self.slot, 5,
                         "abcdefg1234", "A film", "Description", hashlib.sha256(b"film").hexdigest())
        self.code = editor.selection("ZA", self.day, self.clip)
        auth = environment(GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_ACTOR="ramatladi",
                           GITHUB_TRIGGERING_ACTOR="ramatladi", SYNDICATION_PINTEREST_TOKEN="example",
                           PIN_ACTION="Publish one Pin", PIN_ACCESS="standard",
                           PIN_SELECTION=self.code, PIN_CONFIRMED="true")
        auth.start()
        self.addCleanup(auth.stop)

    @patch.object(editor, "request")
    def test_directory_paginates_only_own_public_boards(self, web):
        rows = [board(i, b["name"]) for i, b in enumerate(registered_pinterest().values(), 100)]
        skip = [{**rows[0], "privacy": "SECRET"}, {**rows[1], "owner": {"username": "other"}},
                board(900, "Another board")]
        web.side_effect = [{"username": PINTEREST_ACCOUNT}, {"items": rows[:12] + skip, "bookmark": "a&b"},
                           {"items": rows[12:]}]
        found = editor.resolve_boards()
        self.assertEqual(found, {key: str(i) for i, key in enumerate(registry(), 100)})
        self.assertTrue(all(c.args[0] == "GET" for c in web.call_args_list))
        self.assertIn("bookmark=a%26b", web.call_args.args[1])

    @patch.object(editor, "request")
    def test_ambiguous_owner_or_pagination_never_permits_upload(self, web):
        good = {"username": PINTEREST_ACCOUNT}
        row = board(123, "GlobalNewsflix South Africa")
        looping = {"items": [], "bookmark": "repeated"}
        for replies in ([{"username": "other"}], [good, {"items": [row, {**row, "id": "456"}]}],
                        [good, {"items": [row, board(123, "GlobalNewsflix World")]}],
                        [good, looping, looping], [good, {"items": []}]):
            web.side_effect = replies
            with self.assertRaises(Failure):
                editor.owner_run()
        self.assertTrue(all(c.args[0] == "GET" for c in web.call_args_list))

    def test_date_tampering_and_bulk_rejected(self):
        self.assertEqual(editor.parse_selection(self.code, self.day + timedelta(days=1))[1:], ("ZA","short",self.clip.youtube))
        for candidate in ("", self.code + " " + self.code, self.code + "\n", self.code.replace("ZA","../"),
                          self.code.replace("short","any"), "*"):
            with self.assertRaises(Failure):
                editor.parse_selection(candidate, self.day)
        for shift in (-1, 2):
            with self.assertRaises(Failure):
                editor.parse_selection(self.code, self.day + timedelta(days=shift))

    def test_content_and_destination_fingerprints(self):
        variants = [replace(self.clip, **change) for change in
                    ({"digest": "b"*64}, {"title": "Different"}, {"description": "Different"},
                     {"youtube": "c"*11}, {"kind": "video"}, {"slot": "other"})]
        for item in variants:
            self.assertNotEqual(editor.selection("ZA", self.day, item), self.code)
        self.assertEqual(len({editor.selection(key, self.day, self.clip) for key in registry()}), 27)
        self.thumb.write_bytes(b"other")
        self.assertNotEqual(editor.selection("ZA", self.day, self.clip), self.code)

    @patch.object(editor, "resolve_boards")
    def test_no_api_call_without_gate(self, resolve):
        for field, value in (("GITHUB_ACTOR","someone"), ("GITHUB_TRIGGERING_ACTOR","someone"),
                             ("GITHUB_EVENT_NAME","schedule"), ("GITHUB_RUN_ATTEMPT","2"),
                             ("GITHUB_REF","refs/heads/dev"), ("GITHUB_REPOSITORY","fork/origin"),
                             ("PIN_ACTION","All"), ("PIN_CONFIRMED","false"), ("PIN_ACCESS","trial"),
                             ("PIN_SELECTION",""), ("PIN_ACCESS","")):
            with patch.dict(os.environ, {field: value}), self.assertRaises(Failure):
                editor.owner_run()
        resolve.assert_not_called()

    @patch.object(editor, "log")
    @patch.object(editor, "request")
    @patch.object(editor, "publish_one")
    def test_board_check_cannot_write(self, publish, web, log):
        rows = [board(i, b["name"]) for i, b in enumerate(registered_pinterest().values(), 100)]
        web.side_effect = [{"username": PINTEREST_ACCOUNT}, {"items": rows}]
        with patch.dict(os.environ, PIN_ACTION="Check boards", PIN_SELECTION="", PIN_CONFIRMED="false", PIN_ACCESS=""):
            editor.owner_run()
        self.assertIn("27 of 27", log.call_args.args[0])
        self.assertTrue(all(c.args[0] == "GET" for c in web.call_args_list))
        publish.assert_not_called()

    @patch.object(editor, "read_clips")
    def test_summary_only_for_verified_youtube_inserts(self, read):
        summary = self.folder / "summary.md"
        (self.folder / "result.json").write_text(json.dumps({"date": self.day.isoformat()}))
        with patch.dict(os.environ, GITHUB_STEP_SUMMARY=str(summary)):
            read.return_value = []
            editor.review("ZA", self.folder)
            self.assertFalse(summary.exists())
            read.return_value = [self.clip]
            editor.review("ZA", self.folder)
            self.assertIn(self.code, summary.read_text())
            self.assertIn(registered_pinterest()["ZA"]["url"], summary.read_text())
            self.assertIn(self.clip.youtube, summary.read_text())
            self.assertNotIn("example", summary.read_text())

    @patch("scripts.syndication.deliver.subprocess.check_output")
    @patch("scripts.syndication.pin_editor.subprocess.run")
    def test_recover_exact_original_and_reject_changed_asset(self, download, probe):
        probe.return_value = json.dumps({"streams": [{"codec_type":"video","codec_name":"h264",
                                                    "width":2160,"height":3840},
                                                    {"codec_type":"audio","codec_name":"aac"}],
                                       "format":{"duration":5}})
        meta = {"file":"short.mp4", "tags":[self.slot], "seconds": 5, "title":self.clip.title,
                "description":self.clip.description}
        def assets(cmd, **kwargs):
            self.assertNotIn("SYNDICATION_PINTEREST_TOKEN", kwargs["env"])
            root = Path(cmd[cmd.index("--dir") + 1])
            (root / "v3-za.json").write_text(json.dumps({"short":meta, "edition":"ZA", "date":self.day.isoformat()}))
            (root / "v3-za-short.mp4").write_bytes(b"film")
            (root / "v3-za-short-thumb.jpg").write_bytes(b"cover")
        download.side_effect = assets
        key, day, recovered = editor.recover(self.code, self.folder, self.day)
        self.assertEqual((key, day, recovered), ("ZA", self.day, self.clip))
        meta["title"] = "Changed after review"
        with self.assertRaisesRegex(Failure, "review-changed"):
            editor.recover(self.code, self.folder, self.day)
        self.assertEqual(editor.stem("nunagaming"), "v3-brand-nunagaming")

    @patch.object(editor, "log")
    @patch.object(editor, "Ledger")
    @patch.object(editor, "Pinterest")
    def test_persist_no_api_ids_and_block_repeat(self, client, ledger, log):
        api = client.return_value
        api.board_name = registered_pinterest()["ZA"]["name"]
        api.upload.return_value = {"id":"98989898989"}
        api.verify.return_value = {"state":"verified","url":"https://www.pinterest.com/pin/98989898989/"}
        store = ledger.return_value = MemoryLedger()
        editor.publish_one("ZA", self.day, self.clip, "87878787878")
        with self.assertRaisesRegex(Failure, "already-reserved"):
            editor.publish_one("ZA", self.day, self.clip, "87878787878")
        api.upload.assert_called_once()
        self.assertEqual(store.rows[0]["state"], "verified")
        for secret in ("98989898989", "87878787878", "pinterest.com", "example"):
            self.assertNotIn(secret, json.dumps(store.snapshots) + str(log.call_args_list))

    @patch.object(editor, "Ledger")
    @patch.object(editor, "Pinterest")
    def test_wrong_board_and_uncertain_write(self, client, ledger):
        api = client.return_value
        api.board_name = "Another board"
        with self.assertRaisesRegex(Failure, "wrong-pinterest-board"):
            editor.publish_one("ZA", self.day, self.clip, "101")
        ledger.assert_not_called()
        store = ledger.return_value = MemoryLedger()
        api.board_name = registered_pinterest()["ZA"]["name"]
        api.upload.side_effect = TimeoutError("sensitive")
        for _ in range(2):
            with self.assertRaises(Failure):
                editor.publish_one("ZA", self.day, self.clip, "101")
        self.assertEqual(store.rows[0]["state"], "review")
        api.upload.assert_called_once()
        self.assertNotIn("sensitive", json.dumps(store.snapshots))

    def test_workflow_is_owner_only(self):
        root = Path(".github/workflows")
        doc = yaml.safe_load((root / "syndication-pinterest.yml").read_text())
        self.assertEqual(list(doc.get("on", doc.get(True))), ["workflow_dispatch"])
        self.assertEqual(doc["permissions"], {"contents": "read"})
        self.assertNotIn("permissions", doc["jobs"]["check"])
        self.assertIn("inputs.confirmed", doc["jobs"]["publish"]["if"])
        for job in doc["jobs"].values():
            self.assertIn("github.actor == 'ramatladi'", job["if"])
            self.assertIn("github.ref == 'refs/heads/main'", job["if"])
            self.assertEqual(job["steps"][-1]["env"]["SYNDICATION_PINTEREST_TOKEN"],
                             "$" + "{{ secrets.SYNDICATION_PINTEREST_TOKEN }}")
            for step in job["steps"][:-1]:
                self.assertNotIn("SYNDICATION_PINTEREST_TOKEN", step.get("env", {}))
        for name in ("v3-news", "v3-brands", "v3-daily", "syndication-reconcile"):
            text = (root / (name + ".yml")).read_text()
            self.assertNotIn("SYNDICATION_PINTEREST_TOKEN", text)
            if name != "syndication-reconcile":
                self.assertIn("scripts.syndication.pin_editor --review", text)
