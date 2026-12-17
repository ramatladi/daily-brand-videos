import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock, patch

from .deliver import Clip
from .http import Failure, allow, multipart, request
from .providers import Facebook, Vimeo, Dailymotion, PeerTube, Rumble, Odysee, title_hash


class Requests(unittest.TestCase):
    def test_untrusted_redirects(self):
        for url in ("http://vimeo.com", "https://vimeo.com.bad.org/upload", "https://vimeo.com@bad.org/",
                    "https://user:password@api.vimeo.com/", "https://files.vimeo.com:444/upload"):
            with self.assertRaises(Failure):
                allow(url, "vimeo.com", ".vimeo.com")

    def test_streamed_multipart_length(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "video.mp4"
            file.write_bytes(b"M" * (1024 * 1024 + 19))
            parts, headers = multipart({"title": "São Paulo"}, {"file": file})
            chunks = list(parts)
            self.assertLessEqual(max(map(len, chunks)), 1024 * 1024)
            self.assertEqual(sum(map(len, chunks)), int(headers["Content-Length"]))
            self.assertIn(b'filename="video.mp4"', b"".join(chunks))

    @patch("scripts.syndication.http.time.sleep")
    @patch("scripts.syndication.http.http.client.HTTPSConnection")
    def test_retry_reads_never_replay_writes(self, connect, sleep):
        connection = connect.return_value
        response = MagicMock(status=200)
        response.read.return_value = b'{"ok":true}'
        connection.getresponse.side_effect = [TimeoutError(), response, TimeoutError(), response]
        self.assertEqual(request("GET", "https://test.invalid/info"), {"ok": True})
        with self.assertRaises(Failure):
            request("POST", "https://test.invalid/videos", data={})
        self.assertEqual(connection.request.call_count, 3)
        self.assertEqual(sleep.call_count, 1)


class UploadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "short.mp4"
        path.write_bytes(b"abc")
        self.clip = Clip(path, None, "short", "sample", 35, "abcdefghi01", "Cape Town news", "Credits", "a" * 64, "ZA")
        creds = patch.dict(os.environ, {"SYNDICATION_FACEBOOK_TOKEN": "test", "SYNDICATION_VIMEO_TOKEN": "test",
            "SYNDICATION_DM_CLIENT_ID": "test", "SYNDICATION_DM_CLIENT_SECRET": "test",
            "SYNDICATION_PEERTUBE_ORIGIN": "https://video.example.org", "SYNDICATION_PEERTUBE_TOKEN": "test",
            "SYNDICATION_RUMBLE_TOKEN": "test", "SYNDICATION_RUMBLE_CONFIRMED_ID": "44",
            "SYNDICATION_RUMBLE_LICENSE": "0"}, clear=True)
        creds.start()
        self.addCleanup(creds.stop)
        fake = patch("scripts.syndication.providers.request")
        self.request = fake.start()
        self.addCleanup(fake.stop)

    def test_facebook_reels_and_longer_edits(self):
        self.request.side_effect = [{"id": "44"}, {"video_id": "12",
            "upload_url": "https://rupload.facebook.com/video-upload/v27.0/12"}, {"success": True},
            {"success": True}, {"id": "13"}, {"id": "14"}, {"id": "14", "from": {"id": "44"},
            "status": {"video_status": "ready", "publishing_phase": {"status": "complete"}}}]
        fb = Facebook("44")
        fb.check()
        self.assertEqual(fb.upload(self.clip)["id"], "12")
        self.assertEqual(self.request.call_args.kwargs["form"]["video_state"], "PUBLISHED")
        self.assertEqual(fb.upload(replace(self.clip, seconds=120))["id"], "13")
        self.assertIn("/44/videos", self.request.call_args.args[1])
        self.assertEqual(fb.upload(replace(self.clip, kind="video"))["id"], "14")
        self.assertEqual(fb.verify({"id": "14"})["state"], "verified")

    def test_target_mismatches(self):
        self.request.side_effect = [{"id": "4"}, {"uri": "/users/one"},
                                    {"uri": "/channels/44", "user": {"uri": "/users/two"}},
                                    {"access_token": "test"}, {"profiles": []}, {"videoChannels": []}]
        for client in (Facebook("44"), Vimeo("44"), Dailymotion("x44"), PeerTube("44"), Rumble("99")):
            with self.assertRaises(Failure):
                client.check()
        self.assertFalse(any("files" in c.kwargs for c in self.request.call_args_list))

    def test_vimeo_private_first_assign_then_publish(self):
        self.request.side_effect = [{"uri": "/users/1"}, {"uri": "/channels/44", "user": {"uri": "/users/1"}},
            {"uri": "/videos/77", "upload": {"upload_link": "https://files.tus.vimeo.com/example"}},
            ({}, {"Upload-Offset": "3"}), {}, {}, {"uri": "/videos/77", "transcode": {"status": "complete"},
                                                    "privacy": {"view": "anybody", "embed": "private"}}]
        v = Vimeo("44")
        v.check()
        result = v.upload(self.clip)
        calls = self.request.call_args_list
        self.assertEqual(calls[2].kwargs["data"]["privacy"]["view"], "nobody")
        self.assertIn("globalnewsflix.com/za/?utm_source=vimeo", calls[2].kwargs["data"]["description"])
        self.assertNotIn("token", calls[3].kwargs)
        self.assertTrue(calls[4].args[1].endswith("/channels/44/videos/77"))
        self.assertEqual(calls[5].kwargs["data"]["privacy"]["view"], "anybody")
        for idx in (2, 5):
            self.assertEqual(calls[idx].kwargs["data"]["privacy"]["embed"], "private")
        self.assertEqual(v.verify(result)["state"], "verified")
        self.request.side_effect = [{"uri": "/videos/77", "transcode": {"status": "complete"},
                                     "privacy": {"view": "anybody", "embed": "public"}}]
        with self.assertRaisesRegex(Failure, "vimeo-embedding-enabled"):
            v.verify(result)

    def test_vimeo_offset_mismatch_stays_private(self):
        v = Vimeo("44")
        v.token = "test"
        self.request.side_effect = [{"uri": "/videos/77", "upload": {"upload_link": "https://files.vimeo.com/v"}},
                                    ({}, {"Upload-Offset": "0"})]
        with self.assertRaises(Failure):
            v.upload(self.clip)
        self.assertEqual(2, self.request.call_count)

    def test_dailymotion_private_key_access_and_public_video(self):
        self.request.side_effect = [{"access_token": "test"}, {"profiles": [{"profile_id": "x44"}]},
            {"upload_url": "https://upload-1.dailymotion.com/example"},
            {"url": "https://upload-1.dailymotion.com/files/example"}, {"video_id": "x12"},
            {"video_id": "x12", "profile": {"profile_id": "x44"}, "is_published": True, "visibility": "public"}]
        api = Dailymotion("x44")
        api.check()
        item = api.upload(self.clip)
        self.assertTrue(self.request.call_args.args[1].endswith("/profiles/x44/videos"))
        self.assertNotIn("token", self.request.call_args_list[3].kwargs)
        self.assertEqual("verified", api.verify(item)["state"])

    def test_peertube_checks_channel_and_transcoding(self):
        uid = "a1234567-b111-c222-d333-123456789012"
        self.request.side_effect = [{"videoChannels": [{"id": 44}]}, {"video": {"uuid": uid}},
                                    {"uuid": uid, "channel": {"id": 44}, "privacy": {"id": 1}, "state": {"id": 1}}]
        api = PeerTube("44")
        api.check()
        item = api.upload(self.clip)
        self.assertEqual("44", self.request.call_args.kwargs["form"]["channelId"])
        self.assertEqual(self.clip.path, self.request.call_args.kwargs["files"]["videofile"])
        self.assertEqual(api.verify(item)["state"], "verified")

    def test_rumble_require_partner_and_explicit_license(self):
        api = Rumble("44")
        with patch.dict(os.environ, {"SYNDICATION_RUMBLE_LICENSE": ""}), self.assertRaises(Failure):
            api.check()
        with patch.dict(os.environ, {"SYNDICATION_RUMBLE_LICENSE": "1"}), self.assertRaises(Failure):
            api.check()
        api.check()
        self.request.return_value = {"success": True, "video_id": "v012abc"}
        item = api.upload(self.clip)
        self.assertEqual(self.request.call_args.kwargs["form"]["guid"], self.clip.youtube)
        self.assertEqual(self.request.call_args.kwargs["form"]["channel_id"], "44")
        self.assertEqual(api.verify(item), {})

    def test_odysee_native_sync_requires_corroboration(self):
        api = Odysee("@news:3")
        api.check()
        item = {"title_hash": title_hash(self.clip.title), "youtube": self.clip.youtube}
        feed = ('<rss><channel><item><title>Cape Town news</title><link>https://odysee.com/@news:3/item:a</link>'
                '<description>{}</description></item></channel></rss>')
        self.request.return_value = feed.format("").encode()
        self.assertEqual(api.verify(item)["state"], "title-match")
        self.request.return_value = feed.format("https://youtu.be/" + self.clip.youtube).encode()
        self.assertEqual(api.verify(item)["state"], "verified")
        self.assertTrue(all(c.args[0] == "GET" for c in self.request.call_args_list))
        self.request.return_value = b"<!DOCTYPE doc>"
        with self.assertRaises(Failure):
            api.verify(item)
