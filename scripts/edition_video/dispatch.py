"""Stage an edition pair, or stage and publish it with edition-specific authorization."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from .publish import (FORMATS, TIMEZONE, VIDEO_ID, authorized_target, daily_tags, delivery_match,
                      delivery_rows, find_existing, finish_uploads, load_api, load_manifest, processed,
                      publish, upload_native_captions, upload_source, verify_media, verify_source,
                      video_snippet, wait_for_videos)
from .source import EDITION_NAMES
from .staging import Staging, digest_tag, edition_asset_name, file_digest


def publication_links(ids):
    return {kind: (f"https://www.youtube.com/shorts/{video_id}" if kind == "short"
                   else f"https://www.youtube.com/watch?v={video_id}") for kind, video_id in ids.items()}


def clear_confirmed(staging, videos, ids, tickets, channel, tags, story_id):
    pending = []
    source_tag = f"gnf-source-{story_id}"
    for kind, ticket in tickets.items():
        video_id = ids[kind]
        video = videos.get(video_id, {})
        if staging.remove_processed_upload(ticket, video, channel, video_id, tags[kind], source_tag):
            print(f"Removed staging MP4 for verified YouTube {kind}: {video_id}")
        else:
            pending.append(kind)
    if pending:
        raise ValueError("GitHub MP4s remain staged until their exact uploads are confirmed: " + ", ".join(pending))


def recover_published(staging, api, channel, edition, now, staged, *, legacy=None):
    day, tags = daily_tags(edition, now)
    playlist = authorized_target(api, edition, channel)
    found = find_existing(api, playlist, channel, tags, day)
    sources = set(staged) | {upload_source(item) for item in found.values()}
    if len(sources) > 1:
        raise ValueError("Today's staged and uploaded media identify different edition stories")
    story_id = next(iter(sources), None)
    if len(found) != len(FORMATS) or not all(item["status"]["privacyStatus"] == "public" for item in found.values()):
        return story_id, False
    ids = {kind: item["id"] for kind, item in found.items()}
    videos = delivery_rows(api, ids)
    for kind, video_id in ids.items():
        item = videos.get(video_id, {})
        expected = {tags[kind], f"gnf-source-{story_id}"}
        if not delivery_match(item, video_id, channel, expected) or not processed(item) or item["status"]["privacyStatus"] != "public":
            raise ValueError("The existing publication is not yet confirmed")
    print(json.dumps(publication_links(ids), indent=2))
    tickets = dict(staged.get(story_id, {}))
    # A legacy receipt is only eligible when a matching public upload already exists.
    for kind, ticket in (legacy or {}).get(story_id, {}).items():
        video_tags = videos[ids[kind]]["snippet"]["tags"]
        if kind not in tickets and digest_tag(ticket) in video_tags:
            tickets[kind] = ticket
    clear_confirmed(staging, videos, ids, tickets, channel, tags, story_id)
    return story_id, True


def recover_recent_releases(staging, api, channel, edition, now):
    """Retry verified cleanup when yesterday's publication outlived its job."""
    for offset in range(1, 8):
        prior = now - timedelta(days=offset)
        date = prior.date().isoformat()
        staged = staging.find_tickets(date, edition, publishing=True)
        legacy = staging.find_tickets(date, edition)
        if staged or legacy:
            print(f"Checking pending GitHub assets for {edition} on {prior:%Y-%m-%d}")
            try:
                recover_published(staging, api, channel, edition, prior, staged, legacy=legacy)
            except ValueError as failure:
                print(f"Prior assets remain staged: {failure}")


def package_label(manifest, directory, kind):
    # Pin the metadata and both presentation files, independently of an encoder's MP4 output.
    presentation = [manifest["article_url"], manifest["image_url"], manifest["image_credit"],
                    manifest["metadata"][kind], file_digest(directory / kind / "thumbnail.jpg"),
                    file_digest(directory / kind / "captions.srt")]
    payload = json.dumps(presentation, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return "gnf-package-sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def confirm_delivery(staging, api, ids, tickets, channel, tags, story_id):
    videos = delivery_rows(api, ids)
    for kind, video_id in ids.items():
        item = videos.get(video_id, {})
        expected = {tags[kind], f"gnf-source-{story_id}", digest_tag(tickets[kind])}
        if not delivery_match(item, video_id, channel, expected) or not processed(item) or item["status"]["privacyStatus"] != "public":
            raise ValueError("YouTube has not confirmed both public uploads; the GitHub assets remain staged")
    print(json.dumps(publication_links(ids), indent=2))
    clear_confirmed(staging, videos, ids, tickets, channel, tags, story_id)


def confirmed_existing_pair(api, channel, edition, now, staged, ids):
    day, tags = daily_tags(edition, now)
    playlist = authorized_target(api, edition, channel)
    found = find_existing(api, playlist, channel, tags, day)
    if {kind: item["id"] for kind, item in found.items()} != ids:
        raise ValueError("The chosen IDs do not match today's uploads on the authorized channel")
    sources = {upload_source(item) for item in found.values()}
    if len(sources) != 1 or sources != set(staged):
        raise ValueError("The existing uploads and staging receipts must identify the same original story")
    story_id = next(iter(sources))
    tickets = staged[story_id]
    if set(tickets) != set(FORMATS):
        raise ValueError("Both original GitHub files are required to finish the existing pair")
    expected = {kind: {tag, f"gnf-source-{story_id}", digest_tag(tickets[kind])}
                for kind, tag in tags.items()}
    videos = wait_for_videos(api, ids, channel, expected)
    return story_id, tickets, tags, {kind: videos[video_id] for kind, video_id in ids.items()}


def finish_existing_pair(directory, staging, api, channel, edition, now, staged, ids):
    from .recover_legacy import verify_legacy_pair

    if upload_native_captions():
        raise ValueError("The original timed caption package is required to finish this pair")
    story_id, tickets, tags, found = confirmed_existing_pair(api, channel, edition, now, staged, ids)
    manifest = load_manifest(directory)
    if (manifest["edition"], manifest["article_id"]) != (edition, story_id):
        raise ValueError("The prepared pair does not match the original uploads")
    verify_source(manifest, now)
    staged_paths = {}
    for kind in FORMATS:
        verify_media(directory / kind, kind)
        staged_paths[kind] = directory / kind / "original.mp4"
        staging.download_verified(tickets[kind], staged_paths[kind])
    verify_legacy_pair(directory, staged_paths, found, manifest)
    print("Verified both original staged uploads and their source against the current presentation")
    finish_uploads(api, directory, ids, {ids[kind]: item for kind, item in found.items()}, manifest)
    confirm_delivery(staging, api, ids, tickets, channel, tags, story_id)


def stage_prepared(directory, staging, now, api, channel):
    manifest = load_manifest(directory)
    edition = manifest["edition"]
    story_id = manifest["article_id"]
    day, tags = daily_tags(edition, now)
    date = day.date().isoformat()
    publishing = api is not None
    staged = staging.find_tickets(date, edition, publishing=publishing)
    if publishing:
        original_story, already_published = recover_published(staging, api, channel, edition, now, staged)
        if already_published:
            return
        if original_story and original_story != story_id:
            raise ValueError("The prepared pair does not match the original daily edition story")
    if set(staged).difference({story_id}):
        raise ValueError("Another story is already staged for this edition and date")
    verify_source(manifest, now)
    # Finish QA for both cuts before making either staged file publicly downloadable.
    labels = {}
    for kind in FORMATS:
        verify_media(directory / kind, kind)
        ticket = {"digest": file_digest(directory / kind / "video.mp4")}
        video_snippet(manifest, kind, tags[kind], "gnf-source-" + story_id, ticket)
        labels[kind] = package_label(manifest, directory, kind)
        prior = staged.get(story_id, {}).get(kind)
        if prior and prior["digest"] != ticket["digest"]:
            staging.restore(prior, directory / kind / "video.mp4", labels[kind])
            verify_media(directory / kind, kind)
    tickets = {kind: staging.stage(date, edition_asset_name(edition, story_id, kind, publishing=publishing),
                                   directory / kind / "video.mp4", labels[kind])
               for kind in FORMATS}
    if not publishing:
        print(json.dumps({kind: ticket["url"] for kind, ticket in tickets.items()}, indent=2))
        return
    ids = publish(api, directory, channel, now, tickets)
    confirm_delivery(staging, api, ids, tickets, channel, tags, story_id)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edition", choices=EDITION_NAMES)
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--english-script", type=Path)
    parser.add_argument("--recover-existing", nargs=2, metavar=("VIDEO_ID", "SHORT_ID"))
    args = parser.parse_args()
    recover = args.recover_existing
    if recover and (not args.publish or len(set(recover)) != len(FORMATS)
                    or any(not VIDEO_ID.fullmatch(video_id) for video_id in recover)):
        parser.error("--recover-existing requires --publish and two distinct YouTube video IDs")
    recovery_ids = dict(zip(FORMATS, recover)) if recover else {}
    channel = os.environ.get("YT_CHANNEL_ID", "")
    staging = Staging(os.environ.get("GH_TOKEN", ""))
    api = load_api() if args.publish else None
    now = datetime.now(TIMEZONE)
    staged = staging.find_tickets(now.date().isoformat(), args.edition, publishing=args.publish)
    if recovery_ids:
        story_id, _, _, _ = confirmed_existing_pair(api, channel, args.edition, now, staged, recovery_ids)
    elif args.publish:
        story_id, complete = recover_published(staging, api, channel, args.edition, now, staged)
        recover_recent_releases(staging, api, channel, args.edition, now)
        if complete:
            return
    else:
        if len(staged) > 1:
            raise ValueError("Multiple stories are staged for today's edition")
        story_id = next(iter(staged), None)
    with tempfile.TemporaryDirectory(prefix="edition-video-") as temp:
        directory = Path(temp)
        command = [sys.executable, "-m", "scripts.edition_video.render", args.edition, str(directory)]
        if args.english_script:
            command.extend(["--english-script", str(args.english_script)])
        if story_id:
            command.extend(["--resume-article-id", story_id])
        subprocess.run(command, check=True)
        if recovery_ids:
            finish_existing_pair(directory, staging, api, channel, args.edition, now, staged, recovery_ids)
        else:
            stage_prepared(directory, staging, now, api, channel)


if __name__ == "__main__":
    main()
