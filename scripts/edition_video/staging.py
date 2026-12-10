"""Stage rendered MP4s as GitHub Release assets and clear only verified uploads."""

import hashlib
import json
import re
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


REPO = "ramatladi/daily-brand-videos"
API = f"https://api.github.com/repos/{REPO}"
RELEASE_UPLOAD = f"https://uploads.github.com/repos/{REPO}/releases"
ASSET_NAME = re.compile(r"[a-z0-9][a-z0-9.-]{0,180}\.mp4\Z")
DAY = re.compile(r"\d{4}-\d{2}-\d{2}\Z")


class Staging:
    def __init__(self, token):
        if not token:
            raise ValueError("A GitHub credential with write access to the video staging repository is required")
        self.headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                        "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "daily-brand-videos"}

    def request(self, url, method="GET", data=None, content_type="application/json", size=None):
        headers = {**self.headers, "Content-Type": content_type}
        if size is not None:
            headers["Content-Length"] = str(size)
        request = Request(url, method=method, data=data, headers=headers)
        with urlopen(request, timeout=180) as response:
            data = response.read(6_000_000)
        return json.loads(data) if data else None

    def daily_release(self, day):
        if not DAY.fullmatch(day):
            raise ValueError("Expected the staging date in YYYY-MM-DD format")
        tag = f"staging-{day}"
        by_tag = f"{API}/releases/tags/{tag}"
        try:
            return self.request(by_tag)
        except HTTPError as error:
            if error.code != 404:
                raise
        body = json.dumps({"tag_name": tag, "name": f"YouTube staging {day}",
                           "body": "Video files are removed once their YouTube uploads are verified.",
                           "prerelease": True, "make_latest": "false"}).encode("utf-8")
        try:
            return self.request(f"{API}/releases", "POST", body)
        except HTTPError as error:
            if error.code != 422:
                raise
            return self.request(by_tag)

    def stage(self, day, name, path):
        if not ASSET_NAME.fullmatch(name):
            raise ValueError("Invalid staging filename")
        with path.open("rb") as source:
            digest = "sha256:" + hashlib.file_digest(source, "sha256").hexdigest()
        size = path.stat().st_size
        if not 0 < size < 2 * 1024 ** 3:
            raise ValueError("The video does not meet the GitHub Release asset size limit")
        release = self.daily_release(day)
        asset = next((row for row in release.get("assets", []) if row["name"] == name), None)
        if asset is None:
            with path.open("rb") as source:
                url = f"{RELEASE_UPLOAD}/{int(release['id'])}/assets?{urlencode({'name': name})}"
                asset = self.request(url, "POST", source, "video/mp4", size)
        if asset.get("state") != "uploaded" or asset.get("size") != size or asset.get("digest") != digest:
            raise ValueError("The staged GitHub asset did not match the rendered video")
        return {"id": asset["id"], "name": name, "digest": digest, "url": asset["browser_download_url"]}

    def remove_verified(self, ticket, video, channel_id):
        if video.get("snippet", {}).get("channelId") != channel_id or video.get("status", {}).get("uploadStatus") != "processed":
            return False
        url = f"{API}/releases/assets/{int(ticket['id'])}"
        try:
            asset = self.request(url)
        except HTTPError as error:
            if error.code == 404:
                return True
            raise
        if asset.get("name") != ticket["name"] or asset.get("digest") != ticket["digest"]:
            raise ValueError("The GitHub asset changed before cleanup")
        self.request(url, "DELETE")
        return True
