"""Review material for a rendered preview: a contact sheet, a small copy, when the voice starts, and the gate's verdict.

    python -m scripts.v3.evidence FOLDER          (reads FOLDER/result.json; publishes nothing)

It also draws a second thumbnail ("-thumb-b.jpg") with two to four words on it, to compare with the picture-only one.
"""

import argparse
import json
import re
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from scripts.v3.publish import held_faults
from scripts.v3.quality import bare

FONTS = ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf")


LINKS = set("""a an and are as at be by for from has have her his how if in into is it its least most no not of off on or our out over than that the their to up was we what when
where which who why will with your""".split())


def ffmpeg(*args):
    return subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-y", *map(str, args)], check=True, capture_output=True, text=True).stderr


def voice_starts(path):
    """Seconds of silence before the first word."""
    log = ffmpeg("-t", 8, "-i", path, "-af", "silencedetect=noise=-38dB:d=0.1", "-vn", "-f", "null", "-")
    begins = re.findall(r"silence_start: (-?[\d.]+)", log)
    ends = re.findall(r"silence_end: ([\d.]+)", log)
    return round(float(ends[0]), 2) if begins and float(begins[0]) <= 0.02 and ends else 0.0


def cuts(path):
    """How often the picture changes a lot: cross-fades between shots."""
    log = ffmpeg("-i", path, "-vf", "fps=2,scale=160:-2,select='gt(scene,0.06)',showinfo", "-an", "-f", "null", "-")
    return log.count("pts_time:")


def sheet(path, seconds, out):
    count = 8
    ffmpeg("-i", path, "-vf", f"fps={count / max(seconds, 1):.5f},scale=-2:480,tile={count}x1", "-frames:v", 1, "-q:v", 4, out)


def key_words(title):
    """Two to five words of the headline, always side by side as written: joining separate words turned "barrage on Ukraine kills at least
    19" into "Ukraine kills 19". The words around its figure, else its first phrase."""
    words = bare(title).split()
    plain = [word.strip(",.:;!?“”\"'‘’").lower() for word in words]
    at = next((i for i, word in enumerate(words) if re.search(r"\d", word)), None)
    if at is not None:
        start = at
        while start and plain[start - 1] in LINKS:
            start -= 1
        start = max(0, start - 1)
        end = at + 2 if at + 1 < len(words) and plain[at + 1] not in LINKS else at + 1
    else:
        start = next((i for i, word in enumerate(plain[:-1]) if word not in LINKS and plain[i + 1] not in LINKS), 0)
        end = start + 1
        while end < min(len(words), start + 3) and plain[end] not in LINKS and words[end - 1][-1] not in ",.:;!?":
            end += 1
    return " ".join(words[start:end]).strip(",.:;")


def thumbnail_b(base, words, out):
    image = ImageOps.exif_transpose(Image.open(base)).convert("RGB")
    width, height = image.size
    tall = height > width
    font = next((name for name in FONTS if Path(name).exists()), None)
    size = int(width * (0.13 if tall else 0.085))
    draw = ImageDraw.Draw(image, "RGBA")
    lines, current = [], ""
    for word in words.upper().split():
        face = ImageFont.truetype(font, size) if font else ImageFont.load_default(size)
        if current and draw.textlength(f"{current} {word}", font=face) > width * 0.84:
            lines.append(current)
            current = word
        else:
            current = f"{current} {word}".strip()
    lines.append(current)
    while size > 30 and max(draw.textlength(line, font=face) for line in lines) > width * 0.88:
        size -= 4
        face = ImageFont.truetype(font, size) if font else ImageFont.load_default(size)
    # Clear of YouTube's own buttons: the duration badge (bottom right of videos) and the Shorts controls (lower fifth).
    step, left = int(size * 1.18), int(width * 0.06)
    top = int(height * (0.62 if tall else 0.80)) - step * (len(lines) - 1) - (0 if tall else step // 2)
    for number, line in enumerate(lines):
        y = top + number * step
        draw.rectangle((left - size * 0.18, y - size * 0.06, left + draw.textlength(line, font=face) + size * 0.18, y + size * 1.1), fill=(17, 21, 33, 235))
        draw.text((left, y), line, font=face, fill=(255, 255, 255, 255))
    image.save(out, quality=90)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    folder = parser.parse_args().folder
    result = json.loads((folder / "result.json").read_text(encoding="utf-8"))
    review = folder / "review"
    review.mkdir(exist_ok=True)
    report = {key: result[key] for key in ("edition", "brand", "date", "skipped", "held") if key in result}
    for kind in ("short", "video"):
        meta = result.get(kind)
        if not meta:
            continue
        path = folder / meta["file"]
        sheet(path, meta["seconds"], review / f"{kind}-sheet.jpg")
        ffmpeg("-i", path, "-vf", "scale=-2:960" if kind == "short" else "scale=-2:540", "-c:v", "libx264", "-preset", "veryfast", "-crf", 27, "-c:a", "aac",
               "-b:a", "96k", "-movflags", "+faststart", review / f"{kind}-small.mp4")
        words = key_words(meta["title"])
        thumb = folder / meta["thumbnail"]
        if thumb.exists():
            Image.open(thumb).save(review / f"{kind}-thumb-a.jpg", quality=88)
            thumbnail_b(thumb, words, review / f"{kind}-thumb-b.jpg")
        captions = folder / f"{kind}.vtt"
        if captions.exists():
            (review / captions.name).write_text(captions.read_text(encoding="utf-8"), encoding="utf-8")
        report[kind] = {"title": meta["title"], "seconds": meta["seconds"], "voice_starts": voice_starts(path), "picture_changes": cuts(path),
                        "gate": held_faults(meta), "thumbnail_words": words, "description": meta["description"]}
    (review / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print("V3_EVIDENCE " + json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
