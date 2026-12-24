import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WORKFLOWS = ROOT.parent / ".github" / "workflows"


def run(failures):
    """Run the script with a stand-in `gh` whose uploads fail the first `failures` times."""
    with tempfile.TemporaryDirectory() as folder:
        gh = Path(folder, "gh")
        gh.write_text('#!/bin/sh\n[ "$2" = upload ] || exit 0\necho x >> "$COUNT"\n'
                      '[ "$(wc -l < "$COUNT")" -gt "$FAILURES" ] || { echo "HTTP 502: Server Error" >&2; exit 1; }\n')
        gh.chmod(0o755)
        count = Path(folder, "count")
        done = subprocess.run(["bash", str(ROOT / "stage_release.sh"), "a.mp4"], capture_output=True, text=True, env={
            **os.environ, "PATH": folder + os.pathsep + os.environ["PATH"], "GITHUB_REPOSITORY": "o/r", "STAGE_PAUSE": "0",
            "COUNT": str(count), "FAILURES": str(failures)})
        return done.returncode, len(count.read_text().splitlines())


class StageReleaseTests(unittest.TestCase):
    def test_a_passing_502_does_not_stop_the_upload(self):
        self.assertEqual(run(0), (0, 1))
        self.assertEqual(run(2), (0, 3))

    def test_a_lasting_failure_still_fails(self):
        self.assertEqual(run(99), (1, 5))

    def test_every_publishing_workflow_uses_it(self):
        for name in ("v3-daily", "v3-brands", "v3-news", "tenthcommerce-tour"):
            text = (WORKFLOWS / f"{name}.yml").read_text()
            self.assertIn("scripts/stage_release.sh", text, name)
            self.assertNotIn("gh release upload", text, name)


if __name__ == "__main__":
    unittest.main()
