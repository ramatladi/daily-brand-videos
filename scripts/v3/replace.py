"""Swap an upload for a re-render of the same story with the current framing (Sello, 15 Dec 2026: "Yes" to
re-rendering the day's uploads whose crops cut faces off).

Reads the old video's own description for its kind and the exact stories it carried, so the replacement narrates
the same stories. The publisher uploads the replacement first and only then makes the old video private
(reversible), so a channel never loses a story.

    python -m scripts.v3.replace CHANNEL_KEY VIDEO_ID OUT.json
"""

import argparse
import json
import re
import sys
from pathlib import Path

from scripts.v3.shortlinks import expand

URL = re.compile(r"https?://\S+")


def story_links(description):
    """News: the numbered stories' links, in order ("1. Title" then "   https://...")."""
    lines = description.splitlines()
    links, inside = [], False
    for line in lines:
        if line.startswith("In this "):
            inside = True
            continue
        if inside and line.startswith("Read more"):
            break
        if inside:
            found = URL.search(line)
            if found and line.startswith("   "):
                links.append(found.group(0))
    return links


def article_link(description):
    """Brands: the link under "Read the Full ... Article"."""
    lines = description.splitlines()
    for index, line in enumerate(lines[:-1]):
        if line.startswith("Read the Full") and URL.fullmatch(lines[index + 1].strip()):
            return lines[index + 1].strip()
    return None


def plan_for(video, brand):
    snippet = video["snippet"]
    description, title = snippet.get("description", ""), snippet.get("title", "")
    if brand:
        kind = "short" if "#shorts" in title.lower() else "video"
        url = article_link(description)
        return {"kind": kind, "id": video["id"], "urls": [url] if url else []}
    kind = "short" if "In this Short" in description else "video"
    return {"kind": kind, "id": video["id"], "urls": story_links(description)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("channel_key")
    parser.add_argument("video_id")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    from scripts.edition_video.publish import load_api

    api = load_api()
    found = api.videos().list(part="snippet,status", id=args.video_id).execute(num_retries=3).get("items", [])
    mine = api.channels().list(part="id", mine=True).execute(num_retries=3)["items"][0]["id"]
    if not found or found[0]["snippet"]["channelId"] != mine:
        raise SystemExit(f"{args.video_id} is not an upload of this channel")
    plan = plan_for(found[0], brand=not args.channel_key.isupper())
    plan["urls"] = [expand(url) for url in plan["urls"]]   # short links back to the article
    if not plan["urls"]:
        raise SystemExit(f"{args.video_id}: its description names no story to re-render")
    args.out.write_text(json.dumps(plan, indent=1), encoding="utf-8")
    print("V3_REPLACE_PLAN " + json.dumps(plan))


if __name__ == "__main__":
    main()
