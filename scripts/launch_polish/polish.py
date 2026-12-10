"""Improve a channel's existing launch uploads in place, keeping every video ID.

Adds the launch video and Short to a channel playlist, sets English as the video and
audio language, keeps the synthetic-media label off, and appends a channel call to
action when the description has none. Tags are preserved because the publishing
pipeline uses them to find each day's uploads.
"""

import argparse
import json
import os
import re
from pathlib import Path

from scripts.edition_video.publish import load_api
from scripts.edition_video.source import EDITION_NAMES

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
FORMAT_TAG = re.compile(r"-(video|short)\Z")


def channel_profile(kind, key):
    if kind == "edition":
        name = "Global Newsflix" + ("" if key == "WW" else f" {EDITION_NAMES[key]}")
        site = "https://globalnewsflix.com" + ("/?global=1" if key == "WW" else f"/{key.lower()}/")
        cta = f"Read today's top stories on the {name} edition: {site}"
        return CHANNELS["editions"][key], name, site, cta, f"Latest from {name}"
    name, site, cta = BRANDS[key]
    return CHANNELS["brands"][key], name, site, cta, f"{name}: Latest Videos"


def kind_of(video):
    for tag in video["snippet"].get("tags", []):
        if match := FORMAT_TAG.search(tag):
            return match.group(1)
    seconds = iso_seconds(video["contentDetails"]["duration"])
    return "short" if seconds <= 180 else "video"


def iso_seconds(value):
    match = re.fullmatch(r"P(?:\d+D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", value)
    hours, minutes, seconds = (int(part or 0) for part in match.groups()) if match else (0, 0, 0)
    return hours * 3600 + minutes * 60 + seconds


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("edition", "brand"))
    parser.add_argument("key")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    channel_id, name, site, cta, playlist_title = channel_profile(args.kind, args.key)
    api = load_api()
    mine = api.channels().list(part="id,contentDetails", mine=True).execute()["items"]
    if len(mine) != 1 or mine[0]["id"] != channel_id:
        raise SystemExit(f"OAuth authorization does not select {name} ({channel_id})")
    uploads = mine[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    items = api.playlistItems().list(part="contentDetails", playlistId=uploads, maxResults=50).execute()["items"]
    ids = [item["contentDetails"]["videoId"] for item in items]
    if not ids:
        print(json.dumps({"channel": name, "videos": [], "note": "no uploads yet"}))
        return
    videos = api.videos().list(part="snippet,status,contentDetails", id=",".join(ids)).execute()["items"]
    public = [video for video in videos if video["status"]["privacyStatus"] == "public"]
    # Launch uploads: the earliest public video and the earliest public Short.
    launch = {}
    for video in sorted(public, key=lambda item: item["snippet"]["publishedAt"]):
        launch.setdefault(kind_of(video), video)

    playlists = api.playlists().list(part="snippet", mine=True, maxResults=50).execute().get("items", [])
    playlist = next((item for item in playlists if item["snippet"]["title"] == playlist_title), None)
    report = {"channel": name, "playlist": playlist_title, "changes": {}}
    if playlist is None and args.apply:
        playlist = api.playlists().insert(part="snippet,status", body={
            "snippet": {"title": playlist_title, "defaultLanguage": "en",
                        "description": f"{cta}\n\nNew videos and Shorts from {name}, newest first."},
            "status": {"privacyStatus": "public"}}).execute()
        report["playlist_created"] = playlist["id"]
    listed = set()
    if playlist is not None:
        page = api.playlistItems().list(part="contentDetails", playlistId=playlist["id"], maxResults=50).execute()
        listed = {item["contentDetails"]["videoId"] for item in page.get("items", [])}

    for kind, video in launch.items():
        changes = []
        snippet, status = video["snippet"], video["status"]
        description = snippet.get("description", "")
        new_snippet = {key: snippet[key] for key in ("title", "categoryId", "tags") if key in snippet}
        new_snippet["description"] = description
        if site.split("?")[0].rstrip("/") not in description or "subscribe" not in description.lower():
            addition = ""
            if site.split("?")[0].rstrip("/") not in description:
                addition += f"\n\n{cta}"
            if "subscribe" not in description.lower():
                addition += f"\n\nSubscribe to {name} for a new video and Short every day."
            if len(description) + len(addition) <= 4900:
                new_snippet["description"] = description.rstrip() + addition
                changes.append("added call to action")
        for field in ("defaultLanguage", "defaultAudioLanguage"):
            if snippet.get(field) != "en" and not (field == "defaultLanguage" and snippet.get(field, "").startswith("en")):
                changes.append(f"set {field}")
            new_snippet[field] = snippet.get(field) if str(snippet.get(field, "")).startswith("en") else "en"
        new_status = {key: status[key] for key in ("privacyStatus", "license", "embeddable",
                                                   "publicStatsViewable") if key in status}
        new_status["selfDeclaredMadeForKids"] = False
        if status.get("containsSyntheticMedia") is not False:
            new_status["containsSyntheticMedia"] = False
            changes.append("synthetic-media label off")
        if args.apply and changes:
            api.videos().update(part="snippet,status", body={
                "id": video["id"], "snippet": new_snippet, "status": new_status}).execute(num_retries=3)
        if playlist is not None and video["id"] not in listed:
            changes.append("added to playlist")
            if args.apply:
                api.playlistItems().insert(part="snippet", body={"snippet": {
                    "playlistId": playlist["id"],
                    "resourceId": {"kind": "youtube#video", "videoId": video["id"]}}}).execute(num_retries=3)
        report["changes"][kind] = {"id": video["id"], "title": snippet["title"],
                                   "url": (f"https://www.youtube.com/shorts/{video['id']}" if kind == "short"
                                           else f"https://www.youtube.com/watch?v={video['id']}"),
                                   "seconds": iso_seconds(video["contentDetails"]["duration"]),
                                   "done": changes}
    report["missing"] = sorted({"video", "short"} - set(launch))
    print("POLISH_REPORT " + json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
