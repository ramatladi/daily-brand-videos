"""Verify that an original staged edition cut agrees with a current candidate."""

import json
import math
import re
import subprocess
from pathlib import Path

import numpy as np

from .publish import FORMATS, clean_text


SIZES = {"video": (1280, 720), "short": (720, 1280)}
CHAPTER = re.compile(r"(?:(\d+):)?([0-5]?\d):([0-5]\d) (\S[^\n]*)\Z")
TILE = 6


def narrative(description):
    """Strip a valid generated chapter timeline, preserving all reporting text."""
    plain = clean_text(description).replace("\r\n", "\n")
    blocks = plain.split("\n\n")
    chapter_labels = ()
    for index, block in enumerate(blocks):
        rows = [CHAPTER.fullmatch(line) for line in block.splitlines()]
        if len(rows) < 3 or not all(rows):
            continue
        starts = [int(row[1] or 0) * 3600 + int(row[2]) * 60 + int(row[3]) for row in rows]
        if starts[0] != 0 or any(b <= a for a, b in zip(starts, starts[1:])):
            continue
        if chapter_labels:
            raise ValueError("The existing description contains multiple chapter timelines")
        chapter_labels = tuple(row[4] for row in rows)
        blocks[index] = ""
    return "\n\n".join(block for block in blocks if block), chapter_labels


def verify_metadata(expected, actual, kind, source_url):
    title = clean_text(expected.get("title"))
    description = clean_text(expected.get("description"))
    uploaded = clean_text(actual.get("description"))
    if (not title or title != clean_text(actual.get("title")) or not source_url
            or source_url not in description or source_url not in uploaded):
        raise ValueError(f"The original {kind} title or linked source does not match the current edition")
    if kind == "video":
        expected_text, expected_chapters = narrative(description)
        uploaded_text, uploaded_chapters = narrative(uploaded)
        same_chapters = not (expected_chapters and uploaded_chapters) or expected_chapters == uploaded_chapters
        if expected_text == uploaded_text and same_chapters:
            return
    elif description == uploaded:
        return
    raise ValueError(f"The original {kind} reporting description does not match the current edition")


def command(*args):
    try:
        return subprocess.run(args, capture_output=True, check=True, timeout=90).stdout
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError("FFmpeg could not verify the original and candidate edition media") from error


def format_duration(path, kind):
    probe = json.loads(command("ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)))
    tracks = probe.get("streams", [])
    picture = [track for track in tracks if track.get("codec_type") == "video"]
    sound = [track for track in tracks if track.get("codec_type") == "audio"]
    duration = float(probe.get("format", {}).get("duration", 0))
    if (len(picture) != 1 or len(sound) != 1 or picture[0].get("codec_name") != "h264"
            or sound[0].get("codec_name") != "aac"
            or (picture[0].get("width"), picture[0].get("height")) != SIZES[kind]
            or not math.isfinite(duration) or duration <= 0 or (kind == "short" and duration > 60)):
        raise ValueError(f"The original or candidate {kind} lacks the expected media format")
    return duration


def same_frame(first, second):
    delta = np.abs(first.astype(np.int16) - second)
    height, width, colors = delta.shape
    tiles = delta.reshape(height // TILE, TILE, width // TILE, TILE, colors)
    # Check small regions as well as the whole frame so changed digits or words
    # cannot be hidden by a large matching background.
    return delta.mean() <= 0.85 and tiles.mean(axis=(1, 3, 4)).max() <= 8


def keyframe_scenes(path, kind):
    # Every static reporting card starts with a keyframe in the edition render.
    info = json.loads(command("ffprobe", "-v", "error", "-skip_frame", "nokey", "-select_streams", "v:0",
                              "-show_frames", "-show_entries", "frame=best_effort_timestamp_time", "-of", "json", str(path)))
    times = [float(frame["best_effort_timestamp_time"]) for frame in info.get("frames", [])]
    if not times or not all(math.isfinite(time) for time in times) or any(b <= a for a, b in zip(times, times[1:])):
        raise ValueError(f"The {kind} scene chronology could not be verified")
    width, height = (480, 270) if kind == "video" else (270, 480)
    raw = command("ffmpeg", "-hide_banner", "-loglevel", "error", "-skip_frame", "nokey", "-i", str(path),
                  "-map", "0:v:0", "-vf", f"scale={width}:{height}:flags=area", "-fps_mode", "passthrough",
                  "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1")
    if len(raw) != len(times) * width * height * 3:
        raise ValueError(f"The decoded {kind} did not contain all verified scene frames")
    frames = np.frombuffer(raw, dtype=np.uint8).reshape(len(times), height, width, 3)
    scenes = []
    for time, frame in zip(times, frames, strict=True):
        if not scenes or not same_frame(scenes[-1][1], frame):
            scenes.append((time - times[0], frame.copy()))
    return scenes


def verify_legacy_pair(candidate_dir, staged_paths, found, manifest):
    """Raise ValueError unless both original cuts match the validated candidate.

    Callers independently verify exact YouTube IDs, source and media digest tags,
    processing, and the current source article and image. Scene agreement does
    not establish exact native caption timings.
    """
    if set(staged_paths) != set(FORMATS) or set(found) != set(FORMATS):
        raise ValueError("The original staged edition video and Short are both required")
    for kind in FORMATS:
        verify_metadata(manifest["metadata"][kind], found[kind]["snippet"], kind, manifest["article_url"])
        original = Path(staged_paths[kind])
        candidate = Path(candidate_dir) / kind / "video.mp4"
        if abs(format_duration(original, kind) - format_duration(candidate, kind)) > 0.5:
            raise ValueError(f"The original {kind} duration does not match the current edition")
        archived = keyframe_scenes(original, kind)
        rebuilt = keyframe_scenes(candidate, kind)
        if len(archived) != len(rebuilt) or any(
            abs(start - rebuilt_start) > 0.5 or not same_frame(frame, rebuilt_frame)
            for (start, frame), (rebuilt_start, rebuilt_frame) in zip(archived, rebuilt)
        ):
            raise ValueError(f"The original {kind} visible reporting does not match the current edition")
