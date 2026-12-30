"""One batch per slot: skip a run whose slot was already started by another run.

GitHub starts scheduled runs hours late, so a Cloudflare timer (ramatladi/royal-rs-jobs, src/youtube-timer.ts) now
dispatches v3-daily and v3-brands on time with the input `slot` set to the cron it stands for. GitHub's own schedule
stays as a fallback. Both carry the cron in the run name, e.g. "Global Newsflix v3 daily [17 8 * * *]", and this
check lets only the first run of a slot through. Manual runs without a slot always go ahead.

An optional second argument is the time the timer took over: GitHub can deliver a schedule almost a day late, and a
slot that opened before then is not made up, so the first day does not get two batches.

Prints SLOT_RUN or SLOT_SKIP and writes skip=true|false to $GITHUB_OUTPUT.
"""

import datetime as dt
import json
import os
import re
import sys
import urllib.parse
import urllib.request

EARLY = dt.timedelta(minutes=15)   # the timer fires a few minutes before the cron it stands for
CRON = re.compile(r"(\d{1,2}) (\d{1,2}) \* \* \*")


def slot_start(cron, now):
    """When this slot opened: the newest daily occurrence of the cron, less the timer's head start."""
    match = CRON.fullmatch(cron)
    if not match:
        raise ValueError(f"Not a daily slot: {cron!r}")
    start = now.replace(hour=int(match[2]), minute=int(match[1]), second=0, microsecond=0) - EARLY
    return start if start <= now else start - dt.timedelta(days=1)


def earlier_run(runs, cron, start, own_id):
    """The first other run of this slot, or None. A cancelled run never published, so it does not count."""
    for run in sorted(runs, key=lambda item: item["id"]):
        created = dt.datetime.fromisoformat(run["created_at"].replace("Z", "+00:00"))
        if (run["id"] < own_id and created >= start and f"[{cron}]" in (run.get("display_title") or "")
                and run.get("conclusion") not in ("cancelled", "startup_failure")):
            return run["id"]
    return None


def later_run(runs, cron, start, own_id, went_ahead):
    """A newer run of this slot that is already past its own check and making the batch, or None. On 29 Dec 2026 the timer's run
    waited 19 minutes for a machine while GitHub's own schedule started and rendered; each then went ahead."""
    for run in sorted(runs, key=lambda item: item["id"]):
        created = dt.datetime.fromisoformat(run["created_at"].replace("Z", "+00:00"))
        if (run["id"] > own_id and created >= start and f"[{cron}]" in (run.get("display_title") or "")
                and run.get("conclusion") not in ("cancelled", "startup_failure") and went_ahead(run["id"])):
            return run["id"]
    return None


def batch_started(jobs):
    """True once a run's plan has finished and at least one of its render jobs was not skipped."""
    return any(job["name"].startswith("render") and job.get("conclusion") != "skipped" for job in jobs)


def list_jobs(repository, run_id, token):
    request = urllib.request.Request(
        f"https://api.github.com/repos/{repository}/actions/runs/{run_id}/jobs?per_page=100",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=30) as answer:
        return json.load(answer)["jobs"]


def list_runs(repository, workflow, start, token):
    query = urllib.parse.urlencode({"per_page": 100, "created": f">={start:%Y-%m-%dT%H:%M:%SZ}"})
    request = urllib.request.Request(
        f"https://api.github.com/repos/{repository}/actions/workflows/{workflow}/runs?{query}",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=30) as answer:
        return json.load(answer)["workflow_runs"]


def write_skip(skip):
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        out.write(f"skip={'true' if skip else 'false'}\n")


def main():
    workflow = sys.argv[1]
    cron, skip = os.environ.get("SLOT", "").strip(), False
    if cron:
        start = slot_start(cron, dt.datetime.now(dt.timezone.utc))
        if len(sys.argv) > 2 and start < dt.datetime.fromisoformat(sys.argv[2]):
            print(f"SLOT_SKIP [{cron}] opened {start:%d %b %H:%M} UTC, before the timer took over")
            write_skip(True)
            return
        try:
            repository, token, own_id = os.environ["GITHUB_REPOSITORY"], os.environ["GH_TOKEN"], int(os.environ["GITHUB_RUN_ID"])
            runs = list_runs(repository, workflow, start, token)
            first = earlier_run(runs, cron, start, own_id) or later_run(
                runs, cron, start, own_id, lambda run_id: batch_started(list_jobs(repository, run_id, token)))
        except (OSError, KeyError, ValueError) as error:
            # Never lose a day's batch to a lookup fault: publish.py still refuses a repeat of the same slot.
            print(f"::warning::Could not check for an earlier run of this slot: {type(error).__name__}")
            first = None
        skip = first is not None
        print(f"SLOT_SKIP [{cron}] already started by run {first}" if skip else f"SLOT_RUN [{cron}]")
    else:
        print("SLOT_RUN manual")
    write_skip(skip)


if __name__ == "__main__":
    main()
