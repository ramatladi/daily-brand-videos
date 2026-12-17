"""Provider-specific uploads, ownership checks and read-only delivery checks."""
import hashlib
import os
import re
from urllib.parse import urlsplit, unquote
from xml.etree import ElementTree

from .attribution import vimeo_description
from .common import Destination, identifier, setting
from .social import Bluesky, Mastodon, Tumblr
from .networks import Instagram, LinkedIn, Pinterest, Snapchat, Threads
from .http import allow, request, require

GRAPH = "https://graph.facebook.com/v27.0"
DM = "https://api.dailymotion.com/v2"
VIMEO = "https://api.vimeo.com"


def title_hash(title):
    return hashlib.sha256(" ".join(title.split()).casefold().encode()).hexdigest()


class Facebook(Destination):
    def check(self):
        self.token = setting("FACEBOOK_TOKEN")
        me = request("GET", GRAPH + "/me?fields=id", token=self.token)
        require(me.get("id") == self.target, "wrong-page-token")

    def upload(self, clip):
        meta = {"title": clip.title, "description": clip.description}
        if clip.kind == "short" and 3 <= clip.seconds <= 90:
            endpoint = f"{GRAPH}/{self.target}/video_reels"
            start = request("POST", endpoint, token=self.token, form={"upload_phase": "start"})
            uid = identifier(start["video_id"], r"[0-9]+")
            url = allow(start["upload_url"], "rupload.facebook.com")
            require(urlsplit(url).path.endswith("/" + uid), "unexpected-reel-session")
            reply = request("POST", url, raw=clip.path, headers={
                "Authorization": "OAuth " + self.token, "Content-Type": "application/octet-stream",
                "offset": "0", "file_size": str(clip.path.stat().st_size)})
            require(reply.get("success") is True, "reel-transfer-unconfirmed")
            posted = request("POST", endpoint, token=self.token,
                             form={**meta, "upload_phase": "finish", "video_state": "PUBLISHED", "video_id": uid})
            require(posted.get("success") is True, "reel-publish-unconfirmed")
        else:
            # Preserve the entire edit for Shorts longer than the documented Reels API limit.
            reply = request("POST", f"https://graph-video.facebook.com/v27.0/{self.target}/videos",
                            token=self.token, form={**meta, "published": "true"}, files={"source": clip.path})
            uid = identifier(reply.get("id"), r"[0-9]+")
        return {"id": uid}

    def verify(self, item):
        uid = identifier(item["id"], r"[0-9]+")
        result = request("GET", f"{GRAPH}/{uid}?fields=id,from,status", token=self.token)
        require(result.get("id") == uid and result["from"]["id"] == self.target, "wrong-video-owner")
        status = result["status"]
        require(status.get("video_status") != "error", "processing-error")
        if status.get("video_status") == "ready":
            public = status.get("publishing_phase", {}).get("status") == "complete"
            return {"state": "verified" if public else "processed", "url": f"https://www.facebook.com/watch/?v={uid}"}
        return {}


class Vimeo(Destination):
    def check(self):
        self.token = setting("VIMEO_TOKEN")
        me = request("GET", VIMEO + "/me?fields=uri", token=self.token)
        self.channel = f"/channels/{self.target}"
        response = request("GET", VIMEO + self.channel + "?fields=uri,user.uri", token=self.token)
        require(me.get("uri") and response.get("uri") == self.channel
                and response["user"]["uri"] == me["uri"], "wrong-vimeo-owner")

    def upload(self, clip):
        size = clip.path.stat().st_size
        video = request("POST", VIMEO + "/me/videos", token=self.token,
                        data={"upload": {"approach": "tus", "size": str(size)},
                              "name": clip.title, "description": vimeo_description(clip),
                              "privacy": {"view": "nobody", "embed": "private"}})
        uri = video["uri"]
        require(re.fullmatch(r"/videos/[0-9]+", uri), "invalid-vimeo-uri")
        url = allow(video["upload"]["upload_link"], ".vimeo.com", "vimeo.com")
        offset = 0
        with clip.path.open("rb") as fp:
            while chunk := fp.read(16 * 1024 * 1024):
                _, headers = request("PATCH", url, raw=chunk, with_headers=True, ok=(204,),
                                     headers={"Content-Type": "application/offset+octet-stream",
                                              "Upload-Offset": str(offset), "Tus-Resumable": "1.0.0"})
                offset += len(chunk)
                require(str(offset) == headers.get("Upload-Offset"), "tus-offset-mismatch")
        require(offset == size, "tus-size-mismatch")
        # Fail private if the channel cannot be assigned.
        request("PUT", VIMEO + self.channel + uri, token=self.token, ok=(204,))
        request("PATCH", VIMEO + uri, token=self.token, data={"privacy": {"view": "anybody", "embed": "private"}})
        return {"id": uri.split("/")[-1]}

    def verify(self, item):
        uid = identifier(item["id"], r"[0-9]+")
        video = request("GET", f"{VIMEO}{self.channel}/videos/{uid}?fields=uri,privacy.view,privacy.embed,transcode.status",
                        token=self.token)
        require(video["uri"] == "/videos/" + uid, "wrong-vimeo-video")
        status = video["transcode"]["status"]
        require(status != "error", "processing-error")
        if status == "complete" and video["privacy"]["view"] == "anybody":
            require(video["privacy"].get("embed") == "private", "vimeo-embedding-enabled")
            return {"state": "verified", "url": "https://vimeo.com/" + uid}
        return {}


class Dailymotion(Destination):
    def check(self):
        self.token = request("POST", "https://oauth2.dailymotion.com/v2/token", form={
            "grant_type": "client_credentials", "client_id": setting("DM_CLIENT_ID"),
            "client_secret": setting("DM_CLIENT_SECRET"),
            "scope": "account.read video.manage video.read"})["access_token"]
        profiles = request("GET", DM + "/me", token=self.token)["profiles"]
        require(any(v["profile_id"] == self.target for v in profiles), "wrong-dailymotion-profile")

    def upload(self, clip):
        session = request("POST", DM + "/files/upload_sessions", token=self.token)
        url = allow(session["upload_url"], ".dailymotion.com")
        uploaded = request("POST", url, files={"file": clip.path})
        source = allow(uploaded["url"], ".dailymotion.com")
        reply = request("POST", f"{DM}/profiles/{self.target}/videos", token=self.token,
                        data={"source": {"file_url": source}, "title": clip.title, "description": clip.description,
                              "is_for_kids": False, "visibility": "public"})
        return {"id": identifier(reply.get("video_id") or reply.get("id"))}

    def verify(self, item):
        uid = identifier(item["id"])
        video = request("GET", f"{DM}/videos/{uid}?fields=video_id,profile,visibility,is_published",
                        token=self.token)
        require(video["video_id"] == uid and video["profile"]["profile_id"] == self.target, "wrong-profile")
        if video.get("is_published") is True and video.get("visibility") == "public":
            return {"state": "verified", "url": "https://www.dailymotion.com/video/" + uid}
        return {}


class PeerTube(Destination):
    def check(self):
        # The origin is independently trusted by the operator, never supplied by an article or route.
        origin = setting("PEERTUBE_ORIGIN").rstrip("/")
        require(re.fullmatch(r"https://(?:[a-zA-Z0-9-]+\.)+[A-Za-z]{2,63}", origin), "bad-peertube-origin")
        self.api = origin + "/api/v1"
        self.token = os.getenv("SYNDICATION_PEERTUBE_TOKEN")
        if not self.token:
            refresh = setting("PEERTUBE_REFRESH")
            client = request("GET", self.api + "/oauth-clients/local")
            self.token = request("POST", self.api + "/users/token", form={
                "grant_type": "refresh_token", "refresh_token": refresh, "client_id": client["client_id"],
                "client_secret": client["client_secret"]})["access_token"]
        me = request("GET", self.api + "/users/me", token=self.token)
        require(any(str(c["id"]) == self.target for c in me["videoChannels"]), "wrong-peertube-channel")
        self.origin = origin

    def upload(self, clip):
        files = {"videofile": clip.path}
        if clip.thumb:
            files["thumbnailfile"] = clip.thumb
        result = request("POST", self.api + "/videos/upload", token=self.token, files=files,
                         form={"name": clip.title, "description": clip.description, "channelId": self.target,
                               "privacy": "1", "waitTranscoding": "true", "language": "en"})
        return {"id": identifier(result["video"]["uuid"], r"[0-9a-fA-F-]{36}")}

    def verify(self, item):
        uid = identifier(item["id"], r"[0-9a-fA-F-]{36}")
        result = request("GET", self.api + "/videos/" + uid, token=self.token)
        require(result["uuid"] == uid and str(result["channel"]["id"]) == self.target, "wrong-peertube-video")
        if result["privacy"]["id"] == 1 and result["state"]["id"] == 1:
            return {"state": "verified", "url": self.origin + "/videos/watch/" + uid}
        return {}


class Rumble(Destination):
    """Provisional partner contract. No implicit licence or default channel."""
    def check(self):
        self.token = setting("RUMBLE_TOKEN")
        self.licence = setting("RUMBLE_LICENSE")
        require(self.licence in {"0", "6"}, "unapproved-license")
        require(setting("RUMBLE_CONFIRMED_ID") == self.target, "unconfirmed-rumble-target")

    def upload(self, clip):
        files = {"video": clip.path}
        if clip.thumb:
            files["thumb"] = clip.thumb
        result = request("POST", "https://rumble.com/api/simple-upload.php", files=files, form={
            "access_token": self.token, "channel_id": self.target, "title": clip.title,
            "description": clip.description, "license_type": self.licence, "guid": clip.youtube})
        require(result.get("success") is True, "partner-upload-unconfirmed")
        receipt = {"id": identifier(result["video_id"])}
        url = result.get("url_monetized", "")
        if re.fullmatch(r"https://(?:www\.)?rumble\.com/[a-zA-Z0-9._-]+", url):
            receipt["url"] = url
        return receipt

    def verify(self, item):
        # A partner acknowledgement is not proof of a public, playable video.
        return {}


class Odysee(Destination):
    """Observe the official YouTube sync. A matching title alone is not proof."""
    def check(self):
        self.url = "https://odysee.com/$/rss/" + self.target

    def verify(self, item):
        feed = request("GET", self.url, as_bytes=True)
        require(b"<!DOCTYPE" not in feed.upper() and b"<!ENTITY" not in feed.upper(), "unexpected-feed")
        for entry in ElementTree.fromstring(feed).findall("./channel/item"):
            if title_hash(entry.findtext("title", "")) != item["title_hash"]:
                continue
            link = unquote(entry.findtext("link", ""))
            if not re.fullmatch(r"https://odysee\.com/" + re.escape(self.target) + r"/[\w.%-]+:[a-f0-9]+", link):
                continue
            desc = entry.findtext("description", "")
            matched = re.search(r"(?:youtu\.be/|youtube\.com/(?:watch\?v=|shorts/))" +
                                re.escape(item["youtube"]) + r"(?![\w-])", desc)
            return {"state": "verified" if matched else "title-match", "url": link}
        return {}


PROVIDERS = {"facebook": Facebook, "vimeo": Vimeo, "dailymotion": Dailymotion,
             "peertube": PeerTube, "rumble": Rumble, "odysee": Odysee,
             "instagram": Instagram, "threads": Threads, "linkedin": LinkedIn,
             "pinterest": Pinterest, "bluesky": Bluesky,
             "mastodon": Mastodon, "tumblr": Tumblr, "snapchat": Snapchat}
