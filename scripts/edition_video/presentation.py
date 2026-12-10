"""Snapshot both cuts' published presentation alongside their expected MP4 receipts."""

import base64
import hashlib
import json
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlsplit

from .publish import CHANNEL_ID, FORMATS
from .source import ARTICLE, EDITION_NAMES, site_url
from .staging import DIGEST, edition_asset_name, file_digest


VERSION = 1
MANIFEST_LIMIT = 256 * 1024
THUMBNAIL_LIMIT = 2 * 1024 ** 2
CAPTIONS_LIMIT = 256 * 1024
PRESENTATION_LIMIT = 7 * 1024 ** 2
VIDEO_LIMIT = 2 * 1024 ** 3


@dataclass(frozen=True)
class CutPresentation:
    thumbnail: bytes
    captions: bytes
    name: str
    size: int
    digest: str
    label: str


@dataclass(frozen=True)
class Presentation:
    day: str
    edition: str
    article_id: str
    channel_id: str | None
    manifest: bytes
    cuts: dict[str, CutPresentation]
    digest: str


def presentation_name(edition):
    if not isinstance(edition, str) or edition not in EDITION_NAMES:
        raise ValueError("A known Global Newsflix edition is required for a presentation")
    return f"globalnewsflix-{edition.lower()}-publish-presentation.json"


def _route(day, edition, channel_id):
    presentation_name(edition)
    if not isinstance(day, str) or len(day) != 10 or date.fromisoformat(day).isoformat() != day:
        raise ValueError("The presentation needs a calendar date in YYYY-MM-DD format")
    if channel_id is not None and (not isinstance(channel_id, str) or not CHANNEL_ID.fullmatch(channel_id)):
        raise ValueError("The presentation needs the verified edition channel ID")


def _sha256(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate presentation field {key}")
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError(f"Non-finite presentation value {value}")


def _read_object(data):
    try:
        result = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_pairs, parse_constant=_reject_constant)
    except (UnicodeError, RecursionError) as error:
        raise ValueError("The presentation must be UTF-8 JSON") from error
    if not isinstance(result, dict):
        raise ValueError("The presentation needs JSON objects for its records")
    return result


def _read_bounded(path, limit):
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if not 0 < len(data) <= limit:
        raise ValueError(f"The prepared {path.name} is empty or exceeds its bounded size")
    return data


def _decode_file(value, limit, name):
    if not isinstance(value, str) or not 0 < len(value) <= 4 * ((limit + 2) // 3):
        raise ValueError(f"Invalid encoded {name} size")
    try:
        body = base64.b64decode(value, validate=True)
    except ValueError as error:
        raise ValueError(f"The saved {name} is not valid base64") from error
    if not 0 < len(body) <= limit:
        raise ValueError(f"The saved {name} is empty or exceeds its bounded size")
    return body


def _encode_file(value):
    return base64.b64encode(value).decode("ascii")


def _manifest(data, edition):
    manifest = _read_object(data)
    article = site_url(manifest.get("article_url"))
    match = ARTICLE.fullmatch(urlsplit(article).path) if article else None
    credit = manifest.get("image_credit")
    metadata = manifest.get("metadata")
    editorial = manifest.get("editorial")
    source_sha = manifest.get("source_content_sha256")
    photo_sha = editorial.get("photo_sha256") if isinstance(editorial, dict) else None
    if (manifest.get("edition") != edition or article != manifest.get("article_url")
            or not match or match[1] != manifest.get("article_id") or urlsplit(article).query
            or not site_url(manifest.get("image_url")) or not isinstance(credit, str) or not credit.strip()
            or not all(isinstance(sha, str) and DIGEST.fullmatch("sha256:" + sha) for sha in (source_sha, photo_sha))
            or not isinstance(metadata, dict) or set(metadata) != set(FORMATS)):
        raise ValueError("The saved manifest must identify the original illustrated edition article and both cuts")
    for value in metadata.values():
        if (not isinstance(value, dict)
                or not all(isinstance(value.get(key), str) and value[key].strip() for key in ("title", "description"))
                or manifest["article_url"] not in value["description"]
                or not isinstance(value.get("tags"), list) or not all(isinstance(tag, str) for tag in value["tags"])):
            raise ValueError("The saved manifest needs source-linked title, description and tags for both cuts")
    return manifest


def _label(manifest, kind, thumbnail_digest, captions_digest):
    fields = [manifest["article_url"], manifest["image_url"], manifest["image_credit"],
              manifest["metadata"][kind], thumbnail_digest, captions_digest]
    return "gnf-package-" + _sha256(_json(fields))


def package_label(manifest, directory, kind):
    """Calculate the unchanged staging label from this cut's presentation files."""
    return _label(manifest, kind, file_digest(directory / kind / "thumbnail.jpg"),
                  file_digest(directory / kind / "captions.srt"))


def build_presentation(directory, *, day, edition, channel_id=None):
    """Build one deterministic sidecar from an already QA-checked local pair."""
    _route(day, edition, channel_id)
    original = _read_bounded(directory / "manifest.json", MANIFEST_LIMIT)
    manifest = _manifest(original, edition)
    article_id = manifest["article_id"]
    cuts = {}
    for kind in FORMATS:
        folder = directory / kind
        video = folder / "video.mp4"
        size = video.stat().st_size
        if not 0 < size < VIDEO_LIMIT:
            raise ValueError(f"The prepared {kind} MP4 is empty or exceeds the GitHub staging size limit")
        thumbnail = _read_bounded(folder / "thumbnail.jpg", THUMBNAIL_LIMIT)
        captions = _read_bounded(folder / "captions.srt", CAPTIONS_LIMIT)
        cuts[kind] = {"thumbnail": _encode_file(thumbnail), "captions": _encode_file(captions), "media": {
            "name": edition_asset_name(edition, article_id, kind, publishing=True), "size": size,
            "digest": file_digest(video), "label": _label(manifest, kind, _sha256(thumbnail), _sha256(captions)),
        }}
    payload = _json({"version": VERSION, "day": day, "edition": edition, "article_id": article_id, "channel_id": channel_id,
                     "manifest": _encode_file(original), "cuts": cuts})
    read_presentation(payload, day=day, edition=edition, channel_id=channel_id)
    return payload


def read_presentation(payload, *, day, edition, article_id=None, channel_id=None, digest=None):
    """Verify an immutable pair and its exact original presentation bytes."""
    _route(day, edition, channel_id)
    if not isinstance(payload, bytes) or not 0 < len(payload) <= PRESENTATION_LIMIT:
        raise ValueError("The presentation JSON is empty or exceeds its bounded size")
    actual_digest = _sha256(payload)
    if digest is not None and actual_digest != digest:
        raise ValueError("The presentation JSON did not match its verified SHA-256 receipt")
    value = _read_object(payload)
    if (set(value) != {"version", "day", "edition", "article_id", "channel_id", "manifest", "cuts"}
            or type(value["version"]) is not int or value["version"] != VERSION
            or value["day"] != day or value["edition"] != edition):
        raise ValueError("The saved presentation does not match the requested edition, date or version")
    if value["channel_id"] != channel_id:
        raise ValueError("The saved presentation does not match the verified edition channel ID")
    original = _decode_file(value["manifest"], MANIFEST_LIMIT, "manifest")
    manifest = _manifest(original, edition)
    source = manifest["article_id"]
    if value["article_id"] != source or (article_id is not None and article_id != source):
        raise ValueError("The presentation does not identify the original staged article")
    cuts = value["cuts"]
    if not isinstance(cuts, dict) or set(cuts) != set(FORMATS):
        raise ValueError("The saved presentation must contain one long video and one Short")
    checked = {}
    for kind in FORMATS:
        cut = cuts[kind]
        if not isinstance(cut, dict) or set(cut) != {"thumbnail", "captions", "media"}:
            raise ValueError(f"The saved {kind} presentation is incomplete")
        thumbnail = _decode_file(cut["thumbnail"], THUMBNAIL_LIMIT, f"{kind} thumbnail")
        captions = _decode_file(cut["captions"], CAPTIONS_LIMIT, f"{kind} captions")
        if not thumbnail.startswith(b"\xff\xd8") or not thumbnail.endswith(b"\xff\xd9"):
            raise ValueError(f"The saved {kind} thumbnail needs JPEG bytes")
        try:
            if not captions.decode("utf-8").strip():
                raise ValueError(f"The saved {kind} captions are empty")
        except UnicodeError as error:
            raise ValueError(f"The saved {kind} captions must be UTF-8") from error
        media = cut["media"]
        label = _label(manifest, kind, _sha256(thumbnail), _sha256(captions))
        if (not isinstance(media, dict) or set(media) != {"name", "size", "digest", "label"}
                or media["name"] != edition_asset_name(edition, source, kind, publishing=True)
                or type(media["size"]) is not int or not 0 < media["size"] < VIDEO_LIMIT
                or not isinstance(media["digest"], str) or not DIGEST.fullmatch(media["digest"])
                or media["label"] != label):
            raise ValueError(f"The saved {kind} media receipt does not match its exact presentation")
        checked[kind] = CutPresentation(thumbnail, captions, media["name"], media["size"], media["digest"], label)
    return Presentation(day, edition, source, channel_id, original, checked, actual_digest)


def verify_receipts(presentation, tickets, *, require_complete=True):
    """Bind actual Release receipts to the pair; cleanup can check the surviving subset."""
    if (not isinstance(tickets, dict) or set(tickets).difference(FORMATS)
            or (require_complete and set(tickets) != set(FORMATS))):
        raise ValueError("Only the original matched GitHub receipts for both cuts may be used")
    for kind, ticket in tickets.items():
        cut = presentation.cuts[kind]
        if (not isinstance(ticket, dict) or type(ticket.get("id")) is not int or ticket["id"] < 1
                or ticket.get("day") != presentation.day or ticket.get("name") != cut.name
                or type(ticket.get("size")) is not int or ticket["size"] != cut.size
                or ticket.get("digest") != cut.digest or ticket.get("label") != cut.label):
            raise ValueError(f"The staged GitHub {kind} receipt does not match the saved presentation")
    if len(tickets) == len(FORMATS) and tickets["video"]["id"] == tickets["short"]["id"]:
        raise ValueError("Both cuts must have distinct GitHub release asset IDs")


def restore_presentation(presentation, directory):
    """Recreate only verified presentation inputs in an attempt's temporary directory."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "manifest.json").write_bytes(presentation.manifest)
    for kind in FORMATS:
        cut = presentation.cuts[kind]
        folder = directory / kind
        folder.mkdir(exist_ok=True)
        (folder / "thumbnail.jpg").write_bytes(cut.thumbnail)
        (folder / "captions.srt").write_bytes(cut.captions)
