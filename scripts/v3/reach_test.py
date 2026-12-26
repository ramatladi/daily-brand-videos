import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from scripts.v3 import reach, report
from scripts.v3.report_test import NOW, row


class PublicReach(unittest.TestCase):
    def test_cohort(self):
        rows = report.gather([row("a", 24, "unknown", views=0), row("a", 25, engaged_views=20, views=33),
                              row("b", 25, privacy="private", views=7), row("c", 24, "unknown", views=3)])
        result = report.table(rows, NOW)["ZA"]
        self.assertEqual(0, result["short"]["24h"]["views"]["median"])
        self.assertEqual(20, result["short"]["24h"]["engaged_views"]["median"])
        self.assertEqual({"views", "waiting"}, set(result["unknown"]["24h"]))

    def test_links(self):
        data = {"headers": [{"columns": ["YTVP02", "YTVP05", "YTVP17"]}],
                "rows": [["20261222230605", "https://www.youtube.com/watch?v=ID&t=2", "A"],
                         ["20261222230605", "https://youtube.com/shorts/ID?si=abc", "B"]]}
        self.assertEqual(["ID", "ID"], [v["id"] for v in report.metricool(data, "brand", NOW)])

    def get(self, resource, **params):
        if resource == "channels":
            if params["id"] == "bad":
                return {"items": []}
            return {"items": [{"id": "A", "contentDetails": {"relatedPlaylists": {"uploads": "uploads"}}}]}
        if resource == "playlistItems":
            return {"items": [{"contentDetails": {"videoId": str(i)}} for i in range(6)],
                    "nextPageToken": "" if params["pageToken"] else "next"}
        self.assertEqual(resource, "videos")
        return {"items": [{"id": str(i), "snippet": {"channelId": "A", "title": "Never export #shorts",
                          "publishedAt": (NOW - timedelta(hours=hours)).isoformat()},
                          "status": {"privacyStatus": status}, "contentDetails": {"duration": "PT15S"},
                          "statistics": {"viewCount": "0"} if i == 0 else {}}
                         for i, (hours, status) in enumerate([(24, "public"), (168, "public"), (24, "private"),
                                                              (10, "unlisted"), (697, "public"), (-1, "public")])]}

    def test_partial_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.assertEqual(1, reach.run(self.get, {"WW": "A", "ZA": "bad"}, NOW, folder))
            lines = (folder / "counts.jsonl").read_text().splitlines()
            self.assertEqual([0, None], [json.loads(line)["views"] for line in lines])
            self.assertNotIn("Never export", str(lines))
            self.assertEqual(["ZA"], json.loads((folder / "coverage.json").read_text())["failed"])

    def test_isolation(self):
        with self.assertRaises(ValueError):
            list(reach.collect(self.get, "ZA", "unexpected", NOW))

    def test_rolling_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "reach"
            history = Path(tmp) / "previous"
            history.mkdir()
            folder.mkdir()
            old = row("old", 24, views=100)
            old["published"] = (NOW - timedelta(days=36)).isoformat()
            (history / "counts.jsonl").write_text(json.dumps(row("a", 24, views=5)) + "\n" + json.dumps(old))
            (folder / "counts.jsonl").write_text(json.dumps(row("a", 72, views=10)))
            reach.compare(history, folder, NOW)
            result = json.loads((folder / "comparison.json").read_text())["ZA"]["short"]
            self.assertEqual([5, 10], [result[key]["views"]["median"] for key in ("24h", "72h")])
            self.assertEqual(2, len((folder / "counts.jsonl").read_text().splitlines()))

    def test_public_handles(self):
        def get(resource, **params):
            if resource == "channels":
                self.assertEqual(params["forHandle"], "@Example")
                return {"items": [{"id": "A", "snippet": {"customUrl": "@example"},
                                   "contentDetails": {"relatedPlaylists": {"uploads": "uploads"}}}]}
            return self.get(resource, **params)
        self.assertEqual(2, len(list(reach.collect(get, "Example", "@Example", NOW))))
        with self.assertRaises(ValueError):
            list(reach.collect(lambda *a, **kw: {"items": [{"snippet": {"customUrl": "@wrong"}}]},
                               "Example", "@Example", NOW))
        self.assertEqual(17, len(reach.registry({"brands": {}, "editions": {}})))
