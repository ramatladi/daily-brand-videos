import datetime as dt
import unittest
from pathlib import Path

import yaml

from scripts.v3.slot import earlier_run, slot_start

UTC = dt.timezone.utc
MORNING, EVENING = "17 8 * * *", "47 15 * * *"


def at(day, hour, minute):
    return dt.datetime(2026, 12, day, hour, minute, tzinfo=UTC)


def run(number, created, cron, conclusion=None):
    return {"id": number, "created_at": created.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "display_title": f"Global Newsflix v3 daily [{cron}]", "conclusion": conclusion}


class SlotTests(unittest.TestCase):
    def test_early_timer_and_late_schedule_share_a_slot(self):
        self.assertEqual(slot_start(MORNING, at(16, 8, 12)), at(16, 8, 2))
        self.assertEqual(slot_start(MORNING, at(16, 12, 15)), at(16, 8, 2))

    def test_evening_run_after_midnight_belongs_to_yesterday(self):
        self.assertEqual(slot_start(EVENING, at(16, 5, 17)), at(15, 15, 32))

    def test_late_schedule_is_skipped_after_the_timer(self):
        runs = [run(10, at(16, 8, 12), MORNING, "success"), run(20, at(16, 12, 15), MORNING)]
        self.assertEqual(earlier_run(runs, MORNING, at(16, 8, 2), 20), 10)

    def test_timer_itself_goes_ahead(self):
        runs = [run(5, at(16, 5, 17), EVENING, "success"), run(10, at(16, 8, 12), MORNING)]
        self.assertIsNone(earlier_run(runs, MORNING, at(16, 8, 2), 10))

    def test_other_slot_yesterday_and_cancelled_do_not_count(self):
        runs = [run(1, at(15, 8, 12), MORNING, "success"), run(2, at(16, 8, 12), MORNING, "cancelled"),
                run(3, at(16, 8, 13), EVENING, "success"), run(9, at(16, 12, 15), MORNING)]
        self.assertIsNone(earlier_run(runs, MORNING, at(16, 8, 2), 9))

    def test_a_failed_run_may_have_published_so_it_counts(self):
        runs = [run(1, at(16, 8, 12), MORNING, "failure")]
        self.assertEqual(earlier_run(runs, MORNING, at(16, 8, 2), 9), 1)

    def test_bad_slot_is_refused(self):
        with self.assertRaises(ValueError):
            slot_start("* * * * *", at(16, 8, 12))

    def test_workflows_use_the_guard(self):
        for name in ("v3-daily", "v3-brands"):
            workflow = yaml.safe_load(Path(f".github/workflows/{name}.yml").read_text())
            self.assertIn("github.event.schedule || inputs.slot", workflow["run-name"])
            self.assertIn("slot", workflow[True]["workflow_dispatch"]["inputs"])
            self.assertEqual(workflow["jobs"]["render"]["if"], "needs.plan.outputs.skip != 'true'")
            self.assertEqual(workflow["jobs"]["plan"]["permissions"], {"actions": "read", "contents": "read"})


if __name__ == "__main__":
    unittest.main()
