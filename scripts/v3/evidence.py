"""Review material for a rendered preview: a contact sheet, a small copy, when the voice starts, and the gate's verdict.

    python -m scripts.v3.evidence FOLDER          (reads FOLDER/result.json; publishes nothing)
"""

import argparse
import json
import re
import subprocess
from pathlib import Path

from PIL import Image

from scripts.v3.publish import held_faults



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
        thumb = folder / meta["thumbnail"]
        if thumb.exists():
            Image.open(thumb).save(review / f"{kind}-thumb.jpg", quality=88)
        captions = folder / f"{kind}.vtt"
        if captions.exists():
            (review / captions.name).write_text(captions.read_text(encoding="utf-8"), encoding="utf-8")
        report[kind] = {"title": meta["title"], "seconds": meta["seconds"], "voice_starts": voice_starts(path), "picture_changes": cuts(path),
                        "gate": held_faults(meta), "description": meta["description"]}
    (review / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print("V3_EVIDENCE " + json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
