"""Render an edition's regular video, Short and thumbnails from one published story."""

import argparse
import hashlib
import io
import json
import math
import subprocess
import textwrap
from pathlib import Path
from urllib.request import urlopen

from PIL import Image, ImageDraw, ImageFont, ImageOps

from .editorial import make_metadata, plan_story, source_fingerprint, verify_plan, words
from .source import EDITION_NAMES, fetch, get_story, get_story_by_id


VOICE = "af_heart"
SIZES = {"video": (1280, 720), "short": (720, 1280)}
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
MODEL_FILES = ("kokoro-v1.0.onnx", "voices-v1.0.bin")


def speech_assets(directory):
    directory.mkdir(parents=True, exist_ok=True)
    for name in MODEL_FILES:
        path = directory / name
        if path.is_file():
            continue
        url = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/" + name
        pending = path.with_suffix(".download")
        with urlopen(url, timeout=75) as response, pending.open("wb") as output:
            while chunk := response.read(1024 * 1024):
                output.write(chunk)
        pending.replace(path)
    return tuple(str(directory / name) for name in MODEL_FILES)


def copy_for(story, reviewed):
    if story.language.split("-")[0].lower() == "en":
        return story.title, story.synopsis, story.paragraphs
    if not reviewed or reviewed.get("article_id") != story.id or reviewed.get("edition") != story.country:
        raise ValueError(f"{story.country} needs an English script for article {story.id}")
    if reviewed.get("machine_translation") and reviewed.get("review_status") != "approved":
        raise ValueError("Machine-translated copy needs editorial approval before narration")
    fingerprint = reviewed.get("source_content_sha256")
    if fingerprint and fingerprint != source_fingerprint(story):
        raise ValueError("The English script needs review against the corrected source article")
    title, synopsis, paragraphs = (reviewed.get(key) for key in ("title", "synopsis", "paragraphs"))
    if (
        not isinstance(title, str) or not title.strip()
        or not isinstance(synopsis, str) or not synopsis.strip()
        or not isinstance(paragraphs, list) or not paragraphs
        or not all(isinstance(p, str) and p.strip() for p in paragraphs)
    ):
        raise ValueError("An English title, synopsis and article paragraphs are required")
    return title, synopsis, paragraphs


def scripts(title, synopsis, paragraphs, edition):
    """Return the reporting lines underlying each cut."""
    return {kind: [scene.narration for scene in scenes]
            for kind, scenes in plan_story(synopsis, paragraphs).items()}


def wrap(draw, content, typeface, width):
    lines = []
    for word in content.split():
        if not lines or draw.textlength(f"{lines[-1]} {word}", font=typeface) > width:
            lines.append(word)
        else:
            lines[-1] += f" {word}"
    return "\n".join(lines)


def lettering(draw, content, box, bold, size, minimum, colour):
    x, y, w, h = box
    for font_size in range(size, minimum - 1, -2):
        font = ImageFont.truetype(BOLD if bold else FONT, font_size)
        spacing = max(4, font_size // 5)
        lines = wrap(draw, content, font, w)
        bounds = draw.multiline_textbbox((0, 0), lines, font=font, spacing=spacing)
        if bounds[2] <= w and bounds[3] - bounds[1] <= h:
            draw.multiline_text((x, y - bounds[1]), lines, font=font, spacing=spacing, fill=colour)
            return
    raise ValueError("The source text does not fit within the video frame")


def card(photo, edition, text, credit, format_, scene=None):
    w, h = SIZES[format_]
    vertical = format_ == "short"
    image = Image.new("RGB", (w, h), "#0d1220")
    draw = ImageDraw.Draw(image)
    margin = 50
    draw.rectangle((0, 0, w, 9), fill="#e10d0f")
    lettering(draw, "GLOBAL NEWSFLIX", (margin, 26, w - 100, 38), True, 29, 21, "#ffffff")
    lettering(draw, edition.upper(), (margin, 66, w - 100, 32), True, 23, 17, "#fca5a5")
    if vertical:
        detail = scene and scene.section == "Key detail"
        photo_height = 360 if detail else 456
        photo_box = (w - 158, photo_height)
        photo_at = (margin, 122)
        credit_at = (margin, photo_height + 134, w - 158, 54)
        section_box = (margin, photo_height + 211, w - 158, 34)
        body_at = photo_height + 257
        body_box = (margin, body_at, w - 158, 1050 - body_at)
    else:
        context = scene and scene.section in {"Wider context", "Context and next steps"}
        photo_x = w - margin - 628 if context else margin
        text_x = margin if context else 718
        photo_box = (628, 498)
        photo_at = (photo_x, 117)
        credit_at = (photo_x, 630, 624, 44)
        section_box = (text_x, 164, 510, 34)
        body_box = (text_x, 212, 510, 406)
    rendered = ImageOps.contain(photo, photo_box, Image.Resampling.LANCZOS)
    x, y = photo_at
    image.paste(rendered, (x + (photo_box[0] - rendered.width) // 2, y + (photo_box[1] - rendered.height) // 2))
    if scene:
        lettering(draw, scene.section, section_box, True, 22, 16, "#fca5a5")
        if scene.reported_value:
            x, y, width, height = body_box
            lettering(draw, scene.reported_value, (x, y, width, 43), True, 39, 21, "#ffffff")
            body_box = (x, y + 57, width, height - 57)
    lettering(draw, text, body_box, not scene, 48 if not scene else 38, 23, "#ffffff")
    lettering(draw, textwrap.shorten(credit, width=118), credit_at, False, 18, 14, "#cbd5e1")
    return image


def run_ffmpeg(*args):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


def probe(path):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path],
        check=True, capture_output=True, text=True,
    )
    info = json.loads(result.stdout)
    seconds = float(info["format"]["duration"])
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("Encoded video has no playable duration")
    return seconds, info["streams"]


def srt_timestamp(seconds):
    whole_seconds, millis = divmod(round(seconds * 1000), 1000)
    minutes, seconds = divmod(whole_seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02},{millis:03}"


def write_captions(path, timings):
    cues = []
    for scene, start, stop in timings:
        lines = textwrap.wrap(scene.narration, 42)
        groups = [lines[i:i + 2] for i in range(0, len(lines), 2)]
        weights = [max(1, sum(len(words(line)) for line in group)) for group in groups]
        full_weight = sum(weights)
        elapsed_weight = 0
        for group, weight in zip(groups, weights):
            cue_start = start + (stop - start) * elapsed_weight / full_weight
            elapsed_weight += weight
            cue_stop = start + (stop - start) * elapsed_weight / full_weight
            cue_lines = "\n".join(group)
            cues.append(f"{len(cues) + 1}\n{srt_timestamp(cue_start)} --> {srt_timestamp(cue_stop)}\n{cue_lines}")
    path.write_text("\n\n".join(cues) + "\n", encoding="utf-8")


def video_chapters(timings, duration):
    chapters = []
    for scene, start, _ in timings:
        if not chapters or chapters[-1]["title"] != scene.section:
            chapters.append({"start_seconds": int(start), "title": scene.section})
    boundaries = [entry["start_seconds"] for entry in chapters] + [duration]
    if len(chapters) < 3 or any(end - start < 10 for start, end in zip(boundaries, boundaries[1:])):
        return []
    return chapters


def render_cut(photo, story, title, scenes, format_, folder, speak):
    folder.mkdir(parents=True, exist_ok=True)
    edition = EDITION_NAMES[story.country]
    credit = story.credit
    thumbnail = folder / "thumbnail.jpg"
    card(photo, edition, textwrap.shorten(title, width=110, placeholder="…"), credit, format_).save(thumbnail, quality=88)
    if thumbnail.stat().st_size > 2_000_000:
        raise ValueError("Edition thumbnail exceeds the YouTube upload size limit")
    parts = []
    seconds = 0
    for index, scene in enumerate(scenes):
        frame = folder / f"frame-{index}.jpg"
        wav = folder / f"voice-{index}.wav"
        clip = folder / f"clip-{index}.mp4"
        card(photo, edition, scene.narration, credit, format_, scene=scene).save(frame, quality=90)
        seconds += speak(scene.narration, wav)
        parts.append((scene, frame, wav, clip))
    if format_ == "short" and seconds > 59.0:
        raise ValueError(f"Short narration exceeds 59 seconds ({seconds:.1f})")
    timings = []
    elapsed = 0
    for scene, frame, wav, clip in parts:
        run_ffmpeg("-loop", "1", "-framerate", "24", "-i", frame, "-i", wav,
                   "-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage", "-crf", "21",
                   "-threads", "2", "-pix_fmt", "yuv420p",
                   "-c:a", "aac", "-ar", "48000", "-b:a", "128k", "-shortest", clip)
        duration, _ = probe(clip)
        timings.append((scene, elapsed, elapsed + duration))
        elapsed += duration
    file_list = folder / "clips.txt"
    file_list.write_text("".join(f"file {clip.name}\n" for _, _, _, clip in parts))
    video = folder / "video.mp4"
    run_ffmpeg("-f", "concat", "-i", file_list, "-c:v", "copy", "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
               "-c:a", "aac", "-ar", "48000", "-b:a", "160k", "-movflags", "+faststart", video)
    duration, streams = probe(video)
    dimensions = {(stream.get("width"), stream.get("height")) for stream in streams if stream["codec_type"] == "video"}
    if dimensions != {SIZES[format_]} or not any(stream["codec_type"] == "audio" for stream in streams):
        raise ValueError(f"Encoded {format_} lacks the required frame dimensions or narration audio")
    if format_ == "short" and duration >= 60:
        raise ValueError(f"Encoded Short exceeds one minute ({duration:.1f}s)")
    last_scene, last_start, _ = timings[-1]
    if last_start >= duration:
        raise ValueError("Encoded video ends before its last caption")
    timings[-1] = (last_scene, last_start, duration)
    write_captions(folder / "captions.srt", timings)
    for _, frame, wav, clip in parts:
        for path in (frame, wav, clip):
            path.unlink()
    file_list.unlink()
    return duration, video_chapters(timings, duration) if format_ == "video" else []


def build_pair(story, reviewed, output, speak):
    title, synopsis, paragraphs = copy_for(story, reviewed)
    plan = plan_story(synopsis, paragraphs)
    fact_words = verify_plan(plan)
    photo_bytes = fetch(story.image, limit=8_000_000)
    with Image.open(io.BytesIO(photo_bytes)) as raw:
        if getattr(raw, "is_animated", False) or min(raw.size) < 220:
            raise ValueError("The current article's image is too small or animated")
        photo = ImageOps.exif_transpose(raw).convert("RGB")
    metadata = {}
    seconds = {}
    for kind, scenes in plan.items():
        seconds[kind], chapters = render_cut(photo, story, title, scenes, kind, output / kind, speak)
        metadata[kind] = make_metadata(story, EDITION_NAMES[story.country], title, scenes, kind, chapters)
    manifest = {"edition": story.country, "article_id": story.id, "title": title,
                "synopsis": synopsis, "article_url": story.canonical, "image_url": story.image,
                "image_credit": story.credit, "sources": story.sources, "source_content_sha256": source_fingerprint(story),
                "seconds": seconds, "metadata": metadata,
                "editorial": {"source_language": story.language, "voice": VOICE, "reporting_words": fact_words,
                              "photo_sha256": hashlib.sha256(photo_bytes).hexdigest(),
                              "published_at": story.published_at, "section": story.section}}
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edition", choices=EDITION_NAMES)
    parser.add_argument("output", type=Path)
    parser.add_argument("--english-script", type=Path)
    parser.add_argument("--resume-article-id", help="reuse the source article of this day's staged or uploaded cut")
    args = parser.parse_args()
    reviewed = json.loads(args.english_script.read_text(encoding="utf-8")) if args.english_script else None
    article_id = args.resume_article_id
    if reviewed is not None:
        if reviewed.get("edition") != args.edition or not reviewed.get("article_id"):
            raise SystemExit("The English script must identify a source article in the selected edition")
        if article_id and article_id != reviewed["article_id"]:
            raise SystemExit("The English script does not match the article being resumed")
        article_id = reviewed["article_id"]
    story = get_story_by_id(args.edition, article_id) if article_id else get_story(args.edition)
    rejected = set()
    while story:
        _, synopsis, paragraphs = copy_for(story, reviewed)
        try:
            verify_plan(plan_story(synopsis, paragraphs))
        except ValueError as error:
            if article_id:
                raise
            rejected.add(story.id)
            print(f"Skipping {story.id}: {error}")
            story = get_story(args.edition, exclude=rejected)
            continue
        break
    if not story:
        raise SystemExit(f"No current illustrated article in {args.edition} passed editorial checks")
    from kokoro_onnx import Kokoro
    import soundfile
    model = Kokoro(*speech_assets(Path("voice-assets")))

    def speak(line, path):
        data, rate = model.create(line, voice=VOICE, speed=1.02, lang="en-us")
        if len(data) < rate / 5 or not data.any():
            raise ValueError("The selected narration voice produced unusable audio")
        soundfile.write(path, data, rate)
        return len(data) / rate

    build_pair(story, reviewed, args.output, speak)


if __name__ == "__main__":
    main()
