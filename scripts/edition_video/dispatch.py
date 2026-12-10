"""Stage an edition pair, or stage and publish it with edition-specific authorization."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

from .publish import FORMATS, TIMEZONE, authorized_target, load_api, publish
from .source import EDITION_NAMES
from .staging import Staging


def clear_confirmed(staging, api, ids, tickets, expected_channel):
    pending = dict(tickets)
    for attempt in range(16):
        videos = api.videos().list(part="status,snippet", id=",".join(ids[kind] for kind in pending)).execute(num_retries=3)
        by_id = {row["id"]: row for row in videos.get("items", [])}
        for kind in list(pending):
            video = by_id.get(ids[kind], {})
            if staging.remove_verified(pending[kind], video, expected_channel):
                del pending[kind]
                print(f"Removed staging MP4 for verified YouTube {kind}: {ids[kind]}")
        if not pending:
            return
        if attempt < 15:
            time.sleep(30)
    raise ValueError("Waiting for YouTube to finish processing; the corresponding GitHub MP4s remain staged")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edition", choices=EDITION_NAMES)
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--english-script", type=Path)
    args = parser.parse_args()
    channel = os.environ.get("YT_CHANNEL_ID", "")
    staging = Staging(os.environ.get("GH_TOKEN", ""))
    api = load_api() if args.publish else None
    if api:
        authorized_target(api, args.edition, channel)
    with tempfile.TemporaryDirectory(prefix="edition-video-") as temp:
        directory = Path(temp)
        command = [sys.executable, "-m", "scripts.edition_video.render", args.edition, str(directory)]
        if args.english_script:
            command.extend(["--english-script", str(args.english_script)])
        subprocess.run(command, check=True)
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        now = datetime.now(TIMEZONE)
        day = now.date().isoformat()
        stem = f"globalnewsflix-{args.edition.lower()}-{manifest['article_id']}"
        tickets = {kind: staging.stage(day, f"{stem}-{kind}.mp4", directory / kind / "video.mp4")
                   for kind in FORMATS}
        if not api:
            print(json.dumps({kind: ticket["url"] for kind, ticket in tickets.items()}, indent=2))
            return
        ids = publish(api, directory, channel, now)
        clear_confirmed(staging, api, ids, tickets, channel)
        print(json.dumps({kind: f"https://www.youtube.com/watch?v={video_id}" for kind, video_id in ids.items()}))


if __name__ == "__main__":
    main()
