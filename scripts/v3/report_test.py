import unittest
from datetime import datetime, timedelta, timezone

from scripts.v3 import report

NOW = datetime(2026, 12, 25, 4, tzinfo=timezone.utc)


def row(video, hours, kind="short", **values):
    published = NOW - timedelta(hours=100)
    return {"channel": "ZA", "id": video, "title": video, "kind": kind, "published": published.isoformat(),
            "read_at": (published + timedelta(hours=hours)).isoformat(), **values}


class ReportTests(unittest.TestCase):
    def test_missing_is_not_zero(self):
        rows = report.gather([row("a", 25, views=0), row("b", 24, views=10, engaged_views=None), row("c", 60, views=99)])
        cell = report.table(rows, NOW)["ZA"]["short"]["24h"]
        self.assertEqual({"median": 5, "n": 2, "zero": 1, "missing": 1}, cell["views"])   # c was not read at 24 h
        self.assertEqual({"median": None, "n": 0, "zero": 0, "missing": 3}, cell["engaged_views"])

    def test_only_the_same_age_is_compared_and_young_uploads_wait(self):
        rows = report.gather([row("a", 24, views=10), row("a", 72, views=50)])
        table = report.table(rows, NOW)["ZA"]["short"]
        self.assertEqual((10, 50), (table["24h"]["views"]["median"], table["72h"]["views"]["median"]))
        self.assertEqual({"waiting": 1}, table["7d"])

    def test_shorts_and_videos_have_their_own_measures(self):
        table = report.table(report.gather([row("a", 24, views=1), row("v", 24, "video", views=1)]), NOW)["ZA"]
        self.assertIn("stayed_to_watch", table["short"]["24h"])
        self.assertNotIn("ctr", table["short"]["24h"])
        self.assertIn("retention_30s", table["video"]["24h"])

    def test_rates(self):
        self.assertEqual(4.5, report.per_thousand(9, 2000))
        self.assertIsNone(report.per_thousand(3, 0))
        self.assertIsNone(report.per_thousand(None, 100))
        self.assertEqual(0.6, report.retention_at([(0.1, 0.9), (0.25, 0.6), (0.9, 0.2)], 120))
        self.assertIsNone(report.retention_at([(0.1, 0.9)], 25))

    def test_a_metricool_export_keeps_blanks_blank(self):
        export = {"headers": [{"columns": ["YTVP02", "YTVP05", "YTVP06", "YTVP07", "YTVP08", "YTVP17"]}],
                  "rows": [["20261222230605", "https://www.youtube.com/watch?v=XhR8OWGCr6A", "144.0", "207.8", "86", "Mom"],
                           ["20261222230605", "https://www.youtube.com/watch?v=b", None, "", "", "x #shorts"]]}
        one, two = report.metricool(export, "cartoons", NOW)
        self.assertEqual(("XhR8OWGCr6A", 144.0, "unknown"), (one["id"], one["views"], one["kind"]))
        self.assertEqual((None, None, "short"), (two["views"], two["average_seconds"], two["kind"]))


if __name__ == "__main__":
    unittest.main()
