"""Deliver a verified Video and Short directly to their own brand channel."""

import hashlib
import json
import re
import tempfile
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from scripts.edition_video.dispatch import publication_links
from scripts.edition_video.presentation import PRESENTATION_LIMIT, verify_receipts
from scripts.edition_video.publish import (
    CHANNEL_ID, FORMATS, TIMEZONE, VIDEO_ID, delivery_match, delivery_rows, find_existing,
    processed, upload_custom_thumbnails, verify_media, video_snippet, wait_for_videos,
)
from scripts.edition_video.render import SIZES
from scripts.edition_video.staging import digest_tag, file_digest

from .editorial import verify_brand_editorial
from .presentation import build_presentation, presentation_name, read_presentation, restore_presentation


HANDLES = {
    "tenthcommerce": "@TenthCommerce",
    "contifield": "@Contifield",
    "frontier36": "@Frontier36Official",
    "mutualchapter": "@MutualChapter",
    "glaciermodels": "@GlacierModels",
    "nunagaming": "@NunaGamingOfficial",
}
CATEGORIES = {"tenthcommerce": "28", "contifield": "26", "frontier36": "26",
              "mutualchapter": "22", "glaciermodels": "22", "nunagaming": "20"}
DEMO_BRANDS = {"contifield", "frontier36", "nunagaming"}
HISTORY_BRANDS = {"tenthcommerce", "mutualchapter", "glaciermodels"}
HISTORY_DAILY_TAG = re.compile(r"brand-([a-z0-9]+)-(\d{8})-(?:video|short)\Z")
HISTORY_MEDIA_TAG = re.compile(r"gnf-sha256-[a-f0-9]{64}\Z")
LIVE_TAG = "brand-publish-v2"


def authorize_brand(api, brand, channel_id):
    handle = HANDLES[brand]
    if not CHANNEL_ID.fullmatch(channel_id):
        raise ValueError(f"The confirmed YouTube channel ID for {handle} is required")
    owner = api.channels().list(part="id,contentDetails", mine=True, maxResults=2).execute(num_retries=3)["items"]
    public = api.channels().list(part="id", forHandle=handle).execute(num_retries=3)["items"]
    if [item["id"] for item in owner] != [channel_id] or [item["id"] for item in public] != [channel_id]:
        raise ValueError(f"The OAuth session must belong to {handle}")
    return owner[0]["contentDetails"]["relatedPlaylists"]["uploads"]


def verify_capture(plan, captures, proof, day):
    brand = plan["brand"]
    source = plan["source"]
    url = urlsplit(source["url"])
    if brand not in HANDLES or url.scheme != "https" or url.netloc != f"{brand}.com" or url.path in {"", "/"}:
        raise ValueError("The source URL must identify its own brand's published offering")
    if set(captures) != set(FORMATS):
        raise ValueError("Both cuts need verified capture footage or a published journal image")
    for kind, (recording, intervals, hero) in captures.items():
        if not hero.is_file() or not hero.stat().st_size or len(intervals) != len(plan[kind]["beats"]):
            raise ValueError(f"The {kind} lacks a verified source image or evidence for a narration beat")
        if brand in DEMO_BRANDS:
            record = proof[kind]
            frames = record["capture"]["frames"]
            if (record["brand"] != brand or record["date"] != day or plan["date"] != day
                    or record["source"]["url"] != source["url"] or not record["qa"]["capture_verified"]
                    or recording is None or not recording.is_file() or not recording.stat().st_size
                    or recording.name != record["capture"]["recording"] or hero.name != record["source"]["image"]
                    or intervals != [frames[beat["evidence"]] for beat in plan[kind]["beats"]]):
                raise ValueError(f"The {kind} did not demonstrate actual use of the brand offering")
            observed = record["source"]["observed"]
            if not observed or (brand == "nunagaming" and not (observed["scored_moves"] > 0 and observed["peak_score"] > 0)):
                raise ValueError(f"The {kind} has no observed demo result or successful gameplay")
        elif brand == "tenthcommerce":
            record = proof[kind]
            if (not record["verified"] or record["source_url"] != source["url"] or record["facts"] != source["facts"]
                    or len({fact["label"] for fact in record["facts"]}) < 3 or recording is None
                    or not recording.is_file() or not recording.stat().st_size
                    or str(recording) != record["footage"] or str(hero) not in record["stills"]
                    or record["dimensions"] != list(SIZES[kind])
                    or intervals != [record["frames"][beat["action"]] for beat in plan[kind]["beats"]]):
                raise ValueError(f"The {kind} needs three verified specifications and a native storefront recording")
        elif (not proof["verified"] or proof["source_url"] != source["image"] or str(hero) != proof["image"]
              or proof["sha256"] != source["image_details"]["sha256"]
              or file_digest(hero) != "sha256:" + proof["sha256"]):
            raise ValueError(f"The {kind} did not use the journal's original published image")


def daily_identity(brand, now):
    start = now.astimezone(TIMEZONE).replace(hour=0, minute=0, second=0, microsecond=0)
    return start, {kind: f"brand-{brand}-{start:%Y%m%d}-{kind}" for kind in FORMATS}


def asset_name(brand, key, kind):
    return f"{brand}-verified-{key}-{kind}.mp4"


def existing_assets(staging, brand, day):
    release = staging.lookup_release(day)
    pattern = re.compile(rf"{re.escape(brand)}-verified-([a-f0-9]{{16}})-(video|short)\.mp4\Z")
    found = {}
    for asset in (release or {}).get("assets", []):
        match = pattern.fullmatch(asset["name"])
        if match and asset.get("state") == "uploaded":
            cuts = found.setdefault(match[1], {})
            if match[2] in cuts:
                raise ValueError("Multiple GitHub assets match an already staged daily brand cut")
            cuts[match[2]] = staging.receipt(asset, asset["name"], day)
    return found


def origin(item):
    markers = [tag for tag in item["snippet"]["tags"] if tag.startswith("brand-source-")]
    if len(markers) != 1 or not re.fullmatch(r"brand-source-[a-f0-9]{16}", markers[0]):
        raise ValueError("An existing video is missing its original brand source identity")
    return markers[0].removeprefix("brand-source-")


def history_source(item, brand, channel_id, canonicalize):
    snippet = item.get("snippet", {})
    status = item.get("status", {})
    tags = snippet.get("tags", [])
    if (snippet.get("channelId") != channel_id or status.get("privacyStatus") not in {"private", "public"}
            or status.get("uploadStatus") not in {"uploaded", "processed"}
            or not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags)):
        return None
    daily = [match for tag in tags if (match := HISTORY_DAILY_TAG.fullmatch(tag))]
    if (len(daily) != 1 or daily[0][1] != brand
            or sum(bool(HISTORY_MEDIA_TAG.fullmatch(tag)) for tag in tags) != 1):
        return None
    try:
        date.fromisoformat(daily[0][2])
        key = origin(item)
    except ValueError:
        return None
    description = snippet.get("description")
    if not isinstance(description, str):
        return None
    matches = set()
    for line in description.splitlines():
        url = line.strip()
        if not url.startswith("https://"):
            continue
        try:
            canonical = canonicalize(url)
        except ValueError:
            continue
        if canonical and hashlib.sha256(canonical.encode()).hexdigest()[:16] == key:
            matches.add(canonical)
    return next(iter(matches)) if len(matches) == 1 else None


def recent_brand_sources(api, brand, channel_id):
    """Return source URLs from at most 250 verified uploads on the exact brand channel."""
    if brand not in HISTORY_BRANDS:
        return set()
    if brand == "tenthcommerce":
        from .commerce import product_url as canonicalize
    else:
        from .journals import SITES

        canonicalize = SITES[brand].article_url
    playlist = authorize_brand(api, brand, channel_id)
    sources = set()
    token = None
    for _ in range(5):
        page = api.playlistItems().list(part="contentDetails", playlistId=playlist,
                                        maxResults=50, pageToken=token).execute(num_retries=3)
        ids = {video_id for row in page.get("items", [])[:50]
               if VIDEO_ID.fullmatch(video_id := row.get("contentDetails", {}).get("videoId", ""))}
        if ids:
            videos = api.videos().list(part="snippet,status", id=",".join(sorted(ids))).execute(num_retries=3)
            for item in videos.get("items", []):
                if item.get("id") in ids and (source := history_source(item, brand, channel_id, canonicalize)):
                    sources.add(source)
        token = page.get("nextPageToken")
        if not token:
            break
    return sources


def check_and_clear(staging, api, channel_id, brand, day, tags, ids, key, tickets, presentation=None):
    if set(ids) != set(FORMATS) or len(set(ids.values())) != len(FORMATS):
        raise ValueError("The daily brand delivery needs two distinct YouTube uploads")
    if presentation:
        verify_receipts(presentation, tickets, require_complete=False)
    rows = delivery_rows(api, ids)
    for kind, video_id in ids.items():
        video = rows.get(video_id, {})
        expected = {tags[kind], f"brand-source-{key}"}
        ticket = tickets.get(kind)
        if presentation:
            expected.add(digest_tag({"digest": presentation.cuts[kind].digest}))
            expected.add(LIVE_TAG)
        elif ticket:
            if ticket["name"] != asset_name(brand, key, kind) or ticket["day"] != day:
                raise ValueError("GitHub receipt does not match the verified daily brand cut")
            expected.add(digest_tag(ticket))
        if (not delivery_match(video, video_id, channel_id, expected) or not processed(video)
                or video["status"]["privacyStatus"] != "public"):
            raise ValueError(f"The {brand} {kind} is not verified public on its own channel")
    for kind, ticket in tickets.items():
        if not staging.remove_verified(ticket, rows[ids[kind]], channel_id):
            raise ValueError(f"Retained the {brand} {kind} until its exact YouTube upload is verified")
    return publication_links(ids)


def lookup_checkpoint(staging, receipt, day, brand, channel_id, folder):
    if (receipt["day"] != day or receipt["name"] != presentation_name(brand)
            or not 0 < receipt["size"] <= PRESENTATION_LIMIT):
        raise ValueError("The saved brand presentation receipt does not match this date")
    path = folder / "brand-presentation.json"
    staging.download_verified(receipt, path)
    return read_presentation(path.read_bytes(), day=day, brand=brand, channel_id=channel_id, digest=receipt["digest"])


def presentation_assets(staging, presentation):
    release = staging.lookup_release(presentation.day)
    rows = (release or {}).get("assets", [])
    tickets = {}
    for kind, cut in presentation.cuts.items():
        matches = [row for row in rows if row["name"] == cut.name and row["state"] == "uploaded"]
        if len(matches) > 1:
            raise ValueError(f"The saved brand {kind} has multiple GitHub assets")
        if matches:
            tickets[kind] = staging.receipt(matches[0], cut.name, presentation.day)
    return tickets


def public_pair(found):
    return set(found) == set(FORMATS) and all(item["status"]["privacyStatus"] == "public" for item in found.values())


def finalize_checkpoint(staging, api, checkpoint, presentation, tags, ids, tickets):
    links = check_and_clear(staging, api, presentation.channel_id, presentation.brand,
                            presentation.day, tags, ids, presentation.key, tickets, presentation)
    staging.remove_presentation(checkpoint)
    return links


def clean_previous_days(staging, api, playlist, brand, channel_id, now, folder):
    for offset in range(1, 8):
        start, tags = daily_identity(brand, now - timedelta(days=offset))
        day = start.date().isoformat()
        checkpoint = staging.find_presentation(day, presentation_name(brand))
        if not checkpoint:
            continue
        try:
            found = find_existing(api, playlist, channel_id, tags, start)
            if public_pair(found):
                presentation = lookup_checkpoint(staging, checkpoint, day, brand, channel_id, folder)
                tickets = presentation_assets(staging, presentation)
                finalize_checkpoint(staging, api, checkpoint, presentation, tags,
                                    {kind: item["id"] for kind, item in found.items()}, tickets)
        except ValueError as error:
            print(f"Prior {brand} assets remain staged: {error}")


def recover_brand(staging, api, brand, channel_id, now):
    start, tags = daily_identity(brand, now)
    day = start.date().isoformat()
    playlist = authorize_brand(api, brand, channel_id)
    found = find_existing(api, playlist, channel_id, tags, start)
    checkpoint = staging.find_presentation(day, presentation_name(brand))
    with tempfile.TemporaryDirectory(prefix="brand-recovery-") as temporary:
        folder = Path(temporary)
        clean_previous_days(staging, api, playlist, brand, channel_id, now, folder)
        if checkpoint:
            presentation = lookup_checkpoint(staging, checkpoint, day, brand, channel_id, folder)
            tickets = presentation_assets(staging, presentation)
            if public_pair(found):
                return finalize_checkpoint(staging, api, checkpoint, presentation, tags,
                                           {kind: item["id"] for kind, item in found.items()}, tickets)
            verify_receipts(presentation, tickets)
            restore_presentation(presentation, folder)
            for kind, ticket in tickets.items():
                staging.download_verified(ticket, folder / kind / "video.mp4")
            return send_presentation(staging, api, folder, presentation, checkpoint, tags, tickets, found)
    if found:
        keys = {origin(item) for item in found.values()}
        if len(keys) != 1 or not public_pair(found):
            raise ValueError("Existing brand uploads require the original saved presentation before a retry")
        key = next(iter(keys))
        live = any(LIVE_TAG in item["snippet"]["tags"] for item in found.values())
        legacy = {} if live else existing_assets(staging, brand, day).get(key, {})
        tickets = {kind: ticket for kind, ticket in legacy.items()
                   if digest_tag(ticket) in found[kind]["snippet"]["tags"]}
        return check_and_clear(staging, api, channel_id, brand, day, tags,
                               {kind: item["id"] for kind, item in found.items()}, key, tickets)
    return None


def presentation_label(plan, folder, kind):
    presentation = [plan["source"], plan[kind], file_digest(folder / "thumbnail.jpg"),
                    file_digest(folder / "captions.srt")]
    payload = json.dumps(presentation, ensure_ascii=False, sort_keys=True).encode()
    return "gnf-package-sha256:" + hashlib.sha256(payload).hexdigest()


def insert_private(api, folder, snippet, upload_file):
    upload = api.videos().insert(part="snippet,status", media_body=upload_file(
        str(folder / "video.mp4"), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True),
        body={"snippet": snippet, "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False}})
    result = None
    while result is None:
        _, result = upload.next_chunk(num_retries=5)
    if not VIDEO_ID.fullmatch(result.get("id", "")):
        raise ValueError("YouTube did not return a verified upload ID")
    return result["id"]


def deliver_brand(plan, folder, captures, proof, *, staging, now, api=None, channel_id=""):
    brand = plan["brand"]
    if api is not None and (links := recover_brand(staging, api, brand, channel_id, now)):
        return links
    start, tags = daily_identity(brand, now)
    day = start.date().isoformat()
    verify_capture(plan, captures, proof, day)
    verify_brand_editorial(plan)
    key = hashlib.sha256(plan["source"]["url"].encode()).hexdigest()[:16]
    metadata = {"article_url": plan["source"]["url"], "metadata": {kind: plan[kind] for kind in FORMATS}}
    stage_only = api is None
    previews = existing_assets(staging, brand, day) if stage_only else {}
    if previews and set(previews) != {key}:
        raise ValueError("Another source is already staged for this day's brand preview")
    labels = {}
    for kind in FORMATS:
        media = folder / kind
        verify_media(media, kind)
        labels[kind] = presentation_label(plan, media, kind)
        file = media / "video.mp4"
        prior = previews.get(key, {}).get(kind)
        if prior and prior["digest"] != file_digest(file):
            staging.restore(prior, file, labels[kind])
            verify_media(media, kind)
        video_snippet(metadata, kind, tags[kind], f"brand-source-{key}", {"digest": file_digest(file)})
    if stage_only:
        tickets = {kind: staging.stage(day, asset_name(brand, key, kind), folder / kind / "video.mp4", labels[kind])
                   for kind in FORMATS}
        return {kind: ticket["url"] for kind, ticket in tickets.items()}

    payload = build_presentation(plan, folder, day=day, brand=brand, channel_id=channel_id)
    presentation = read_presentation(payload, day=day, brand=brand, channel_id=channel_id)
    tickets = {kind: staging.stage(day, cut.name, folder / kind / "video.mp4", cut.label)
               for kind, cut in presentation.cuts.items()}
    verify_receipts(presentation, tickets)
    snapshot = folder / "brand-presentation.json"
    snapshot.write_bytes(payload)
    checkpoint = staging.stage_presentation(day, presentation_name(brand), snapshot)
    if checkpoint["digest"] != file_digest(snapshot):
        raise ValueError("GitHub did not confirm the saved brand presentation")
    playlist = authorize_brand(api, brand, channel_id)
    found = find_existing(api, playlist, channel_id, tags, start)
    return send_presentation(staging, api, folder, presentation, checkpoint, tags, tickets, found)


def send_presentation(staging, api, folder, presentation, checkpoint, tags, tickets, found):
    from googleapiclient.http import MediaFileUpload

    brand, key, channel_id, plan = presentation.brand, presentation.key, presentation.channel_id, presentation.plan
    try:
        verify_brand_editorial(plan)
    except ValueError as error:
        raise ValueError(f"Saved {brand} presentation retained for an editorial rerender before publication. {error}") from error
    metadata = {"article_url": plan["source"]["url"], "metadata": {kind: plan[kind] for kind in FORMATS}}
    verify_receipts(presentation, tickets)
    snippets = {}
    for kind, ticket in tickets.items():
        media = folder / kind
        verify_media(media, kind)
        cut = presentation.cuts[kind]
        if (file_digest(media / "video.mp4") != ticket["digest"]
                or (media / "thumbnail.jpg").read_bytes() != cut.thumbnail
                or (media / "captions.srt").read_bytes() != cut.captions):
            raise ValueError("The brand video or presentation changed after verification")
        snippets[kind] = video_snippet(metadata, kind, tags[kind], f"brand-source-{key}", ticket)
        snippets[kind]["categoryId"] = CATEGORIES[brand]
        keywords = snippets[kind]["tags"]
        keywords.insert(3, LIVE_TAG)
        while sum(len(tag.encode()) + 1 + (2 if " " in tag else 0) for tag in keywords) - 1 > 500:
            keywords.pop()
        old = found.get(kind)
        if old and (not delivery_match(old, old["id"], channel_id, set(keywords[:4]))
                    or any(old["snippet"].get(field) != snippets[kind][field] for field in ("title", "description"))):
            raise ValueError("An existing private upload needs its original verified GitHub video")
    ids = {kind: (found[kind]["id"] if kind in found else insert_private(api, folder / kind, snippets[kind], MediaFileUpload))
           for kind in FORMATS}
    if len(set(ids.values())) != len(FORMATS):
        raise ValueError("YouTube did not identify two separate daily brand uploads")
    expected = {kind: set(snippets[kind]["tags"][:4]) for kind in FORMATS}
    expected_copy = {kind: {field: snippet[field] for field in ("title", "description")}
                     for kind, snippet in snippets.items()}
    confirmed = wait_for_videos(api, ids, channel_id, expected, expected_copy=expected_copy)
    if upload_custom_thumbnails():
        for kind, video_id in ids.items():
            if confirmed[video_id]["status"]["privacyStatus"] != "public":
                thumbnail = MediaFileUpload(str(folder / kind / "thumbnail.jpg"), mimetype="image/jpeg")
                result = api.thumbnails().set(videoId=video_id, media_body=thumbnail).execute(num_retries=3)
                if not result.get("items"):
                    raise ValueError(f"YouTube did not acknowledge the original {brand} {kind} thumbnail")
    for video_id in ids.values():
        status = confirmed[video_id]["status"]
        if status["privacyStatus"] != "public":
            settings = {key: status[key] for key in ("license", "embeddable", "publicStatsViewable") if key in status}
            settings.update(privacyStatus="public", selfDeclaredMadeForKids=False)
            result = api.videos().update(part="status", body={"id": video_id, "status": settings}).execute(num_retries=3)
            if result.get("status", {}).get("privacyStatus") != "public":
                raise ValueError("YouTube did not confirm the brand upload's public status")
    return finalize_checkpoint(staging, api, checkpoint, presentation, tags, ids, tickets)
