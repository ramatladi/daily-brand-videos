"""What a channel has already published, so v3 never re-narrates the same story or topic.

Reads the channel's latest uploads once (2 quota units) and writes the links, titles and lead stories they carry.
Without YouTube sign-in (preview runs) it writes an empty history, so previews still render.
Duplicate check (Sello, 13 Dec 2026): evening Shorts and next-morning uploads repeated the same lead story.

    python -m scripts.v3.history CHANNEL_KEY OUT.json [--report]
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

# Channels fed by lasting guides look back over every upload: after 100 newer ones a guide would count as never posted.
LASTING = {"contifield": 100, "frontier36": 100, "nunagaming": 100}

URL = re.compile(r"https?://[^\s)\"'<>]+")


def normal_title(title):
    title = re.sub(r"#shorts", "", title, flags=re.I)
    title = title.split(" | ")[0]                       # drop the channel suffix
    title = re.sub(r"\s*\+\s*\d+(\s*more)?(\.\.\.)?\s*$", "", title)   # "+ 2 more" counts differ
    title = re.sub(r"\.\.\.$|…$", "", title)
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def recent_uploads(api, pages=2):
    mine = api.channels().list(part="contentDetails", mine=True).execute(num_retries=3)["items"][0]
    playlist = mine["contentDetails"]["relatedPlaylists"]["uploads"]
    videos, token = [], None
    for _ in range(pages):
        page = api.playlistItems().list(part="contentDetails", playlistId=playlist, maxResults=50,
                                        pageToken=token).execute(num_retries=3)
        ids = [item["contentDetails"]["videoId"] for item in page.get("items", [])]
        if ids:
            found = api.videos().list(part="snippet", id=",".join(ids)).execute(num_retries=3).get("items", [])
            order = {video_id: n for n, video_id in enumerate(ids)}
            videos += sorted(found, key=lambda v: order[v["id"]])
        token = page.get("nextPageToken")
        if not token:
            break
    return videos


def summarise(videos):
    urls, titles = set(), set()
    for video in videos:
        snippet = video["snippet"]
        titles.add(normal_title(snippet.get("title", "")))
        urls.update(u.rstrip(".,") for u in URL.findall(snippet.get("description", "")))
    return {"urls": sorted(urls), "titles": sorted(t for t in titles if t)}


def duplicates(videos):
    groups = {}
    for video in videos:   # newest first: the last of each group is the original, which is kept
        groups.setdefault(normal_title(video["snippet"]["title"]), []).append(video)
    return {title: group for title, group in groups.items() if title and len(group) > 1}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("channel_key")
    parser.add_argument("out", type=Path)
    parser.add_argument("--report", action="store_true", help="List repeated uploads on the channel")
    parser.add_argument("--delete-approved", default="",
                        help="Comma-separated video ids Sello approved; only repeats among them are deleted")
    args = parser.parse_args()
    if not all(os.environ.get(k) for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN")):
        args.out.write_text(json.dumps({"urls": [], "titles": []}))
        print("V3_HISTORY none (no YouTube sign-in in this run)")
        return
    from scripts.edition_video.publish import load_api

    try:
        videos = recent_uploads(load_api(), pages=LASTING.get(args.channel_key, 2))
    except Exception as error:   # history must never block a day's upload; publish still refuses repeats
        print(f"::warning::Upload history unavailable: {error}", file=sys.stderr)
        videos = []
    data = summarise(videos)
    if args.report:
        data["duplicates"] = [{"title": group[0]["snippet"]["title"],
                               "keep": group[-1]["id"], "repeats": [v["id"] for v in group[:-1]]}
                              for group in duplicates(videos).values()]
        for item in data["duplicates"]:
            print("V3_DUPLICATE " + json.dumps({"channel": args.channel_key, **item}, ensure_ascii=False))
        approved = {i.strip() for i in args.delete_approved.split(",") if i.strip()}
        if approved:
            api = load_api()
            for item in data["duplicates"]:
                for video_id in item["repeats"]:
                    if video_id in approved:   # still a repeat now, and on Sello's approved list
                        api.videos().delete(id=video_id).execute(num_retries=3)
                        print(f"V3_DELETED {args.channel_key} {video_id} (kept {item['keep']})")
    args.out.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"V3_HISTORY {len(videos)} uploads, {len(data['urls'])} links, {len(data['titles'])} titles")


if __name__ == "__main__":
    main()
