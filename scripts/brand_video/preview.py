"""Render and stage a brand pair using verified live capture or a published journal image."""

import argparse
import json
import os
import subprocess
import tempfile
import textwrap
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageOps

from scripts.edition_video.publish import TIMEZONE, load_api
from scripts.edition_video.render import SIZES, VOICE, speech_assets
from scripts.edition_video.staging import Staging

from .delivery import deliver_brand, recent_brand_sources, recover_brand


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
    rows = textwrap.wrap(line, 36 if kind == "short" else 56, break_long_words=False)
    groups = ["\n".join(rows[i:i + 2]) for i in range(0, len(rows), 2)]
    total = sum(len(group) for group in groups)
    so_far = 0
    for group in groups:
        a = start + duration * so_far / total
        so_far += len(group)
        b = start + duration * so_far / total
        cues.append(f"{len(cues) + 1}\n{timestamp(a)} --> {timestamp(b)}\n{group}\n")


def render_cut(cut, kind, capture, folder, narrate):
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
                     f"tpad=stop_mode=clone:stop_duration={duration},fps=24,setsar=1")
        command(*video_input, "-i", audio, "-map", "0:v:0", "-map", "1:a:0", "-vf", transform, "-t", duration,
                "-c:v", "libx264", "-preset", "fast", "-crf", "21", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", segment)
        append_captions(subtitles, line, kind, seconds, duration)
        seconds += duration
    if seconds <= 0 or kind == "short" and seconds >= 59:
        raise ValueError(f"Unexpected {kind} duration {seconds:.1f}s")
    (folder / "captions.srt").write_text("\n".join(subtitles), encoding="utf-8")
    (folder / "segments.txt").write_text("".join(f"file segment-{index}.mp4\n" for index in range(len(intervals))))
    style = "FontName=DejaVu Sans,FontSize=13,Outline=2,MarginV=58,MarginL=28,MarginR=44" if kind == "short" else "FontName=DejaVu Sans,FontSize=17,Outline=2,MarginV=27"
    vf = f"subtitles=captions.srt:force_style='{style},Alignment=2'"
    command("-f", "concat", "-i", "segments.txt", "-vf", vf, "-c:v", "libx264", "-preset", "fast", "-crf", "20",
            "-c:a", "copy", "-movflags", "+faststart", "video.mp4", cwd=folder)
    output = probe(folder / "video.mp4")
    streams = {stream["codec_type"]: stream for stream in output["streams"]}
    video, audio = streams.get("video", {}), streams.get("audio", {})
    if (video.get("width"), video.get("height"), video.get("codec_name"), audio.get("codec_name")) != (w, h, "h264", "aac"):
        raise ValueError("The final media did not match the required encoding or aspect ratio")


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
        voice = Kokoro(*speech_assets(Path("voice-assets")))

        def narrate(line, path):
            audio, rate = voice.create(line, voice=VOICE, speed=1.03, lang="en-us")
            if len(audio) < rate / 5 or not audio.any():
                raise ValueError("Narration could not be verified")
            soundfile.write(path, audio, rate)
            return len(audio) / rate

        kinds = ("video", "short")
        for kind in kinds:
            render_cut(plan[kind], kind, captures[kind], folder / kind, narrate)
        result = deliver_brand(plan, folder, captures, proof, staging=staging, now=now, api=api, channel_id=channel)
        print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
