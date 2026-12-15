"""Retire weak uploads once their replacements are live (Sello, 15 Dec 2026: "delete and replace the old weak uploads").

Sello approved deleting every upload on the channels in RETIRE that was published before the 15 Dec 2026 video fixes
(one still per story, small inset photos). An old upload is deleted only when the channel already has at least one
upload published after the cutoff, so a channel is never left empty. It also makes listed videos private (reversible).

    python -m scripts.v3.retire CHANNEL_KEY [--private ID,ID] [--retire]
"""

import argparse
import os
import sys
from datetime import datetime

from scripts.v3.history import recent_uploads

CUTOFF = "2026-12-14T22:30:00+00:00"   # 00:30 SAST, 15 Dec 2026: the fixed renderer went live after this
RETIRE = {"WW", "US", "GB", "CA", "ZA", "AU", "NZ", "IE", "IS", "SG", "DE", "AT", "CH", "NL", "LU", "DK", "NO", "IL",
          "AE", "HK", "MC", "mutualchapter", "glaciermodels"}


def when(video):
    return datetime.fromisoformat(video["snippet"]["publishedAt"].replace("Z", "+00:00"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("channel_key")
    parser.add_argument("--private", default="")
    parser.add_argument("--retire", action="store_true", help="Also delete this channel's pre-fix uploads")
    args = parser.parse_args()
    if not os.environ.get("YT_REFRESH_TOKEN"):
        print("V3_RETIRE skipped: no YouTube sign-in in this run")
        return
    from scripts.edition_video.publish import load_api

    api = load_api()
    videos = recent_uploads(api, pages=4)
    ids = {video["id"] for video in videos}
    hidden = {i.strip() for i in args.private.split(",") if i.strip()}
    for video_id in hidden & ids:
        api.videos().update(part="status", body={"id": video_id, "status": {
            "privacyStatus": "private", "selfDeclaredMadeForKids": False}}).execute(num_retries=3)
        print(f"V3_PRIVATE {video_id}")
    if not args.retire or args.channel_key not in RETIRE:
        return
    cutoff = datetime.fromisoformat(CUTOFF)
    new = [v for v in videos if when(v) > cutoff and v["id"] not in hidden]
    old = [v for v in videos if when(v) <= cutoff]
    if not new:
        print(f"V3_RETIRE waiting: no replacement upload yet; {len(old)} old upload(s) kept for now")
        return
    for video in old:
        try:
            api.videos().delete(id=video["id"]).execute(num_retries=3)
            print(f"V3_DELETED {video['id']} {video['snippet']['title'][:80]}")
        except Exception as error:   # keep going; it is retried on the next run
            print(f"::warning::Could not delete {video['id']}: {error}", file=sys.stderr)
    print(f"V3_RETIRE done: {len(old)} old, {len(new)} new upload(s) on the channel")


if __name__ == "__main__":
    main()
