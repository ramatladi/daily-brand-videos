"""Global Newsflix v2 news video and Short with the official Global Newsflix brand.

Format: animated official wordmark ident, full-bleed credited article photo with slow
camera moves, large lower-third captions synced to narration, GN circle bug, and a
branded closing card with the edition URL and subscribe call to action.
"""

import argparse
import io
import json
import re
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from scripts.edition_video.render import VOICE, copy_for, read_english_script, select_issue, speech_assets
from scripts.edition_video.source import EDITION_NAMES, edition_url, fetch

ROOT = Path(__file__).resolve().parents[2]
BRAND = ROOT / "assets" / "brand" / "globalnewsflix"
SERIF_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"
SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
SANS_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
NAVY = (17, 21, 33)
RED = (227, 30, 36)
SIZE = {"video": (1280, 720), "short": (720, 1280)}
FPS = 25
LIMIT = {"video": 300.0, "short": 179.0}


def face(path, size):
    return ImageFont.truetype(path, size)


def wrap(draw, text, font, width):
    rows, row = [], ""
    for word in text.split():
        test = f"{row} {word}".strip()
        if draw.textlength(test, font=font) <= width:
            row = test
        else:
            rows.append(row)
            row = word
    return rows + ([row] if row else [])


def sentences(text):
    return [part.strip() for part in re.split(r"(?<=[.!?])\s+(?=[A-Z\"“'‘0-9])", " ".join(text.split())) if part.strip()]


def script_lines(title, synopsis, paragraphs, kind):
    body = [s for paragraph in paragraphs for s in sentences(paragraph)]
    body = [s for s in body if 3 <= len(s.split()) <= 45]
    keep = 9 if kind == "video" else 4
    seen, lines = set(), []
    for line in [synopsis, *body]:
        key = line.lower()[:60]
        if key not in seen:
            seen.add(key)
            lines.append(line)
        if len(lines) >= keep:
            break
    return lines


def logo(name, width):
    image = Image.open(BRAND / name).convert("RGBA")
    return image.resize((width, round(image.height * width / image.width)), Image.LANCZOS)


def cover(photo, size, scale=1.18):
    width, height = size
    return ImageOps.fit(photo, (round(width * scale), round(height * scale)), Image.LANCZOS)


def card_overlay(kind, kicker, caption, credit, headline=False):
    width, height = SIZE[kind]
    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    shade = Image.new("L", (1, height))
    start = 0.42 if kind == "video" else 0.38
    for y in range(height):
        t = max(0.0, (y / height - start) / (1 - start))
        shade.putpixel((0, y), int(235 * min(1.0, t * 1.15)))
    layer.paste(Image.new("RGBA", (width, height), NAVY + (255,)), (0, 0), shade.resize((width, height)))
    draw = ImageDraw.Draw(layer)
    bug = logo("gn-circle-512.png", 74 if kind == "video" else 92)
    layer.alpha_composite(bug, (width - bug.width - 26, 24))
    tag = face(SANS_BOLD, 20 if kind == "video" else 24)
    pad = 12
    tag_w = draw.textlength(kicker, font=tag) + pad * 2
    draw.rectangle([28, 30, 28 + tag_w, 30 + tag.size + pad * 1.4], fill=RED)
    draw.text((28 + pad, 30 + pad * 0.6), kicker, font=tag, fill="white")
    margin = 44 if kind == "video" else 40
    font = face(SERIF_BOLD if headline else SANS_BOLD, (46 if headline else 38) if kind == "video" else (54 if headline else 44))
    text_width = width - margin * 2 if kind == "video" else width - margin - 140
    rows = wrap(draw, caption, font, text_width)[:4 if kind == "video" else 7]
    line_h = int(font.size * 1.22)
    bottom = height - (64 if kind == "video" else 330)
    y = bottom - line_h * len(rows)
    draw.rectangle([margin - 18, y + 4, margin - 10, bottom - 6], fill=RED)
    for row in rows:
        draw.text((margin, y), row, font=font, fill="white")
        y += line_h
    small = face(SANS, 16 if kind == "video" else 20)
    draw.text((margin, height - (34 if kind == "video" else 300)), credit, font=small, fill=(205, 210, 220))
    return layer


def ident_overlay(kind, edition_name):
    width, height = SIZE[kind]
    layer = Image.new("RGBA", (width, height), NAVY + (255,))
    mark = logo("wordmark-white.png", int(width * (0.62 if kind == "video" else 0.82)))
    x, y = (width - mark.width) // 2, height // 2 - mark.height
    layer.alpha_composite(mark, (x, y))
    draw = ImageDraw.Draw(layer)
    draw.rectangle([x, y + mark.height + 26, x + mark.width, y + mark.height + 32], fill=RED)
    font = face(SANS_BOLD, 34 if kind == "video" else 40)
    label = edition_name.upper()
    draw.text(((width - draw.textlength(label, font=font)) // 2, y + mark.height + 54), label, font=font, fill="white")
    return layer


def outro_overlay(kind, edition_name, url):
    width, height = SIZE[kind]
    layer = Image.new("RGBA", (width, height), NAVY + (255,))
    mark = logo("wordmark-white.png", int(width * (0.5 if kind == "video" else 0.78)))
    y = height // 2 - mark.height - (60 if kind == "video" else 140)
    layer.alpha_composite(mark, ((width - mark.width) // 2, y))
    draw = ImageDraw.Draw(layer)
    y += mark.height + 40
    for text, font, colour in (("Read the full story", face(SANS, 32 if kind == "video" else 38), (205, 210, 220)),
                               (url.replace("https://", ""), face(SANS_BOLD, 40 if kind == "video" else 42), "white")):
        draw.text(((width - draw.textlength(text, font=font)) // 2, y), text, font=font, fill=colour)
        y += int(font.size * 1.5)
    button = f"Subscribe to Global Newsflix {edition_name}"
    font = face(SANS_BOLD, 26 if kind == "video" else 30)
    bw = draw.textlength(button, font=font) + 48
    bx, by = (width - bw) // 2, y + 24
    draw.rounded_rectangle([bx, by, bx + bw, by + font.size + 30], radius=(font.size + 30) // 2, fill=RED)
    draw.text((bx + 24, by + 14), button, font=font, fill="white")
    return layer


def run(*args):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *map(str, args)], check=True)


def segment(kind, background, overlay, wav, out, index, still=False):
    width, height = SIZE[kind]
    frames = int(float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                                "csv=p=0", str(wav)]).decode()) * FPS) + int(0.5 * FPS)
    if still:
        video = f"[0:v]scale={width}:{height},format=rgba,fade=in:st=0:d=0.6:alpha=0[bg]"
        inputs = ["-loop", "1", "-t", f"{frames / FPS:.2f}", "-i", background]
    else:
        direction = ["x='iw/2-(iw/zoom/2)'", "x='0'", "x='iw-iw/zoom'"][index % 3]
        video = (f"[0:v]zoompan=z='min(1+0.0009*on,1.14)':{direction}:y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={FPS}[bg]")
        inputs = ["-i", background]
    run(*inputs, "-loop", "1", "-t", f"{frames / FPS:.2f}", "-i", overlay, "-i", wav,
        "-filter_complex", f"{video};[1:v]format=rgba{',fade=in:st=0:d=0.35:alpha=1' if still else ''}[ov];[bg][ov]overlay=0:0:shortest=1,format=yuv420p[v];[2:a]apad[a]",
        "-map", "[v]", "-map", "[a]", "-t", f"{frames / FPS:.2f}", "-r", FPS, "-c:v", "libx264", "-preset", "veryfast",
        "-crf", "21", "-c:a", "aac", "-ar", "48000", "-ac", "2", out)


def render(kind, story, copy, folder, model):
    import soundfile

    title, synopsis, paragraphs = copy
    edition_name = EDITION_NAMES[story.country]
    url = edition_url(story.country)
    section = (story.section or "News").upper()
    kicker = f"{edition_name.upper()} · {section}"
    photo = Image.open(io.BytesIO(fetch(story.image, limit=8_000_000))).convert("RGB")
    background = folder / f"{kind}-photo.jpg"
    cover(photo, SIZE[kind]).save(background, quality=92)
    credit = story.credit if story.credit.lower().startswith("photo") else f"Photo: {story.credit}"
    plan = [("ident", f"This is Global Newsflix, {edition_name}.", ident_overlay(kind, edition_name), True),
            ("headline", title, card_overlay(kind, kicker, title, credit, headline=True), False)]
    for line in script_lines(title, synopsis, paragraphs, kind):
        plan.append(("line", line, card_overlay(kind, kicker, line, credit), False))
    plan.append(("outro", f"Read the full story at globalnewsflix dot com, and subscribe to Global Newsflix {edition_name} for more.",
                 outro_overlay(kind, edition_name, url), True))
    clips = []
    for index, (step, line, layer, still) in enumerate(plan):
        overlay = folder / f"{kind}-{index}.png"
        layer.save(overlay)
        audio, rate = model.create(line, voice=VOICE, speed=1.0, lang="en-us")
        wav = folder / f"{kind}-{index}.wav"
        soundfile.write(wav, audio, rate)
        clip = folder / f"{kind}-{index}.mp4"
        segment(kind, overlay if still else background, overlay, wav, clip, index, still=still)
        clips.append(clip)
    listing = folder / f"{kind}.txt"
    listing.write_text("".join(f"file '{clip.name}'\n" for clip in clips))
    output = folder / f"{kind}.mp4"
    run("-f", "concat", "-safe", "0", "-i", listing.name, "-c", "copy", "-movflags", "+faststart", output.name) if False else \
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", listing.name,
                        "-c", "copy", "-movflags", "+faststart", output.name], check=True, cwd=folder)
    seconds = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                             str(output)]).decode())
    if not 15 <= seconds <= LIMIT[kind]:
        raise ValueError(f"{kind} runs {seconds:.1f}s, outside 15s-{LIMIT[kind]:.0f}s")
    return output, seconds, [line for step, line, _, _ in plan]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edition", choices=EDITION_NAMES)
    parser.add_argument("output", type=Path)
    parser.add_argument("--english-script", type=Path)
    args = parser.parse_args()
    from kokoro_onnx import Kokoro

    reviewed = read_english_script(args.english_script) if args.english_script else None
    story, reviewed = select_issue(args.edition, reviewed=reviewed)
    copy = copy_for(story, reviewed)
    args.output.mkdir(parents=True, exist_ok=True)
    model = Kokoro(*speech_assets(ROOT / "voice-assets"))
    result = {"article": story.canonical, "edition": args.edition}
    for kind in ("video", "short"):
        path, seconds, lines = render(kind, story, copy, args.output, model)
        result[kind] = {"file": path.name, "seconds": round(seconds, 1), "lines": lines}
    (args.output / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1))
    print(json.dumps({k: (v if not isinstance(v, dict) else {"seconds": v["seconds"]}) for k, v in result.items()}))


if __name__ == "__main__":
    main()
