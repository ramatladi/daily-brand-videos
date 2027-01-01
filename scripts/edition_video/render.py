"""Render an edition's regular video, Short and thumbnails from one published story."""

import argparse
import hashlib
import io
import json
import math
import subprocess
import sys
import textwrap
from datetime import datetime
from pathlib import Path
from urllib.request import urlopen

from PIL import Image, ImageDraw, ImageFont, ImageOps

from .editorial import (METADATA_VERSION, READ_FULL_REPORT, make_metadata, plan_story, source_fingerprint,
                        verify_plan, with_briefing, words)
from .publish import MEDIA_DIMENSIONS, MEDIA_DURATION_LIMITS, TIMEZONE, verify_video_file
from .source import ARTICLE_ID, EDITION_NAMES, base_language, edition_url, fetch, get_story_by_id, iter_stories


VOICE = "af_heart"
SIZES = MEDIA_DIMENSIONS
FRAME_RATE = 24
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
MODEL_FILES = ("kokoro-v1.0.onnx", "voices-v1.0.bin")
REVIEW_ROOT = Path(__file__).resolve().parents[2] / "reviewed-editions"
SCRIPT_LIMIT = 256 * 1024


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
    english = base_language(story.language) == "en"
    if english and reviewed is None:
        return story.title, story.synopsis, story.paragraphs
    if not isinstance(reviewed, dict) or reviewed.get("article_id") != story.id or reviewed.get("edition") != story.country:
        raise ValueError(f"{story.country} needs an English script for article {story.id}")
    if reviewed.get("review_status") != "approved":
        raise ValueError("The English script needs editorial approval before narration")
    if reviewed.get("source_content_sha256") != source_fingerprint(story):
        raise ValueError("The English script needs an exact fingerprint of the current or corrected source article")
    if english:
        return story.title, story.synopsis, story.paragraphs
    title, synopsis, paragraphs = (reviewed.get(key) for key in ("title", "synopsis", "paragraphs"))
    if (
        not isinstance(title, str) or not title.strip()
        or not isinstance(synopsis, str) or not synopsis.strip()
        or not isinstance(paragraphs, list) or not paragraphs
        or not all(isinstance(p, str) and p.strip() for p in paragraphs)
    ):
        raise ValueError("An English title, synopsis and article paragraphs are required")
    return title, synopsis, paragraphs


def read_english_script(path):
    with path.open("rb") as stream:
        payload = stream.read(SCRIPT_LIMIT + 1)
    if not payload or len(payload) > SCRIPT_LIMIT:
        raise ValueError("The English script is empty or exceeds its size limit")
    record = json.loads(payload.decode("utf-8"))
    if not isinstance(record, dict):
        raise ValueError("The English script must be a JSON object")
    return record


def read_daily_review(edition, issue_date, root=REVIEW_ROOT):
    """Load the opt-in, versioned review from today's contained repository path."""
    if edition not in EDITION_NAMES:
        raise ValueError("A known edition is required for an approved script")
    path = root / issue_date.isoformat() / f"{edition}.json"
    try:
        resolved = path.resolve(strict=True)
    except FileNotFoundError:
        return None
    except (OSError, RuntimeError) as error:
        raise ValueError("The approved English script path could not be resolved") from error
    if not resolved.is_relative_to(root.absolute()) or not resolved.is_file():
        raise ValueError("The approved English script must be a file inside reviewed-editions")
    record = read_english_script(resolved)
    article_id = record.get("article_id")
    if (type(record.get("version")) is not int or record["version"] != 1
            or record.get("date") != issue_date.isoformat() or record.get("edition") != edition
            or not isinstance(article_id, str) or not ARTICLE_ID.fullmatch(article_id)):
        raise ValueError("The approved English script needs version 1 and the exact edition, date and article ID")
    return record


def select_issue(edition, *, reviewed=None, article_id=None, now=None, review_root=REVIEW_ROOT):
    """Respect a resumed or chosen article; otherwise choose one eligible report in a single pass."""
    now = now or datetime.now(TIMEZONE)
    pinned = reviewed is not None or article_id is not None
    if reviewed is not None:
        if not isinstance(reviewed, dict):
            raise ValueError("The English script must be a JSON object")
        reviewed_id = reviewed.get("article_id")
        if reviewed.get("edition") != edition or not isinstance(reviewed_id, str) or not ARTICLE_ID.fullmatch(reviewed_id):
            raise ValueError("The English script must identify a source article in the selected edition")
        if article_id and article_id != reviewed_id:
            raise ValueError("The English script does not match the article being resumed")
    else:
        try:
            reviewed = read_daily_review(edition, now.astimezone(TIMEZONE).date(), review_root)
        except (OSError, ValueError) as error:
            print(f"Held the approved script for {edition}. {error}", file=sys.stderr)
        if article_id and reviewed and article_id != reviewed["article_id"]:
            reviewed = None

    selected_id = article_id or (reviewed["article_id"] if reviewed else None)
    if selected_id:
        try:
            story = get_story_by_id(edition, selected_id, now=now)
            if not story:
                raise ValueError(f"Article {selected_id} is no longer a current illustrated report in {edition}")
            _, synopsis, paragraphs = copy_for(story, reviewed)
            verify_plan(plan_story(synopsis, paragraphs, edition=EDITION_NAMES[edition]))
            return story, reviewed
        except ValueError as error:
            if pinned:
                raise
            print(f"Held the approved article {selected_id} for {edition}. {error}", file=sys.stderr)

    for story in iter_stories(edition, now=now, language="en"):
        try:
            verify_plan(plan_story(story.synopsis, story.paragraphs, edition=EDITION_NAMES[edition]))
            return story, None
        except ValueError as error:
            print(f"Skipped article {story.id} for {edition}. {error}", file=sys.stderr)
    raise ValueError(f"No current illustrated English report in {edition} passed editorial checks and no approved script was usable")


def scripts(title, synopsis, paragraphs, edition):
    """Return the reporting lines underlying each cut."""
    return {kind: [scene.narration for scene in scenes]
            for kind, scenes in plan_story(synopsis, paragraphs, edition=edition).items()}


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
        if bounds[2] - bounds[0] <= w and bounds[3] - bounds[1] <= h:
            draw.multiline_text((x - bounds[0], y - bounds[1]), lines, font=font, spacing=spacing, fill=colour)
            return
    raise ValueError("The source text does not fit within the video frame")


def card(photo, edition, text, credit, format_, scene=None):
    w, h = SIZES[format_]
    vertical = format_ == "short"
    image = Image.new("RGB", (w, h), "#0d1220")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, w, 9), fill="#e10d0f")
    if vertical:
        # Leave room for the top, right and bottom controls in the vertical player.
        margin, width, top = 54, w - 54 - 144, 94
        photo_height = 300 if scene and scene.section in {"Key detail", READ_FULL_REPORT} else 386
        photo_box = (width, photo_height)
        photo_at = (margin, 180)
        photo_end = photo_at[1] + photo_height
        credit_at = (margin, photo_end + 14, width, 52)
        section_box = (margin, photo_end + 80, width, 38)
        body_at = photo_end + 128 if scene else photo_end + 80
        body_box = (margin, body_at, width, 992 - body_at)
    else:
        margin, width, top = 54, w - 108, 34
        context = scene and scene.section in {"Wider context", "Context and next steps"}
        photo_box = (470, 472)
        photo_x = w - margin - photo_box[0] if context else margin
        text_x = margin if context else margin + photo_box[0] + 30
        text_width = width - photo_box[0] - 30
        photo_at = (photo_x, 125)
        credit_at = (photo_x, 610, photo_box[0], 51)
        section_box = (text_x, 144, text_width, 42)
        body_box = (text_x, 194, text_width, 422)
    lettering(draw, "GLOBAL NEWSFLIX", (margin, top, width, 37), True, 32, 24, "#ffffff")
    lettering(draw, edition.upper(), (margin, top + 44, width, 30), True, 24, 18, "#fca5a5")
    rendered = ImageOps.contain(photo, photo_box, Image.Resampling.LANCZOS)
    x, y = photo_at
    image.paste(rendered, (x + (photo_box[0] - rendered.width) // 2, y + (photo_box[1] - rendered.height) // 2))
    if scene:
        lettering(draw, scene.section, section_box, True, 28, 20, "#fca5a5")
        if scene.reported_value:
            x, y, width, height = body_box
            lettering(draw, scene.reported_value, (x, y, width, 43), True, 39, 21, "#ffffff")
            body_box = (x, y + 57, width, height - 57)
    lettering(draw, text, body_box, not scene, 48 if not scene else 40, 26, "#ffffff")
    lettering(draw, textwrap.shorten(credit, width=118), credit_at, False, 20, 16, "#cbd5e1")
    return image


def run_ffmpeg(*args):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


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
        if scene.section != READ_FULL_REPORT and (not chapters or chapters[-1]["title"] != scene.section):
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
    timings = []
    for index, scene in enumerate(scenes):
        frame = folder / f"frame-{index}.jpg"
        wav = folder / f"voice-{index}.wav"
        clip = folder / f"clip-{index}.mp4"
        card(photo, edition, scene.on_screen or scene.narration, credit, format_, scene=scene).save(frame, quality=90)
        speech = speak(scene.narration, wav)
        if not math.isfinite(speech) or speech <= 0:
            raise ValueError(f"A {format_} narration scene did not produce playable audio")
        timings.append((scene, seconds, seconds + speech))
        seconds += speech
        parts.append((scene, frame, wav, clip))
    limit = MEDIA_DURATION_LIMITS[format_]
    if seconds > limit + 1e-9:
        raise ValueError(f"The full {format_} narration is {seconds:.2f} seconds and exceeds {limit:g} seconds")
    previous_frame = 0
    video_entries = []
    for (_, _, stop), (_, frame, _, clip) in zip(timings, parts, strict=True):
        last_frame = math.ceil(stop * FRAME_RATE - 1e-7)
        frames = last_frame - previous_frame
        if frames <= 0:
            raise ValueError(f"A {format_} narration scene was shorter than an encoded frame")
        run_ffmpeg("-loop", "1", "-framerate", str(FRAME_RATE), "-i", frame, "-frames:v", str(frames),
                   "-vf", "scale=in_range=full:out_range=tv,setsar=1", "-color_range", "tv", "-an",
                   "-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage", "-crf", "21",
                   "-threads", "2", "-pix_fmt", "yuv420p", clip)
        video_entries.append(f"file {clip.name}\nduration {frames / FRAME_RATE:.9f}\n")
        previous_frame = last_frame
    video_list = folder / "clips.txt"
    video_list.write_text("".join(video_entries), encoding="utf-8")
    audio_list = folder / "voices.txt"
    audio_list.write_text("".join(f"file {wav.name}\n" for _, _, wav, _ in parts), encoding="utf-8")
    video = folder / "video.mp4"
    # Align stills to cumulative narration, then encode all audio once without cutting the closing line.
    run_ffmpeg("-f", "concat", "-i", video_list, "-f", "concat", "-i", audio_list,
               "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
               "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "160k", "-movflags", "+faststart", video)
    duration = verify_video_file(video, format_)
    write_captions(folder / "captions.srt", timings)
    for _, frame, wav, clip in parts:
        for path in (frame, wav, clip):
            path.unlink()
    video_list.unlink()
    audio_list.unlink()
    return duration, video_chapters(timings, duration) if format_ == "video" else []


def build_pair(story, reviewed, output, speak):
    title, synopsis, paragraphs = copy_for(story, reviewed)
    edition = EDITION_NAMES[story.country]
    landing = edition_url(story.country)
    plan = plan_story(synopsis, paragraphs, edition=edition)
    fact_words = verify_plan(plan)
    photo_bytes = fetch(story.image, limit=8_000_000)
    with Image.open(io.BytesIO(photo_bytes)) as raw:
        if getattr(raw, "is_animated", False) or min(raw.size) < 220:
            raise ValueError("The current article's image is too small or animated")
        photo = ImageOps.exif_transpose(raw).convert("RGB")
    metadata = {}
    seconds = {}
    for kind, scenes in plan.items():
        briefing = with_briefing(scenes, edition, kind, landing)
        seconds[kind], chapters = render_cut(photo, story, title, briefing, kind, output / kind, speak)
        metadata[kind] = make_metadata(story, edition, title, scenes, kind, chapters)
    manifest = {"edition": story.country, "article_id": story.id, "title": title,
                "synopsis": synopsis, "article_url": story.canonical, "image_url": story.image,
                "image_credit": story.credit, "sources": story.sources, "source_content_sha256": source_fingerprint(story),
                "seconds": seconds, "metadata_version": METADATA_VERSION, "metadata": metadata,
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
    try:
        reviewed = read_english_script(args.english_script) if args.english_script else None
        story, reviewed = select_issue(args.edition, reviewed=reviewed, article_id=args.resume_article_id)
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from error
    from scripts.speech import Kokoro   # says years, money, acronyms and names as people do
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
