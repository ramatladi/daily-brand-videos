"""Send a verified edition pair directly to its own YouTube channel."""

import argparse
import json
import os
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from .source import EDITION_NAMES, fetch, read_story


TIMEZONE = ZoneInfo("Africa/Johannesburg")
SCOPE = "https://www.googleapis.com/auth/youtube.force-ssl"
CHANNEL_ID = re.compile(r"UC[A-Za-z0-9_-]{22}\Z")
FORMATS = ("video", "short")


def edition_handle(edition):
    if edition not in EDITION_NAMES:
        raise ValueError("Select an active Global Newsflix edition")
    return "@GlobalNewsflix" + {"WW": "", "GB": "UK"}.get(edition, edition)


def authorized_target(api, edition, channel_id):
    if not CHANNEL_ID.fullmatch(channel_id):
        raise ValueError("The edition's verified YouTube channel ID is required")
    owner = api.channels().list(part="id,contentDetails", mine=True, maxResults=2).execute().get("items", [])
    actual = api.channels().list(part="id", forHandle=edition_handle(edition)).execute().get("items", [])
    if len(owner) != 1 or len(actual) != 1 or owner[0]["id"] != channel_id or actual[0]["id"] != channel_id:
        raise ValueError(f"OAuth authorization must select {edition_handle(edition)}")
    return owner[0]["contentDetails"]["relatedPlaylists"]["uploads"]


def load_api():
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    keys = ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN")
    values = {key: os.environ.get(key, "") for key in keys}
    if not all(values.values()):
        raise ValueError("Direct YouTube authorization is missing for this edition")
    credentials = Credentials(None, refresh_token=values["YT_REFRESH_TOKEN"],
                              client_id=values["YT_CLIENT_ID"], client_secret=values["YT_CLIENT_SECRET"],
                              token_uri="https://oauth2.googleapis.com/token", scopes=[SCOPE])
    return build("youtube", "v3", credentials=credentials, cache_discovery=False)


def find_existing(api, playlist, channel_id, tags, start):
    found = {}
    next_page = None
    for _ in range(5):
        response = api.playlistItems().list(part="snippet,contentDetails", playlistId=playlist,
                                           maxResults=50, pageToken=next_page).execute(num_retries=3)
        ids = [item["contentDetails"]["videoId"] for item in response.get("items", [])
               if datetime.fromisoformat(item["snippet"]["publishedAt"]) >= start]
        if ids:
            results = api.videos().list(part="snippet,status", id=",".join(ids)).execute(num_retries=3)
            for item in results.get("items", []):
                if item["snippet"]["channelId"] != channel_id:
                    continue
                marks = set(item["snippet"].get("tags", []))
                for kind, tag in tags.items():
                    if tag in marks:
                        if kind in found:
                            raise ValueError(f"Multiple YouTube uploads already exist for {tag}")
                        found[kind] = item
        next_page = response.get("nextPageToken")
        if not next_page or len(ids) < len(response.get("items", [])):
            return found
    raise ValueError("Could not confirm today's uploads; retry before creating more videos")


def publish(api, folder, channel_id, now):
    from googleapiclient.http import MediaFileUpload

    edition_data = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    edition = edition_data["edition"]
    playlist = authorized_target(api, edition, channel_id)
    today = now.astimezone(TIMEZONE).replace(hour=0, minute=0, second=0, microsecond=0)
    tags = {kind: f"gnf-edition-{edition.lower()}-{today:%Y%m%d}-{kind}" for kind in FORMATS}
    found = find_existing(api, playlist, channel_id, tags, today)
    source_tag = "gnf-source-" + edition_data["article_id"]
    for item in found.values():
        if source_tag not in item["snippet"].get("tags", []):
            raise ValueError("Resume today's uploads with their original edition story")
    if len(found) == len(FORMATS) and all(v["status"]["privacyStatus"] == "public" for v in found.values()):
        return {kind: found[kind]["id"] for kind in FORMATS}

    for kind in FORMATS:
        for name in ("video.mp4", "thumbnail.jpg"):
            if not (folder / kind / name).is_file() or not (folder / kind / name).stat().st_size:
                raise ValueError(f"Missing {kind} {name}")
    article = edition_data["article_url"]
    story = read_story(fetch(article).decode("utf-8"), edition_data["article_id"], edition, int(now.timestamp() * 1000))
    if not story or story.image != edition_data["image_url"]:
        raise ValueError("The original illustrated edition story is no longer current")
    ids = {}
    for kind in FORMATS:
        if kind in found:
            ids[kind] = found[kind]["id"]
            continue
        suffix = " | " + EDITION_NAMES[edition] + (" #Shorts" if kind == "short" else "")
        title = edition_data["title"].replace("<", "").replace(">", "")[:100 - len(suffix)].strip() + suffix
        description = f"{edition_data['synopsis']}\n\nFull article: {article}\n{story.credit}\n"
        if story.sources:
            description += "\nReporting sources\n" + "\n".join(story.sources)
        media = MediaFileUpload(str(folder / kind / "video.mp4"), mimetype="video/mp4",
                                chunksize=8 * 1024 * 1024, resumable=True)
        upload = api.videos().insert(part="snippet,status", media_body=media, body={
            "snippet": {"title": title, "description": description.replace("<", "").replace(">", "")[:4800],
                        "tags": [tags[kind], source_tag, "Global Newsflix", EDITION_NAMES[edition]],
                        "categoryId": "25", "defaultLanguage": "en", "defaultAudioLanguage": "en"},
            "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False},
        })
        response = None
        while response is None:
            _, response = upload.next_chunk(num_retries=5)
        ids[kind] = response["id"]
    for kind, video_id in ids.items():
        thumbnail = MediaFileUpload(str(folder / kind / "thumbnail.jpg"), mimetype="image/jpeg")
        applied = api.thumbnails().set(videoId=video_id, media_body=thumbnail).execute(num_retries=3)
        if not applied.get("items"):
            raise ValueError(f"YouTube did not acknowledge the {kind} thumbnail")
    for kind, video_id in ids.items():
        if found.get(kind, {}).get("status", {}).get("privacyStatus") == "public":
            continue
        published = api.videos().update(part="status", body={"id": video_id, "status": {
            "privacyStatus": "public", "selfDeclaredMadeForKids": False,
        }}).execute(num_retries=3)
        if published.get("status", {}).get("privacyStatus") != "public":
            raise ValueError(f"YouTube did not make the {kind} public")
    return ids


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    result = publish(load_api(), args.folder, os.environ.get("YT_CHANNEL_ID", ""), datetime.now(TIMEZONE))
    print(json.dumps({kind: f"https://www.youtube.com/watch?v={video_id}" for kind, video_id in result.items()}))


if __name__ == "__main__":
    main()
