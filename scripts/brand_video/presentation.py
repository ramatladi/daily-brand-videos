"""Persist the exact qualified brand presentation alongside its two live MP4s."""

import hashlib
import re
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlsplit

from scripts.edition_video.presentation import (
    CAPTIONS_LIMIT, MANIFEST_LIMIT, PRESENTATION_LIMIT, THUMBNAIL_LIMIT, VIDEO_LIMIT,
    CutPresentation, _decode_file, _encode_file, _json, _read_bounded, _read_object, _sha256,
)
from scripts.edition_video.publish import CHANNEL_ID, FORMATS
from scripts.edition_video.staging import DIGEST, file_digest


@dataclass(frozen=True)
class BrandPresentation:
    day: str
    brand: str
    channel_id: str
    key: str
    plan: dict
    cuts: dict[str, CutPresentation]


def presentation_name(brand):
    if not re.fullmatch(r"[a-z0-9]{3,20}", brand):
        raise ValueError("A known brand slug is required for a presentation")
    return f"{brand}-publish-presentation.json"


def source_key(plan, brand):
    source = plan.get("source")
    address = source.get("url", "") if isinstance(source, dict) else ""
    parsed = urlsplit(address)
    if (plan.get("brand") != brand or parsed.scheme != "https" or parsed.netloc != f"{brand}.com"
            or parsed.path in {"", "/"} or len(_json(plan)) > MANIFEST_LIMIT):
        raise ValueError("The saved brand plan must identify its original public source")
    return hashlib.sha256(address.encode()).hexdigest()[:16]


def publication_name(brand, key, kind, digest):
    if not DIGEST.fullmatch(digest):
        raise ValueError("The live brand video needs its SHA-256 digest")
    return f"{brand}-publish-{key}-{digest.removeprefix('sha256:')}-{kind}.mp4"


def label_for(plan, kind, thumbnail_sha, captions_sha):
    fields = [plan["source"], plan[kind], thumbnail_sha, captions_sha]
    return "gnf-package-" + _sha256(_json(fields))


def build_presentation(plan, directory, *, day, brand, channel_id):
    key = source_key(plan, brand)
    cuts = {}
    for kind in FORMATS:
        folder = directory / kind
        thumbnail = _read_bounded(folder / "thumbnail.jpg", THUMBNAIL_LIMIT)
        captions = _read_bounded(folder / "captions.srt", CAPTIONS_LIMIT)
        video = folder / "video.mp4"
        digest = file_digest(video)
        cuts[kind] = {
            "thumbnail": _encode_file(thumbnail), "captions": _encode_file(captions),
            "media": {"name": publication_name(brand, key, kind, digest), "size": video.stat().st_size,
                      "digest": digest, "label": label_for(plan, kind, _sha256(thumbnail), _sha256(captions))},
        }
    payload = _json({"version": 1, "day": day, "brand": brand, "channel_id": channel_id, "plan": plan, "cuts": cuts})
    return payload


def read_presentation(payload, *, day, brand, channel_id, digest=None):
    presentation_name(brand)
    if not CHANNEL_ID.fullmatch(channel_id) or date.fromisoformat(day).isoformat() != day:
        raise ValueError("The brand presentation requires a verified channel and calendar date")
    if (not isinstance(payload, bytes) or not 0 < len(payload) <= PRESENTATION_LIMIT
            or (digest is not None and _sha256(payload) != digest)):
        raise ValueError("The brand presentation does not match its bounded GitHub SHA-256 receipt")
    data = _read_object(payload)
    if (set(data) != {"version", "day", "brand", "channel_id", "plan", "cuts"}
            or type(data["version"]) is not int or data["version"] != 1 or
            (data["day"], data["brand"], data["channel_id"]) != (day, brand, channel_id)):
        raise ValueError("The brand presentation does not belong to this day and channel")
    plan = data["plan"]
    if not isinstance(plan, dict) or not isinstance(data["cuts"], dict) or set(data["cuts"]) != set(FORMATS):
        raise ValueError("The saved brand presentation must contain its source plan and both cuts")
    key = source_key(plan, brand)
    checked = {}
    for kind in FORMATS:
        section = data["cuts"][kind]
        if not isinstance(section, dict) or set(section) != {"thumbnail", "captions", "media"}:
            raise ValueError(f"The saved brand {kind} presentation is incomplete")
        thumbnail = _decode_file(section["thumbnail"], THUMBNAIL_LIMIT, f"{kind} thumbnail")
        captions = _decode_file(section["captions"], CAPTIONS_LIMIT, f"{kind} captions")
        if not thumbnail.startswith(b"\xff\xd8") or not thumbnail.endswith(b"\xff\xd9") or not captions.decode("utf-8").strip():
            raise ValueError(f"The saved brand {kind} lacks a JPEG thumbnail or timed captions")
        media = section["media"]
        label = label_for(plan, kind, _sha256(thumbnail), _sha256(captions))
        if (not isinstance(media, dict) or set(media) != {"name", "size", "digest", "label"}
                or type(media["size"]) is not int or not 0 < media["size"] < VIDEO_LIMIT
                or not isinstance(media["digest"], str)
                or media["name"] != publication_name(brand, key, kind, media["digest"])
                or media["label"] != label):
            raise ValueError(f"The saved brand {kind} does not match its exact video and presentation")
        checked[kind] = CutPresentation(thumbnail, captions, media["name"], media["size"], media["digest"], label)
    return BrandPresentation(day, brand, channel_id, key, plan, checked)


def restore_presentation(presentation, directory):
    for kind, cut in presentation.cuts.items():
        folder = directory / kind
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "thumbnail.jpg").write_bytes(cut.thumbnail)
        (folder / "captions.srt").write_bytes(cut.captions)
