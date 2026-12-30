"""Publish rendered v3 media (Short and/or video) to the verified channel.

Idempotent: an upload already carrying the item's unique tag is reused, never duplicated, and an item whose
title matches anything among the channel's latest 50 uploads (or the other item of this run) is not uploaded
at all (duplicate check, Sello 13 Dec 2026). Each new upload gets its rendered custom thumbnail.
Uploads are public, not made for kids, and not labelled as altered or synthetic media.
"""

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

from scripts.v3.shortlinks import shorten
from scripts.edition_video.publish import load_api
from scripts.v3.history import normal_title
from scripts.v3.quality import item_faults, same_story

CHANNELS = json.loads((Path(__file__).resolve().parent.parent / "channels.json").read_text())


def latest(api, uploads):
    page = api.playlistItems().list(part="contentDetails", playlistId=uploads, maxResults=50).execute(num_retries=3)
    ids = [item["contentDetails"]["videoId"] for item in page.get("items", [])]
    if not ids:
        return []
    return api.videos().list(part="snippet", id=",".join(ids)).execute(num_retries=3).get("items", [])


HINTS = {"eligible": "YouTube reports phone verification as available but not done",
         "disallowed": "YouTube reports a feature restriction on this channel"}


def feature_hint(channel):
    """What `longUploadsStatus` suggests about a refused thumbnail. Google documents it only for uploads over 15 minutes, so it is a
    hint beside YouTube's real answer and never decides whether a thumbnail is tried."""
    return HINTS.get(channel.get("status", {}).get("longUploadsStatus"), "no signal from longUploadsStatus")


def processed(api, video_id, tries=20, pause=15):
    """True once YouTube has finished with the file. A Short takes its thumbnail only after that (API note, 3 Nov 2026)."""
    for attempt in range(tries):
        items = api.videos().list(part="processingDetails", id=video_id).execute(num_retries=3).get("items", [])
        state = items[0].get("processingDetails", {}).get("processingStatus") if items else None
        if state == "succeeded":
            return True
        if state in ("failed", "terminated"):
            return False
        if attempt + 1 < tries:
            time.sleep(pause)
    return False


def set_thumbnail(api, video_id, path):
    """Best effort: the upload stands whatever happens here. Returns "set", "refused" or "failed"."""
    from googleapiclient.http import MediaFileUpload

    if not path.exists():
        return "failed"
    try:
        answer = api.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(str(path), mimetype="image/jpeg")
                                      ).execute(num_retries=3)
    except Exception as error:
        print(f"::warning::Thumbnail not applied to {video_id}: {error}", file=sys.stderr)
        return "refused" if "permissions to upload and set custom" in str(error) else "failed"
    ok = bool(answer.get("items"))
    print(("V3_THUMBNAIL set " if ok else "::warning::YouTube did not acknowledge the thumbnail for ") + video_id)
    return "set" if ok else "failed"


def thumbnails(api, channel_key, waiting, hint=""):
    """Set the thumbnails of this run's new uploads and print one line a monitor can read. `waiting`: [(kind, video id, file)].
    Every channel gets a real try. Once YouTube refuses the right itself, the rest of the run is skipped: a refusal costs 50 units."""
    if not waiting:
        return {}
    states, refused = {}, False
    for kind, video_id, path in sorted(waiting, key=lambda item: item[0] == "short"):   # the video needs no wait
        if refused:
            states[kind] = "skipped after refusal"
            continue
        try:
            ready = kind != "short" or processed(api, video_id)
        except Exception as error:
            print(f"::warning::Could not read the processing state of {video_id}: {error}", file=sys.stderr)
            ready = False
        states[kind] = set_thumbnail(api, video_id, path) if ready else "not processed in time"
        refused = states[kind] == "refused"
    record = {"channel": channel_key, "states": states}
    if refused:
        record["hint"] = hint
        print(f"::notice title={channel_key} thumbnails::YouTube refused custom thumbnails (403); {hint}")
    print("V3_THUMBNAILS " + json.dumps(record))
    return states


def upload_tags(tags):
    """The tags as YouTube keeps them. Every upload of 26-29 Dec 2026 with a comma inside a tag ("How to play Word Chain: rules,
    controls and tips") came back without its marker tag, and none without a comma did. A second run of the slot could then not see
    the first one's upload: Glacier Models got two pairs on 29 Dec. Commas go, repeats go, and the marker stays last."""
    kept = {}
    for tag in tags:
        tag = " ".join(tag.replace(",", " ").split())
        if tag:
            kept.setdefault(tag.casefold(), tag)
    return list(kept.values())


def record_new(folder, key, channel, kind, meta, response):
    """Only the local files created by this run's new public inserts can reach other sites."""
    if os.getenv("SYNDICATION_HANDOFF") != "true" or meta.get("replaces"):
        return
    try:
        expected = CHANNELS["editions"].get(key) or CHANNELS["brands"][key]
        status, snippet = response["status"], response["snippet"]
        if (channel != expected or snippet.get("channelId") != expected or
                meta["tags"][-1] not in snippet.get("tags", []) or status.get("privacyStatus") != "public" or
                status.get("uploadStatus") not in ("uploaded", "processed") or meta["file"] != kind + ".mp4"):
            raise ValueError("No matching public insertion")
        path = folder / "syndication.json"
        data = json.loads(path.read_text()) if path.exists() else {
            "key": key, "channel": channel, "run": os.environ["GITHUB_RUN_ID"],
            "attempt": os.environ["GITHUB_RUN_ATTEMPT"], "new": {}}
        with (folder / meta["file"]).open("rb") as source:
            digest = hashlib.file_digest(source, "sha256").hexdigest()
        data["new"][kind] = {"video": response["id"], "slot": meta["tags"][-1], "sha256": digest}
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data))
        tmp.replace(path)
    except Exception:
        print(f"::warning::Could not confirm a new public {kind} for syndication. YouTube is unchanged.")


def narration(description):
    """The script printed in a description (scripts.v3.news and script_text.with_script)."""
    for start, end in ((": full script\n", "\n\nRead more "), ("\nFull script\n", "\n\nPhoto:")):
        if start in description:
            text = description.partition(start)[2].partition(end)[0]
            return [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("http")]
    return []


def held_faults(meta):
    """The editorial check again, on exactly what would go up. A replacement the owner asked for is checked too."""
    lines = narration(meta["description"])
    return item_faults(meta, [line.split(". ", 1)[-1] if line[:1].isdigit() else line for line in lines])


def shortfall(result, links, duplicates, held=None):
    """(level, message) when this run published less than it rendered or nothing at all, else None. An empty run used to
    end green ("V3_PUBLISHED {}"), so channels stayed empty for a week without anyone seeing it (22 Dec 2026)."""
    held = held or {}
    rendered = [kind for kind in ("short", "video") if kind in result]
    if not rendered:
        return "warning", "Nothing uploaded: " + str(result.get("skipped") or "nothing was rendered")
    missing = [kind for kind in rendered if kind not in links]
    if not missing:
        return None
    return ("warning" if links or all(kind in held for kind in missing) else "error"), "Not uploaded: " + "; ".join(
        f"{kind} ({'held: ' + held[kind] if kind in held else duplicates.get(kind, 'no video id')})" for kind in missing)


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
    mine = api.channels().list(part="id,contentDetails,status", mine=True).execute(num_retries=3)["items"]
    if len(mine) != 1 or mine[0]["id"] != channel:
        raise SystemExit("The stored sign-in does not select this channel")
    uploads = mine[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    recent = latest(api, uploads)
    titles = {normal_title(video["snippet"]["title"]): video["id"] for video in recent}
    links, duplicates, held, waiting = {}, {}, {}, []
    for kind in ("short", "video"):
        if kind not in result:
            continue
        meta = result[kind]
        meta["tags"] = upload_tags(meta["tags"])
        found = next((v for v in recent if meta["tags"][-1] in v["snippet"].get("tags", [])), None)
        if found:
            video_id = found["id"]
        else:
            key = normal_title(meta["title"])
            if key in titles and titles[key] != meta.get("replaces"):
                print(f"V3_DUPLICATE_SKIPPED {kind}: '{meta['title']}' is already on the channel as {titles[key]}")
                duplicates[kind] = f"'{meta['title']}' repeats {titles[key]}"
                continue
            if faults := held_faults(meta):
                held[kind] = "; ".join(faults)
                print("V3_HOLD " + json.dumps({"kind": kind, "title": meta["title"], "reasons": faults}, ensure_ascii=False))
                continue
            retold = next((video_id for title, video_id in titles.items() if same_story(title, key) and video_id != meta.get("replaces")),
                          None) if args.channel_key in CHANNELS["editions"] else None
            if retold:   # one event under another headline; brands may compare the same product twice
                print(f"V3_DUPLICATE_SKIPPED {kind}: '{meta['title']}' tells the story of {retold} again")
                duplicates[kind] = f"'{meta['title']}' retells {retold}"
                continue
            body = {"snippet": {"title": meta["title"], "description": shorten(meta["description"]), "tags": meta["tags"],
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
            record_new(args.folder, args.channel_key, channel, kind, meta, response)
            titles[key] = video_id
            if meta.get("thumbnail"):
                waiting.append((kind, video_id, args.folder / meta["thumbnail"]))
        if meta.get("replaces") and video_id != meta["replaces"]:
            # The replacement is live: the earlier upload of the same story goes private (reversible).
            api.videos().update(part="status", body={"id": meta["replaces"], "status": {
                "privacyStatus": "private", "selfDeclaredMadeForKids": False}}).execute(num_retries=3)
            print(f"V3_REPLACED {meta['replaces']} -> {video_id}")
        links[kind] = (f"https://www.youtube.com/shorts/{video_id}" if kind == "short"
                       else f"https://www.youtube.com/watch?v={video_id}")
        time.sleep(2)
    print("V3_PUBLISHED " + json.dumps(links))
    thumbnails(api, args.channel_key, waiting, feature_hint(mine[0]))
    if short := shortfall(result, links, duplicates, held):
        level, message = short
        print(f"::{level} title={args.channel_key} upload missing::{message}")
        if level == "error":   # the topic picker offered only repeats: a fault to fix, not a quiet day
            raise SystemExit(1)


if __name__ == "__main__":
    main()
