"""Publish approved Nuna Gaming "Did you know?" videos to @NunaGamingOfficial with this repo's Nuna Gaming sign-in.

Sello, 14-15 Dec 2026: one Short (15:00 SAST) and one video (19:00 SAST) a day about nunagaming.com/did-you-know/.
They are made and reviewed in ramatladi/videosyndication (nunadyk/): its media branch holds
nunadyk/<DATE>/manifest.json, and items with "status": "ready" (passed the accuracy review) carry the 4K file and
thumbnail as release assets. The channel's working sign-in lives here (environment youtube-brand-nunagaming), so
this repo publishes them.

Idempotent without any state: every upload carries the tag "nunadyk-<date>-<role>" and anything already on the
channel with that tag (or the same title) is never uploaded again. YouTube is only contacted when an approved item
is due, to spare the shared daily quota. Uploads are public, not made for kids, not labelled altered or synthetic.

    python -m scripts.nunadyk.publish [--dry-run] [--max 2]
"""

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from scripts.v3.shortlinks import shorten

CHANNEL = "UC5N2wus_TBsOb2tM848dcuQ"  # @NunaGamingOfficial (scripts/channels.json "nunagaming")
HANDLE = "@NunaGamingOfficial"
RAW = "https://raw.githubusercontent.com/ramatladi/videosyndication/media/nunadyk/{day}/manifest.json"
ASSET = re.compile(r"^https://github\.com/ramatladi/videosyndication/releases/download/nunadyk-[0-9-]+/[\w.-]+$")
SAST = dt.timezone(dt.timedelta(hours=2))


def fetch(url, timeout=60, tries=4, wait=10):
    """Read a public file. GitHub answered "503 Backend.max_conn reached" on 25 and 26 Dec 2026: a passing fault is tried again."""
    req = urllib.request.Request(url, headers={"User-Agent": "daily-brand-videos-nunadyk"})
    for attempt in range(1, tries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as answer:
                return answer.read()
        except OSError as error:   # HTTPError and URLError are OSErrors
            lasting = isinstance(error, urllib.error.HTTPError) and error.code < 500 and error.code != 429
            if lasting or attempt == tries:
                raise
            time.sleep(wait * attempt)


def manifest(day):
    try:
        return json.loads(fetch(RAW.format(day=day)))
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise


def tag_for(item):
    """Stable per day and role, whatever the revision (nd-2026-12-15-short-r2 -> nunadyk-2026-12-15-short)."""
    m = re.fullmatch(r"nd-(\d{4}-\d\d-\d\d)-([a-z0-9]+?)(?:-r\d+)?", item["slug"])
    if not m:
        raise ValueError(f"unexpected slug {item['slug']}")
    return f"nunadyk-{m.group(1)}-{m.group(2)}"


def due(now):
    """Ready, reviewed items for @NunaGamingOfficial whose slot has passed, for today and the two days before."""
    out = []
    for back in (2, 1, 0):
        day = (now - dt.timedelta(days=back)).date().isoformat()
        m = manifest(day)
        if not m:
            continue
        for it in m.get("items", []):
            if it.get("handle") != HANDLE or it.get("status") != "ready" or it.get("review") != "passed":
                continue
            slot = dt.datetime.strptime(it["slot_sast"], "%Y-%m-%d %H:%M").replace(tzinfo=SAST)
            if slot <= now:
                out.append((slot, it))
    out.sort(key=lambda x: x[0])
    # One item per day and role: the newest approved revision wins.
    best = {}
    for slot, it in out:
        best[tag_for(it)] = (slot, it)
    return sorted(best.values(), key=lambda x: x[0])


def download(url, sha, dest):
    if not ASSET.match(url):
        raise ValueError(f"refusing unexpected media URL {url}")
    data = fetch(url, timeout=600)
    if sha and hashlib.sha256(data).hexdigest() != sha:
        raise ValueError(f"checksum mismatch for {url}")
    dest.write_bytes(data)
    return dest


def norm(title):
    return re.sub(r"\W+", " ", title.lower()).strip()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--max", type=int, default=2)
    a = ap.parse_args()
    now = dt.datetime.now(SAST)
    work = due(now)
    if not work:
        print("NUNADYK nothing due")
        return
    print("NUNADYK due:", ", ".join(f"{tag_for(it)} ({it['slug']})" for _, it in work))
    if a.dry_run:
        return

    from googleapiclient.http import MediaFileUpload
    from scripts.edition_video.publish import load_api

    api = load_api()
    mine = api.channels().list(part="id,contentDetails", mine=True).execute(num_retries=3)["items"]
    if len(mine) != 1 or mine[0]["id"] != CHANNEL:
        raise SystemExit("The stored sign-in does not select Nuna Gaming")
    uploads = mine[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    page = api.playlistItems().list(part="contentDetails", playlistId=uploads, maxResults=50).execute(num_retries=3)
    ids = [x["contentDetails"]["videoId"] for x in page.get("items", [])]
    recent = api.videos().list(part="snippet", id=",".join(ids)).execute(num_retries=3).get("items", []) if ids else []
    have_tags = {t for v in recent for t in v["snippet"].get("tags", [])}
    have_titles = {norm(v["snippet"]["title"]) for v in recent}

    done = 0
    for _, it in work:
        tag = tag_for(it)
        if tag in have_tags or norm(it["title"]) in have_titles:
            print(f"NUNADYK already on the channel: {tag}")
            continue
        if done >= a.max:
            print(f"NUNADYK {tag} waits for the next run (max {a.max} per run)")
            continue
        with tempfile.TemporaryDirectory() as tmp:
            video = download(it["media_url"], it.get("sha256"), Path(tmp) / "video.mp4")
            tags = [t for t in (it.get("tags") or []) if isinstance(t, str)][:25] + [tag]
            body = {"snippet": {"title": it["title"][:100], "description": shorten(it["description"]), "tags": tags,
                                "categoryId": str(it.get("category_id") or "27"), "defaultLanguage": "en",
                                "defaultAudioLanguage": "en"},
                    "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False,
                               "containsSyntheticMedia": False}}
            req = api.videos().insert(part="snippet,status", body=body,
                                      media_body=MediaFileUpload(str(video), mimetype="video/mp4", resumable=True,
                                                                 chunksize=16 * 1024 * 1024))
            resp = None
            while resp is None:
                _, resp = req.next_chunk(num_retries=3)
            vid = resp["id"]
            print(f"NUNADYK_UPLOADED {tag} https://youtu.be/{vid} ({it['slug']})")
            if it.get("thumbnail_url"):
                try:
                    thumb = download(it["thumbnail_url"], it.get("thumbnail_sha256"), Path(tmp) / "thumb.jpg")
                    api.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(thumb), mimetype="image/jpeg")
                                         ).execute(num_retries=3)
                except Exception as error:  # the upload stands without a custom thumbnail
                    print(f"::warning::Thumbnail not applied to {vid}: {error}", file=sys.stderr)
        have_tags.add(tag); have_titles.add(norm(it["title"]))
        done += 1


if __name__ == "__main__":
    main()
