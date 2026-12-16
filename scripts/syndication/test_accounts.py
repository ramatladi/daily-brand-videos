import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import yaml
from . import accounts
from .http import Failure
from .routes import inventory, registry


class DirectoryTests(unittest.TestCase):
    def test_twelve_additional_services(self):
        env = {"SYNDICATION_ROUTES": json.dumps({"WW": {"youtube": registry()["WW"],
               "tumblr": "test-blog", "rumble": "8003774"}}), "GITHUB_STEP_SUMMARY": ""}
        out = io.StringIO()
        with patch.dict(os.environ, env), redirect_stdout(out):
            inventory()
        self.assertIn("1 of 324 destination IDs mapped", out.getvalue())
        self.assertIn("| tumblr | 1 | 26 |", out.getvalue())
        self.assertIn("2 of 378 destination IDs configured", out.getvalue())

    def test_27_names_and_handles_never_activate(self):
        for provider in accounts.SUPPORTED:
            rows = [(h, h) if provider == "tumblr" else (title, str(num))
                    for num, (title, h) in enumerate(accounts.roster().values(), 100)]
            result = accounts.review(provider, rows, "{}")
            self.assertEqual(27, len(result))
            self.assertEqual({"confirm destination"}, set(result.values()))
        self.assertEqual("globalnewsflixuk", accounts.roster()["GB"][1])

    def test_conflicts_and_invalid_names(self):
        data = json.dumps({"WW": {"youtube": registry()["WW"], "dailymotion": "ww1"}})
        title = accounts.roster()["WW"][0]
        us = accounts.roster()["US"][0]
        for rows, status in [
            ([(title, "ww1")], "matches mapping"), ([(title.lower(), "ww1")], "check mapping"),
            ([(title, "ww2")], "check mapping"), ([(title, "../")], "review directory"),
            ([(title, "ww1"), (title, "ww2")], "review directory"),
            ([(title, "ww1"), (us, "WW1")], "review directory"),
        ]:
            self.assertEqual(status, accounts.review("dailymotion", rows, data)["WW"])
        self.assertEqual("check mapping", accounts.review("dailymotion", [(us, "ww1")], data)["US"])

    @patch.dict(os.environ, {"SYNDICATION_TUMBLR_TOKEN": "test-only"})
    @patch.object(accounts, "request")
    def test_only_public_blog_candidates(self, api):
        blog = dict(name="contifield", type="public", admin=True)
        api.return_value = {"response": {"user": {"blogs": [
            blog, dict(blog, admin=False), dict(blog, password_protected=True),
            dict(blog, type="private"), dict(blog, hidden=True), {"admin": True, "name": "unknown"}]}}}
        self.assertEqual([("contifield", "contifield")], accounts.directory("tumblr"))
        api.assert_called_once_with("GET", "https://api.tumblr.com/v2/user/info", token="test-only")

    @patch.dict(os.environ, {"SYNDICATION_PEERTUBE_ORIGIN": "https://example.org",
                              "SYNDICATION_PEERTUBE_TOKEN": "test-only"})
    @patch.object(accounts, "request")
    def test_trusted_origin_and_owned_channels(self, api):
        api.return_value = {"videoChannels": [{"id": 53, "displayName": "Example"}]}
        self.assertEqual([("Example", "53")], accounts.directory("peertube"))
        with patch.dict(os.environ, {"SYNDICATION_PEERTUBE_ORIGIN": "https://user@example.org"}):
            with self.assertRaises(Failure):
                accounts.directory("peertube")
        api.assert_called_once_with("GET", "https://example.org/api/v1/users/me", token="test-only")

    @patch.dict(os.environ, {"SYNDICATION_DM_CLIENT_ID": "test", "SYNDICATION_DM_CLIENT_SECRET": "example"})
    @patch.object(accounts, "request")
    def test_dailymotion_read_scope_only(self, api):
        api.side_effect = [{"access_token": "test"}, {"profiles": [{"name": "Example", "profile_id": "x01"}]}]
        self.assertEqual([("Example", "x01")], accounts.directory("dailymotion"))
        self.assertEqual("account.read", api.call_args_list[0].kwargs["form"]["scope"])
        self.assertEqual("GET", api.call_args.args[0])

    def test_report_does_not_echo_remote_data(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()) as out:
            path = Path(tmp) / "report"
            env = {"SERVICE": "dailymotion", "GITHUB_STEP_SUMMARY": str(path), "SYNDICATION_ROUTES": "{}"}
            with patch.dict(os.environ, env), patch.object(accounts, "directory") as call:
                call.return_value = [("Contifield", "hiddenID"), ("privateDetails", "unrelated")]
                self.assertEqual(0, accounts.main())
                call.side_effect = ValueError("hiddenID")
                self.assertEqual(1, accounts.main())
            report = path.read_text() + out.getvalue()
            self.assertIn("| contifield | confirm destination |", report)
            self.assertNotRegex(report, "hiddenID|privateDetails|unrelated")

    def test_owner_only_manual_workflow(self):
        doc = Path(__file__).resolve().parents[2] / ".github/workflows/syndication-accounts.yml"
        cfg = yaml.load(doc.read_text(), Loader=yaml.BaseLoader)
        self.assertEqual(["workflow_dispatch"], list(cfg["on"]))
        inputs = cfg["on"]["workflow_dispatch"]["inputs"]
        self.assertEqual(list(accounts.SUPPORTED), inputs["service"]["options"])
        self.assertEqual("false", inputs["confirmed"]["default"])
        self.assertEqual({"contents": "read"}, cfg["permissions"])
        job = cfg["jobs"]["directory"]
        for check in ("github.actor == 'ramatladi'", "github.triggering_actor == 'ramatladi'",
                      "github.ref == 'refs/heads/main'", "inputs.confirmed"):
            self.assertIn(check, job["if"])
        for key, expression in job["steps"][-1]["env"].items():
            if "secrets." in expression:
                provider = "dailymotion" if key.startswith("SYNDICATION_DM_") else key.split("_")[1].lower()
                self.assertIn(f"inputs.service == '{provider}' && secrets.{key} || ''", expression)
