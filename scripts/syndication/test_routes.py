import json
import unittest
from pathlib import Path
from .routes import routes, template, registry, DESTINATIONS


class RouteTests(unittest.TestCase):
    def test_exact_network(self):
        self.assertEqual(27, len(registry()))
        self.assertEqual(162, sum(len(row) for row in routes("{}").values()))
        self.assertEqual(template(), json.loads(Path(__file__).with_name("routes.example.json").read_text()))
        self.assertTrue(all(not any(row.values()) for row in routes("{}").values()))

    def test_independent_destinations(self):
        sample = template()
        for i, row in enumerate(sample.values(), 100):
            for platform in DESTINATIONS:
                row[platform] = f"@feed-{i}:123abc" if platform == "odysee" else str(i)
        self.assertEqual(162, sum(map(len, routes(json.dumps(sample)).values())))
        sample["ZA"]["facebook"] = sample["US"]["facebook"]
        with self.assertRaises(ValueError):
            routes(json.dumps(sample))

    def test_configuration_fails_closed(self):
        for bad in ('{"ZA":{}, "ZA":{}}', '{"ZZ":{}}', '[]', '{"US":{"youtube":"wrong"}}'):
            with self.assertRaises(ValueError):
                routes(bad)
        for key in ("facebook", "bogus", "peertube", "vimeo", "dailymotion", "odysee", "rumble"):
            with self.assertRaises(ValueError):
                routes(json.dumps({"ZA": {"youtube": registry()["ZA"], key: "../wrong"}}))
