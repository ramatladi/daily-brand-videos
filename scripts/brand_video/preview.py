"""Render and stage a brand pair using verified live capture or a published journal image."""

import argparse
import json
import math
import os
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image, ImageDraw, ImageFont, ImageOps

from scripts.edition_video.publish import MEDIA_DURATION_LIMITS, TIMEZONE, load_api, verify_video_file
from scripts.edition_video.render import SIZES, VOICE, speech_assets
from scripts.edition_video.staging import Staging

from .delivery import deliver_brand, recent_brand_sources, recover_brand
from .editorial import verify_brand_editorial


DEMOS = frozenset(("contifield", "frontier36", "nunagaming"))
BRANDS = tuple(sorted(DEMOS | {"tenthcommerce", "mutualchapter", "glaciermodels"}))
FONT_DIRECTORY = Path("/usr/share/fonts/truetype/dejavu")
# Pixel bounds leave room for the player controls and the Shorts action rail.
SAFE_AREA = {"video": (44, 36, 1236, 614), "short": (36, 166, 560, 954)}
CAPTION_SIZE = {"video": 36, "short": 34}


def command(*args, cwd=None):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *map(str, args)], cwd=cwd, check=True)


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
        captures, proof = {}, {}
        for kind in ("video", "short"):
            verified = capture_commerce(plan, folder / kind, kind=kind)
            if not verified["verified"]:
                raise ValueError(f"Product specifications or the {kind} recording did not verify")
            frames = [verified["frames"][beat["action"]] for beat in plan[kind]["beats"]]
            captures[kind] = (Path(verified["footage"]), frames, Path(verified["stills"][0]))
            proof[kind] = verified
        return plan, captures, proof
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


def wrap_text(value, font, width):
    lines = []
    row = ""
    for word in value.split():
        candidate = f"{row} {word}" if row else word
        if font.getlength(candidate) <= width:
            row = candidate
            continue
        if row:
            lines.append(row)
        while font.getlength(word) > width:
            end = len(word) - 1
            while font.getlength(word[:end]) > width:
                end -= 1
            lines.append(word[:end])
            word = word[end:]
        row = word
    if row:
        lines.append(row)
    return lines


def append_captions(cues, line, font, width, start, duration):
    rows = wrap_text(line, font, width)
    groups = ["\n".join(rows[i:i + 2]) for i in range(0, len(rows), 2)]
    total = sum(len(group) for group in groups)
    so_far = 0
    for group in groups:
        a = start + duration * so_far / total
        so_far += len(group)
        b = start + duration * so_far / total
        cues.append((a, b, group))


def ass_timestamp(seconds):
    return timestamp(round(seconds, 2)).replace(",", ".")[:-1]


def write_captions(folder, kind, cues):
    srt = [f"{index}\n{timestamp(start)} --> {timestamp(end)}\n{line}\n"
           for index, (start, end, line) in enumerate(cues, 1)]
    (folder / "captions.srt").write_text("\n".join(srt), encoding="utf-8")
    w, h = SIZES[kind]
    left, _, right, bottom = SAFE_AREA[kind]
    script = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}",
        "WrapStyle: 2", "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Caption,DejaVu Sans,{CAPTION_SIZE[kind]},&H00FFFFFF,&H00FFFFFF,&H00000000,&H66000000,0,0,0,0,100,100,0,0,1,2.5,0,2,{left},{w - right},{h - bottom},1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for start, end, line in cues:
        visible = line.replace("\\", "∖").replace("{", "｛").replace("}", "｝").replace("\n", r"\N")
        script.append(f"Dialogue: 0,{ass_timestamp(start)},{ass_timestamp(end)},Caption,,0,0,0,,{visible}")
    (folder / "captions.ass").write_text("\n".join(script) + "\n", encoding="utf-8")


def framing_card(path, size, kind, brand, heading, destination="", logo_path=None):
    inset, top, right, bottom = SAFE_AREA[kind]
    max_width = min(right - inset, int(size[0] * 0.82))
    pad, gap = 22, 8
    brand_font = ImageFont.truetype(str(FONT_DIRECTORY / "DejaVuSans-Bold.ttf"), 24)
    heading_font = ImageFont.truetype(str(FONT_DIRECTORY / "DejaVuSans-Bold.ttf"), 34 if kind == "short" else 38)
    link_font = ImageFont.truetype(str(FONT_DIRECTORY / "DejaVuSans.ttf"), 28)
    canvas = Image.new("RGBA", size)
    draw = ImageDraw.Draw(canvas)
    rows = wrap_text(heading, heading_font, max_width - 2 * pad - 2)
    mark = None
    if logo_path and Path(logo_path).is_file():
        mark = Image.open(logo_path).convert("RGBA")
        mark.thumbnail((max_width - 2 * pad, 64 if kind == "video" else 72), Image.LANCZOS)
    pieces = [*([] if mark else [(brand, brand_font, "#8ff1d3")]), *((row, heading_font, "#ffffff") for row in rows)]
    if destination:
        pieces.append((destination, link_font, "#d0d9e7"))
    logo_h = (mark.height + 14) if mark else 0
    width = math.ceil(max([draw.textlength(value, font=font) for value, font, _ in pieces] + [mark.width if mark else 0]) + 2 * pad)
    height = sum(font.size + gap for _, font, _ in pieces) + 2 * pad - gap + logo_h
    if inset + width > right or top + height > bottom:
        raise ValueError(f"The {kind} title or call to action does not fit in the player-safe area")
    draw.rounded_rectangle((inset, top, inset + width, top + height), radius=16, fill=(10, 19, 34, 242))
    y = top + pad
    if mark:
        plate = Image.new("RGBA", (mark.width + 16, mark.height + 8), (255, 255, 255, 235))
        canvas.alpha_composite(plate, (inset + pad - 8, y - 4))
        canvas.alpha_composite(mark, (inset + pad, y))
        y += logo_h
    for value, font, color in pieces:
        draw.text((inset + pad, y), value, font=font, fill=color, anchor="lt")
        y += font.size + gap
    canvas.save(path)


def brand_logo(brand, folder):
    """Capture the brand's official logo as shown in its own site header."""
    from playwright.sync_api import sync_playwright

    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "brand-logo.png"
    selectors = ("header a[href='/'] img", "header a[href='/'] svg", "header [class*='logo' i] img",
                 "header [class*='logo' i] svg", "header [class*='brand' i]", "a[aria-label*='home' i] img",
                 "header img", "nav a[href='/']")
    with sync_playwright() as playwright:
        engine = playwright.firefox if os.environ.get("FRONTIER_CAPTURE_BROWSER") == "firefox" else playwright.chromium
        browser = engine.launch(executable_path=None if engine is playwright.firefox else os.environ.get("CHROME"))
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 720}, device_scale_factor=3)
            page.goto(f"https://{brand}.com/", wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1500)
            for selector in selectors:
                element = page.locator(selector).first
                if element.count() and element.is_visible():
                    box = element.bounding_box()
                    if box and box["width"] >= 24 and box["height"] >= 12:
                        element.screenshot(path=str(path), omit_background=True)
                        return path
        finally:
            browser.close()
    return None


def render_cut(cut, kind, capture, folder, narrate, *, source_url, logo_path=None):
    recording, intervals, hero = capture
    folder.mkdir(parents=True)
    w, h = SIZES[kind]
    with Image.open(hero) as photo:
        thumbnail = ImageOps.pad(ImageOps.exif_transpose(photo).convert("RGB"), (w, h), color="#101725")
        thumbnail.save(folder / "thumbnail.jpg", quality=90)
    subtitles = []
    seconds = 0
    limit = MEDIA_DURATION_LIMITS[kind]
    font = ImageFont.truetype(str(FONT_DIRECTORY / "DejaVuSans.ttf"), CAPTION_SIZE[kind])
    caption_width = SAFE_AREA[kind][2] - SAFE_AREA[kind][0] - 20
    for index, (beat, interval) in enumerate(zip(cut["beats"], intervals, strict=True)):
        line = beat["narration"]
        if not isinstance(line, str) or not line.strip():
            raise ValueError("An empty narration beat cannot be staged")
        audio = folder / f"voice-{index}.wav"
        segment = folder / f"segment-{index}.mp4"
        duration = narrate(line, audio)
        if not math.isfinite(duration) or duration <= 0 or seconds + duration > limit:
            raise ValueError(f"The {kind} narration must fit within {limit} seconds")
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
        append_captions(subtitles, line, font, caption_width, seconds, duration)
        seconds += duration
    if not subtitles:
        raise ValueError(f"The {kind} needs timed narration")
    write_captions(folder, kind, subtitles)
    (folder / "segments.txt").write_text("".join(f"file segment-{index}.mp4\n" for index in range(len(intervals))))
    framing = cut["framing"]
    brand = framing["brand"]
    action = framing["action"].removesuffix(f" with {brand}").removesuffix(f" on {brand}").replace(f" {brand} ", " ")
    framing_card(folder / "opening.png", (w, h), kind, brand, cut["title"].removesuffix(f" | {brand}"), logo_path=logo_path)
    framing_card(folder / "closing.png", (w, h), kind, brand, action, urlsplit(source_url).netloc, logo_path=logo_path)
    opening_end, closing_start = min(3, seconds / 3), max(seconds - 5, seconds * 2 / 3)
    # Narrator only: captions.ass stays available for a closed-caption track and is never burned in.
    vf = ("[0:v]null[captioned];"
          f"[captioned][1:v]overlay=enable='lt(t,{opening_end:.3f})'[opening];"
          f"[opening][2:v]overlay=enable='gte(t,{closing_start:.3f})'[framed]")
    command("-f", "concat", "-i", "segments.txt", "-i", "opening.png", "-i", "closing.png",
            "-filter_complex", vf, "-map", "[framed]", "-map", "0:a:0", "-c:v", "libx264", "-preset", "fast",
            "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", "video.mp4", cwd=folder)
    verify_video_file(folder / "video.mp4", kind)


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
    channel = os.environ.get("YT_CHANNEL_ID", "") or json.loads(
        (Path(__file__).resolve().parent.parent / "channels.json").read_text())["brands"].get(args.brand, "")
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
        logo_path = brand_logo(args.brand, folder / "logo")
        print(f"Official logo {'captured' if logo_path else 'not found'} for {args.brand}")
        for kind in kinds:
            render_cut(plan[kind], kind, captures[kind], folder / kind, narrate, source_url=plan["source"]["url"],
                       logo_path=logo_path)
        result = deliver_brand(plan, folder, captures, proof, staging=staging, now=now, api=api, channel_id=channel)
        print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
