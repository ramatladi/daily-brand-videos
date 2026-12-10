"""Update the metadata and playlists for public launch uploads."""

import argparse
import json
import re
from pathlib import Path

from googleapiclient.errors import HttpError

from scripts.edition_video.publish import load_api
from scripts.edition_video.source import EDITION_NAMES, edition_url

CHANNELS = json.loads((Path(__file__).resolve().parent.parent / "channels.json").read_text())
BRANDS = {
    "contifield": ("Contifield", "https://contifield.com",
                   "Try Contifield's free calculators, country guides and interactive tools at https://contifield.com"),
    "glaciermodels": ("Glacier Models", "https://glaciermodels.com",
                      "Start your modeling journey with Glacier Models: https://glaciermodels.com"),
    "mutualchapter": ("MutualChapter", "https://mutualchapter.com",
                      "Meet driven professionals who share your ambition on MutualChapter: https://mutualchapter.com"),
    "nunagaming": ("Nuna Gaming", "https://nunagaming.com",
                   "Play free browser games instantly, no download needed, at https://nunagaming.com"),
    "frontier36": ("Frontier36", "https://frontier36.com",
                   "Create with Frontier36's creative tools at https://frontier36.com"),
    "tenthcommerce": ("TenthCommerce", "https://tenthcommerce.com",
                      "Shop laptops, monitors, printers and IT gear at https://tenthcommerce.com"),
}
FORMAT_TAG = re.compile(r"\d{8}-(video|short)\Z")


def channel_profile(kind, key):
    if kind == "edition":
        name = "Global Newsflix" + ("" if key == "WW" else f" {EDITION_NAMES[key]}")
        site = edition_url(key)
        cta = f"Read today's top stories on the {name} edition: {site}"
        return CHANNELS["editions"][key], name, site, cta, f"Latest from {name}"
    name, site, cta = BRANDS[key]
    return CHANNELS["brands"][key], name, site, cta, f"{name}: Latest Videos"


def upload_kind(video, target, key):
    prefix = f"gnf-edition-{key.lower()}-" if target == "edition" else f"brand-{key}-"
    formats = {
        match.group(1)
        for tag in video["snippet"].get("tags", [])
        if tag.startswith(prefix) and (match := FORMAT_TAG.fullmatch(tag[len(prefix):]))
    }
    return next(iter(formats)) if len(formats) == 1 else None


def iso_seconds(value):
    match = re.fullmatch(r"P(?:\d+D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", value)
    hours, minutes, seconds = (int(part or 0) for part in match.groups()) if match else (0, 0, 0)
    return hours * 3600 + minutes * 60 + seconds


def pages(resource, **params):
    while True:
        page = resource.list(**params).execute(num_retries=3)
        yield page.get("items", [])
        token = page.get("nextPageToken")
        if not token:
            return
        params["pageToken"] = token


def public_uploads(api, uploads, channel_id):
    for batch in pages(api.playlistItems(), part="contentDetails", playlistId=uploads, maxResults=50):
        ids = [item["contentDetails"]["videoId"] for item in batch]
        if not ids:
            continue
        response = api.videos().list(part="snippet,status,contentDetails", id=",".join(ids)).execute(num_retries=3)
        for video in response.get("items", []):
            if video["snippet"]["channelId"] == channel_id and video["status"]["privacyStatus"] == "public":
                yield video


def metadata_update(snippet, name, site, cta):
    writable = ("title", "categoryId", "tags", "defaultLanguage", "defaultAudioLanguage")
    updated = {field: snippet[field] for field in writable if field in snippet}
    description = snippet.get("description", "")
    updated["description"] = description
    additions = []
    if site.split("?")[0].rstrip("/") not in description:
        additions.append(cta)
    if not re.search(r"\bsubscribe\b", description, re.IGNORECASE):
        additions.append(f"Subscribe to {name} for new videos and Shorts.")
    changes = []
    if additions:
        revised = "\n\n".join(part for part in [description.rstrip(), *additions] if part)
        if len(revised.encode("utf-8")) <= 5000:
            updated["description"] = revised
            changes.append("added call to action")
    for field in ("defaultLanguage", "defaultAudioLanguage"):
        if not updated.get(field):
            updated[field] = "en"
            changes.append(f"set {field}")
    return updated, changes


def polish_playlist(api, report, name, cta):
    title = report["playlist"]
    apply = report["applied"]
    playlist = next((item for page in pages(api.playlists(), part="snippet", mine=True, maxResults=50)
                     for item in page if item["snippet"]["title"] == title), None)
    listed = set()
    if playlist is None:
        report["playlist_needed"] = True
        if apply:
            playlist = api.playlists().insert(part="snippet,status", body={
                "snippet": {"title": title, "defaultLanguage": "en",
                            "description": f"{cta}\n\nVideos and Shorts from {name}."},
                "status": {"privacyStatus": "public"},
            }).execute(num_retries=3)
            report["playlist_created"] = playlist["id"]
    else:
        listed = {item["contentDetails"]["videoId"]
                  for page in pages(api.playlistItems(), part="contentDetails", playlistId=playlist["id"], maxResults=50)
                  for item in page}

    for change in report["changes"].values():
        video_id = change["id"]
        if video_id in listed:
            continue
        if apply:
            api.playlistItems().insert(part="snippet", body={"snippet": {
                "playlistId": playlist["id"],
                "resourceId": {"kind": "youtube#video", "videoId": video_id},
            }}).execute(num_retries=3)
        change["done" if apply else "planned"].append("added to playlist")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("edition", "brand"))
    parser.add_argument("key")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    channel_id, name, site, cta, playlist_title = channel_profile(args.kind, args.key)
    api = load_api()
    mine = api.channels().list(part="id,contentDetails", mine=True).execute(num_retries=3).get("items", [])
    if len(mine) != 1 or mine[0]["id"] != channel_id:
        raise SystemExit(f"OAuth authorization does not select {name} ({channel_id})")
    uploads = mine[0]["contentDetails"]["relatedPlaylists"]["uploads"]

    launch = {}
    unclassified = []
    for video in sorted(public_uploads(api, uploads, channel_id), key=lambda item: item["snippet"]["publishedAt"]):
        kind = upload_kind(video, args.kind, args.key)
        if kind:
            launch.setdefault(kind, video)
        else:
            unclassified.append(video["id"])
    report = {"channel": name, "playlist": playlist_title, "changes": {}, "applied": args.apply,
              "missing": sorted({"video", "short"} - set(launch)), "unclassified_public_ids": unclassified}
    if not launch:
        print("POLISH_REPORT " + json.dumps(report, ensure_ascii=False))
        return

    for kind, video in launch.items():
        video_id = video["id"]
        snippet, changes = metadata_update(video["snippet"], name, site, cta)
        if args.apply and changes:
            result = api.videos().update(part="snippet", body={"id": video_id, "snippet": snippet}).execute(num_retries=3)
            if result.get("id") != video_id:
                raise ValueError(f"YouTube did not confirm the metadata change for {video_id}")
        url = f"https://www.youtube.com/shorts/{video_id}" if kind == "short" else f"https://www.youtube.com/watch?v={video_id}"
        report["changes"][kind] = {"id": video_id, "title": snippet["title"], "url": url,
                                   "seconds": iso_seconds(video["contentDetails"]["duration"]),
                                   "done": changes if args.apply else [], "planned": [] if args.apply else changes}

    try:
        polish_playlist(api, report, name, cta)
    except HttpError as error:
        if error.resp.status != 404:
            raise
        report["playlist_pending"] = "YouTube could not find the playlist during verification or insertion."
    finally:
        print("POLISH_REPORT " + json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
