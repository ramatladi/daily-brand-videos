import datetime as dt
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from scripts.v3.slot import batch_started, earlier_run, later_run, main, slot_start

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

    def test_a_run_that_waited_for_a_machine_gives_way_to_the_one_already_rendering(self):
        """Glacier Models, 29 Dec 2026: the 08:42 timer run started at 09:01, after the 08:49 schedule run had published."""
        runs = [run(10, at(29, 8, 42), MORNING), run(20, at(29, 8, 49), MORNING, "success")]
        start = at(29, 8, 2)
        self.assertIsNone(earlier_run(runs, MORNING, start, 10))
        self.assertEqual(later_run(runs, MORNING, start, 10, lambda run_id: True), 20)
        self.assertIsNone(later_run(runs, MORNING, start, 10, lambda run_id: False))   # it skipped: this run makes the batch
        self.assertIsNone(later_run(runs, EVENING, start, 10, lambda run_id: True))
        self.assertIsNone(later_run([runs[0], run(20, at(29, 8, 49), MORNING, "cancelled")], MORNING, start, 10, lambda run_id: True))

    def test_a_batch_has_started_only_when_a_render_job_was_not_skipped(self):
        plan = {"name": "plan", "conclusion": "success"}
        self.assertFalse(batch_started([plan]))
        self.assertFalse(batch_started([plan, {"name": "render", "conclusion": "skipped"}]))
        self.assertTrue(batch_started([plan, {"name": "render (glaciermodels)", "conclusion": None}]))

    def test_slots_from_before_the_timer_are_not_made_up(self):
        with tempfile.NamedTemporaryFile("r+") as out, mock.patch.dict(os.environ, SLOT=MORNING, GITHUB_OUTPUT=out.name), \
                mock.patch("sys.argv", ["slot", "v3-daily.yml", "2999-01-01T00:00:00+00:00"]), \
                mock.patch("scripts.v3.slot.list_runs") as runs:
            main()
            self.assertEqual(out.read(), "skip=true\n")
            runs.assert_not_called()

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
