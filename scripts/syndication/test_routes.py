import io
import json
import os
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from .routes import routes, template, registry, registered_pinterest, registered_rumble, inventory, DESTINATIONS


class RouteTests(unittest.TestCase):
    def test_exact_network(self):
        self.assertEqual(27, len(registry()))
        self.assertEqual(378, sum(len(row) for row in routes("{}").values()))
        self.assertEqual(template(), json.loads(Path(__file__).with_name("routes.example.json").read_text()))
        self.assertTrue(all(not any(row.values()) for row in routes("{}").values()))

    def test_independent_destinations(self):
        sample = template()
        for i, row in enumerate(sample.values(), 100):
            for platform in DESTINATIONS:
                row[platform] = {
                    "odysee": f"@feed-{i}:123abc", "linkedin": f"urn:li:organization:{i}",
                    "tumblr": f"brand-{i}",
                    "bluesky": "did:plc:" + "a" * 22 + chr(97 + i // 26) + chr(97 + i % 26),
                    "snapchat": f"01234567-89ab-cdef-1234-{i:012}",
                }.get(platform, str(i))
        self.assertEqual(378, sum(map(len, routes(json.dumps(sample)).values())))
        sample["ZA"]["facebook"] = sample["US"]["facebook"]
        with self.assertRaises(ValueError):
            routes(json.dumps(sample))

    def test_configuration_fails_closed(self):
        for bad in ('{"ZA":{}, "ZA":{}}', '{"ZZ":{}}', '[]', '{"US":{"youtube":"wrong"}}'):
            with self.assertRaises(ValueError):
                routes(bad)
        for key in (*DESTINATIONS, "bogus"):
            with self.assertRaises(ValueError):
                routes(json.dumps({"ZA": {"youtube": registry()["ZA"], key: "../wrong"}}))

    def test_registered_channels_do_not_enable_delivery(self):
        records = registered_rumble()
        self.assertEqual(len(records), len(set(records.values())))
        self.assertTrue(records.keys() <= registry().keys())
        self.assertTrue(all(not r["rumble"] for r in routes("{}").values()))
        self.assertEqual(records["WW"], "8003774")

    def test_board_pages_are_separate_from_delivery(self):
        boards = registered_pinterest()
        self.assertEqual(boards.keys(), registry().keys())
        self.assertEqual(len({b["url"] for b in boards.values()}), 27)
        self.assertEqual(boards["GB"]["name"], "GlobalNewsflix United Kingdom")
        self.assertEqual(boards["nunagaming"]["name"], "Nuna Gaming")
        self.assertTrue(all(not row["pinterest"] for row in routes("{}").values()))
        output = io.StringIO()
        with patch.dict(os.environ, {"SYNDICATION_ROUTES": "{}", "GITHUB_STEP_SUMMARY": ""}):
            with redirect_stdout(output):
                inventory()
        text = output.getvalue()
        self.assertEqual(text.count("[board created]("), 27)
        self.assertIn("0 of 378 destination IDs configured.", text)
        self.assertIn("Numeric board IDs configured: 0.", text)

    def test_board_directory_rejects_invalid_bindings_and_unsafe_links(self):
        boards = registered_pinterest()
        sources = registry()
        for bad in ({"url": "https://example.org/board/"},
                    {"youtube": sources["CA"]}, {"name": "Another name"},
                    {"url": boards["ZA"]["url"], "name": boards["ZA"]["name"]},
                    {"extra": "unexpected"}):
            rows = {**boards, "US": {**boards["US"], **bad}}
            with self.subTest(bad=bad), patch("scripts.syndication.routes.registry", return_value=sources), \
                    patch.object(Path, "read_text", return_value=json.dumps(rows)):
                with self.assertRaises(ValueError):
                    registered_pinterest()

    def test_inventory_distinguishes_held_matching_and_conflicting_ids(self):
        target = registered_rumble()["WW"]
        for configured, text in [(None, "registered"), (target, "mapped"), (target + "1", "check ID")]:
            data = {"WW": {"youtube": registry()["WW"], "rumble": configured}}
            output = io.StringIO()
            with patch.dict(os.environ, {"SYNDICATION_ROUTES": json.dumps(data), "GITHUB_STEP_SUMMARY": ""}):
                with redirect_stdout(output):
                    inventory()
            self.assertIn(f"[{text}](https://rumble.com/c/c-{target})", output.getvalue())
            self.assertIn(f"{int(bool(configured))} of 378 destination IDs configured.", output.getvalue())
