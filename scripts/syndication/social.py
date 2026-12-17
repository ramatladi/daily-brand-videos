"""Direct, non-promoted video posts to independently authorised accounts."""
import json
import re
import time
from urllib.parse import urlencode, urlsplit

from .attribution import bluesky_text, tumblr_link
from .common import Destination, caption, identifier, setting, wait_for
from .http import allow, request, require
from .ledger import utc
from .media import encode

DECIMAL = r"[1-9][0-9]{0,24}"


class Mastodon(Destination):
    def check(self):
        self.origin = setting("MASTODON_ORIGIN").rstrip("/")
        require(re.fullmatch(r"https://(?:[a-z0-9-]+\.)+[a-z]{2,63}", self.origin), "bad-mastodon-origin")
        self.token = setting("MASTODON_TOKEN")
        self.api = self.origin + "/api/v1"
        me = request("GET", self.api + "/accounts/verify_credentials", token=self.token)
        require(me["id"] == self.target and not me.get("locked"), "wrong-or-restricted-mastodon-account")
        config = request("GET", self.origin + "/api/v2/instance")["configuration"]
        media = config["media_attachments"]
        require("video/mp4" in media["supported_mime_types"] and media["video_matrix_limit"] >= 720 * 1280
                and media.get("video_frame_rate_limit", 30) >= 30, "mastodon-video-unsupported")
        self.max_size = media["video_size_limit"]
        self.limit = min(500, config["statuses"]["max_characters"])

    def upload(self, clip):
        video = encode(clip, compact=True)
        require(video.stat().st_size <= self.max_size, "mastodon-size-limit")
        text = caption(clip, self.limit)
        media = request("POST", self.origin + "/api/v2/media", token=self.token,
                        files={"file": video}, form={"description": clip.title})
        mid = identifier(media["id"], DECIMAL)
        if not media.get("url"):
            def ready():
                status = request("GET", self.api + "/media/" + mid, token=self.token)
                return bool(status.get("url"))
            wait_for(ready, {True}, set())
        post = request("POST", self.api + "/statuses", token=self.token,
                       headers={"Idempotency-Key": f"video-{clip.youtube}"},
                       data={"status": text, "visibility": "public", "media_ids": [mid]})
        require(post["account"]["id"] == self.target, "wrong-mastodon-owner")
        return {"id": identifier(post["id"], DECIMAL)}

    def verify(self, item):
        uid = identifier(item["id"], DECIMAL)
        post = request("GET", self.api + "/statuses/" + uid)
        require(post["id"] == uid and post["account"]["id"] == self.target, "wrong-mastodon-post")
        if post["visibility"] == "public" and any(m["type"] == "video" and m["url"]
                                                 for m in post["media_attachments"]):
            return {"state": "verified", "url": allow(post["url"], urlsplit(self.origin).hostname)}
        return {}


class Bluesky(Destination):
    api = "https://bsky.social/xrpc/"

    def check(self):
        session = request("POST", self.api + "com.atproto.server.createSession",
                          data={"identifier": self.target, "password": setting("BLUESKY_APP_PASSWORD")})
        require(session["did"] == self.target and session.get("active", True), "wrong-bluesky-account")
        self.token = session["accessJwt"]
        account = request("GET", self.api + "com.atproto.server.getSession", token=self.token)
        require(account["did"] == self.target and account.get("emailConfirmed") is True,
                "bluesky-email-not-confirmed")

    def upload(self, clip):
        require(1 <= clip.seconds <= 300, "bluesky-duration")
        copy = bluesky_text(clip)
        video = encode(clip, compact=True)
        require(video.stat().st_size < 50_000_000, "bluesky-size")
        blob = request("POST", self.api + "com.atproto.repo.uploadBlob", token=self.token,
                       raw=video, headers={"Content-Type": "video/mp4"})["blob"]
        require(blob["mimeType"] == "video/mp4" and blob["size"] == video.stat().st_size, "wrong-bluesky-blob")
        collection = "app.bsky.feed.post"
        record = {"$type": collection, **copy, "createdAt": utc(), "langs": ["en"],
                  "embed": {"$type": "app.bsky.embed.video", "video": blob, "alt": clip.title,
                            "aspectRatio": {"width": 9, "height": 16} if clip.kind == "short"
                            else {"width": 16, "height": 9}}}
        result = request("POST", self.api + "com.atproto.repo.createRecord", token=self.token,
                         data={"repo": self.target, "collection": collection, "record": record})
        uri = result["uri"]
        key = identifier(uri.rsplit("/", 1)[-1])
        require(uri == f"at://{self.target}/{collection}/{key}", "wrong-bluesky-uri")
        return {"id": key}

    def verify(self, item):
        uid = identifier(item["id"])
        uri = f"at://{self.target}/app.bsky.feed.post/{uid}"
        response = request("GET", "https://public.api.bsky.app/xrpc/app.bsky.feed.getPosts?" +
                           urlencode({"uris": uri}))
        for post in response["posts"]:
            embed = post.get("embed", {})
            if (post["uri"] == uri and post["author"]["did"] == self.target and
                    embed.get("$type") == "app.bsky.embed.video#view" and embed.get("playlist")):
                return {"state": "verified", "url": f"https://bsky.app/profile/{self.target}/post/{uid}"}
        return {}


def public_blog(blog):
    # /user/info specifies public or private in blogs.type. Never infer public visibility.
    return (blog.get("type") == "public" and not blog.get("password_protected")
            and not blog.get("hidden") and not blog.get("is_private"))


class Tumblr(Destination):
    api = "https://api.tumblr.com/v2"

    def check(self):
        self.token = setting("TUMBLR_TOKEN")
        blogs = request("GET", self.api + "/user/info", token=self.token)["response"]["user"]["blogs"]
        require(any(b["name"] == self.target and b.get("admin") is True and public_blog(b)
                    for b in blogs), "wrong-tumblr-blog")
        self.posts = self.api + f"/blog/{self.target}.tumblr.com/posts"

    def upload(self, clip):
        video = encode(clip)
        width, height = (1080, 1920) if clip.kind == "short" else (1920, 1080)
        body = {"state": "published", "content": [
            {"type": "video", "media": {"type": "video/mp4", "identifier": "movie",
                                        "width": width, "height": height}},
            tumblr_link(clip), {"type": "text", "text": caption(clip, 4000)}]}
        reply = request("POST", self.posts, token=self.token, form={"json": json.dumps(body)},
                        files={"movie": video})
        return {"id": identifier(reply["response"]["id"], DECIMAL)}

    def verify(self, item):
        uid = identifier(item["id"], DECIMAL)
        for attempt in range(7):
            if attempt:
                time.sleep(10)
            post = request("GET", self.posts + "/" + uid, token=self.token)["response"]
            require(str(post["id"]) == uid and post["blog"]["name"] == self.target, "wrong-tumblr-post")
            if post.get("state") == "published" and any(b.get("type") == "video" for b in post["content"]):
                return {"state": "verified", "url": f"https://www.tumblr.com/{self.target}/{uid}"}
        return {}
