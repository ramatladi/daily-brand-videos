"""Stage rendered MP4s as GitHub Release assets and clear only verified uploads."""

import hashlib
import json
import re
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


REPO = "ramatladi/daily-brand-videos"
API = f"https://api.github.com/repos/{REPO}"
RELEASE_UPLOAD = f"https://uploads.github.com/repos/{REPO}/releases"
ASSET_NAME = re.compile(r"[a-z0-9][a-z0-9.-]{0,180}\.mp4\Z")
DAY = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
DIGEST = re.compile(r"sha256:([a-f0-9]{64})\Z")
EDITION_TAG = re.compile(r"gnf-edition-([a-z]{2})-(\d{4})(\d{2})(\d{2})-(video|short)\Z")
SOURCE_TAG = re.compile(r"gnf-source-([a-f0-9]{16})\Z")
PACKAGE_LABEL = re.compile(r"gnf-package-sha256:([a-f0-9]{64})\Z")
PRESENTATION_NAME = re.compile(
    r"(?:globalnewsflix-[a-z]{2}|tenthcommerce|contifield|frontier36|mutualchapter|glaciermodels|nunagaming)"
    r"-publish-presentation\.json\Z"
)


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class PublicDownloads(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if target.scheme != "https" or target.netloc not in {
            "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com",
            "github-releases.githubusercontent.com",
        }:
            raise ValueError("GitHub staging media redirected outside the trusted download hosts")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def file_digest(path):
    with path.open("rb") as source:
        return "sha256:" + hashlib.file_digest(source, "sha256").hexdigest()


def digest_tag(ticket):
    match = DIGEST.fullmatch(ticket.get("digest", ""))
    if not match:
        raise ValueError("The GitHub staging receipt is missing its verified SHA-256")
    return "gnf-sha256-" + match[1]


def edition_asset_name(edition, story_id, kind, *, publishing=False):
    namespace = "-publish" if publishing else ""
    return f"globalnewsflix-{edition.lower()}-{story_id}{namespace}-{kind}.mp4"


class Staging:
    def __init__(self, token):
        if not token:
            raise ValueError("A GitHub credential with write access to the video staging repository is required")
        self.headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                        "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "daily-brand-videos"}

    def request(self, url, method="GET", data=None, content_type="application/json", size=None):
        target = urlsplit(url)
        if (target.scheme != "https" or target.netloc not in {"api.github.com", "uploads.github.com"}
                or not target.path.startswith(f"/repos/{REPO}/releases")):
            raise ValueError("GitHub media staging is restricted to this repository's releases")
        headers = {**self.headers, "Content-Type": content_type}
        if size is not None:
            headers["Content-Length"] = str(size)
        request = Request(url, method=method, data=data, headers=headers)
        with build_opener(NoRedirects()).open(request, timeout=180) as response:
            data = response.read(6_000_000)
        return json.loads(data) if data else None

    def lookup_release(self, day):
        if not DAY.fullmatch(day):
            raise ValueError("Expected the staging date in YYYY-MM-DD format")
        tag = f"staging-{day}"
        try:
            return self.request(f"{API}/releases/tags/{tag}")
        except HTTPError as error:
            if error.code != 404:
                raise
        return None

    def daily_release(self, day):
        if release := self.lookup_release(day):
            return release
        tag = f"staging-{day}"
        body = json.dumps({"tag_name": tag, "name": f"YouTube staging {day}",
                           "body": "Video files are removed once their YouTube uploads are verified.",
                           "prerelease": True, "make_latest": "false"}).encode("utf-8")
        try:
            return self.request(f"{API}/releases", "POST", body)
        except HTTPError as error:
            if error.code != 422:
                raise
            return self.request(f"{API}/releases/tags/{tag}")

    def find_tickets(self, day, edition, *, publishing=False):
        """Discover either publication assets or previews for a known daily edition."""
        if not re.fullmatch(r"[A-Z]{2}", edition):
            raise ValueError("Expected a two-character edition code")
        release = self.lookup_release(day)
        namespace = "-publish" if publishing else ""
        pattern = re.compile(rf"globalnewsflix-{edition.lower()}-([a-f0-9]{{16}}){namespace}-(video|short)\.mp4\Z")
        result = {}
        for asset in (release or {}).get("assets", []):
            match = pattern.fullmatch(asset["name"])
            if match and asset.get("state") == "uploaded":
                tickets = result.setdefault(match[1], {})
                if match[2] in tickets:
                    raise ValueError("Multiple GitHub staging assets match a daily edition cut")
                tickets[match[2]] = self.receipt(asset, asset["name"], day)
                digest_tag(tickets[match[2]])
        return result

    def find_presentation(self, day, name):
        if not PRESENTATION_NAME.fullmatch(name):
            raise ValueError("Invalid edition presentation filename")
        release = self.lookup_release(day)
        for asset in (release or {}).get("assets", []):
            if asset["name"] == name and asset.get("state") == "uploaded":
                return self.receipt(asset, name, day)
        return None

    @staticmethod
    def receipt(asset, name, day):
        return {"id": asset["id"], "name": name, "day": day, "digest": asset["digest"],
                "url": asset["browser_download_url"], "size": asset["size"], "label": asset.get("label")}

    def restore(self, ticket, path, label):
        if not PACKAGE_LABEL.fullmatch(label) or ticket.get("label") != label:
            raise ValueError("The prepared captions, thumbnail or metadata changed after staging")
        self.download_verified(ticket, path)

    def download_verified(self, ticket, path):
        target = urlsplit(ticket["url"])
        expected = f"/{REPO}/releases/download/staging-{ticket['day']}/{ticket['name']}"
        if target.scheme != "https" or target.netloc != "github.com" or target.path != expected or target.query or target.fragment:
            raise ValueError("The published GitHub download does not match the staging receipt")
        size = ticket["size"]
        if not 0 < size < 2 * 1024 ** 3:
            raise ValueError("The staged GitHub asset has an invalid size")
        temporary = path.with_suffix(".download")
        try:
            count = 0
            with build_opener(PublicDownloads()).open(ticket["url"], timeout=180) as response, temporary.open("wb") as out:
                while block := response.read(1024 * 1024):
                    count += len(block)
                    if count > size:
                        raise ValueError("The GitHub download exceeded its verified size")
                    out.write(block)
            if count != size or file_digest(temporary) != ticket["digest"]:
                raise ValueError("The GitHub download did not match its verified SHA-256")
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)

    def stage(self, day, name, path, label=None):
        if not ASSET_NAME.fullmatch(name):
            raise ValueError("Invalid staging filename")
        if label is not None and not PACKAGE_LABEL.fullmatch(label):
            raise ValueError("Invalid staging package label")
        if not 0 < path.stat().st_size < 2 * 1024 ** 3:
            raise ValueError("The video does not meet the GitHub Release asset size limit")
        return self._stage_asset(day, name, path, "video/mp4", label)

    def stage_presentation(self, day, name, path):
        if not PRESENTATION_NAME.fullmatch(name) or not 0 < path.stat().st_size <= 7 * 1024 ** 2:
            raise ValueError("Invalid edition presentation asset")
        return self._stage_asset(day, name, path, "application/json", None)

    def _stage_asset(self, day, name, path, content_type, label):
        digest = file_digest(path)
        size = path.stat().st_size
        release = self.daily_release(day)
        asset = next((row for row in release.get("assets", []) if row["name"] == name), None)
        if asset is None:
            try:
                with path.open("rb") as source:
                    params = {"name": name}
                    if label:
                        params["label"] = label
                    url = f"{RELEASE_UPLOAD}/{int(release['id'])}/assets?{urlencode(params)}"
                    asset = self.request(url, "POST", source, content_type, size)
            except HTTPError as error:
                if error.code != 422:
                    raise
                # A concurrent request or an ambiguous previous response may have created the same asset.
                latest = self.daily_release(day)
                asset = next((row for row in latest.get("assets", []) if row["name"] == name), None)
                if asset is None:
                    raise
        if (asset.get("state") != "uploaded" or asset.get("size") != size or asset.get("digest") != digest
                or (label and asset.get("label") not in {None, "", label})):
            raise ValueError("The staged GitHub asset did not match the rendered video")
        return self.receipt(asset, name, day)

    def remove_processed_upload(self, ticket, video, channel_id, video_id, publication_tag, source_tag):
        edition = EDITION_TAG.fullmatch(publication_tag)
        source = SOURCE_TAG.fullmatch(source_tag)
        if not edition or not source:
            raise ValueError("Invalid daily edition or source tag for GitHub cleanup")
        day = f"{edition[2]}-{edition[3]}-{edition[4]}"
        names = {edition_asset_name(edition[1], source[1], edition[5], publishing=mode) for mode in (False, True)}
        if ticket.get("name") not in names or ticket.get("day") != day:
            return False
        status = video.get("status", {})
        tags = set(video.get("snippet", {}).get("tags", []))
        expected = {digest_tag(ticket), publication_tag, source_tag}
        if (video.get("id") != video_id or status.get("privacyStatus") != "public"
                or video.get("processingDetails", {}).get("processingStatus") != "succeeded"
                or not expected.issubset(tags)):
            return False
        return self.remove_verified(ticket, video, channel_id)

    def remove_verified(self, ticket, video, channel_id):
        if video.get("snippet", {}).get("channelId") != channel_id or video.get("status", {}).get("uploadStatus") != "processed":
            return False
        return self._remove_asset(ticket)

    def remove_presentation(self, ticket):
        if not PRESENTATION_NAME.fullmatch(ticket.get("name", "")):
            raise ValueError("Invalid edition presentation receipt")
        return self._remove_asset(ticket)

    def _remove_asset(self, ticket):
        url = f"{API}/releases/assets/{int(ticket['id'])}"
        try:
            asset = self.request(url)
        except HTTPError as error:
            if error.code == 404:
                return True
            raise
        if asset.get("name") != ticket["name"] or asset.get("digest") != ticket["digest"]:
            raise ValueError("The GitHub asset changed before cleanup")
        try:
            self.request(url, "DELETE")
        except HTTPError as error:
            if error.code != 404:
                raise
        return True
