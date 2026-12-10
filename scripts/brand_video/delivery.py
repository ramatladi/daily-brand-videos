"""Deliver a verified Video and Short directly to their own brand channel."""

import hashlib
import json
import re
from urllib.parse import urlsplit

from scripts.edition_video.dispatch import publication_links
from scripts.edition_video.publish import (
    CHANNEL_ID, FORMATS, TIMEZONE, VIDEO_ID, delivery_match, delivery_rows, find_existing,
    processed, verify_media, video_snippet, wait_for_videos,
)
from scripts.edition_video.staging import digest_tag, file_digest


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
            if (not proof["verified"] or proof["source_url"] != source["url"] or proof["facts"] != source["facts"]
                    or len({fact["label"] for fact in proof["facts"]}) < 3 or recording is None
                    or not recording.is_file() or not recording.stat().st_size
                    or str(recording) != proof["footage"] or str(hero) not in proof["stills"]):
                raise ValueError(f"The {kind} did not verify three actual specifications and the storefront capture")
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


def check_and_clear(staging, api, channel_id, brand, day, tags, ids, key, tickets):
    rows = delivery_rows(api, ids)
    for kind, video_id in ids.items():
        video = rows.get(video_id, {})
        expected = {tags[kind], f"brand-source-{key}"}
        ticket = tickets.get(kind)
        if ticket:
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


def brand_state(staging, api, brand, channel_id, now):
    start, tags = daily_identity(brand, now)
    day = start.date().isoformat()
    staged = existing_assets(staging, brand, day)
    found = {}
    if api is not None:
        playlist = authorize_brand(api, brand, channel_id)
        found = find_existing(api, playlist, channel_id, tags, start)
    keys = set(staged) | {origin(item) for item in found.values()}
    if len(keys) > 1:
        raise ValueError("The daily brand cuts do not share one source")
    return day, tags, next(iter(keys), None), found, staged


def recovered_links(staging, api, brand, channel_id, state):
    day, tags, key, found, staged = state
    if len(found) == len(FORMATS) and all(item["status"]["privacyStatus"] == "public" for item in found.values()):
        ids = {kind: item["id"] for kind, item in found.items()}
        return check_and_clear(staging, api, channel_id, brand, day, tags, ids, key, staged.get(key, {}))
    return None


def recover_brand(staging, api, brand, channel_id, now):
    state = brand_state(staging, api, brand, channel_id, now)
    return recovered_links(staging, api, brand, channel_id, state)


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
    state = brand_state(staging, api, brand, channel_id, now)
    if links := recovered_links(staging, api, brand, channel_id, state):
        return links
    day, tags, prior_key, found, staged = state
    verify_capture(plan, captures, proof, day)
    key = hashlib.sha256(plan["source"]["url"].encode()).hexdigest()[:16]
    if prior_key is not None and key != prior_key:
        raise ValueError("Resume the original source already used for today's brand pair")
    cuts = {"article_url": plan["source"]["url"], "metadata": {kind: plan[kind] for kind in FORMATS}}
    labels, snippets = {}, {}
    for kind in FORMATS:
        media = folder / kind
        verify_media(media, kind)
        labels[kind] = presentation_label(plan, media, kind)
        file = media / "video.mp4"
        prior = staged.get(key, {}).get(kind)
        if prior and prior["digest"] != file_digest(file):
            staging.restore(prior, file, labels[kind])
            verify_media(media, kind)
        receipt = {"digest": file_digest(file)}
        snippets[kind] = video_snippet(cuts, kind, tags[kind], f"brand-source-{key}", receipt)
        snippets[kind]["categoryId"] = CATEGORIES[brand]
        old = found.get(kind)
        if old and not delivery_match(old, old["id"], channel_id, set(snippets[kind]["tags"][:3])):
            raise ValueError("An existing private upload needs its original verified GitHub video")
    tickets = {kind: staging.stage(day, asset_name(brand, key, kind), folder / kind / "video.mp4", labels[kind])
               for kind in FORMATS}
    if api is None:
        return {kind: ticket["url"] for kind, ticket in tickets.items()}
    from googleapiclient.http import MediaFileUpload

    for kind, ticket in tickets.items():
        if digest_tag(ticket) != snippets[kind]["tags"][2]:
            raise ValueError("The brand video changed after verification")
    ids = {kind: (found[kind]["id"] if kind in found else insert_private(api, folder / kind, snippets[kind], MediaFileUpload))
           for kind in FORMATS}
    expected = {kind: set(snippets[kind]["tags"][:3]) for kind in FORMATS}
    confirmed = wait_for_videos(api, ids, channel_id, expected)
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
    return check_and_clear(staging, api, channel_id, brand, day, tags, ids, key, tickets)
