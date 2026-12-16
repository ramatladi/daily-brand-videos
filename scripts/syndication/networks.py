"""Organic social publishing. These adapters do not buy promotions or API credits."""
import base64
import os
import re
import secrets
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import quote, urlsplit

from .common import Destination, caption, identifier, setting, wait_for
from .http import allow, request, require
from .media import encode, fetchable
from .routes import PINTEREST_ACCOUNT

DECIMAL = r"[1-9][0-9]{0,24}"


class MetaVideo(Destination):
    def upload(self, clip):
        require(3 <= clip.seconds <= 300, "unsupported-meta-duration")
        with fetchable(encode(clip), clip) as link:
            form = {"video_url": link, **self.fields(clip)}
            created = request("POST", self.api + "/" + self.target + "/" + self.collection,
                              token=self.token, form=form)
            container = identifier(created["id"], DECIMAL)

            def status():
                return request("GET", f"{self.api}/{container}?fields={self.status_field}",
                               token=self.token)[self.status_field]
            wait_for(status, {"FINISHED"}, {"ERROR", "EXPIRED"}, attempts=36)
            post = request("POST", f"{self.api}/{self.target}/{self.collection}_publish", token=self.token,
                           form={"creation_id": container})
            return {"id": identifier(post["id"], DECIMAL)}

    def verify(self, item):
        uid = identifier(item["id"], DECIMAL)
        post = request("GET", self.api + "/" + uid + "?fields=id,username,media_type,permalink", token=self.token)
        require(post["id"] == uid and post["username"] == self.username, "wrong-meta-author")
        if post.get("media_type") == "VIDEO" and post.get("permalink"):
            return {"state": "verified", "url": allow(post["permalink"], *self.hosts)}
        return {}


class Instagram(MetaVideo):
    """A Page token bound to its linked professional Instagram account."""
    api = "https://graph.facebook.com/v27.0"
    collection = "media"
    status_field = "status_code"
    hosts = ("www.instagram.com", "instagram.com")

    def check(self):
        self.token = setting("INSTAGRAM_TOKEN")
        page = request("GET", self.api + "/me?fields=instagram_business_account%7Bid%2Cusername%7D",
                       token=self.token)
        account = page.get("instagram_business_account") or {}
        require(account.get("id") == self.target and account.get("username"), "wrong-instagram-profile")
        self.username = account["username"]

    def fields(self, clip):
        return {"media_type": "REELS", "share_to_feed": "true", "caption": caption(clip, 2150)}


class Threads(MetaVideo):
    api = "https://graph.threads.net/v1.0"
    collection = "threads"
    status_field = "status"
    hosts = ("www.threads.net", "threads.net", "www.threads.com", "threads.com")

    def check(self):
        self.token = setting("THREADS_TOKEN")
        me = request("GET", self.api + "/me?fields=id,username", token=self.token)
        require(me.get("id") == self.target and me.get("username"), "wrong-threads-profile")
        self.username = me["username"]

    def fields(self, clip):
        return {"media_type": "VIDEO", "text": caption(clip, 480)}


class Pinterest(Destination):
    api = "https://api.pinterest.com/v5"

    def check(self):
        self.token = setting("PINTEREST_TOKEN")
        account = request("GET", self.api + "/user_account", token=self.token)
        require(account.get("username") == PINTEREST_ACCOUNT, "wrong-pinterest-account")
        board = request("GET", self.api + "/boards/" + self.target, token=self.token)
        require(board["id"] == self.target and board["owner"]["username"] == account["username"]
                and board["privacy"] == "PUBLIC", "wrong-or-private-board")
        self.board_name = board.get("name")

    def upload(self, clip):
        require(clip.seconds >= 4, "pin-too-short")
        video = encode(clip)
        reg = request("POST", self.api + "/media", token=self.token, data={"media_type": "video"})
        uid = identifier(reg["media_id"], DECIMAL)
        host = allow(reg["upload_url"], "pinterest-media-upload.s3-accelerate.amazonaws.com",
                     "pinterest-media-upload.s3.amazonaws.com")
        fields = reg["upload_parameters"]
        require(fields.get("key") and fields.get("policy") and not fields.get("file"), "invalid-pin-upload")
        request("POST", host, form=fields, files={"file": video}, as_bytes=True, ok=(204, 201))

        def status():
            return request("GET", self.api + "/media/" + uid, token=self.token)["status"]
        wait_for(status, {"succeeded"}, {"failed"})
        media = {"source_type": "video_id", "media_id": uid}
        if clip.thumb and clip.thumb.stat().st_size <= 2_000_000:
            media.update(cover_image_content_type="image/jpeg",
                         cover_image_data=base64.b64encode(clip.thumb.read_bytes()).decode())
        else:
            media["cover_image_key_frame_time"] = 1
        post = request("POST", self.api + "/pins", token=self.token,
                       data={"board_id": self.target, "title": clip.title, "description": caption(clip, 490),
                             "link": "https://www.youtube.com/watch?v=" + clip.youtube, "media_source": media})
        return {"id": identifier(post["id"], DECIMAL)}

    def verify(self, item):
        uid = identifier(item["id"], DECIMAL)
        pin = request("GET", self.api + "/pins/" + uid, token=self.token)
        require(pin["id"] == uid and pin["board_id"] == self.target, "wrong-pin")
        if pin.get("media", {}).get("media_type") == "video" and pin.get("is_standard", True):
            return {"state": "verified", "url": f"https://www.pinterest.com/pin/{uid}/"}
        return {}


class LinkedIn(Destination):
    api = "https://api.linkedin.com/rest"

    def call(self, method, path, **kwargs):
        return request(method, self.api + path, headers=self.headers, token=self.token, **kwargs)

    def check(self):
        self.token = setting("LINKEDIN_TOKEN")
        self.headers = {"Linkedin-Version": "202609", "X-Restli-Protocol-Version": "2.0.0"}
        if self.target.startswith("urn:li:person:"):
            me = request("GET", "https://api.linkedin.com/v2/userinfo", token=self.token)
            require("urn:li:person:" + me["sub"] == self.target, "wrong-linkedin-member")
        else:
            roles = self.call("GET", "/organizationAcls?q=roleAssignee&state=APPROVED")
            require(any(r.get("organization", r.get("organizationTarget")) == self.target and
                        r["state"] == "APPROVED" and r["role"] in {"ADMINISTRATOR", "CONTENT_ADMIN"}
                        for r in roles["elements"]), "wrong-linkedin-organization")

    def upload(self, clip):
        video = encode(clip)
        size = video.stat().st_size
        session = self.call("POST", "/videos?action=initializeUpload", data={"initializeUploadRequest": {
            "owner": self.target, "fileSizeBytes": size, "uploadCaptions": False, "uploadThumbnail": False
        }})["value"]
        urn = identifier(session["video"], r"urn:li:video:[a-zA-Z0-9_-]{1,100}")
        parts = []
        with video.open("rb") as stream:
            for part in session["uploadInstructions"]:
                url = allow(part["uploadUrl"], "www.linkedin.com")
                require(urlsplit(url).path.startswith("/dms-uploads/"), "invalid-linkedin-upload")
                start, end = part["firstByte"], part["lastByte"]
                require(start == stream.tell() and start <= end < size and end - start < 16 * 1024 * 1024,
                        "wrong-video-part")
                _, headers = request("PUT", url, headers={"Content-Type": "application/octet-stream"},
                                     raw=stream.read(end - start + 1), as_bytes=True, with_headers=True)
                require(headers.get("ETag"), "missing-linkedin-part")
                parts.append(headers["ETag"])
            require(stream.tell() == size and parts, "incomplete-linkedin-upload")
        self.call("POST", "/videos?action=finalizeUpload", data={"finalizeUploadRequest": {
            "video": urn, "uploadToken": session["uploadToken"], "uploadedPartIds": parts}})

        def status():
            asset = self.call("GET", "/videos/" + quote(urn, safe=""))
            require(asset["id"] == urn and asset["owner"] == self.target, "wrong-linkedin-video")
            return asset["status"]
        wait_for(status, {"AVAILABLE"}, {"PROCESSING_FAILED"})
        _, headers = self.call("POST", "/posts", ok=(201,), with_headers=True, data={
            "author": self.target, "commentary": caption(clip, 2800), "visibility": "PUBLIC",
            "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [],
                             "thirdPartyDistributionChannels": []},
            "content": {"media": {"id": urn, "title": clip.title}}, "lifecycleState": "PUBLISHED",
            "isReshareDisabledByAuthor": False})
        return {"id": identifier(headers.get("x-restli-id"), r"urn:li:(?:share|ugcPost):[0-9]+"), "asset": urn}

    def verify(self, item):
        uid = identifier(item["id"], r"urn:li:(?:share|ugcPost):[0-9]+")
        post = self.call("GET", "/posts/" + quote(uid, safe=""))
        require(post["author"] == self.target and post["id"] == uid
                and post["content"]["media"]["id"] == item["asset"], "wrong-linkedin-post")
        if post["visibility"] == "PUBLIC" and post["lifecycleState"] == "PUBLISHED":
            return {"state": "verified", "url": f"https://www.linkedin.com/feed/update/{uid}/"}
        return {}


class Snapchat(Destination):
    """Spotlight only. No ads, boosts or other paid operations."""
    service = "https://businessapi.snapchat.com"

    def call(self, method, path, **kwargs):
        result = request(method, self.service + path, token=self.token, **kwargs)
        require(result.get("request_status") == "SUCCESS", "snapchat-request-failed")
        return result

    def check(self):
        require(setting("SNAPCHAT_CONFIRMED_ID") == self.target, "unconfirmed-snapchat-target")
        self.token = setting("SNAPCHAT_TOKEN")
        self.profile = "/v1/public_profiles/" + self.target
        self.call("GET", self.profile + "/spotlights?limit=1")

    def upload(self, clip):
        require(5 <= clip.seconds <= 300, "invalid-spotlight-duration")
        source = encode(clip)
        key, iv = secrets.token_bytes(32), secrets.token_bytes(16)
        with tempfile.TemporaryDirectory() as folder:
            encrypted = Path(folder) / "sealed.bin"
            subprocess.run(["openssl", "enc", "-aes-256-cbc", "-nosalt", "-e", "-in", str(source),
                            "-out", str(encrypted), "-K", key.hex(), "-iv", iv.hex()],
                           check=True, timeout=120, env={"PATH": os.environ["PATH"]}, stderr=subprocess.DEVNULL)
            session = self.call("POST", self.profile + "/media", data={
                "type": "VIDEO", "name": clip.youtube + ".mp4", "key": base64.b64encode(key).decode(),
                "iv": base64.b64encode(iv).decode()})
            mid = identifier(session["media_id"])
            for path in (session["add_path"], session["finalize_path"]):
                require(re.fullmatch(r"(?:/[a-z]{2,8})?" + re.escape(self.profile + "/media/" + mid +
                                                                  "/multipart-upload"), path),
                        "wrong-snapchat-session")
            chunk = Path(folder) / "part.mp4"
            number = 0
            with encrypted.open("rb") as stream:
                while data := stream.read(32 * 1024 * 1024):
                    number += 1
                    chunk.write_bytes(data)
                    self.call("POST", session["add_path"], form={"action": "ADD", "part_number": number},
                              files={"file": chunk})
            self.call("POST", session["finalize_path"], form={"action": "FINALIZE"}, files={})
        result = self.call("POST", self.profile + "/spotlights",
                           data={"media_id": mid, "locale": "en_US", "description": clip.title})
        return {"id": identifier(result["spotlight_id"], r"[a-zA-Z0-9_-]{1,200}")}

    def verify(self, item):
        uid = identifier(item["id"], r"[a-zA-Z0-9_-]{1,200}")
        result = self.call("GET", self.profile + "/spotlights/" + uid)
        for obj in result["spotlights"]:
            post = obj.get("spotlight") or {}
            if post.get("id") == uid and post.get("profile_id") == self.target and post.get("status") == "LIVE":
                return {"state": "verified", "url": f"https://www.snapchat.com/spotlight/{uid}"}
        return {}
