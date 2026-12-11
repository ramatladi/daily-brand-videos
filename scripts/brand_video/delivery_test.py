import hashlib
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from .delivery import (
    DEMO_BRANDS, HANDLES, asset_name, authorize_brand, deliver_brand,
    recent_brand_sources, recover_brand, verify_capture,
)
from .editorial import BRAND_NAMES, editorial_cut
from .presentation import presentation_name, source_key
from scripts.edition_video.render import SIZES
from scripts.edition_video.staging import file_digest
from scripts.edition_video.publish import forget_playlist_pages


CHANNEL = "UC" + "A" * 22
OTHER = "UC" + "B" * 22
NOW = datetime.fromisoformat("2026-12-10T07:00:00+02:00")
DAY = NOW.date().isoformat()
IDS = {"video": "v" * 11, "short": "s" * 11}


def fixture(folder, brand):
    source_url = f"https://{brand}.com/published-example"
    plan = {"brand": brand, "date": DAY, "source": {"url": source_url}}
    hero = folder / "result.png"
    hero.write_bytes(b"source image")
    recording = folder / "recording.webm"
    recording.write_bytes(b"source capture")
    frame = {"start": 1, "end": 2}
    cuts = {}
    publisher = BRAND_NAMES[brand]
    for kind in IDS:
        path = folder / kind
        path.mkdir()
        (path / "video.mp4").write_bytes(kind.encode())
        (path / "thumbnail.jpg").write_bytes(b"\xff\xd8" + kind.encode() + b" thumbnail\xff\xd9")
        (path / "captions.srt").write_bytes(b"timed captions")
        cuts[kind] = (recording, [frame, frame], hero)
        beats = [{"evidence": "result", "narration": f"See the {publisher} {kind} walkthrough."},
                 {"evidence": "result", "narration": "Check the result."}]
        plan[kind] = editorial_cut(brand, f"Offering walkthrough {kind}", f"See actual {kind} usage.", source_url,
                                   "Try the offering", f"Try it on {publisher} dot com.", beats, [brand],
                                   details=("Follow the example step by step.",))
    if brand in DEMO_BRANDS:
        proof = {kind: {"brand": brand, "date": DAY, "qa": {"capture_verified": True},
                        "source": {"url": source_url, "image": hero.name, "observed": {"scored_moves": 2, "peak_score": 100}},
                        "capture": {"recording": recording.name, "frames": {"result": frame}}} for kind in IDS}
    elif brand == "tenthcommerce":
        facts = [{"label": key, "value": "listed"} for key in ("Processor", "Memory", "Storage")]
        plan["source"]["facts"] = facts
        proof = {}
        for kind in IDS:
            native = folder / f"{kind}-storefront.webm"
            native.write_bytes(kind.encode())
            cuts[kind] = (native, [frame, frame], hero)
            for beat in plan[kind]["beats"]:
                beat["action"] = "show_live_product_page"
            proof[kind] = {"verified": True, "source_url": source_url, "facts": facts,
                           "footage": str(native), "stills": [str(hero)], "dimensions": list(SIZES[kind]),
                           "frames": {"show_live_product_page": frame}}
    else:
        sha = hashlib.sha256(hero.read_bytes()).hexdigest()
        image_url = f"https://{brand}.com/published-photo.jpg"
        plan["source"].update(image=image_url, image_details={"sha256": sha})
        proof = {"verified": True, "source_url": image_url, "sha256": sha, "image": str(hero)}
        cuts = {kind: (None, [None, None], hero) for kind in IDS}
    return plan, cuts, proof


def response(data):
    return Mock(execute=Mock(return_value=data))


def mock_youtube(events, *, owner=CHANNEL, own_handle=CHANNEL, thumb_success=True):
    api = Mock()
    records = {}
    api.thumbnail_success = thumb_success

    def channels(**params):
        events.append(("channels", params))
        if params.get("mine"):
            return response({"items": [{"id": owner, "contentDetails": {"relatedPlaylists": {"uploads": "playlist"}}}]})
        return response({"items": [{"id": own_handle}]})

    def uploaded(**_):
        return response({"items": [{"contentDetails": {"videoId": video_id},
                                    "snippet": {"publishedAt": NOW.isoformat()}} for video_id in records]})

    def videos(**params):
        events.append(("read", params["part"]))
        return response({"items": [records[video_id].copy() for video_id in params["id"].split(",") if video_id in records]})

    def insert(**params):
        tags = params["body"]["snippet"]["tags"]
        kind = tags[0].split("-")[-1]
        video_id = IDS[kind]
        events.append(("upload", params["body"]["status"]["privacyStatus"]))
        records[video_id] = {"id": video_id, "snippet": {"channelId": owner, **params["body"]["snippet"]},
                             "status": {"privacyStatus": "private", "uploadStatus": "processed"},
                             "processingDetails": {"processingStatus": "succeeded"}}
        return Mock(next_chunk=Mock(return_value=(None, {"id": video_id})))

    def update(**params):
        video_id = params["body"]["id"]
        privacy = params["body"]["status"]["privacyStatus"]
        events.append(("publish", video_id))
        records[video_id]["status"]["privacyStatus"] = privacy
        return response({"status": {"privacyStatus": privacy}})

    def thumbnail(**params):
        events.append(("thumbnail", params["videoId"]))
        return response({"items": [{"default": "thumbnail"}] if api.thumbnail_success else []})

    api.channels().list.side_effect = channels
    api.playlistItems().list.side_effect = uploaded
    api.videos().list.side_effect = videos
    api.videos().insert.side_effect = insert
    api.videos().update.side_effect = update
    api.thumbnails().set.side_effect = thumbnail
    return api


def mock_staging(events):
    staging = Mock()
    assets = {}
    staging.assets = assets
    staging.lookup_release.side_effect = lambda day: {
        "assets": [row for (date, _), (row, _) in assets.items() if date == day]
    }
    staging.receipt.side_effect = lambda row, _name, _day: row
    staging.find_presentation.side_effect = lambda day, name: assets.get((day, name), (None, None))[0]

    def stage(day, name, path, label):
        events.append(("stage", name))
        body = path.read_bytes()
        row = {"id": len(assets) + 1, "name": name, "day": day, "digest": file_digest(path),
               "url": "https://example.com/" + name, "label": label, "size": len(body), "state": "uploaded"}
        assets[(day, name)] = (row, body)
        return row

    def save_checkpoint(day, name, path):
        events.append(("checkpoint", name))
        return stage(day, name, path, None)

    def download(ticket, path):
        row, body = assets[(ticket["day"], ticket["name"])]
        if row != ticket or "sha256:" + hashlib.sha256(body).hexdigest() != ticket["digest"]:
            raise ValueError("GitHub download failed digest verification")
        path.write_bytes(body)

    def remove(ticket, video, channel):
        events.append(("cleanup", ticket["name"]))
        if video["status"]["privacyStatus"] == "public" and video["snippet"]["channelId"] == channel:
            assets.pop((ticket["day"], ticket["name"]), None)
            return True
        return False

    def remove_checkpoint(ticket):
        events.append(("checkpoint cleanup", ticket["name"]))
        assets.pop((ticket["day"], ticket["name"]), None)
        return True

    staging.stage.side_effect = stage
    staging.remove_verified.side_effect = remove
    staging.stage_presentation.side_effect = save_checkpoint
    staging.download_verified.side_effect = download
    staging.remove_presentation.side_effect = remove_checkpoint
    return staging


def history_item(video_id, brand, url, *, channel=CHANNEL, privacy="public", upload="processed",
                 expected_url=None, date_tag="20261209", other_brand=None, digest=True):
    source = hashlib.sha256((expected_url or url).encode()).hexdigest()[:16]
    tags = [f"brand-{other_brand or brand}-{date_tag}-video", f"brand-source-{source}"]
    if digest:
        tags.append("gnf-sha256-" + "a" * 64)
    return {"id": video_id, "snippet": {"channelId": channel, "tags": tags,
                                      "description": f"Published source:\nhttps://[invalid\n{url}"},
            "status": {"privacyStatus": privacy, "uploadStatus": upload}}


class DeliveryTest(unittest.TestCase):
    def setUp(self):
        forget_playlist_pages()

    def test_every_brand_is_proof_gated_and_uses_its_exact_youtube_handle(self):
        for brand, handle in HANDLES.items():
            with self.subTest(brand=brand), tempfile.TemporaryDirectory() as temp:
                folder = Path(temp)
                plan, captures, proof = fixture(folder, brand)
                events = []
                api, staging = mock_youtube(events), mock_staging(events)
                modules = {"googleapiclient.http": SimpleNamespace(MediaFileUpload=Mock())}
                with (patch.dict(sys.modules, modules), patch("scripts.brand_video.delivery.verify_media"),
                      patch.dict(os.environ, {"YT_UPLOAD_THUMBNAILS": "true"})):
                    links = deliver_brand(plan, folder, captures, proof, staging=staging, now=NOW, api=api, channel_id=CHANNEL)
                    self.assertEqual(links, recover_brand(staging, api, brand, CHANNEL, NOW))
                self.assertEqual(f"https://www.youtube.com/watch?v={IDS['video']}", links["video"])
                self.assertEqual(f"https://www.youtube.com/shorts/{IDS['short']}", links["short"])
                self.assertIn(("channels", {"part": "id", "forHandle": handle}), events)
                actions = [action for action, _ in events]
                self.assertEqual(2, actions.count("upload"))
                self.assertLess(actions.index("read"), actions.index("thumbnail"))
                self.assertLess(actions.index("thumbnail"), actions.index("publish"))
                self.assertLess(actions.index("publish"), actions.index("cleanup"))

    def test_default_publishing_does_not_need_custom_thumbnail_permission(self):
        with tempfile.TemporaryDirectory() as temp:
            events = []
            folder = Path(temp)
            plan, captures, proof = fixture(folder, "contifield")
            api, staging = mock_youtube(events, thumb_success=False), mock_staging(events)
            modules = {"googleapiclient.http": SimpleNamespace(MediaFileUpload=Mock())}
            with (patch.dict(sys.modules, modules), patch("scripts.brand_video.delivery.verify_media"),
                  patch.dict(os.environ)):
                os.environ.pop("YT_UPLOAD_THUMBNAILS", None)
                links = deliver_brand(plan, folder, captures, proof, staging=staging, now=NOW, api=api, channel_id=CHANNEL)
            api.thumbnails().set.assert_not_called()
            self.assertEqual({"video": f"https://www.youtube.com/watch?v={IDS['video']}",
                              "short": f"https://www.youtube.com/shorts/{IDS['short']}"}, links)
            self.assertEqual(2, api.videos().update.call_count)
            self.assertEqual({}, staging.assets)

    def test_handles_cannot_use_another_credentials_or_public_id(self):
        for bad in [mock_youtube([], owner=OTHER), mock_youtube([], own_handle=OTHER)]:
            with self.assertRaisesRegex(ValueError, "must belong to @Frontier36Official"):
                authorize_brand(bad, "frontier36", CHANNEL)

    def test_refuses_fake_gameplay_or_a_replaced_journal_image(self):
        for brand in ("nunagaming", "glaciermodels"):
            with self.subTest(brand=brand), tempfile.TemporaryDirectory() as temp:
                plan, captures, proof = fixture(Path(temp), brand)
                if brand == "nunagaming":
                    proof["short"]["source"]["observed"]["peak_score"] = 0
                else:
                    Path(proof["image"]).write_bytes(b"replaced photo")
                with self.assertRaises(ValueError):
                    verify_capture(plan, captures, proof, DAY)

    def test_storefront_short_requires_its_own_portrait_capture(self):
        with tempfile.TemporaryDirectory() as temp:
            plan, captures, proof = fixture(Path(temp), "tenthcommerce")
            verify_capture(plan, captures, proof, DAY)
            captures["short"], proof["short"] = captures["video"], proof["video"]
            with self.assertRaisesRegex(ValueError, "native storefront recording"):
                verify_capture(plan, captures, proof, DAY)

    def test_thumbnail_failure_holds_both_uploads_private_and_preserves_assets(self):
        with tempfile.TemporaryDirectory() as temp:
            events = []
            folder = Path(temp)
            plan, captures, proof = fixture(folder, "contifield")
            api, staging = mock_youtube(events, thumb_success=False), mock_staging(events)
            modules = {"googleapiclient.http": SimpleNamespace(MediaFileUpload=Mock())}
            with (patch.dict(sys.modules, modules), patch("scripts.brand_video.delivery.verify_media"),
                  patch.dict(os.environ, {"YT_UPLOAD_THUMBNAILS": "true"})):
                with self.assertRaisesRegex(ValueError, "did not acknowledge"):
                    deliver_brand(plan, folder, captures, proof, staging=staging, now=NOW, api=api, channel_id=CHANNEL)
            self.assertEqual(2, staging.stage.call_count)
            self.assertIn((DAY, presentation_name("contifield")), staging.assets)
            staging.remove_verified.assert_not_called()
            api.videos().update.assert_not_called()

    def test_live_attempt_leaves_legacy_preview_files_untouched(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            plan, captures, proof = fixture(folder, "contifield")
            events = []
            api, staging = mock_youtube(events), mock_staging(events)
            preview = asset_name("contifield", source_key(plan, "contifield"), "video")
            staging.stage(DAY, preview, folder / "video" / "video.mp4", None)
            modules = {"googleapiclient.http": SimpleNamespace(MediaFileUpload=Mock())}
            with patch.dict(sys.modules, modules), patch("scripts.brand_video.delivery.verify_media"):
                deliver_brand(plan, folder, captures, proof, staging=staging, now=NOW, api=api, channel_id=CHANNEL)
                recover_brand(staging, api, "contifield", CHANNEL, NOW)
            self.assertEqual({(DAY, preview)}, set(staging.assets))
            self.assertTrue(all("-publish-" in row.args[0]["name"] for row in staging.remove_verified.call_args_list))

    def test_private_pair_retry_uses_exact_saved_thumbnail_and_existing_ids(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            plan, captures, proof = fixture(folder, "contifield")
            events = []
            api, staging = mock_youtube(events, thumb_success=False), mock_staging(events)
            uploaded_thumbnails = []

            def upload_file(filename, *, mimetype, **kwargs):
                if mimetype == "image/jpeg":
                    uploaded_thumbnails.append(Path(filename).read_bytes())
                return Mock()

            modules = {"googleapiclient.http": SimpleNamespace(MediaFileUpload=upload_file)}
            originals = [(folder / kind / "thumbnail.jpg").read_bytes() for kind in IDS]
            with (patch.dict(sys.modules, modules), patch("scripts.brand_video.delivery.verify_media"),
                  patch.dict(os.environ, {"YT_UPLOAD_THUMBNAILS": "true"})):
                with self.assertRaisesRegex(ValueError, "thumbnail"):
                    deliver_brand(plan, folder, captures, proof, staging=staging, now=NOW, api=api, channel_id=CHANNEL)
                for kind in IDS:
                    (folder / kind / "thumbnail.jpg").write_bytes(b"unrelated rerender")
                uploaded_thumbnails.clear()
                api.thumbnail_success = True
                links = recover_brand(staging, api, "contifield", CHANNEL, NOW)
            self.assertEqual(originals, uploaded_thumbnails)
            self.assertEqual(2, api.videos().insert.call_count)
            self.assertIn(IDS["short"], links["short"])
            self.assertEqual({}, staging.assets)

    def test_private_legacy_checkpoint_holds_uploads_and_assets_for_rerender(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            plan, captures, proof = fixture(folder, "contifield")
            del plan["video"]["framing"]
            events = []
            api, staging = mock_youtube(events, thumb_success=False), mock_staging(events)
            modules = {"googleapiclient.http": SimpleNamespace(MediaFileUpload=Mock())}
            with (patch.dict(sys.modules, modules), patch("scripts.brand_video.delivery.verify_media"),
                  patch.dict(os.environ, {"YT_UPLOAD_THUMBNAILS": "true"})):
                with patch("scripts.brand_video.delivery.verify_brand_editorial"):
                    with self.assertRaisesRegex(ValueError, "thumbnail"):
                        deliver_brand(plan, folder, captures, proof, staging=staging, now=NOW, api=api, channel_id=CHANNEL)
                saved = dict(staging.assets)
                api.thumbnail_success = True
                with self.assertRaisesRegex(ValueError, "retained for an editorial rerender"):
                    recover_brand(staging, api, "contifield", CHANNEL, NOW)
            self.assertEqual(3, len(saved))
            self.assertEqual(saved, staging.assets)
            self.assertEqual(2, api.videos().insert.call_count)
            api.videos().update.assert_not_called()
            staging.remove_verified.assert_not_called()

    def test_corrupted_snapshot_preserves_private_uploads_and_staging(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            plan, captures, proof = fixture(folder, "contifield")
            events = []
            api, staging = mock_youtube(events, thumb_success=False), mock_staging(events)
            modules = {"googleapiclient.http": SimpleNamespace(MediaFileUpload=Mock())}
            with (patch.dict(sys.modules, modules), patch("scripts.brand_video.delivery.verify_media"),
                  patch.dict(os.environ, {"YT_UPLOAD_THUMBNAILS": "true"})):
                with self.assertRaisesRegex(ValueError, "thumbnail"):
                    deliver_brand(plan, folder, captures, proof, staging=staging, now=NOW, api=api, channel_id=CHANNEL)
                checkpoint_key = DAY, presentation_name("contifield")
                row, _ = staging.assets[checkpoint_key]
                staging.assets[checkpoint_key] = (row, b"changed")
                with self.assertRaisesRegex(ValueError, "digest"):
                    recover_brand(staging, api, "contifield", CHANNEL, NOW)
            self.assertEqual(3, len(staging.assets))
            staging.remove_verified.assert_not_called()
            api.videos().update.assert_not_called()

    def test_pre_checkpoint_staging_failure_does_not_pin_the_next_live_attempt(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            plan, captures, proof = fixture(folder, "contifield")
            events = []
            api, staging = mock_youtube(events), mock_staging(events)
            real_stage = staging.stage.side_effect

            def interrupted(day, name, path, label):
                if name.endswith("-short.mp4"):
                    raise OSError("test interruption")
                return real_stage(day, name, path, label)

            staging.stage.side_effect = interrupted
            modules = {"googleapiclient.http": SimpleNamespace(MediaFileUpload=Mock())}
            with patch.dict(sys.modules, modules), patch("scripts.brand_video.delivery.verify_media"):
                with self.assertRaisesRegex(OSError, "test interruption"):
                    deliver_brand(plan, folder, captures, proof, staging=staging, now=NOW, api=api, channel_id=CHANNEL)
                staging.stage_presentation.assert_not_called()
                api.videos().insert.assert_not_called()
                inactive_asset, = tuple(staging.assets)
                staging.stage.side_effect = real_stage
                (folder / "video" / "video.mp4").write_bytes(b"A fresh, independently verified live render")
                deliver_brand(plan, folder, captures, proof, staging=staging, now=NOW, api=api, channel_id=CHANNEL)
            self.assertEqual({inactive_asset}, set(staging.assets))

    def test_next_day_cleans_a_presentation_left_by_a_verified_public_pair(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            plan, captures, proof = fixture(folder, "contifield")
            events = []
            api, staging = mock_youtube(events), mock_staging(events)
            delete_checkpoint = staging.remove_presentation.side_effect
            staging.remove_presentation.side_effect = OSError("temporary checkpoint cleanup failure")
            modules = {"googleapiclient.http": SimpleNamespace(MediaFileUpload=Mock())}
            with patch.dict(sys.modules, modules), patch("scripts.brand_video.delivery.verify_media"):
                with self.assertRaisesRegex(OSError, "cleanup failure"):
                    deliver_brand(plan, folder, captures, proof, staging=staging, now=NOW, api=api, channel_id=CHANNEL)
                self.assertEqual({(DAY, presentation_name("contifield"))}, set(staging.assets))
                staging.remove_presentation.side_effect = delete_checkpoint
                self.assertIsNone(recover_brand(staging, api, "contifield", CHANNEL, NOW + timedelta(days=1)))
            self.assertEqual({}, staging.assets)
            self.assertEqual(2, api.videos().insert.call_count)

    def test_history_accepts_only_own_verified_public_or_private_sources(self):
        for brand, root, trailing in (("tenthcommerce", "p", "/"), ("mutualchapter", "dating-tips", "/"),
                                      ("glaciermodels", "journal", "")):
            with self.subTest(brand=brand):
                base = f"https://{brand}.com/{root}/"
                public, private = (base + path + trailing for path in ("public-source", "private-source"))
                rows = [
                    history_item("a" * 11, brand, public),
                    history_item("b" * 11, brand, private, privacy="private", upload="uploaded"),
                    history_item("c" * 11, brand, base + "foreign-channel" + trailing, channel=OTHER),
                    history_item("d" * 11, brand, base + "wrong-source" + trailing, expected_url=public),
                    history_item("e" * 11, brand, base + "failed-source" + trailing, upload="failed"),
                    history_item("f" * 11, brand, base + "unlisted-source" + trailing, privacy="unlisted"),
                    history_item("g" * 11, brand, base + "not-managed" + trailing, digest=False),
                    history_item("h" * 11, brand, base + "wrong-brand" + trailing, other_brand="contifield"),
                    history_item("i" * 11, brand, base + "invalid-day" + trailing, date_tag="20261243"),
                ]
                api = mock_youtube([])
                api.playlistItems().list.side_effect = None
                api.playlistItems().list.return_value = response(
                    {"items": [{"contentDetails": {"videoId": row["id"]}} for row in rows]})
                api.videos().list.side_effect = None
                api.videos().list.return_value = response({"items": rows})
                self.assertEqual({public, private}, recent_brand_sources(api, brand, CHANNEL))

    def test_playlist_pages_are_read_once_per_run_until_an_upload(self):
        from scripts.edition_video.publish import playlist_page
        api = mock_youtube([])
        api.playlistItems().list.side_effect = None
        api.playlistItems().list.return_value = response({"items": []})
        for _ in range(7):
            playlist_page(api, "UUx", None)
        self.assertEqual(1, api.playlistItems().list.call_count)
        forget_playlist_pages()
        playlist_page(api, "UUx", None)
        self.assertEqual(2, api.playlistItems().list.call_count)

    def test_history_has_a_five_page_bound_and_skips_demo_brands(self):
        forget_playlist_pages()
        api = mock_youtube([])
        api.playlistItems().list.side_effect = [response({"items": [], "nextPageToken": f"page{n}"}) for n in range(9)]
        self.assertEqual(set(), recent_brand_sources(api, "tenthcommerce", CHANNEL))
        self.assertEqual(5, api.playlistItems().list.call_count)
        api.reset_mock()
        self.assertEqual(set(), recent_brand_sources(api, "contifield", CHANNEL))
        api.channels.assert_not_called()


if __name__ == "__main__":
    unittest.main()
