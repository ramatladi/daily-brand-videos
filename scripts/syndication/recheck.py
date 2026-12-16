"""Date-scoped recovery of missed news roundups without retirement, paid APIs or replacement."""
import argparse
import json
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path

from scripts.edition_video.publish import TIMEZONE, load_api
from scripts.v3.history import recent_uploads, summarise

from .deliver import inspect_media, log
from .http import require
from .routes import registry, unique

ORDER = Path(__file__).with_name("edition-recheck.json")


def request_for(today, order=ORDER):
    data = json.loads(order.read_text(), object_pairs_hook=unique)
    if set(data) == {"date", "verify"}:
        verification = data["verify"]
        require(isinstance(verification, dict), "invalid-check")
        for pair in verification.values():
            require(isinstance(pair, dict) and set(pair) == {"short", "video"}
                    and all(isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9_-]{11}", v)
                            for v in pair.values()) and len(set(pair.values())) == 2, "invalid-video-pair")
        keys = list(verification)
    else:
        require(set(data) == {"date", "editions"}, "unknown-recheck-mode")
        keys, verification = data["editions"], None
    known = registry()
    require(isinstance(keys, list)
            and 0 < len(keys) <= 21 and len(keys) == len(set(keys))
            and all(k in known and len(k) == 2 for k in keys), "invalid-recheck")
    return (keys if data["date"] == today.isoformat() else []), verification


def plan(today, order=ORDER):
    return request_for(today, order)[0]


def occupied(videos, key, day):
    prefix = f"gnf-v3-{key.lower()}-{day:%Y%m%d}-"
    return any(tag.startswith(prefix) for item in videos for tag in item["snippet"].get("tags", []))


def signed_in(key):
    channel = registry()[key]
    require(os.getenv("YT_CHANNEL_ID") in (None, "", channel), "unexpected-channel-variable")
    api = load_api()
    owners = api.channels().list(part="id", mine=True).execute(num_retries=3)["items"]
    require(len(owners) == 1 and owners[0]["id"] == channel, "wrong-recheck-owner")
    return api, channel


def check_public(key, day, pair):
    """Read the exact IDs, including during feed delays. Never post or change visibility."""
    api, channel = signed_in(key)
    result = api.videos().list(part="snippet,status,contentDetails", id=",".join(pair.values()),
                               fields="items(id,snippet(channelId,tags),status(privacyStatus,uploadStatus),"
                                      "contentDetails(duration,regionRestriction))").execute(num_retries=3)
    items = {v["id"]: v for v in result["items"]}
    require(set(items) == set(pair.values()), "missing-requested-video")
    complete = True
    for kind, uid in pair.items():
        item = items[uid]
        prefix = f"gnf-v3-{key.lower()}-{day:%Y%m%d}-"
        require(item["snippet"]["channelId"] == channel and any(
            tag == prefix + slot + "-" + kind for tag in item["snippet"].get("tags", [])
            for slot in ("morning", "evening")), "wrong-verified-slot")
        status, media = item["status"], item["contentDetails"]
        public = status["privacyStatus"] == "public"
        processed = status["uploadStatus"] == "processed"
        duration = media["duration"]
        require(re.fullmatch(r"PT[0-9HMS.]+", duration), "unexpected-duration")
        restricted = bool(media.get("regionRestriction"))
        log(f"YOUTUBE_CHECK {key} {kind} public={public} processed={processed} "
            f"duration={duration} regional_restrictions={restricted}" +
            (f" https://www.youtube.com/watch?v={uid}" if public else ""))
        complete = complete and public and processed
    require(complete, "visibility-or-processing-unconfirmed")


def history(key, day):
    api, channel = signed_in(key)
    # No fail-open preview fallback. A lookup error must stop before a write.
    videos = recent_uploads(api)
    require(all(v["snippet"]["channelId"] == channel for v in videos), "channel-history-mismatch")
    if occupied(videos, key, day):
        print(f"{key} has an upload for this date already. Skipping the entire pair.")
        return None
    return summarise(videos)


def validate(folder, key, day):
    data = json.loads((folder / "result.json").read_text())
    require(data.get("edition") == key and data.get("date") == day.isoformat(), "wrong-recheck-day")
    if data.get("skipped") or not all(kind in data for kind in ("short", "video")):
        print(f"{key} has no complete fresh pair, leaving the channel unchanged.")
        return False
    for kind in ("short", "video"):
        meta = data[kind]
        require(meta["file"] == kind + ".mp4" and not meta.get("replaces"), "replacement-forbidden")
        require(meta.get("thumbnail") == kind + "-thumb.jpg", "invalid-thumbnail")
        inspect_media(key, folder, kind, meta, day)
    return True


def output(key, value):
    with open(os.environ["GITHUB_OUTPUT"], "a") as stream:
        print(key + "=" + value, file=stream)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=("plan", "history", "publish"))
    args = parser.parse_args()
    require(os.getenv("GITHUB_REPOSITORY") == "ramatladi/daily-brand-videos" and
            os.getenv("GITHUB_REF") == "refs/heads/main" and os.getenv("GITHUB_EVENT_NAME") == "push",
            "untrusted-order")
    day = datetime.now(TIMEZONE).date()
    keys, verification = request_for(day)
    if args.stage == "plan":
        output("keys", json.dumps(keys, separators=(",", ":")))
        return
    key = os.environ["EDITION"]
    require(key in keys, "expired-or-unlisted-edition")
    if verification is not None:
        require(args.stage == "history", "verification-is-read-only")
        check_public(key, day, verification[key])
        return
    folder = Path(os.environ["RUNNER_TEMP"])
    if args.stage == "history":
        previous = history(key, day)
        if previous is not None:
            (folder / "history.json").write_text(json.dumps(previous))
            output("render", "true")
        return
    if not validate(folder / "v3", key, day):
        return
    current = history(key, day)
    if current is None or current != json.loads((folder / "history.json").read_text()):
        print("History changed during rendering. No uploads.")
        return
    os.environ["YT_CHANNEL_ID"] = registry()[key]
    subprocess.run(["python", "-m", "scripts.v3.publish", key, str(folder / "v3")], check=True)


if __name__ == "__main__":
    main()
