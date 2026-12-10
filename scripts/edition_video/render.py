"""Render an edition's regular video, Short and thumbnails from one published story."""

import argparse
import io
import json
import re
import subprocess
import textwrap
from pathlib import Path
from urllib.request import urlopen

from PIL import Image, ImageDraw, ImageFont, ImageOps

from .source import EDITION_NAMES, fetch, get_story


VOICE = "af_heart"
SIZES = {"video": (1280, 720), "short": (720, 1280)}
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9“‘\"(])")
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
    title, synopsis, paragraphs = (reviewed.get(key) for key in ("title", "synopsis", "paragraphs"))
    if (
        not isinstance(title, str) or not title.strip()
        or not isinstance(synopsis, str) or not synopsis.strip()
        or not isinstance(paragraphs, list) or not paragraphs
        or not all(isinstance(p, str) and p.strip() for p in paragraphs)
    ):
        raise ValueError("An English title, synopsis and article paragraphs are required")
    return title, synopsis, paragraphs


def excerpts(paragraphs, budget):
    """Keep complete, non-repeated sentences within the spoken word budget."""
    selected = []
    used = set()
    for paragraph in paragraphs:
        for sentence in SENTENCE.split(" ".join(paragraph.split())):
            words = len(sentence.split())
            normalized = sentence.casefold().strip(".?! ")
            if not words or words > budget or normalized in used:
                continue
            selected.append(sentence)
            used.add(normalized)
            budget -= words
    return selected


def scripts(title, synopsis, paragraphs, edition):
    title = title.rstrip(".?!") + "."
    intro = f"From the Global Newsflix {edition} edition."
    short = excerpts([title, synopsis, paragraphs[0]], 91)
    long = excerpts([title, synopsis, *paragraphs], 305)
    if len(short) < 2 or len(long) < 3:
        raise ValueError("The article needs enough substantive text for both cuts")
    return {"short": [*short, "Read the full story on Global Newsflix."],
            "video": [intro, *long, "The full article and sources are linked in the description."]}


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


def card(photo, edition, text, credit, format_, thumbnail=False):
    w, h = SIZES[format_]
    vertical = format_ == "short"
    image = Image.new("RGB", (w, h), "#0d1220")
    draw = ImageDraw.Draw(image)
    margin = 50
    draw.rectangle((0, 0, w, 9), fill="#e10d0f")
    lettering(draw, "GLOBAL NEWSFLIX", (margin, 26, w - 100, 38), True, 29, 21, "#ffffff")
    lettering(draw, edition.upper(), (margin, 66, w - 100, 32), True, 23, 17, "#fca5a5")
    if vertical:
        photo_box = (w - 100, 480)
        photo_at = (margin, 117)
        credit_at = (margin, 617, w - 130, 64)
        body_box = (margin, 706, w - 144, 354)
    else:
        photo_box = (628, 520)
        photo_at = (margin, 117)
        credit_at = (margin, 655, 624, 44)
        body_box = (718, 154, 510, 468)
    if thumbnail:
        rendered = ImageOps.fit(photo, photo_box, Image.Resampling.LANCZOS)
    else:
        rendered = ImageOps.contain(photo, photo_box, Image.Resampling.LANCZOS)
    x, y = photo_at
    image.paste(rendered, (x + (photo_box[0] - rendered.width) // 2, y + (photo_box[1] - rendered.height) // 2))
    lettering(draw, text, body_box, True, 49 if thumbnail else 41, 26, "#ffffff")
    lettering(draw, textwrap.shorten(credit, width=118), credit_at, False, 18, 14, "#cbd5e1")
    return image


def run_ffmpeg(*args):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


def render_cut(photo, story, title, lines, format_, folder, speak):
    folder.mkdir(parents=True, exist_ok=True)
    edition = EDITION_NAMES[story.country]
    credit = story.credit
    card(photo, edition, title, credit, format_, thumbnail=True).save(folder / "thumbnail.jpg", quality=88)
    parts = []
    seconds = 0
    for index, line in enumerate(lines):
        frame = folder / f"frame-{index}.jpg"
        wav = folder / f"voice-{index}.wav"
        clip = folder / f"clip-{index}.mp4"
        card(photo, edition, title if index == 0 else line, credit, format_).save(frame, quality=90)
        seconds += speak(line, wav)
        parts.append((frame, wav, clip))
    if format_ == "short" and seconds > 59.0:
        raise ValueError(f"Short narration exceeds 59 seconds ({seconds:.1f})")
    for frame, wav, clip in parts:
        run_ffmpeg("-loop", "1", "-framerate", "24", "-i", frame, "-i", wav,
                   "-c:v", "libx264", "-preset", "fast", "-crf", "21", "-pix_fmt", "yuv420p",
                   "-c:a", "aac", "-ar", "48000", "-b:a", "128k", "-shortest", clip)
    file_list = folder / "clips.txt"
    file_list.write_text("".join(f"file {clip.name}\n" for _, _, clip in parts))
    run_ffmpeg("-f", "concat", "-i", file_list, "-c", "copy", "-movflags", "+faststart", folder / "video.mp4")
    for paths in parts:
        for path in paths:
            path.unlink()
    file_list.unlink()
    return seconds


def build_pair(story, reviewed, output, speak):
    title, synopsis, paragraphs = copy_for(story, reviewed)
    narration = scripts(title, synopsis, paragraphs, EDITION_NAMES[story.country])
    with Image.open(io.BytesIO(fetch(story.image, limit=8_000_000))) as raw:
        if getattr(raw, "is_animated", False) or min(raw.size) < 220:
            raise ValueError("The current article's image is too small or animated")
        photo = ImageOps.exif_transpose(raw).convert("RGB")
    seconds = {kind: render_cut(photo, story, title, narration[kind], kind, output / kind, speak)
               for kind in ("video", "short")}
    manifest = {"edition": story.country, "article_id": story.id, "title": title,
                "synopsis": synopsis, "article_url": story.canonical, "image_url": story.image,
                "image_credit": story.credit, "sources": story.sources, "seconds": seconds}
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edition", choices=EDITION_NAMES)
    parser.add_argument("output", type=Path)
    parser.add_argument("--english-script", type=Path)
    args = parser.parse_args()
    story = get_story(args.edition)
    if not story:
        raise SystemExit(f"No current illustrated article in {args.edition}")
    reviewed = json.loads(args.english_script.read_text(encoding="utf-8")) if args.english_script else None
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
