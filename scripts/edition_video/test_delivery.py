import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from .dispatch import confirmed_existing_pair, recover_published, recover_recent_releases, stage_prepared
from .editorial import source_fingerprint
from .publish import (MEDIA_DIMENSIONS, MEDIA_DURATION_LIMITS, daily_tags, fast_start_mp4, finish_uploads,
                      video_snippet, verify_source, verify_timing, verify_video_file, wait_for_videos)
from .source import Story
from .staging import Staging, edition_asset_name


CHANNEL = "UC" + "A" * 22
OTHER_CHANNEL = "UC" + "B" * 22
SOURCE = "a" * 16
VIDEO = "v" * 11
SHORT = "s" * 11
NOW = datetime.fromisoformat("2026-12-10T07:00:00+02:00")
DIGEST = "d" * 64
SOURCE_TAG = "gnf-source-" + SOURCE


def ticket(kind="video"):
    return {"id": 123, "name": f"globalnewsflix-us-{SOURCE}-{kind}.mp4", "day": "2026-12-10",
            "digest": "sha256:" + DIGEST}


def video(kind="video", *, channel=CHANNEL, privacy="public", upload="processed", process="succeeded",
          digest=DIGEST):
    _, tags = daily_tags("US", NOW)
    return {"id": VIDEO if kind == "video" else SHORT,
            "snippet": {"channelId": channel, "tags": [tags[kind], SOURCE_TAG, "gnf-sha256-" + digest]},
            "status": {"privacyStatus": privacy, "uploadStatus": upload},
            "processingDetails": {"processingStatus": process}}


class StagingDeliveryTest(unittest.TestCase):
    def test_cleanup_requires_specific_day_edition_format_story_digest_and_video_id(self):
        staging = Staging("test-token")
        _, tags = daily_tags("US", NOW)
        receipt = ticket()
        match = video()
        with patch.object(staging, "request", return_value=receipt) as request:
            for wrong, wrong_id, wrong_receipt in (
                (video(channel=OTHER_CHANNEL), VIDEO, receipt),
                (video(privacy="private"), VIDEO, receipt),
                (video(upload="uploaded", process="processing"), VIDEO, receipt),
                (video(digest="e" * 64), VIDEO, receipt),
                (video("short"), VIDEO, receipt),
                (video(), SHORT, receipt),
                (video(), VIDEO, ticket("short")),
                (video(), VIDEO, {**receipt, "day": "2026-12-09"}),
            ):
                self.assertFalse(staging.remove_processed_upload(wrong_receipt, wrong, CHANNEL, wrong_id,
                                                                 tags["video"], SOURCE_TAG))
                request.assert_not_called()
            self.assertTrue(staging.remove_processed_upload(receipt, match, CHANNEL, VIDEO, tags["video"], SOURCE_TAG))
            self.assertEqual("DELETE", request.call_args.args[1])

    def test_cleanup_checks_github_receipt_again(self):
        staging = Staging("test-token")
        receipt = ticket()
        _, tags = daily_tags("US", NOW)
        changed = {**receipt, "digest": "sha256:" + "b" * 64}
        with patch.object(staging, "request", return_value=changed) as request:
            with self.assertRaisesRegex(ValueError, "changed before cleanup"):
                staging.remove_processed_upload(receipt, video(), CHANNEL, VIDEO, tags["video"], SOURCE_TAG)
            request.assert_called_once()

    def test_recovery_checks_completed_uploads_before_rerender_and_cleans_remaining_asset(self):
        staging = Mock()
        staging.remove_processed_upload.return_value = True
        videos = {VIDEO: video(), SHORT: video("short")}
        with patch("scripts.edition_video.dispatch.authorized_target", return_value="playlist"), \
             patch("scripts.edition_video.dispatch.find_existing", return_value={"video": videos[VIDEO], "short": videos[SHORT]}), \
             patch("scripts.edition_video.dispatch.delivery_rows", return_value=videos), \
             contextlib.redirect_stdout(io.StringIO()) as logged:
            result = recover_published(staging, Mock(), CHANNEL, "US", NOW, {SOURCE: {"short": ticket("short")}})
        self.assertEqual((SOURCE, True), result)
        self.assertIn("/shorts/" + SHORT, logged.getvalue())
        self.assertEqual((ticket("short"), videos[SHORT], CHANNEL, SHORT),
                         staging.remove_processed_upload.call_args.args[:4])

    def test_existing_pair_is_bound_to_the_requested_ids_and_staged_digests(self):
        ids = {"video": VIDEO, "short": SHORT}
        found = {kind: video(kind, privacy="private") for kind in ids}
        staged = {SOURCE: {kind: ticket(kind) for kind in ids}}
        with patch("scripts.edition_video.dispatch.authorized_target", return_value="playlist"), \
             patch("scripts.edition_video.dispatch.find_existing", return_value=found), \
             patch("scripts.edition_video.publish.delivery_rows",
                   return_value={item["id"]: item for item in found.values()}):
            self.assertEqual(SOURCE, confirmed_existing_pair(Mock(), CHANNEL, "US", NOW, staged, ids)[0])
            with self.assertRaisesRegex(ValueError, "chosen IDs"):
                confirmed_existing_pair(Mock(), CHANNEL, "US", NOW, staged, {"video": SHORT, "short": VIDEO})
            staged[SOURCE]["short"]["digest"] = "sha256:" + "e" * 64
            with patch("scripts.edition_video.publish.time.sleep"), \
                 self.assertRaisesRegex(ValueError, "staged-media verification"):
                confirmed_existing_pair(Mock(), CHANNEL, "US", NOW, staged, ids)

    def test_processing_wait_requires_exact_channel_and_both_success_fields(self):
        _, tags = daily_tags("US", NOW)
        required = {"video": {tags["video"], SOURCE_TAG, "gnf-sha256-" + DIGEST}}
        with patch("scripts.edition_video.publish.delivery_rows", side_effect=[
            {VIDEO: video(upload="processed", process="processing")}, {VIDEO: video()}]):
            self.assertEqual({VIDEO: video()}, wait_for_videos(Mock(), {"video": VIDEO}, CHANNEL,
                                                               required, attempts=2, interval=0))
        for rows, reason in (
            ({VIDEO: video(channel=OTHER_CHANNEL)}, "channel or staged-media"),
            ({VIDEO: video("short")}, "channel or staged-media"),
            ({SHORT: video("short")}, "unexpected video ID"),
            ({VIDEO: video(upload="rejected")}, "could not process"),
            ({VIDEO: video(process="terminated")}, "could not process"),
        ):
            with self.subTest(rows=rows), \
                 patch("scripts.edition_video.publish.delivery_rows", return_value=rows) as read_rows:
                with self.assertRaisesRegex(ValueError, reason):
                    wait_for_videos(Mock(), {"video": VIDEO}, CHANNEL, required, attempts=2, interval=0)
                read_rows.assert_called_once()

    def test_processing_wait_allows_incomplete_identity_metadata_to_settle(self):
        ids = {"video": VIDEO, "short": SHORT}
        ready = {video_id: video(kind, privacy="private") for kind, video_id in ids.items()}
        required = {kind: set(ready[video_id]["snippet"]["tags"]) for kind, video_id in ids.items()}
        untagged = video(privacy="private")
        del untagged["snippet"]["tags"]
        del untagged["snippet"]["channelId"]
        partially_tagged = video("short", privacy="private")
        partially_tagged["snippet"]["tags"].pop()
        with patch("scripts.edition_video.publish.delivery_rows", side_effect=[
            {**ready, VIDEO: untagged}, {**ready, SHORT: partially_tagged}, ready,
        ]) as read_rows:
            self.assertEqual(ready, wait_for_videos(Mock(), ids, CHANNEL, required, attempts=3, interval=0))
        self.assertEqual(3, read_rows.call_count)

    def test_processing_wait_requires_both_prepared_copy_fields_when_provided(self):
        expected = {"video": {"title": "What changed", "description": "Full source and edition links"}}
        incomplete = video(privacy="private")
        ready = video(privacy="private")
        ready["snippet"].update(expected["video"])
        required = {"video": set(ready["snippet"]["tags"])}
        with patch("scripts.edition_video.publish.delivery_rows", side_effect=[{VIDEO: incomplete}, {VIDEO: ready}]):
            self.assertEqual({VIDEO: ready}, wait_for_videos(Mock(), {"video": VIDEO}, CHANNEL, required,
                                                             expected_copy=expected, attempts=2, interval=0))
        with patch("scripts.edition_video.publish.delivery_rows", return_value={VIDEO: incomplete}), \
                self.assertRaisesRegex(ValueError, "prepared title and description"):
            wait_for_videos(Mock(), {"video": VIDEO}, CHANNEL, required,
                            expected_copy=expected, attempts=1, interval=0)

    def test_pair_fails_before_staging_if_second_cut_fails_qa(self):
        staging = Mock()
        staging.find_tickets.return_value = {}
        minimal = {"edition": "US", "article_id": SOURCE}
        with patch("scripts.edition_video.dispatch.load_manifest", return_value=minimal), \
             patch("scripts.edition_video.dispatch.verify_source"), \
             patch("scripts.edition_video.dispatch.verify_media", side_effect=[None, ValueError("invalid Short")]), \
             patch("scripts.edition_video.dispatch.file_digest", return_value="sha256:" + DIGEST), \
             patch("scripts.edition_video.dispatch.package_label", return_value="mocked"), \
             patch("scripts.edition_video.dispatch.video_snippet"):
            with self.assertRaisesRegex(ValueError, "invalid Short"):
                stage_prepared(Path("/unused"), staging, NOW, None, "")
        staging.stage.assert_not_called()

    def test_restoration_reuses_original_bytes_if_package_agrees(self):
        staging = Staging("test-token")
        original = b"Original rendered media"
        label = "gnf-package-sha256:" + "e" * 64
        receipt = {**ticket(), "label": label, "size": len(original), "digest": "sha256:" + hashlib.sha256(original).hexdigest()}
        receipt["url"] = "https://github.com/ramatladi/daily-brand-videos/releases/download/staging-2026-12-10/" + receipt["name"]
        opener = Mock()
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "video.mp4"
            target.write_bytes(b"Second encode")
            opener.open.return_value = io.BytesIO(original)
            with patch("scripts.edition_video.staging.build_opener", return_value=opener):
                with self.assertRaisesRegex(ValueError, "metadata changed"):
                    staging.restore(receipt, target, "gnf-package-sha256:" + "a" * 64)
                opener.open.assert_not_called()
                staging.restore(receipt, target, label)
                self.assertEqual(original, target.read_bytes())
                opener.open.assert_called_once_with(receipt["url"], timeout=180)

    def test_recovers_pending_assets_from_previous_day(self):
        staging = Mock()
        staging.find_presentation.return_value = None
        staging.find_tickets.side_effect = lambda date, _, publishing=False: (
            {SOURCE: {}} if date == "2026-12-09" and publishing else {}
        )
        with patch("scripts.edition_video.dispatch.recover_published") as recover, \
             contextlib.redirect_stdout(io.StringIO()):
            recover_recent_releases(staging, Mock(), CHANNEL, "US", NOW)
        recover.assert_called_once()
        self.assertEqual("2026-12-09", recover.call_args.args[4].date().isoformat())

    def test_preview_receipts_do_not_pin_or_replace_the_live_pair(self):
        staging = Mock()
        staging.find_tickets.side_effect = lambda _day, _edition, publishing=False: (
            {} if publishing else {"b" * 16: {"video": ticket()}}
        )
        staging.stage.side_effect = lambda day, name, _path, _label: {
            "name": name, "day": day, "digest": "sha256:" + DIGEST
        }
        manifest = {"edition": "US", "article_id": SOURCE}
        with patch("scripts.edition_video.dispatch.load_manifest", return_value=manifest), \
             patch("scripts.edition_video.dispatch.recover_published", return_value=(None, False)), \
             patch("scripts.edition_video.dispatch.verify_source"), \
             patch("scripts.edition_video.dispatch.verify_media"), \
             patch("scripts.edition_video.dispatch.file_digest", return_value="sha256:" + DIGEST), \
             patch("scripts.edition_video.dispatch.package_label", return_value="mocked"), \
             patch("scripts.edition_video.dispatch.save_checkpoint"), \
             patch("scripts.edition_video.dispatch.video_snippet"), \
             patch("scripts.edition_video.dispatch.publish", return_value={"video": VIDEO, "short": SHORT}), \
             patch("scripts.edition_video.dispatch.delivery_rows", return_value={VIDEO: video(), SHORT: video("short")}), \
             contextlib.redirect_stdout(io.StringIO()):
            staging.remove_processed_upload.return_value = True
            stage_prepared(Path("/unused"), staging, NOW, Mock(), CHANNEL)
        staging.restore.assert_not_called()
        self.assertEqual([f"globalnewsflix-us-{SOURCE}-publish-{kind}.mp4" for kind in ("video", "short")],
                         [call.args[1] for call in staging.stage.call_args_list])
        self.assertEqual([call.args[1] for call in staging.stage.call_args_list],
                         [call.args[0]["name"] for call in staging.remove_processed_upload.call_args_list])

    def test_namespace_discovery_preserves_each_version(self):
        staging = Staging("test-token")
        preview = {**ticket(), "id": 1, "state": "uploaded", "size": 14,
                   "browser_download_url": "https://example.com/preview"}
        live = {**preview, "id": 2, "name": edition_asset_name("US", SOURCE, "video", publishing=True)}
        with patch.object(staging, "lookup_release", return_value={"assets": [preview, live]}):
            self.assertEqual(1, staging.find_tickets("2026-12-10", "US")[SOURCE]["video"]["id"])
            self.assertEqual(2, staging.find_tickets("2026-12-10", "US", publishing=True)[SOURCE]["video"]["id"])

    def test_historical_legacy_asset_requires_exact_published_hash(self):
        staging = Mock()
        staging.remove_processed_upload.return_value = True
        videos = {VIDEO: video(), SHORT: video("short")}
        wrong = {**ticket("short"), "digest": "sha256:" + "a" * 64}
        with patch("scripts.edition_video.dispatch.authorized_target", return_value="playlist"), \
             patch("scripts.edition_video.dispatch.find_existing", return_value={"video": videos[VIDEO], "short": videos[SHORT]}), \
             patch("scripts.edition_video.dispatch.delivery_rows", return_value=videos), \
             contextlib.redirect_stdout(io.StringIO()):
            recover_published(staging, Mock(), CHANNEL, "US", NOW, {},
                              legacy={SOURCE: {"video": ticket(), "short": wrong}})
        staging.remove_processed_upload.assert_called_once()
        self.assertEqual(ticket()["name"], staging.remove_processed_upload.call_args.args[0]["name"])


class FinishUploadsTest(unittest.TestCase):
    def setUp(self):
        self.api = Mock()
        self.folder = Path("/unused")
        self.ids = {"video": VIDEO, "short": SHORT}
        self.videos = {video_id: video(kind, privacy="private") for kind, video_id in self.ids.items()}
        self.manifest = {"edition": "US", "article_id": SOURCE}
        self.media_upload = Mock()
        self.modules = {"googleapiclient.http": SimpleNamespace(MediaFileUpload=self.media_upload)}

    def test_default_keeps_opted_in_captions_and_publishes_without_custom_thumbnails(self):
        self.api.videos().update.return_value.execute.return_value = {"status": {"privacyStatus": "public"}}
        with patch.dict(os.environ, {"YT_UPLOAD_CAPTIONS": "true"}, clear=True), \
             patch.dict(sys.modules, self.modules), \
             patch("scripts.edition_video.publish.verify_source") as source, \
             patch("scripts.edition_video.publish.verify_captions") as captions:
            finish_uploads(self.api, self.folder, self.ids, self.videos, self.manifest)
        self.api.thumbnails.assert_not_called()
        self.media_upload.assert_not_called()
        self.assertEqual([call(self.api, video_id, self.folder / kind / "captions.srt", self.media_upload)
                          for kind, video_id in self.ids.items()], captions.call_args_list)
        source.assert_called_once()
        self.assertEqual([VIDEO, SHORT], [c.kwargs["body"]["id"] for c in self.api.videos().update.call_args_list])

    def test_enabled_thumbnail_still_requires_youtube_acknowledgment_to_publish(self):
        self.api.thumbnails().set.return_value.execute.return_value = {"items": []}
        with patch.dict(os.environ, {"YT_UPLOAD_THUMBNAILS": "1"}, clear=True), \
             patch.dict(sys.modules, self.modules), \
             patch("scripts.edition_video.publish.verify_source") as source:
            with self.assertRaisesRegex(ValueError, "did not acknowledge the video thumbnail"):
                finish_uploads(self.api, self.folder, self.ids, self.videos, self.manifest)
        self.api.thumbnails().set.assert_called_once_with(videoId=VIDEO, media_body=self.media_upload.return_value)
        self.media_upload.assert_called_once_with(str(self.folder / "video" / "thumbnail.jpg"), mimetype="image/jpeg")
        self.api.videos.assert_not_called()
        source.assert_not_called()


class MetadataTest(unittest.TestCase):
    def test_editors_metadata_retains_required_upload_markers_and_bounded_tags(self):
        _, tags = daily_tags("US", NOW)
        article = f"https://globalnewsflix.com/a/{SOURCE}"
        metadata = {"article_url": article, "metadata": {"video": {"title": "What changed",
                    "description": f"Verified reporting on the change.\n\nFull story: {article}",
                    "tags": ["What changed", "WHAT CHANGED", "gnf-source-overwrite",
                             *["A deliberately long topic tag " + str(i) * 20 for i in range(30)]]}}}
        snippet = video_snippet(metadata, "video", tags["video"], SOURCE_TAG, ticket())
        self.assertEqual([tags["video"], SOURCE_TAG, "gnf-sha256-" + DIGEST], snippet["tags"][:3])
        self.assertEqual(1, sum(tag.lower() == "what changed" for tag in snippet["tags"]))
        self.assertNotIn("gnf-source-overwrite", snippet["tags"])
        self.assertLessEqual(sum(len(tag.encode("utf-8")) + (2 if " " in tag else 0) for tag in snippet["tags"])
                             + len(snippet["tags"]) - 1, 500)

    def test_new_metadata_requires_the_full_source_and_matching_edition_urls(self):
        from .editorial import METADATA_VERSION
        from .source import edition_url

        _, tags = daily_tags("US", NOW)
        article = f"https://globalnewsflix.com/a/{SOURCE}/the-complete-story"
        landing = edition_url("US")
        copy = {"title": "What changed", "description": f"Read the report\n{article}\n\nVisit the edition\n{landing}"}
        data = {"article_url": article, "edition": "US", "metadata_version": METADATA_VERSION,
                "metadata": {"video": copy}}
        valid_description = copy["description"]
        snippet = video_snippet(data, "video", tags["video"], SOURCE_TAG, ticket())
        self.assertEqual(snippet["description"], valid_description)
        for malformed in (valid_description.replace(article, article[:-4] + "..."),
                          valid_description.replace(landing, edition_url("GB")),
                          valid_description + "\nhttps://example.org/trunc..."):
            with self.subTest(description=malformed):
                copy["description"] = malformed
                with self.assertRaises(ValueError):
                    video_snippet(data, "video", tags["video"], SOURCE_TAG, ticket())

    def test_caption_timestamps_must_be_sequential_and_within_video(self):
        with tempfile.TemporaryDirectory() as temp:
            caption = Path(temp) / "captions.srt"
            caption.write_text("1\n00:00:00,000 --> 00:00:01,700\nFirst caption\n\n"
                               "2\n00:00:01,700 --> 00:00:02,600\nSecond caption\n")
            verify_timing(caption, 2.61)
            with self.assertRaisesRegex(ValueError, "timestamps"):
                verify_timing(caption, 2.3)


class PlaybackTest(unittest.TestCase):
    def probe(self, kind, seconds):
        width, height = MEDIA_DIMENSIONS[kind]
        return {"format": {"duration": str(seconds)}, "streams": [
            {"codec_type": "video", "codec_name": "h264", "width": width, "height": height,
             "pix_fmt": "yuv420p", "sample_aspect_ratio": "1:1", "start_time": "0", "duration": str(seconds)},
            {"codec_type": "audio", "codec_name": "aac", "start_time": "0", "duration": str(seconds)},
        ]}

    def test_measured_caps_are_inclusive_and_reject_over_limit_media(self):
        for kind, limit in MEDIA_DURATION_LIMITS.items():
            with self.subTest(kind=kind), patch("scripts.edition_video.publish.fast_start_mp4", return_value=True), \
                    patch("scripts.edition_video.publish.subprocess.check_output") as ffprobe:
                ffprobe.return_value = json.dumps(self.probe(kind, limit))
                self.assertEqual(limit, verify_video_file(Path("sample.mp4"), kind))
                ffprobe.return_value = json.dumps(self.probe(kind, limit + 0.001))
                with self.assertRaisesRegex(ValueError, f"no longer than {limit:g} seconds"):
                    verify_video_file(Path("sample.mp4"), kind)
                too_long_audio = self.probe(kind, limit)
                too_long_audio["streams"][1]["duration"] = str(limit + 0.001)
                ffprobe.return_value = json.dumps(too_long_audio)
                with self.assertRaisesRegex(ValueError, f"no longer than {limit:g} seconds"):
                    verify_video_file(Path("sample.mp4"), kind)

    def test_playback_checks_orientation_color_and_audio_alignment(self):
        for track, change, message in (
            (0, {"side_data_list": [{"rotation": 90}]}, "square-pixel"),
            (0, {"sample_aspect_ratio": "4:3"}, "square-pixel"),
            (0, {"width": 1280, "height": 720}, "square-pixel"),
            (0, {"pix_fmt": "yuv422p"}, "square-pixel"),
            (1, {"duration": "58.5"}, "tracks do not align"),
            (1, {"start_time": "0.3", "duration": "58.7"}, "tracks do not align"),
        ):
            media = self.probe("short", 59)
            media["streams"][track].update(change)
            with self.subTest(change=change), patch("scripts.edition_video.publish.fast_start_mp4", return_value=True), \
                    patch("scripts.edition_video.publish.subprocess.check_output", return_value=json.dumps(media)):
                with self.assertRaisesRegex(ValueError, message):
                    verify_video_file(Path("sample.mp4"), "short")

    def test_fast_start_requires_the_movie_box_before_media(self):
        def box(name, payload):
            return (len(payload) + 8).to_bytes(4, "big") + name + payload

        ftyp = box(b"ftyp", b"isom")
        moov = box(b"moov", b"movie")
        mdat = box(b"mdat", b"frames")
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "test.mp4"
            path.write_bytes(ftyp + moov + mdat)
            self.assertTrue(fast_start_mp4(path))
            path.write_bytes(ftyp + mdat + moov)
            self.assertFalse(fast_start_mp4(path))
            path.write_bytes(ftyp + moov + mdat[:-1])
            self.assertFalse(fast_start_mp4(path))

    def test_prepublication_source_checks_facts_and_the_original_image_bytes(self):
        article = f"https://globalnewsflix.com/a/{SOURCE}"
        story = Story(SOURCE, "US", "en", "Headline", "Standfirst", ["Actual facts"],
                      "https://globalnewsflix.com/media/captioned.jpg", "Image credit", article, [])
        photo = b"original photo"
        data = {"edition": "US", "article_id": SOURCE, "article_url": article, "image_url": story.image,
                "image_credit": story.credit, "source_content_sha256": source_fingerprint(story),
                "editorial": {"photo_sha256": hashlib.sha256(photo).hexdigest()}}
        with patch("scripts.edition_video.publish.read_story", return_value=story), \
             patch("scripts.edition_video.publish.fetch", side_effect=[b"article text", photo]):
            verify_source(data, NOW)
        with patch("scripts.edition_video.publish.read_story", return_value=story), \
             patch("scripts.edition_video.publish.fetch", side_effect=[b"article text", b"changed photo"]):
            with self.assertRaisesRegex(ValueError, "article image changed"):
                verify_source(data, NOW)


if __name__ == "__main__":
    unittest.main()
