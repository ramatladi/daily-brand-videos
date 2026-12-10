"""Render and stage a brand pair using verified live capture or a published journal image."""

import argparse
import json
import os
import subprocess
import tempfile
import textwrap
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image, ImageDraw, ImageFont, ImageOps

from scripts.edition_video.publish import TIMEZONE, load_api
from scripts.edition_video.render import SIZES, VOICE, speech_assets
from scripts.edition_video.staging import Staging

from .delivery import deliver_brand, recent_brand_sources, recover_brand
from .editorial import verify_brand_editorial


DEMOS = frozenset(("contifield", "frontier36", "nunagaming"))
BRANDS = tuple(sorted(DEMOS | {"tenthcommerce", "mutualchapter", "glaciermodels"}))


def command(*args, cwd=None):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *map(str, args)], cwd=cwd, check=True)


def probe(path):
    data = subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)])
    return json.loads(data)


def source_for(brand, day, offering, folder, *, used_urls=()):
    if brand in DEMOS:
        from .demos import capture_demo, select_demo

        plan = select_demo(brand, day, offering=offering or None)
        captures = {}
        proof = {}
        for kind, aspect in (("video", "wide"), ("short", "vertical")):
            path = folder / aspect
            result = capture_demo(plan, path, aspect=aspect)
            if not result["qa"]["capture_verified"]:
                raise ValueError("The live offering did not produce validated output")
            capture = result["capture"]
            frames = capture["frames"]
            scopes = [frames[beat["evidence"]] for beat in plan[kind]["beats"]]
            captures[kind] = (path / capture["recording"], scopes, path / result["source"]["image"])
            proof[kind] = result
        return plan, captures, proof
    if brand == "tenthcommerce":
        from .commerce import capture_commerce, select_commerce

        plan = select_commerce(day, product_url_override=offering or None, used_urls=used_urls)
        verified = capture_commerce(plan, folder)
        if not verified["verified"]:
            raise ValueError("Product specifications or the recording did not verify")
        footage = Path(verified["footage"])
        duration = float(probe(footage)["format"]["duration"])
        frames = {key: {"start": frame["start"], "end": min(frame["end"], duration)}
                  for key, frame in verified["frames"].items()}
        spec = frames["show_live_specifications"]
        return plan, {kind: (footage, [frames.get(beat["action"], spec) for beat in plan[kind]["beats"]], Path(verified["stills"][0]))
                      for kind in ("video", "short")}, verified
    from .journals import capture_journal, select_journal

    plan = select_journal(brand, day, article_url=offering or None, used_urls=used_urls)
    proof = capture_journal(plan, folder)
    image = Path(proof["image"])
    return plan, {kind: (None, [None] * len(plan[kind]["beats"]), image) for kind in ("video", "short")}, proof


def timestamp(seconds):
    hours, ms = divmod(round(seconds * 1000), 3_600_000)
    minutes, ms = divmod(ms, 60_000)
    seconds, ms = divmod(ms, 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02},{ms:03}"


def append_captions(cues, line, kind, start, duration):
    rows = textwrap.wrap(line, 30 if kind == "short" else 56, break_long_words=False)
    groups = ["\n".join(rows[i:i + 2]) for i in range(0, len(rows), 2)]
    total = sum(len(group) for group in groups)
    so_far = 0
    for group in groups:
        a = start + duration * so_far / total
        so_far += len(group)
        b = start + duration * so_far / total
        cues.append(f"{len(cues) + 1}\n{timestamp(a)} --> {timestamp(b)}\n{group}\n")


def framing_card(path, size, kind, brand, heading, destination=""):
    vertical = kind == "short"
    inset = 28 if vertical else 36
    top = 142 if vertical else 28
    max_width = int(size[0] * (0.77 if vertical else 0.8))
    pad, gap = 22, 8
    font_dir = Path("/usr/share/fonts/truetype/dejavu")
    brand_font = ImageFont.truetype(str(font_dir / "DejaVuSans-Bold.ttf"), 22)
    heading_font = ImageFont.truetype(str(font_dir / "DejaVuSans-Bold.ttf"), 31 if vertical else 34)
    link_font = ImageFont.truetype(str(font_dir / "DejaVuSans.ttf"), 25)
    canvas = Image.new("RGBA", size)
    draw = ImageDraw.Draw(canvas)
    rows = []
    for word in heading.split():
        combined = f"{rows[-1]} {word}" if rows else word
        if rows and draw.textlength(combined, font=heading_font) <= max_width - 2 * pad:
            rows[-1] = combined
        else:
            rows.append(word)
    pieces = [(brand, brand_font, "#8ff1d3"), *((row, heading_font, "#ffffff") for row in rows)]
    if destination:
        pieces.append((destination, link_font, "#d0d9e7"))
    width = min(max_width, round(max(draw.textlength(value, font=font) for value, font, _ in pieces) + 2 * pad))
    height = sum(font.size + gap for _, font, _ in pieces) + 2 * pad - gap
    draw.rounded_rectangle((inset, top, inset + width, top + height), radius=16, fill=(10, 19, 34, 242))
    y = top + pad
    for value, font, color in pieces:
        draw.text((inset + pad, y), value, font=font, fill=color, anchor="lt")
        y += font.size + gap
    canvas.save(path)


def render_cut(cut, kind, capture, folder, narrate, *, source_url):
    recording, intervals, hero = capture
    folder.mkdir(parents=True)
    w, h = SIZES[kind]
    with Image.open(hero) as photo:
        thumbnail = ImageOps.pad(ImageOps.exif_transpose(photo).convert("RGB"), (w, h), color="#101725")
        thumbnail.save(folder / "thumbnail.jpg", quality=90)
    subtitles = []
    seconds = 0
    for index, (beat, interval) in enumerate(zip(cut["beats"], intervals, strict=True)):
        line = beat["narration"]
        if not isinstance(line, str) or not line.strip():
            raise ValueError("An empty narration beat cannot be staged")
        audio = folder / f"voice-{index}.wav"
        segment = folder / f"segment-{index}.mp4"
        duration = narrate(line, audio)
        if recording:
            video_input = ["-ss", interval["start"], "-i", recording]
            span = interval["end"] - interval["start"]
            if span < 0.3:
                raise ValueError("A required interaction clip is too short")
        else:
            video_input = ["-loop", "1", "-i", hero]
            span = duration
        speed_scale = min(1, duration / span)
        transform = (f"trim=duration={span},setpts={speed_scale}*(PTS-STARTPTS),"
                     f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=0x101725,"
                     f"fps=24,tpad=stop_mode=clone:stop_duration={duration},setsar=1")
        command(*video_input, "-i", audio, "-map", "0:v:0", "-map", "1:a:0", "-vf", transform, "-t", duration,
                "-c:v", "libx264", "-preset", "fast", "-crf", "21", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", segment)
        append_captions(subtitles, line, kind, seconds, duration)
        seconds += duration
    if seconds <= 0 or kind == "short" and seconds >= 59:
        raise ValueError(f"Unexpected {kind} duration {seconds:.1f}s")
    (folder / "captions.srt").write_text("\n".join(subtitles), encoding="utf-8")
    (folder / "segments.txt").write_text("".join(f"file segment-{index}.mp4\n" for index in range(len(intervals))))
    style = "FontName=DejaVu Sans,FontSize=9.5,Outline=1,Shadow=0,MarginV=58,MarginL=28,MarginR=44" if kind == "short" else "FontName=DejaVu Sans,FontSize=15,Outline=1.5,Shadow=0,MarginV=27"
    framing = cut["framing"]
    brand = framing["brand"]
    action = framing["action"].removesuffix(f" with {brand}").removesuffix(f" on {brand}").replace(f" {brand} ", " ")
    framing_card(folder / "opening.png", (w, h), kind, brand, cut["title"].removesuffix(f" | {brand}"))
    framing_card(folder / "closing.png", (w, h), kind, brand, action, urlsplit(source_url).netloc)
    opening_end, closing_start = min(3, seconds / 3), max(seconds - 5, seconds * 2 / 3)
    vf = (f"[0:v]subtitles=captions.srt:force_style='{style},Alignment=2'[captioned];"
          f"[captioned][1:v]overlay=enable='lt(t,{opening_end:.3f})'[opening];"
          f"[opening][2:v]overlay=enable='gte(t,{closing_start:.3f})'[framed]")
    command("-f", "concat", "-i", "segments.txt", "-i", "opening.png", "-i", "closing.png",
            "-filter_complex", vf, "-map", "[framed]", "-map", "0:a:0", "-c:v", "libx264", "-preset", "fast",
            "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", "video.mp4", cwd=folder)
    output = probe(folder / "video.mp4")
    streams = {stream["codec_type"]: stream for stream in output["streams"]}
    video, audio = streams.get("video", {}), streams.get("audio", {})
    if (video.get("width"), video.get("height"), video.get("codec_name"), audio.get("codec_name")) != (w, h, "h264", "aac"):
        raise ValueError("The final media did not match the required encoding or aspect ratio")
    if abs(float(video["duration"]) - float(audio["duration"])) > 0.25:
        raise ValueError("The final branded picture and narration do not finish together")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("brand", choices=BRANDS)
    parser.add_argument("--offering", default="")
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    from kokoro_onnx import Kokoro
    import soundfile

    now = datetime.now(TIMEZONE)
    day = now.date().isoformat()
    staging = Staging(os.environ.get("GH_TOKEN", ""))
    channel = os.environ.get("YT_CHANNEL_ID", "")
    api = load_api() if args.publish else None
    if api and (existing := recover_brand(staging, api, args.brand, channel, now)):
        print(json.dumps(existing, ensure_ascii=False))
        return
    used_urls = recent_brand_sources(api, args.brand, channel) if api else ()
    with tempfile.TemporaryDirectory(prefix="brand-video-") as workspace:
        folder = Path(workspace).resolve()
        plan, captures, proof = source_for(args.brand, day, args.offering, folder / "capture", used_urls=used_urls)
        verify_brand_editorial(plan)
        voice = Kokoro(*speech_assets(Path("voice-assets")))

        def narrate(line, path):
            audio, rate = voice.create(line, voice=VOICE, speed=1.03, lang="en-us")
            if len(audio) < rate / 5 or not audio.any():
                raise ValueError("Narration could not be verified")
            soundfile.write(path, audio, rate)
            return len(audio) / rate

        kinds = ("video", "short")
        for kind in kinds:
            render_cut(plan[kind], kind, captures[kind], folder / kind, narrate, source_url=plan["source"]["url"])
        result = deliver_brand(plan, folder, captures, proof, staging=staging, now=now, api=api, channel_id=channel)
        print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
