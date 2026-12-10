import hashlib
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from .delivery import DEMO_BRANDS, HANDLES, authorize_brand, deliver_brand, recover_brand, verify_capture
from scripts.edition_video.staging import file_digest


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
    for kind in IDS:
        path = folder / kind
        path.mkdir()
        (path / "video.mp4").write_bytes(kind.encode())
        (path / "thumbnail.jpg").write_bytes(b"thumbnail")
        (path / "captions.srt").write_bytes(b"timed captions")
        cuts[kind] = (recording, [frame], hero)
        plan[kind] = {"title": f"{brand} {kind}", "description": f"See actual usage.\n\n{source_url}",
                      "tags": [brand], "beats": [{"evidence": "result"}]}
    if brand in DEMO_BRANDS:
        proof = {kind: {"brand": brand, "date": DAY, "qa": {"capture_verified": True},
                        "source": {"url": source_url, "image": hero.name, "observed": {"scored_moves": 2, "peak_score": 100}},
                        "capture": {"recording": recording.name, "frames": {"result": frame}}} for kind in IDS}
    elif brand == "tenthcommerce":
        facts = [{"label": key, "value": "listed"} for key in ("Processor", "Memory", "Storage")]
        plan["source"]["facts"] = facts
        proof = {"verified": True, "source_url": source_url, "facts": facts, "footage": str(recording), "stills": [str(hero)]}
    else:
        sha = hashlib.sha256(hero.read_bytes()).hexdigest()
        image_url = f"https://{brand}.com/published-photo.jpg"
        plan["source"].update(image=image_url, image_details={"sha256": sha})
        proof = {"verified": True, "source_url": image_url, "sha256": sha, "image": str(hero)}
        cuts = {kind: (None, [None], hero) for kind in IDS}
    return plan, cuts, proof


def response(data):
    return Mock(execute=Mock(return_value=data))


def mock_youtube(events, *, owner=CHANNEL, own_handle=CHANNEL, thumb_success=True):
    api = Mock()
    records = {}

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
        records[video_id] = {"id": video_id, "snippet": {"channelId": owner, "tags": tags},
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
        return response({"items": [{"default": "thumbnail"}] if thumb_success else []})

    api.channels().list.side_effect = channels
    api.playlistItems().list.side_effect = uploaded
    api.videos().list.side_effect = videos
    api.videos().insert.side_effect = insert
    api.videos().update.side_effect = update
    api.thumbnails().set.side_effect = thumbnail
    return api


def mock_staging(events):
    staging = Mock()
    staging.lookup_release.return_value = None

    def stage(day, name, path, label):
        events.append(("stage", name))
        return {"name": name, "day": day, "digest": file_digest(path), "url": "https://example.com/" + name, "label": label}

    def remove(ticket, video, channel):
        events.append(("cleanup", ticket["name"]))
        return video["status"]["privacyStatus"] == "public" and video["snippet"]["channelId"] == channel

    staging.stage.side_effect = stage
    staging.remove_verified.side_effect = remove
    return staging


class DeliveryTest(unittest.TestCase):
    def test_every_brand_is_proof_gated_and_uses_its_exact_youtube_handle(self):
        for brand, handle in HANDLES.items():
            with self.subTest(brand=brand), tempfile.TemporaryDirectory() as temp:
                folder = Path(temp)
                plan, captures, proof = fixture(folder, brand)
                events = []
                api, staging = mock_youtube(events), mock_staging(events)
                modules = {"googleapiclient.http": SimpleNamespace(MediaFileUpload=Mock())}
                with patch.dict(sys.modules, modules), patch("scripts.brand_video.delivery.verify_media"):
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

    def test_thumbnail_failure_holds_both_uploads_private_and_preserves_assets(self):
        with tempfile.TemporaryDirectory() as temp:
            events = []
            folder = Path(temp)
            plan, captures, proof = fixture(folder, "contifield")
            api, staging = mock_youtube(events, thumb_success=False), mock_staging(events)
            modules = {"googleapiclient.http": SimpleNamespace(MediaFileUpload=Mock())}
            with patch.dict(sys.modules, modules), patch("scripts.brand_video.delivery.verify_media"):
                with self.assertRaisesRegex(ValueError, "did not acknowledge"):
                    deliver_brand(plan, folder, captures, proof, staging=staging, now=NOW, api=api, channel_id=CHANNEL)
            self.assertEqual(2, staging.stage.call_count)
            staging.remove_verified.assert_not_called()
            api.videos().update.assert_not_called()


if __name__ == "__main__":
    unittest.main()
