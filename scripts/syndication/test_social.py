"""Contract tests with mocked remote services and a real local FFmpeg conversion."""
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

import yaml

from .common import caption
from .deliver import Clip, upload_clip
from .http import Failure, multipart
from .media import REPO, encode, fetchable
from .networks import Instagram, LinkedIn, Pinterest, Snapchat, Threads
from .providers import PROVIDERS
from .social import Bluesky, Mastodon, Telegram, Tumblr

DID = "did:plc:" + "a" * 24
SNAP = "01234567-89ab-cdef-1234-567890abcdef"
ENV = {k: "sample" for k in ("INSTAGRAM_TOKEN", "THREADS_TOKEN", "TUMBLR_TOKEN", "LINKEDIN_TOKEN",
                            "SNAPCHAT_TOKEN", "PINTEREST_TOKEN", "MASTODON_TOKEN", "BLUESKY_APP_PASSWORD")}
ENV.update(TELEGRAM_BOT_TOKEN="123:abc", SNAPCHAT_CONFIRMED_ID=SNAP, MASTODON_ORIGIN="https://social.example")


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "short.mp4"
        path.write_bytes(b"sample")
        self.clip = Clip(path, None, "short", "slot", 95, "abcdefghi01", "Local report", "Image sources", "1"*64)
        self.env = patch.dict(os.environ, {"SYNDICATION_"+k: v for k, v in ENV.items()})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.http = Mock()
        for mod in ("networks", "social"):
            for attr, value in (("request", self.http), ("encode", Mock(return_value=path))):
                handle = patch("scripts.syndication." + mod + "." + attr, value)
                handle.start()
                self.addCleanup(handle.stop)

    def test_no_paid_api_or_private_tiktok_fallback(self):
        self.assertFalse({"x", "twitter", "metricool", "tiktok"} & PROVIDERS.keys())
        self.assertEqual(len(PROVIDERS), 15)
        for stem in ("v3-daily", "v3-news", "v3-brands", "syndication-reconcile"):
            workflow = yaml.safe_load(Path(".github/workflows/" + stem + ".yml").read_text())
            for job in workflow["jobs"].values():
                self.assertEqual(job["runs-on"], "ubuntu-latest")
                for step in job["steps"]:
                    env = step.get("env", {})
                    wanted = {"SYNDICATION_" + k for k in ENV}
                    if "scripts.syndication.deliver" in step.get("run", ""):
                        self.assertLessEqual(wanted, env.keys())
                        for name in wanted:
                            self.assertEqual(env[name], "$" + "{{ secrets." + name + " }}")
                    else:
                        self.assertFalse(wanted & env.keys())

    def test_all_new_destinations_reject_mismatched_access(self):
        for client, replies in [
                (Instagram("45"), [{"instagram_business_account": {"id": "46"}}]),
                (Threads("45"), [{"id": "46"}]),
                (LinkedIn("urn:li:person:45"), [{"sub": "46"}]),
                (LinkedIn("urn:li:organization:45"), [{"elements": []}]),
                (Pinterest("45"), [{"username": "a"}, {"id": "45", "owner": {"username": "b"}}]),
                (Telegram("-100123456"), [{"id": 34}, {"type": "group"}]),
                (Mastodon("45"), [{"id": "46"}]),
                (Tumblr("news"), [{"response": {"user": {"blogs": []}}}]),
                (Bluesky(DID), [{"did": "did:plc:wrong"}]),
                (Snapchat("wrong"), [])]:
            with self.subTest(dest=type(client).__name__):
                self.http.side_effect = replies
                with self.assertRaises(Failure):
                    client.check()
        self.assertFalse(any("files" in call.kwargs for call in self.http.call_args_list))

    @patch("scripts.syndication.networks.fetchable")
    def test_meta_waits_for_success_then_publishes_to_matching_profile(self, hosted):
        for cls, profile, field, host in [(Instagram, {"instagram_business_account": {"id":"45","username":"a"}},
                                          "status_code", "www.instagram.com"),
                                         (Threads, {"id": "45", "username": "a"}, "status", "www.threads.com")]:
            hosted.return_value = nullcontext("https://example.org/media.mp4")
            client = cls("45")
            link = "https://" + host + "/video"
            self.http.side_effect = [profile, {"id": "5"}, {field: "FINISHED"}, {"id": "6"},
                                     {"id": "6", "media_type":"VIDEO", "username":"a", "permalink":link}]
            client.check()
            result = client.upload(self.clip)
            self.assertEqual(self.http.call_args.kwargs["form"], {"creation_id":"5"})
            self.assertEqual(client.verify(result), {"state": "verified", "url": link})
            self.http.side_effect = [{"id":"7"}, {field:"ERROR"}]
            with self.assertRaisesRegex(Failure, "media-rejected"):
                client.upload(self.clip)
            self.assertEqual(self.http.call_args.args[0], "GET")

    def test_pinterest_signatures_are_only_sent_to_pinterest_bucket(self):
        client = Pinterest("11")
        begin = {"media_id":"12", "upload_url":"https://pinterest-media-upload.s3-accelerate.amazonaws.com/",
                 "upload_parameters":{"key":"file", "policy":"signed"}}
        self.http.side_effect = [{"username":"org"}, {"id":"11","privacy":"PUBLIC","owner":{"username":"org"}},
                                 begin, b"", {"status":"succeeded"}, {"id":"13"},
                                 {"id":"13","board_id":"11","media":{"media_type":"video"}}]
        client.check()
        self.assertEqual(client.verify(client.upload(self.clip))["url"], "https://www.pinterest.com/pin/13/")
        self.assertNotIn("token", self.http.call_args_list[3].kwargs)
        self.http.side_effect = [{**begin,"upload_url":"https://attacker.example/"}]
        with self.assertRaises(Failure):
            client.upload(self.clip)

    def test_linkedin_validates_chunks_before_publishing(self):
        owner, video, uid = "urn:li:organization:34", "urn:li:video:demo", "urn:li:ugcPost:56"
        client = LinkedIn(owner)
        part = {"firstByte":0, "lastByte":5, "uploadUrl":"https://www.linkedin.com/dms-uploads/abc"}
        session = {"value": {"video":video, "uploadToken":"", "uploadInstructions":[part]}}
        self.http.side_effect = [{"elements":[{"role":"ADMINISTRATOR","organization":owner,"state":"APPROVED"}]},
                                 session, (b"",{"ETag":"one"}), {}, {"owner":owner,"id":video,"status":"AVAILABLE"},
                                 ({},{"x-restli-id":uid}), {"id":uid, "author":owner, "visibility":"PUBLIC",
                                 "content":{"media":{"id":video}}, "lifecycleState":"PUBLISHED"}]
        client.check()
        self.assertEqual(client.verify(client.upload(self.clip))["state"], "verified")
        self.assertEqual(self.http.call_args_list[2].kwargs["raw"], b"sample")
        self.assertNotIn("token", self.http.call_args_list[2].kwargs)
        part["firstByte"] = 1
        self.http.side_effect = [session]
        with self.assertRaisesRegex(Failure, "wrong-video-part"):
            client.upload(self.clip)

    def test_snapchat_only_verifies_live_spotlight(self):
        client = Snapchat(SNAP)
        base = "/us/v1/public_profiles/" + SNAP + "/media/abc/multipart-upload"
        ok = {"request_status":"SUCCESS"}
        current = {"id":"film","profile_id":SNAP,"status":"SUBMITTED"}
        posts = {**ok, "spotlights":[{"spotlight":current}]}
        self.http.side_effect = [ok, {**ok, "add_path":base, "finalize_path":base, "media_id":"abc"},
                                 ok, ok, {**ok,"spotlight_id":"film"}, posts, posts]
        client.check()
        result = client.upload(self.clip)
        self.assertEqual(client.verify(result), {})
        current["status"]="LIVE"
        self.assertEqual(client.verify(result)["state"],"verified")
        self.assertEqual(self.http.call_args_list[2].kwargs["form"], {"action":"ADD","part_number":1})

    def test_telegram_bot_must_be_admin_and_capable_of_posting(self):
        def result(value):
            return {"ok":True,"result":value}
        client = Telegram("-100123456")
        chat = {"type":"channel", "id":-100123456, "username":"daily_news"}
        auth = [result({"id":12}), result(chat)]
        member = {"status":"administrator", "user":{"id":12}}
        self.http.side_effect = [*auth, result(member)]
        with self.assertRaisesRegex(Failure, "telegram-posting"):
            client.check()
        self.http.side_effect = [*auth,result({**member,"can_post_messages":True}),
                                 result({"chat":chat,"video":{"file_id":"token"},"message_id":23}),
                                 b'<div data-post="daily_news/23"><a class="tgme_widget_message_video">']
        client.check()
        published = client.upload(self.clip)
        self.assertEqual(published, {"id":"23"})
        self.assertNotIn("allow_paid_broadcast", self.http.call_args.kwargs["form"])
        self.assertEqual(client.verify(published)["url"], "https://t.me/daily_news/23")

    def test_mastodon_waits_for_media_and_uses_idempotency_key(self):
        config = {"media_attachments":{"supported_mime_types":["video/mp4"],"video_matrix_limit":1200000,
                                      "video_size_limit":10}, "statuses":{"max_characters":500}}
        post = {"account":{"id":"10"},"id":"7","visibility":"public","media_attachments":[{"type":"video","url":"ok"}],
                "url":"https://social.example/@demo/7"}
        client = Mastodon("10")
        self.http.side_effect = [{"id":"10"},{"configuration":config},{"id":"30"},{"url":"ok"},post,post]
        client.check()
        self.assertEqual(client.verify(client.upload(self.clip))["url"],post["url"])
        self.assertEqual(self.http.call_args_list[4].kwargs["headers"]["Idempotency-Key"],"video-abcdefghi01")

    def test_bluesky_checks_identity_blob_and_rendered_video(self):
        client = Bluesky(DID)
        uri = f"at://{DID}/app.bsky.feed.post/k1"
        post = {"uri":uri,"author":{"did":DID},"embed":{"$type":"app.bsky.embed.video#view","playlist":"ok"}}
        self.http.side_effect = [{"did":DID,"accessJwt":"session"},{"did":DID,"emailConfirmed":True},
                                 {"blob":{"mimeType":"video/mp4","size":6}},{"uri":uri},{"posts":[]},{"posts":[post]}]
        client.check()
        result = client.upload(self.clip)
        self.assertEqual(client.verify(result),{})
        self.assertEqual(client.verify(result)["state"],"verified")

    def test_tumblr_attaches_native_video_using_json_content_type(self):
        client = Tumblr("news")
        self.http.side_effect = [{"response":{"user":{"blogs":[{"name":"news","admin":True}]}}},
                                 {"response":{"id":"23"}}, {"response":{"id":"23","state":"published",
                                 "blog":{"name":"news"},"content":[{"type":"video"}]}}]
        client.check()
        item = client.upload(self.clip)
        args = self.http.call_args.kwargs
        raw = b"".join(multipart(args["form"],args["files"])[0])
        self.assertIn(b'Content-Type: application/json',raw)
        self.assertIn(b'"identifier": "movie"',raw)
        self.assertEqual(client.verify(item)["state"],"verified")

    def test_hold_without_cutting_or_reserving_an_overlength_clip(self):
        store = Mock(key="GB")
        store.reserve.return_value = {}
        client = Mock(target=DID)
        upload_clip(replace(self.clip, seconds=196.4), store, {"bluesky":client})
        store.reserve.assert_called_once_with(replace(self.clip,seconds=196.4),{})
        client.upload.assert_not_called()
        self.assertIn("abcdefghi01",caption(replace(self.clip,description="x"*5000),290))

    @patch.dict(os.environ, {"GH_TOKEN":"token","GITHUB_REF":"refs/heads/main","GITHUB_REPOSITORY":REPO})
    @patch("scripts.syndication.media.request")
    def test_staging_cleanup_on_rejected_video_never_deletes_an_original(self, send):
        def answer(method, url, **kwargs):
            if method == "GET":
                return {"tag_name":url.rsplit("/",1)[-1], "id":5, "draft":False, "prerelease":True}
            if method == "POST":
                return {"name":url.split("name=")[1], "id":987, "browser_download_url":"https://other.example"}
            return {}
        send.side_effect = answer
        with self.assertRaisesRegex(Failure,"staging-transfer"):
            with fetchable(self.clip.path,self.clip):
                self.fail("Unexpected URL")
        self.assertEqual(send.call_args.args,("DELETE",f"https://api.github.com/repos/{REPO}/releases/assets/987"))

    def test_actual_ffmpeg_orientation_duration_audio_and_cached_copy(self):
        for kind, compact, dims in (("short",True,(720,1280)),("video",False,(1920,1080))):
            p = self.clip.path
            subprocess.run(["ffmpeg","-loglevel","error","-y","-f","lavfi","-i","color=size=128x72:rate=30",
                            "-f","lavfi","-i","anullsrc=r=48000:cl=stereo","-t","0.6",
                            "-c:v","libx264","-c:a","aac",str(p)],check=True)
            clip = replace(self.clip,kind=kind,seconds=0.6)
            raw = p.read_bytes()
            out = encode(clip,compact=compact)
            data = json.loads(subprocess.check_output(["ffprobe","-loglevel","error","-show_streams","-of","json",str(out)]))
            self.assertEqual((data["streams"][0]["width"],data["streams"][0]["height"]),dims)
            self.assertEqual(data["streams"][1]["codec_name"],"aac")
            self.assertEqual(p.read_bytes(),raw)
            self.assertEqual(encode(clip,compact=compact),out)
