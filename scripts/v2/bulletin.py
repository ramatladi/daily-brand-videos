"""Global Newsflix bulletin: several current stories in one video and one Short.

Narrator only: the spoken script is never shown as on-screen text. On screen are the
official Global Newsflix wordmark (opening and closing), the GN circle mark, a section
tag, a story counter and the photo credit. Videos stay within 5:00, Shorts within 2:59.
"""

import argparse
import io
import json
import subprocess
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw

from scripts.edition_video.render import VOICE, speech_assets
from scripts.edition_video.source import EDITION_NAMES, edition_url, fetch, iter_stories
from scripts.v2.news import (NAVY, RED, SANS, SANS_BOLD, SIZE, FPS, cover, face, ident_overlay, logo, outro_overlay,
                             segment, sentences)

ZONE = __import__("zoneinfo").ZoneInfo("Africa/Johannesburg")
LIMIT = {"video": 300.0, "short": 179.0}
STORIES = {"video": 6, "short": 3}
SENTENCES = {"video": 3, "short": 1}


def story_overlay(kind, tag, counter, credit):
    width, height = SIZE[kind]
    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    band = int(height * 0.16)
    shade = Image.new("L", (1, band))
    for y in range(band):
        shade.putpixel((0, y), int(170 * (1 - y / band)))
    layer.paste(Image.new("RGBA", (width, band), NAVY + (255,)), (0, 0), shade.resize((width, band)))
    draw = ImageDraw.Draw(layer)
    bug = logo("gn-circle-512.png", 70 if kind == "video" else 84)
    top = 24 if kind == "video" else 150
    layer.alpha_composite(bug, (width - bug.width - 24, top))
    f = face(SANS_BOLD, 20 if kind == "video" else 24)
    pad = 12
    w = draw.textlength(tag, font=f) + pad * 2
    draw.rectangle([28, top + 8, 28 + w, top + 8 + f.size + pad * 1.4], fill=RED)
    draw.text((28 + pad, top + 8 + pad * 0.6), tag, font=f, fill="white")
    c = face(SANS_BOLD, 18 if kind == "video" else 22)
    draw.text((28, top + 8 + f.size + pad * 1.4 + 8), counter, font=c, fill="white", stroke_width=2, stroke_fill=NAVY)
    small = face(SANS, 16 if kind == "video" else 20)
    y = height - (34 if kind == "video" else 300)
    draw.text((28, y), credit, font=small, fill="white", stroke_width=2, stroke_fill=NAVY)
    return layer


def spoken(story, count):
    lines = [story.title.rstrip(".") + "."]
    for paragraph in [story.synopsis, *story.paragraphs]:
        for sentence in sentences(paragraph):
            if len(lines) > count:
                break
            if 4 <= len(sentence.split()) <= 40 and sentence.lower()[:50] not in " ".join(lines).lower():
                lines.append(sentence)
    return " ".join(lines)


def run_part(kind, folder, name, background, layer, text, model, still=False):
    import soundfile

    overlay = folder / f"{kind}-{name}.png"
    layer.save(overlay)
    audio, rate = model.create(text, voice=VOICE, speed=1.0, lang="en-us")
    wav = folder / f"{kind}-{name}.wav"
    soundfile.write(wav, audio, rate)
    clip = folder / f"{kind}-{name}.mp4"
    segment(kind, overlay if still else background, overlay, wav, clip, int(name.split("-")[-1]) if name[-1].isdigit() else 0, still=still)
    return clip, len(audio) / rate + 0.5


def render(kind, edition, stories, folder, model, slot):
    name = EDITION_NAMES[edition]
    url = edition_url(edition)
    clips, total, used = [], 0.0, []
    clip, seconds = run_part(kind, folder, "ident", None, ident_overlay(kind, name),
                             f"This is Global Newsflix, {name}. Here are the {slot} top stories.", model, still=True)
    clips.append(clip)
    total += seconds
    outro_text = f"Read every story at globalnewsflix dot com, and subscribe to Global Newsflix {name}."
    reserve = 9.0
    for index, story in enumerate(stories[:STORIES[kind]], start=1):
        photo = Image.open(io.BytesIO(fetch(story.image, limit=8_000_000))).convert("RGB")
        background = folder / f"{kind}-photo-{index}.jpg"
        cover(photo, SIZE[kind]).save(background, quality=92)
        credit = story.credit if story.credit.lower().startswith("photo") else f"Photo: {story.credit}"
        tag = f"{name.upper()} · {(story.section or 'News').upper()}"
        lead = "" if index == 1 else ("Next. " if index < len(stories[:STORIES[kind]]) else "And finally. ")
        text = lead + spoken(story, SENTENCES[kind])
        clip, seconds = run_part(kind, folder, f"story-{index}", background, story_overlay(kind, tag, f"STORY {index}", credit),
                                 text, model)
        if total + seconds + reserve > LIMIT[kind]:
            break
        clips.append(clip)
        total += seconds
        used.append(story)
    clip, seconds = run_part(kind, folder, "outro", None, outro_overlay(kind, name, url), outro_text, model, still=True)
    clips.append(clip)
    listing = folder / f"{kind}.txt"
    listing.write_text("".join(f"file '{c.name}'\n" for c in clips))
    output = folder / f"{kind}.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", listing.name,
                    "-c", "copy", "-movflags", "+faststart", output.name], check=True, cwd=folder)
    duration = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                              "csv=p=0", str(output)]).decode())
    if not 20 <= duration <= LIMIT[kind] or len(used) < 2:
        raise ValueError(f"{kind}: {duration:.1f}s with {len(used)} stories is outside the bulletin limits")
    return output, duration, used


def metadata(edition, slot, day, video_stories, short_stories):
    name = EDITION_NAMES[edition]
    url = edition_url(edition)
    label = f"{day:%d %b %Y}"
    def block(stories):
        return "\n\n".join(f"{i}. {s.title}\n{s.canonical}" for i, s in enumerate(stories, 1))
    credits = sorted({(s.credit if s.credit.lower().startswith("photo") else f"Photo: {s.credit}") for s in video_stories + short_stories})
    tail = (f"\n\nFollow the Global Newsflix {name} edition\n{url}\n\nImage credits\n" + "\n".join(credits) +
            f"\n\nSubscribe to Global Newsflix {name} for a news bulletin every morning and evening.")
    lead = video_stories[0].title
    return {
        "video": {"title": f"{name} News {slot.title()} Bulletin, {label}: {lead}"[:100],
                  "description": f"The {slot} {name} news bulletin from Global Newsflix: {len(video_stories)} top stories.\n\n"
                                 f"In this bulletin\n\n{block(video_stories)}" + tail,
                  "tags": [f"{name} news", "Global Newsflix", f"{name} news today", "news bulletin", f"gnf-bulletin-{edition.lower()}-{day:%Y%m%d}-{slot}-video"]},
        "short": {"title": f"{name} News in 60 Seconds, {label} ({slot.title()}) | Global Newsflix"[:100],
                  "description": f"{len(short_stories)} {name} stories from the Global Newsflix {slot} bulletin.\n\n{block(short_stories)}" + tail,
                  "tags": [f"{name} news", "Global Newsflix", "news shorts", f"gnf-bulletin-{edition.lower()}-{day:%Y%m%d}-{slot}-short"]},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edition", choices=EDITION_NAMES)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    from kokoro_onnx import Kokoro

    now = datetime.now(ZONE)
    slot = "morning" if now.hour < 14 else "evening"
    stories = []
    for story in iter_stories(args.edition, language="en"):
        if story.image and len(story.paragraphs) >= 2:
            stories.append(story)
        if len(stories) >= STORIES["video"]:
            break
    if len(stories) < 2:
        raise ValueError(f"{args.edition} has fewer than two current illustrated English stories")
    args.output.mkdir(parents=True, exist_ok=True)
    model = Kokoro(*speech_assets(Path(__file__).resolve().parents[2] / "voice-assets"))
    out = {}
    used = {}
    for kind in ("video", "short"):
        path, seconds, chosen = render(kind, args.edition, stories, args.output, model, slot)
        out[kind] = {"file": path.name, "seconds": round(seconds, 1), "stories": [s.canonical for s in chosen]}
        used[kind] = chosen
    (args.output / "metadata.json").write_text(json.dumps(metadata(args.edition, slot, now, used["video"], used["short"]),
                                                          ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(out))


if __name__ == "__main__":
    main()
