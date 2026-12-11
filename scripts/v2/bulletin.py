"""Global Newsflix v2 news bulletin: several stories in one video and one Short.

Narrator only. The screen carries the official Global Newsflix brand, a headline
title card per story, the story photo with its credit, and branded opening and
closing cards. Narration is never written out on screen.
"""

import argparse
import io
import json
import subprocess
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw

from scripts.edition_video.publish import TIMEZONE
from scripts.edition_video.render import VOICE, speech_assets
from scripts.edition_video.source import EDITION_NAMES, edition_url, fetch, iter_stories
from scripts.v2.news import (NAVY, RED, SANS, SANS_BOLD, SERIF_BOLD, SIZE, cover, face, logo, outro_overlay,
                             sentences, wrap)

LIMIT = {"video": 290.0, "short": 170.0}
STORIES = {"video": 6, "short": 3}
SENTENCES = {"video": 4, "short": 2}
FPS = 25


def slot_name(now):
    return "Morning" if now.hour < 12 else "Evening"


def ident_layer(kind, edition_name, slot, day):
    width, height = SIZE[kind]
    layer = Image.new("RGBA", (width, height), NAVY + (255,))
    mark = logo("wordmark-white.png", int(width * (0.62 if kind == "video" else 0.82)))
    x, y = (width - mark.width) // 2, height // 2 - mark.height
    layer.alpha_composite(mark, (x, y))
    draw = ImageDraw.Draw(layer)
    draw.rectangle([x, y + mark.height + 26, x + mark.width, y + mark.height + 32], fill=RED)
    for text, f, top, colour in ((edition_name.upper(), face(SANS_BOLD, 36 if kind == "video" else 42), 52, "white"),
                                 (f"{slot.upper()} BULLETIN · {day}", face(SANS_BOLD, 22 if kind == "video" else 26),
                                  104 if kind == "video" else 112, (248, 160, 160))):
        draw.text(((width - draw.textlength(text, font=f)) // 2, y + mark.height + top), text, font=f, fill=colour)
    return layer


def chrome_layer(kind, kicker, credit, headline=None, number=None, total=None):
    """Logo bug, section tag and photo credit; a headline title card only when given."""
    width, height = SIZE[kind]
    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    bug = logo("gn-circle-512.png", 74 if kind == "video" else 92)
    layer.alpha_composite(bug, (width - bug.width - 24, 24 if kind == "video" else 150))
    tag = face(SANS_BOLD, 20 if kind == "video" else 24)
    label = kicker if number is None else f"{number}/{total} · {kicker}"
    tag_w = draw.textlength(label, font=tag) + 24
    top = 30 if kind == "video" else 156
    draw.rectangle([28, top, 28 + tag_w, top + tag.size + 16], fill=RED)
    draw.text((40, top + 8), label, font=tag, fill="white")
    small = face(SANS, 16 if kind == "video" else 20)
    credit_y = height - (30 if kind == "video" else 300)
    shadow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rectangle([20, credit_y - 6, 28 + draw.textlength(credit, font=small) + 12, credit_y + small.size + 6],
                                     fill=(0, 0, 0, 140))
    layer.alpha_composite(shadow)
    draw = ImageDraw.Draw(layer)
    draw.text((28, credit_y), credit, font=small, fill=(225, 228, 235))
    if headline:
        margin = 44 if kind == "video" else 40
        f = face(SERIF_BOLD, 48 if kind == "video" else 54)
        text_w = width - margin * 2 - (0 if kind == "video" else 100)
        rows = wrap(draw, headline, f, text_w)
        while len(rows) > (3 if kind == "video" else 5) and f.size > 30:
            f = face(SERIF_BOLD, f.size - 2)
            rows = wrap(draw, headline, f, text_w)
        line_h = int(f.size * 1.2)
        bottom = height - (70 if kind == "video" else 340)
        y = bottom - line_h * len(rows)
        panel = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        ImageDraw.Draw(panel).rounded_rectangle([margin - 20, y - 20, margin + text_w + 20, bottom + 14], radius=14,
                                                fill=NAVY + (225,))
        layer.alpha_composite(panel)
        draw = ImageDraw.Draw(layer)
        draw.rectangle([margin - 20, y - 20, margin - 12, bottom + 14], fill=RED)
        for row in rows:
            draw.text((margin, y), row, font=f, fill="white")
            y += line_h
    return layer


def seconds_of(path):
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                          str(path)]).decode())


def clip(kind, background, overlay, wav, out, index, still):
    width, height = SIZE[kind]
    seconds = seconds_of(wav) + 0.45
    frames = int(seconds * FPS)
    if still:
        base = f"[0:v]scale={width}:{height},format=yuv420p[bg]"
        inputs = ["-loop", "1", "-t", f"{seconds:.2f}", "-i", str(background)]
    else:
        x = ["iw/2-(iw/zoom/2)", "0", "iw-iw/zoom"][index % 3]
        base = (f"[0:v]zoompan=z='min(1+0.0008*on,1.15)':x='{x}':y='ih/2-(ih/zoom/2)':d={frames}:"
                f"s={width}x{height}:fps={FPS}[bg]")
        inputs = ["-i", str(background)]
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *inputs, "-loop", "1", "-t", f"{seconds:.2f}",
                    "-i", str(overlay), "-i", str(wav), "-filter_complex",
                    f"{base};[1:v]format=rgba[ov];[bg][ov]overlay=0:0:shortest=1,format=yuv420p[v];[2:a]apad[a]",
                    "-map", "[v]", "-map", "[a]", "-t", f"{seconds:.2f}", "-r", str(FPS), "-c:v", "libx264",
                    "-preset", "veryfast", "-crf", "21", "-c:a", "aac", "-ar", "48000", "-ac", "2", str(out)], check=True)
    return seconds


def pick_stories(edition, now, count):
    stories = []
    for story in iter_stories(edition, now=now, language="en"):
        try:
            photo = Image.open(io.BytesIO(fetch(story.image, limit=8_000_000))).convert("RGB")
        except Exception:
            continue
        if photo.width < 480:
            continue
        stories.append((story, photo))
        if len(stories) >= count:
            break
    return stories


def render(kind, edition, stories, folder, model, now):
    import soundfile

    edition_name = EDITION_NAMES[edition]
    slot, day = slot_name(now), f"{now:%d %b %Y}".lstrip("0")
    parts, total, used = [], 0.0, []

    def add(name, text, background, layer, still, index=0):
        nonlocal total
        overlay = folder / f"{kind}-{name}.png"
        layer.save(overlay)
        audio, rate = model.create(text, voice=VOICE, speed=1.0, lang="en-us")
        wav = folder / f"{kind}-{name}.wav"
        soundfile.write(wav, audio, rate)
        out = folder / f"{kind}-{name}.mp4"
        total += clip(kind, background, overlay, wav, out, index, still)
        parts.append(out)

    intro = ident_layer(kind, edition_name, slot, day)
    add("intro", f"This is the Global Newsflix {edition_name} {slot.lower()} bulletin.", folder / f"{kind}-intro.png",
        intro, True)
    outro = outro_overlay(kind, edition_name, edition_url(edition))
    reserve = 9.0
    for number, (story, photo) in enumerate(stories, 1):
        lines = [s for p in story.paragraphs for s in sentences(p) if 3 <= len(s.split()) <= 40]
        body = []
        for line in [story.synopsis, *lines]:
            if line not in body:
                body.append(line)
            if len(body) >= SENTENCES[kind]:
                break
        estimate = (len(story.title.split()) + sum(len(b.split()) for b in body)) / 2.6 + 2
        if total + estimate + reserve > LIMIT[kind]:
            break
        background = folder / f"{kind}-{number}-photo.jpg"
        cover(photo, SIZE[kind]).save(background, quality=92)
        credit = story.credit if story.credit.lower().startswith("photo") else f"Photo: {story.credit}"
        kicker = (story.section or "News").upper()
        add(f"{number}-head", story.title, background, chrome_layer(kind, kicker, credit, story.title, number, len(stories)),
            False, number)
        add(f"{number}-body", " ".join(body), background, chrome_layer(kind, kicker, credit, None, number, len(stories)),
            False, number + 1)
        used.append({"id": story.id, "title": story.title, "url": story.canonical, "credit": credit})
    if not used:
        raise ValueError(f"No illustrated English stories fit the {kind} bulletin")
    add("outro", f"Read every story at globalnewsflix dot com, and subscribe to Global Newsflix {edition_name}.",
        folder / f"{kind}-outro.png", outro, True)
    listing = folder / f"{kind}.txt"
    listing.write_text("".join(f"file '{p.name}'\n" for p in parts))
    output = folder / f"{kind}.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", listing.name,
                    "-c", "copy", "-movflags", "+faststart", output.name], check=True, cwd=folder)
    seconds = seconds_of(output)
    if not 20 <= seconds <= (300 if kind == "video" else 179):
        raise ValueError(f"{kind} runs {seconds:.1f}s, outside the limit")
    return output, seconds, used


def metadata(edition, now, kind, used):
    name = EDITION_NAMES[edition]
    slot = slot_name(now)
    day = f"{now:%d %B %Y}".lstrip("0")
    lead = used[0]["title"]
    title = f"{lead} + {len(used) - 1} more | Global Newsflix {name} {slot} News" if len(used) > 1 else \
        f"{lead} | Global Newsflix {name} {slot} News"
    if len(title) > 100:
        title = f"{name} {slot} News, {day}: {lead}"[:97].rstrip() + "..."
    lines = [f"The Global Newsflix {name} {slot.lower()} bulletin for {day}.", "", "In this bulletin"]
    for index, item in enumerate(used, 1):
        lines += [f"{index}. {item['title']}", f"   {item['url']}"]
    lines += ["", f"Read more {name} news on Global Newsflix", edition_url(edition), "", "Image credits"]
    lines += [f"{i}. {item['credit']}" for i, item in enumerate(used, 1)]
    lines += ["", f"Subscribe to Global Newsflix {name} for a new bulletin every morning and evening."]
    tags = [f"{name} news", "Global Newsflix", f"Global Newsflix {name}", f"{name} news today", "news bulletin",
            f"gnf-v2-{edition.lower()}-{now:%Y%m%d}-{slot.lower()}-{kind}"]
    return {"title": title, "description": "\n".join(lines), "tags": tags}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edition", choices=EDITION_NAMES)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    from kokoro_onnx import Kokoro

    now = datetime.now(TIMEZONE)
    folder = args.output.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    model = Kokoro(*speech_assets(Path("voice-assets")))
    stories = pick_stories(args.edition, now, STORIES["video"])
    result = {"edition": args.edition, "slot": slot_name(now), "date": now.date().isoformat()}
    for kind in ("video", "short"):
        path, seconds, used = render(kind, args.edition, stories[:STORIES[kind]], folder, model, now)
        result[kind] = {"file": path.name, "seconds": round(seconds, 1), **metadata(args.edition, now, kind, used)}
    (folder / "bulletin.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: (v["seconds"] if isinstance(v, dict) else v) for k, v in result.items()}))


if __name__ == "__main__":
    main()
