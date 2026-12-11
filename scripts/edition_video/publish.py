"""Send a verified edition pair directly to its own YouTube channel."""

import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from .editorial import METADATA_VERSION, source_fingerprint, verify_discovery_links
from .source import ARTICLE, EDITION_NAMES, fetch, read_story, site_url
from .staging import digest_tag, file_digest


TIMEZONE = ZoneInfo("Africa/Johannesburg")
SCOPE = "https://www.googleapis.com/auth/youtube.force-ssl"
CHANNEL_ID = re.compile(r"UC[A-Za-z0-9_-]{22}\Z")
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}\Z")
SOURCE_ID = re.compile(r"[a-f0-9]{16}\Z")
FORMATS = ("video", "short")
MEDIA_DIMENSIONS = {"video": (1280, 720), "short": (720, 1280)}
MEDIA_DURATION_LIMITS = {"video": 300.0, "short": 179.0}
AUDIO_VIDEO_TOLERANCE = 0.25
CAPTION_NAME = "Global Newsflix US English"
CAPTION_LANG = "en-US"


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


# YouTube quota (Sello, 11 Dec 2026): every playlistItems.list / videos.list call costs quota from the project's
# shared 10,000-unit daily pool, and one run used to re-read the same upload playlist up to 8 times (today plus
# seven earlier days, then the source history). Pages are now read once per run and reused; any upload clears them.
_PLAYLIST_PAGES = {}


def forget_playlist_pages():
    _PLAYLIST_PAGES.clear()


def playlist_page(api, playlist, page_token):
    """One page of the upload playlist plus its videos (snippet, status), read at most once per run."""
    key = (id(api), playlist, page_token)
    if key not in _PLAYLIST_PAGES:
        response = api.playlistItems().list(part="snippet,contentDetails", playlistId=playlist,
                                            maxResults=50, pageToken=page_token).execute(num_retries=3)
        ids = [item["contentDetails"]["videoId"] for item in response.get("items", [])]
        videos = api.videos().list(part="snippet,status", id=",".join(ids)).execute(num_retries=3) if ids else {}
        _PLAYLIST_PAGES[key] = (response, videos)
    return _PLAYLIST_PAGES[key]


def find_existing(api, playlist, channel_id, tags, start):
    found = {}
    next_page = None
    for _ in range(5):
        response, results = playlist_page(api, playlist, next_page)
        items = response.get("items", [])
        for item in results.get("items", []):
            if item["snippet"]["channelId"] != channel_id:
                continue
            marks = set(item["snippet"].get("tags", []))
            for kind, tag in tags.items():
                if tag in marks:
                    if kind in found and found[kind]["id"] != item["id"]:
                        raise ValueError(f"Multiple YouTube uploads already exist for {tag}")
                    found[kind] = item
        next_page = response.get("nextPageToken")
        if not next_page or (items and all(datetime.fromisoformat(item["snippet"]["publishedAt"]) < start for item in items)):
            return found
    raise ValueError("Could not confirm today's uploads; retry before creating more videos")


def daily_tags(edition, now):
    start = now.astimezone(TIMEZONE).replace(hour=0, minute=0, second=0, microsecond=0)
    return start, {kind: f"gnf-edition-{edition.lower()}-{start:%Y%m%d}-{kind}" for kind in FORMATS}


def upload_source(item):
    markers = [tag.removeprefix("gnf-source-") for tag in item["snippet"].get("tags", [])
               if tag.startswith("gnf-source-")]
    if len(markers) != 1 or not SOURCE_ID.fullmatch(markers[0]):
        raise ValueError("Today's YouTube upload is missing its source identity")
    return markers[0]


def load_manifest(folder):
    data = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    article = data.get("article_url", "")
    match = ARTICLE.fullmatch(urlsplit(article).path) if site_url(article) else None
    if data.get("edition") not in EDITION_NAMES or not match or match[1] != data.get("article_id"):
        raise ValueError("The video manifest does not identify one original edition article")
    if not data.get("image_url") or not site_url(data["image_url"]) or not data.get("image_credit", "").strip():
        raise ValueError("The video manifest needs a credited source image")
    return data


def fast_start_mp4(path):
    """Check top-level MP4 boxes without reading the encoded media payload."""
    length = path.stat().st_size
    with path.open("rb") as stream:
        offset = 0
        file_type = movie = False
        while offset + 8 <= length:
            stream.seek(offset)
            header = stream.read(8)
            size = int.from_bytes(header[:4], "big")
            box = header[4:]
            header_size = 8
            if size == 1:
                size = int.from_bytes(stream.read(8), "big")
                header_size = 16
            if size == 0:
                size = length - offset
            if not header_size <= size <= length - offset:
                return False
            if box == b"mdat":
                return file_type and movie and size > header_size
            file_type = file_type or box == b"ftyp"
            movie = movie or box == b"moov"
            offset += size
    return False


def verify_video_file(path, kind):
    """Validate the measured media used by both publishing workflows."""
    path = Path(path)
    try:
        raw = subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-show_format",
                                       "-of", "json", str(path)], timeout=30)
        probe = json.loads(raw)
        duration = float(probe["format"]["duration"])
        streams = probe["streams"]
        video, = [row for row in streams if row.get("codec_type") == "video"]
        audio, = [row for row in streams if row.get("codec_type") == "audio"]
        rotations = [video.get("tags", {}).get("rotate", 0),
                     *[item.get("rotation", 0) for item in video.get("side_data_list", [])]]
        starts = [float(row.get("start_time", 0)) for row in (video, audio)]
        lengths = [float(row["duration"]) for row in (video, audio)]
        ends = [start + length for start, length in zip(starts, lengths, strict=True)]
        rotated = any(float(rotation) != 0 for rotation in rotations)
    except (KeyError, OSError, TypeError, ValueError, subprocess.SubprocessError) as error:
        raise ValueError(f"The {kind} could not be measured as one video track and one audio track") from error
    limit = MEDIA_DURATION_LIMITS[kind]
    if (not all(math.isfinite(value) for value in [duration, *starts, *lengths, *ends])
            or not 0 < duration <= limit or any(not 0 < length <= limit for length in lengths)):
        raise ValueError(f"The measured {kind} must be playable and no longer than {limit:g} seconds")
    if (video.get("codec_name") != "h264" or video.get("pix_fmt") not in {"yuv420p", "yuvj420p"} or rotated
            or video.get("sample_aspect_ratio") not in {None, "N/A", "1:1"}
            or video.get("field_order") not in {None, "progressive", "unknown"}
            or (video.get("width"), video.get("height")) != MEDIA_DIMENSIONS[kind]
            or audio.get("codec_name") != "aac" or not fast_start_mp4(path)):
        raise ValueError(f"The {kind} needs a fast-start MP4 with square-pixel H.264 video and AAC audio")
    if (abs(starts[0] - starts[1]) > AUDIO_VIDEO_TOLERANCE or abs(ends[0] - ends[1]) > AUDIO_VIDEO_TOLERANCE
            or any(abs(duration - end) > AUDIO_VIDEO_TOLERANCE for end in ends)):
        raise ValueError(f"The {kind} video and audio tracks do not align within 250 milliseconds")
    return duration


def verify_media(folder, kind):
    from PIL import Image

    for name in ("video.mp4", "thumbnail.jpg", "captions.srt"):
        member = folder / name
        if not member.is_file() or not member.stat().st_size:
            raise ValueError(f"Missing {kind} {name}")
    duration = verify_video_file(folder / "video.mp4", kind)
    with Image.open(folder / "thumbnail.jpg") as thumbnail:
        if thumbnail.format != "JPEG" or thumbnail.size != MEDIA_DIMENSIONS[kind]:
            raise ValueError(f"{kind} thumbnail did not match the rendered edition cut")
        thumbnail.verify()
    verify_timing(folder / "captions.srt", duration)


SRT_TIMING = re.compile(r"(\d{2}):(\d{2}):(\d{2}),(\d{3}) --> (\d{2}):(\d{2}):(\d{2}),(\d{3})\Z")


def verify_timing(path, duration):
    def seconds(fields):
        hours, minutes, whole, milliseconds = map(int, fields)
        return hours * 3600 + minutes * 60 + whole + milliseconds / 1000

    cues = re.split(r"\n[ \t]*\n", path.read_text(encoding="utf-8").strip())
    last_stop = 0
    for number, cue in enumerate(cues, 1):
        lines = cue.splitlines()
        match = SRT_TIMING.fullmatch(lines[1].strip()) if len(lines) >= 3 else None
        if not match or lines[0].strip() != str(number) or not any(line.strip() for line in lines[2:]):
            raise ValueError("Malformed timed US English captions")
        start = seconds(match.groups()[:4])
        stop = seconds(match.groups()[4:])
        if not last_stop <= start < stop <= duration + 0.25:
            raise ValueError("Caption timestamps are invalid, overlap, or extend beyond the video")
        last_stop = stop


def clean_text(value):
    return value.replace("<", "").replace(">", "").strip() if isinstance(value, str) else ""


def video_snippet(data, kind, episode_tag, source_tag, ticket):
    metadata = data.get("metadata", {}).get(kind, {})
    title = clean_text(metadata.get("title"))
    description = clean_text(metadata.get("description"))
    if (not title or len(title) > 100 or not description or data["article_url"] not in description
            or len(description.encode("utf-8")) > 5000):
        raise ValueError(f"Missing valid source-linked editorial metadata for the {kind}")
    version = data.get("metadata_version")
    if version is not None:
        if type(version) is not int or version != METADATA_VERSION:
            raise ValueError("Unknown edition metadata version")
        verify_discovery_links(metadata["description"], data["article_url"], data["edition"])
    tags = [episode_tag, source_tag, digest_tag(ticket)]
    used = set(tags)
    total = sum(len(tag) for tag in tags) + len(tags) - 1
    for keyword in metadata.get("tags", []):
        tag = clean_text(keyword)
        cost = len(tag.encode("utf-8")) + 1 + (2 if " " in tag else 0)
        if 1 < len(tag) <= 100 and not tag.startswith("gnf-") and tag.casefold() not in used and total + cost <= 500:
            tags.append(tag)
            used.add(tag.casefold())
            total += cost
    return {"title": title, "description": description, "tags": tags, "categoryId": "25",
            "defaultLanguage": CAPTION_LANG, "defaultAudioLanguage": CAPTION_LANG}


def delivery_match(item, video_id, channel_id, required_tags):
    snippet = item.get("snippet", {})
    return (item.get("id") == video_id and snippet.get("channelId") == channel_id
            and required_tags.issubset(snippet.get("tags") or ()))


def processed(item):
    return (item.get("status", {}).get("uploadStatus") == "processed"
            and item.get("processingDetails", {}).get("processingStatus") == "succeeded")


def delivery_rows(api, ids):
    if not ids:
        return {}
    result = api.videos().list(part="id,status,snippet,processingDetails",
                              id=",".join(ids.values())).execute(num_retries=3)
    return {item["id"]: item for item in result.get("items", [])}


def wait_for_videos(api, ids, channel_id, required_tags, *, expected_copy=None, attempts=24, interval=15):
    expected_ids = set(ids.values())
    for attempt in range(attempts):
        videos = delivery_rows(api, ids)
        if videos.keys() - expected_ids:
            raise ValueError("YouTube returned an unexpected video ID during staged-media verification")
        confirmed = 0
        for kind, video_id in ids.items():
            if video_id not in videos:
                continue
            video = videos[video_id]
            snippet = video.get("snippet", {})
            reported_channel = snippet.get("channelId")
            if video.get("id") != video_id or (reported_channel and reported_channel != channel_id):
                raise ValueError(f"The {kind} failed YouTube channel or staged-media verification")
            if (video.get("status", {}).get("uploadStatus") in {"deleted", "failed", "rejected"}
                    or video.get("processingDetails", {}).get("processingStatus") in {"failed", "terminated"}):
                raise ValueError(f"YouTube could not process the {kind}; its GitHub asset remains staged")
            expected = expected_copy[kind] if expected_copy is not None else {}
            if (processed(video) and delivery_match(video, video_id, channel_id, required_tags[kind])
                    and all(snippet.get(field) == value for field, value in expected.items())):
                confirmed += 1
        if confirmed == len(videos) == len(ids):
            return videos
        if attempt + 1 < attempts:
            time.sleep(interval)
    verification = "processing and staged-media verification"
    if expected_copy is not None:
        verification += " with the prepared title and description"
    raise ValueError(f"YouTube did not complete {verification}. Its GitHub assets remain staged")


def caption_track(api, video_id):
    response = api.captions().list(part="snippet", videoId=video_id).execute(num_retries=3)
    matches = [row["snippet"] for row in response.get("items", [])
               if row["snippet"]["name"] == CAPTION_NAME and row["snippet"]["language"] == CAPTION_LANG]
    if len(matches) > 1:
        raise ValueError("Multiple caption tracks match this edition upload")
    return matches[0] if matches else None


def verify_captions(api, video_id, caption_file, media_upload, *, attempts=12, interval=5):
    row = caption_track(api, video_id)
    if row is None:
        api.captions().insert(part="snippet", body={"snippet": {"videoId": video_id, "language": CAPTION_LANG,
                              "name": CAPTION_NAME, "isDraft": False}},
                              media_body=media_upload(str(caption_file), mimetype="application/octet-stream")
                              ).execute(num_retries=3)
    for attempt in range(attempts):
        if row and row["status"] == "serving" and row.get("isDraft") is False:
            return
        if row and row["status"] == "failed":
            raise ValueError("YouTube rejected the timed US English captions")
        if attempt + 1 < attempts:
            time.sleep(interval)
            row = caption_track(api, video_id)
    raise ValueError("YouTube has not confirmed the public caption track")


def verify_source(data, now):
    raw = fetch(data["article_url"]).decode("utf-8")
    story = read_story(raw, data["article_id"], data["edition"], int(now.timestamp() * 1000))
    if (not story or story.canonical != data["article_url"] or story.image != data["image_url"]
            or story.credit != data["image_credit"]
            or source_fingerprint(story) != data.get("source_content_sha256")):
        raise ValueError("The current illustrated story and the prepared edition no longer match")
    image_hash = data.get("editorial", {}).get("photo_sha256")
    if not image_hash or hashlib.sha256(fetch(story.image, limit=8_000_000)).hexdigest() != image_hash:
        raise ValueError("The original article image changed after the video was rendered")


def upload_custom_thumbnails():
    return os.environ.get("YT_UPLOAD_THUMBNAILS", "").lower() in {"1", "true"}


def upload_native_captions():
    return os.environ.get("YT_UPLOAD_CAPTIONS", "").lower() in {"1", "true"}


def finish_uploads(api, folder, ids, videos, edition_data):
    from googleapiclient.http import MediaFileUpload

    for kind, video_id in ids.items():
        if videos[video_id]["status"]["privacyStatus"] == "public":
            continue
        if upload_custom_thumbnails():
            thumbnail = MediaFileUpload(str(folder / kind / "thumbnail.jpg"), mimetype="image/jpeg")
            applied = api.thumbnails().set(videoId=video_id, media_body=thumbnail).execute(num_retries=3)
            if not applied.get("items"):
                raise ValueError(f"YouTube did not acknowledge the {kind} thumbnail")
            print(f"YouTube confirmed the {kind} thumbnail: {video_id}")
        if upload_native_captions():
            verify_captions(api, video_id, folder / kind / "captions.srt", MediaFileUpload)
    verify_source(edition_data, datetime.now(TIMEZONE))
    for kind, video_id in ids.items():
        status = videos[video_id]["status"]
        if status["privacyStatus"] == "public":
            continue
        settings = {key: status[key] for key in ("license", "embeddable", "publicStatsViewable") if key in status}
        settings.update(privacyStatus="public", selfDeclaredMadeForKids=False)
        published = api.videos().update(part="status", body={"id": video_id, "status": settings}).execute(num_retries=3)
        if published.get("status", {}).get("privacyStatus") != "public":
            raise ValueError(f"YouTube did not make the {kind} public")


def publish(api, folder, channel_id, now, tickets):
    from googleapiclient.http import MediaFileUpload

    edition_data = load_manifest(folder)
    edition = edition_data["edition"]
    playlist = authorized_target(api, edition, channel_id)
    today, tags = daily_tags(edition, now)
    found = find_existing(api, playlist, channel_id, tags, today)
    source_tag = "gnf-source-" + edition_data["article_id"]
    required_tags = {kind: {tags[kind], source_tag, digest_tag(tickets[kind])} for kind in FORMATS}
    for kind, item in found.items():
        if not delivery_match(item, item["id"], channel_id, required_tags[kind]):
            raise ValueError("Resume today's uploads with their original verified GitHub assets")
    snippets = {}
    for kind in FORMATS:
        verify_media(folder / kind, kind)
        if file_digest(folder / kind / "video.mp4") != tickets[kind]["digest"]:
            raise ValueError(f"The {kind} changed after GitHub staging")
        snippets[kind] = video_snippet(edition_data, kind, tags[kind], source_tag, tickets[kind])
    verify_source(edition_data, now)
    ids = {}
    for kind in FORMATS:
        if kind in found:
            ids[kind] = found[kind]["id"]
            continue
        media = MediaFileUpload(str(folder / kind / "video.mp4"), mimetype="video/mp4",
                                chunksize=8 * 1024 * 1024, resumable=True)
        forget_playlist_pages()
        upload = api.videos().insert(part="snippet,status", media_body=media, body={
            "snippet": snippets[kind],
            "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False},
        })
        response = None
        while response is None:
            _, response = upload.next_chunk(num_retries=5)
        if not VIDEO_ID.fullmatch(response.get("id", "")):
            raise ValueError(f"YouTube did not acknowledge the {kind} upload")
        ids[kind] = response["id"]
    expected_copy = None
    if edition_data.get("metadata_version") == METADATA_VERSION:
        expected_copy = {kind: {field: snippet[field] for field in ("title", "description")}
                         for kind, snippet in snippets.items()}
    videos = wait_for_videos(api, ids, channel_id, required_tags, expected_copy=expected_copy)
    finish_uploads(api, folder, ids, videos, edition_data)
    return ids


def main():
    from .dispatch import stage_prepared
    from .staging import Staging

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    stage_prepared(args.folder, Staging(os.environ.get("GH_TOKEN", "")), datetime.now(TIMEZONE),
                   load_api(), os.environ.get("YT_CHANNEL_ID", ""))


if __name__ == "__main__":
    main()
