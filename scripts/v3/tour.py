"""Render the weekly TenthCommerce store tour: one 4K video and one 4K Short (scripts.brand_video.store_tour).

Sello's standard: 4K, narrator only, no text added on screen, the official logo in the margin and on the opening and
closing cards, nothing cut off or overlapping. The camera glides over full-resolution photographs of the live pages
and slides from one department into the next. Output matches scripts.v3.brand, so scripts.v3.publish uploads it.
"""

import argparse
import json
import subprocess
from datetime import date, datetime
from pathlib import Path

import cv2
import numpy
from PIL import Image, ImageDraw, ImageFilter, ImageOps

from scripts.brand_video.editorial import verify_brand_editorial
from scripts.brand_video.store_tour import tour
from scripts.edition_video.publish import TIMEZONE
from scripts.edition_video.render import VOICE, speech_assets
from scripts.v3.script_text import with_script
from scripts.v3.brand import BOX, INK, LIMIT, MARK, SIZE, official_logo, seconds_of

FPS = 25
RATE = 48000
CARD = 1.8        # seconds of logo before and after
SLIDE = 0.5       # seconds to move from one page to the next
GAP = {"video": 0.45, "short": 0.28}
DRIFT = 150       # output pixels a second once the camera has reached the shelf
SPEED = {"video": 1.0, "short": 1.08}


def week_number(day):
    """Counts Mondays, so it keeps going across New Year."""
    return (day.toordinal() - 1) // 7


def ease(x):
    x = max(0.0, min(1.0, x))
    return x * x * x * (x * (6 * x - 15) + 10)


def camera(t, seconds, glide, room):
    """Vertical position: rest on the page heading, glide to the shelf, then drift slowly along it."""
    if room <= 0:
        return 0
    if glide is None:
        return round(ease((t - 0.25 * seconds) / (0.65 * seconds)) * min(room, int(DRIFT * seconds * 0.8)))
    glide = min(glide, room)
    rest = min(1.3, 0.22 * seconds)
    move = max(0.9, min(2.2, 0.3 * seconds))
    late = max(0.0, t - rest - move * 0.8)
    return min(room, round(ease((t - rest) / move) * glide + min(late, 1.0) * late * DRIFT * 0.6))


def backdrop(kind, accent, logo):
    """Navy margin with a soft glow in this week's colour, and the logo in the margin."""
    width, height = SIZE[kind]
    small = Image.new("RGB", (width // 16, height // 16), INK)
    glow = Image.new("L", small.size, 0)
    w, h = small.size
    ImageDraw.Draw(glow).ellipse((-w // 3, -h // 4, w // 2, h // 3), fill=110)
    ImageDraw.Draw(glow).ellipse((w // 2, int(h * 0.7), int(w * 1.3), int(h * 1.25)), fill=90)
    glow = glow.filter(ImageFilter.GaussianBlur(min(w, h) // 5))
    small.paste(Image.new("RGB", small.size, accent[::-1]), (0, 0), glow)
    frame = small.resize((width, height), Image.BICUBIC)
    size, left, top = MARK[kind]
    mark = logo.resize((size, size), Image.LANCZOS)
    frame.paste(mark, (left, top), mark)
    return cv2.cvtColor(numpy.asarray(frame), cv2.COLOR_RGB2BGR)


def card_frame(kind, accent, logo):
    width, height = SIZE[kind]
    plain = Image.new("RGBA", logo.size, (0, 0, 0, 0))
    frame = Image.fromarray(cv2.cvtColor(backdrop(kind, accent, plain), cv2.COLOR_BGR2RGB))
    size = int(min(width, height) * 0.55)
    mark = logo.resize((size, size), Image.LANCZOS)
    frame.paste(mark, ((width - size) // 2, (height - size) // 2), mark)
    return cv2.cvtColor(numpy.asarray(frame), cv2.COLOR_RGB2BGR)


def shelf(photos, size, columns, logo=None):
    """This week's product photos, one per department, on white tiles. Used for the closing shot and thumbnail,
    where the logo gets the middle tile to itself."""
    if logo is not None:
        photos = list(photos)
        rows = (len(photos) + columns) // columns
        photos.insert((rows // 2) * columns + columns // 2, logo)
    width, height = size
    board = Image.new("RGB", size, (238, 241, 246))
    rows = -(-len(photos) // columns)
    gap = round(min(size) * 0.022)
    tile_w, tile_h = (width - gap * (columns + 1)) // columns, (height - gap * (rows + 1)) // rows
    for index, photo in enumerate(photos):
        row, column = divmod(index, columns)
        in_row = min(columns, len(photos) - row * columns)
        shift = (columns - in_row) * (tile_w + gap) // 2
        left, top = gap + column * (tile_w + gap) + shift, gap + row * (tile_h + gap)
        ImageDraw.Draw(board).rounded_rectangle((left, top, left + tile_w, top + tile_h), radius=gap, fill="white")
        inner = (int(tile_w * 0.84), int(tile_h * 0.84))
        item = ImageOps.contain(photo, inner, Image.LANCZOS)
        board.paste(item, (left + (tile_w - item.width) // 2, top + (tile_h - item.height) // 2),
                    item if item.mode == "RGBA" else None)
    return board


def load_photos(paths):
    photos = []
    for path in paths:
        try:
            image = ImageOps.exif_transpose(Image.open(path)).convert("RGBA")
        except Exception as error:
            print(f"STORE_TOUR unreadable photo {path}: {error}")
            continue
        flat = Image.new("RGB", image.size, "white")
        flat.paste(image, (0, 0), image)
        photos.append(flat)
    if len(photos) < 6:
        raise ValueError("Too few product photos for the closing shelf")
    return photos


def fit_page(path, kind):
    """The page photograph at exactly the box width, at least one box tall."""
    width, height, _, _ = BOX[kind]
    image = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if abs(image.shape[1] - width) > 4:
        raise ValueError(f"{path} is {image.shape[1]} pixels wide, not {width}")
    if image[: height].std() < 6:
        raise ValueError(f"{path} is blank")
    image = cv2.copyMakeBorder(image, 0, max(0, height - image.shape[0]), 0, max(0, width - image.shape[1]),
                               cv2.BORDER_REPLICATE)
    return image[:, :width]


def narrate(voice, beats, kind):
    """One audio track for the whole item and the length of each beat."""
    tracks, lengths = [numpy.zeros(int(CARD * RATE), numpy.float32)], []
    for beat in beats:
        samples, rate = voice.create(beat["narration"], voice=VOICE, speed=SPEED[kind], lang="en-us")
        samples = numpy.asarray(samples, numpy.float32).reshape(-1)
        if len(samples) < rate / 3 or numpy.abs(samples).max() < 0.02:
            raise ValueError("A narration line came out silent: " + beat["narration"])
        seconds = len(samples) / rate
        samples = numpy.interp(numpy.arange(int(seconds * RATE)) / RATE, numpy.arange(len(samples)) / rate, samples)
        frames = round((seconds + GAP[kind]) * FPS)
        track = numpy.zeros(frames * RATE // FPS, numpy.float32)
        lead = int(0.1 * RATE)
        usable = min(len(samples), len(track) - lead)
        track[lead:lead + usable] = samples[:usable]
        tracks.append(track)
        lengths.append(frames)
    tracks.append(numpy.zeros(int(CARD * RATE), numpy.float32))
    return numpy.concatenate(tracks), lengths


def chapters(beats, lengths):
    """YouTube chapters: the first at 0:00 and none shorter than ten seconds (short stops share one)."""
    marks, start, names = [], 0.0, []
    clock = CARD
    for index, (beat, frames) in enumerate(zip(beats, lengths)):
        names.append(beat["chapter"])
        clock += frames / FPS
        left = sum(lengths[index + 1:]) / FPS + CARD
        if clock - start >= 10.5 and left >= 10.5 or index == len(beats) - 1:
            marks.append(f"{int(start) // 60}:{int(start) % 60:02} {' / '.join(names)}")
            start, names = clock, []
    return marks


def render(kind, cut, shots, photos, logo, voice, folder):
    import soundfile

    width, height = SIZE[kind]
    bw, bh, left, top = BOX[kind]
    beats = cut["beats"]
    audio, lengths = narrate(voice, beats, kind)
    total = 2 * CARD + sum(lengths) / FPS
    if total > LIMIT[kind] - 1:
        raise ValueError(f"The {kind} tour would run {total:.0f} s, over its limit")
    wav = folder / f"{kind}.wav"
    soundfile.write(wav, audio, RATE)
    closing = cv2.cvtColor(numpy.asarray(shelf(photos, (bw, bh), 5 if kind == "video" else 3)), cv2.COLOR_RGB2BGR)
    base, card = backdrop(kind, cut["accent"], logo), card_frame(kind, cut["accent"], logo)
    output = folder / f"{kind}.mp4"
    encoder = subprocess.Popen(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{width}x{height}",
         "-r", str(FPS), "-i", "-", "-i", str(wav), "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "veryfast",
         "-crf", "18", "-profile:v", "high", "-level", "5.1", "-pix_fmt", "yuv420p",
         "-af", "loudnorm=I=-15:TP=-1.5:LRA=11", "-c:a", "aac", "-b:a", "192k", "-ar", str(RATE), "-ac", "2",
         "-movflags", "+faststart", "-shortest", str(output)], stdin=subprocess.PIPE)
    write = lambda frame: encoder.stdin.write(cv2.cvtColor(frame, cv2.COLOR_BGR2YUV_I420).tobytes())
    for _ in range(round(CARD * FPS)):
        write(card)
    previous, slide = None, round(SLIDE * FPS)
    for index, (beat, frames) in enumerate(zip(beats, lengths)):
        shot = shots.get(beat["shot"])
        page = closing if beat["shot"] == "shelf" else fit_page(shot["image"], kind)
        glide, room = (shot or {}).get("glide"), page.shape[0] - bh
        frame = base.copy()
        region = frame[top:top + bh, left:left + bw]
        for number in range(frames):
            y = camera(number / FPS, frames / FPS, glide, room)
            view = page[y:y + bh]
            if number < slide and previous is None:
                whole = base.copy()
                whole[top:top + bh, left:left + bw] = view
                write(cv2.addWeighted(whole, ease((number + 1) / slide), card, 1 - ease((number + 1) / slide), 0))
                continue
            if number < slide:   # walk through to the next room: alternate sideways and upward
                amount = ease((number + 1) / slide)
                if kind == "short" or index % 2:
                    cut_at = round(bh * amount)
                    region[: bh - cut_at] = previous[cut_at:]
                    region[bh - cut_at:] = view[:cut_at]
                else:
                    cut_at = round(bw * amount)
                    region[:, : bw - cut_at] = previous[:, cut_at:]
                    region[:, bw - cut_at:] = view[:, :cut_at]
            else:
                region[:] = view
            write(frame)
        previous = view.copy()
    last = frame.copy()
    for number in range(round(CARD * FPS)):
        amount = ease((number + 1) / slide)
        write(cv2.addWeighted(card, amount, last, 1 - amount, 0))
    encoder.stdin.close()
    if encoder.wait():
        raise ValueError(f"The {kind} did not encode")
    seconds = seconds_of(output)
    if abs(seconds - total) > 0.6:
        raise ValueError(f"The {kind} runs {seconds:.1f} s, not the planned {total:.1f} s")
    thumb = shelf(photos[:8], (1280, 720), 3, logo) if kind == "video" else shelf(photos[:11], (1080, 1920), 3, logo)
    thumb.save(folder / f"{kind}-thumb.jpg", quality=90)
    # A frame from the middle of every stop, for the quality check.
    sheet, at, stills = folder / f"{kind}-sheet.jpg", CARD, []
    for frames in lengths:
        for share in (0.12, 0.75):
            still = folder / "still.jpg"
            subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{at + share * frames / FPS:.2f}", "-i",
                            str(output), "-frames:v", "1", "-vf", "scale=960:-2" if kind == "video" else "scale=432:-2", str(still)], check=True)
            stills.append(cv2.imread(str(still)))
        at += frames / FPS
    columns = 4 if kind == "video" else 10
    stills += [numpy.zeros_like(stills[0])] * (-len(stills) % columns)
    cv2.imwrite(str(sheet), numpy.vstack([numpy.hstack(stills[i:i + columns]) for i in range(0, len(stills), columns)]),
                [cv2.IMWRITE_JPEG_QUALITY, 82])
    return seconds, lengths


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--day", type=date.fromisoformat, default=None)
    args = parser.parse_args()
    from scripts.speech import Kokoro   # says years, money, acronyms and names as people do

    day = args.day or datetime.now(TIMEZONE).date()
    week = week_number(day)
    folder = args.output.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    plan, store, captures = tour(folder / "pages", week)
    verify_brand_editorial(plan)
    voice = Kokoro(*speech_assets(Path("voice-assets")))
    logo = official_logo("tenthcommerce", folder)
    result = {"brand": "tenthcommerce", "date": day.isoformat(), "tour_week": week, "products": store["total"],
              "departments": len(store["departments"]), "services": store["services"]}
    for kind in ("short", "video"):
        cut, (shots, paths) = plan[kind], captures[kind]
        seconds, lengths = render(kind, cut, shots, load_photos(paths), logo, voice, folder)
        description = cut["description"]
        if kind == "video":
            description += "\n\nChapters\n" + "\n".join(chapters(cut["beats"], lengths))
        description = with_script(description, [beat["narration"] for beat in cut["beats"]])
        title = cut["title"] + (" #shorts" if kind == "short" and len(cut["title"]) <= 91 else "")
        result[kind] = {"file": f"{kind}.mp4", "seconds": round(seconds, 1), "title": title, "description": description,
                        "thumbnail": f"{kind}-thumb.jpg", "theme": "store-tour", "angle": cut["angle"],
                        "narration": [beat["narration"] for beat in cut["beats"]],
                        "tags": cut["tags"] + [f"store-tour-tenthcommerce-w{week}-{kind}"]}
    (folder / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print("V3_TOUR_RENDERED " + json.dumps({k: result[k]["seconds"] for k in ("short", "video")}))


if __name__ == "__main__":
    main()
