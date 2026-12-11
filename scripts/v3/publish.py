"""Publish rendered v3 media (Short and/or video) to the verified channel.

Idempotent: an upload already carrying the item's unique tag is reused, never duplicated.
Uploads are public, not made for kids, and not labelled as altered or synthetic media.
"""

import argparse
import json
import os
import time
from pathlib import Path

from scripts.edition_video.publish import load_api

CHANNELS = json.loads((Path(__file__).resolve().parent.parent / "channels.json").read_text())


def existing(api, uploads, tag):
    page = api.playlistItems().list(part="contentDetails", playlistId=uploads, maxResults=50).execute(num_retries=3)
    ids = [item["contentDetails"]["videoId"] for item in page.get("items", [])]
    if not ids:
        return None
    for video in api.videos().list(part="snippet", id=",".join(ids)).execute(num_retries=3).get("items", []):
        if tag in video["snippet"].get("tags", []):
            return video
    return None


def main():
    from googleapiclient.http import MediaFileUpload

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("channel_key", help="Edition code (e.g. ZA) or brand key (e.g. contifield)")
    parser.add_argument("folder", type=Path)
    parser.add_argument("--category", default="25")
    args = parser.parse_args()
    channel = os.environ.get("YT_CHANNEL_ID") or CHANNELS["editions"].get(args.channel_key) \
        or CHANNELS["brands"][args.channel_key]
    result = json.loads((args.folder / "result.json").read_text())
    api = load_api()
    mine = api.channels().list(part="id,contentDetails", mine=True).execute(num_retries=3)["items"]
    if len(mine) != 1 or mine[0]["id"] != channel:
        raise SystemExit("The stored sign-in does not select this channel")
    uploads = mine[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    links = {}
    for kind in ("short", "video"):
        if kind not in result:
            continue
        meta = result[kind]
        found = existing(api, uploads, meta["tags"][-1])
        if found:
            video_id = found["id"]
        else:
            body = {"snippet": {"title": meta["title"], "description": meta["description"], "tags": meta["tags"],
                                "categoryId": args.category, "defaultLanguage": "en", "defaultAudioLanguage": "en"},
                    "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False,
                               "containsSyntheticMedia": False}}
            media = MediaFileUpload(str(args.folder / meta["file"]), mimetype="video/mp4", resumable=True,
                                    chunksize=16 * 1024 * 1024)
            request = api.videos().insert(part="snippet,status", body=body, media_body=media)
            response = None
            while response is None:
                _, response = request.next_chunk(num_retries=3)
            video_id = response["id"]
        links[kind] = (f"https://www.youtube.com/shorts/{video_id}" if kind == "short"
                       else f"https://www.youtube.com/watch?v={video_id}")
        time.sleep(2)
    print("V3_PUBLISHED " + json.dumps(links))


if __name__ == "__main__":
    main()
