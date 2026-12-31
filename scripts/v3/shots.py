"""Turn one still photo into several moving, full-frame shots.

Sello's review (15 Dec 2026, morning): videos held one photo for a whole story, and Shorts showed a small landscape
picture on a blurred backdrop. Evening: crops cut faces off and the same photo looked different in a Short and a
video, so crops now keep the people whole (subject_box) and fall back to the whole picture. Each still now becomes a short sequence: a full-frame establishing shot, then detail shots
cropped around the busiest parts of the picture, each with its own slow drift, joined with short cross-fades and
changing about every 4-5 seconds. Shorts fill the portrait frame with full-height crops of the photo; the whole
picture on a soft backdrop appears only as one shot among several, never for a whole story.
No text is ever drawn.
"""

import subprocess

import numpy
from PIL import Image, ImageFilter, ImageOps

PAN = 1.06          # each shot is prepared 6% larger than the frame and drifts gently across it
SHOT_SECONDS = 4.6  # target time on screen per shot
FADE = 0.45         # cross-fade between shots
MIN_CROP = 300      # never blow up a crop narrower than this many source pixels


def _edges(photo, width=160):
    """Edge energy on a small grayscale copy: busy, detailed areas score high, sky and blur low."""
    scale = width / photo.width
    small = photo.convert("L").resize((width, max(1, round(photo.height * scale))), Image.BILINEAR)
    energy = numpy.asarray(small.filter(ImageFilter.FIND_EDGES), dtype=numpy.float64)
    energy[[0, -1], :] = 0
    energy[:, [0, -1]] = 0
    return energy, scale


def _best_windows(photo, crop_w, crop_h, count, taken=()):
    """Up to `count` crop boxes (in photo pixels) of the given size, on the most detailed areas, not overlapping
    each other or the `taken` boxes by more than about a third."""
    energy, scale = _edges(photo)
    h, w = energy.shape
    cw, ch = max(1, round(crop_w * scale)), max(1, round(crop_h * scale))
    if cw > w or ch > h:
        return []
    integral = numpy.pad(energy.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    sums = integral[ch:, cw:] - integral[:-ch, cw:] - integral[ch:, :-cw] + integral[:-ch, :-cw]
    # Mild centre bias: subjects usually sit near the middle; edges of frame are often cropped heads or signage.
    ys, xs = numpy.mgrid[0:sums.shape[0], 0:sums.shape[1]]
    cy, cx = (sums.shape[0] - 1) / 2, (sums.shape[1] - 1) / 2
    bias = 1 - 0.25 * (((ys - cy) / max(cy, 1)) ** 2 + ((xs - cx) / max(cx, 1)) ** 2) / 2
    scores = sums * bias
    boxes = []

    def overlap(a, b):
        ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
        iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
        return ix * iy / ((a[2] - a[0]) * (a[3] - a[1]))

    order = numpy.argsort(scores, axis=None)[::-1]
    for flat in order[: 4000]:
        y, x = divmod(int(flat), scores.shape[1])
        box = (round(x / scale), round(y / scale), round(x / scale) + crop_w, round(y / scale) + crop_h)
        box = (min(box[0], photo.width - crop_w), min(box[1], photo.height - crop_h),
               min(box[2], photo.width), min(box[3], photo.height))
        if all(overlap(box, other) < 0.35 for other in [*boxes, *taken]):
            boxes.append(box)
            if len(boxes) >= count:
                break
    return boxes


def _fit_crop(photo, ratio, fraction):
    """Largest crop of the given aspect ratio, shrunk to `fraction` of it."""
    if photo.width / photo.height > ratio:
        h = photo.height * fraction
        w = h * ratio
    else:
        w = photo.width * fraction
        h = w / ratio
    return round(w), round(h)


def subject_box(photo):
    """The people in a photo (photo pixels): {"keep": every face with a little room, "centre": head and shoulders}.
    None when no face is found or OpenCV is missing (the planner then shows more of the whole picture).

    Sello's review (15 Dec 2026): crops chosen by detail alone cut faces off, most of all in Shorts, and the same
    photo looked different in a channel's Short and video. Faces now decide what every crop must keep."""
    try:
        import cv2
    except ImportError:
        return None
    scale = min(1.0, 900 / max(photo.size))
    small = photo.convert("L").resize((max(1, round(photo.width * scale)), max(1, round(photo.height * scale))))
    gray = cv2.equalizeHist(numpy.asarray(small, dtype=numpy.uint8))
    side = min(gray.shape)
    minimum = (max(24, side // 14),) * 2
    found = []
    for name, flip in (("haarcascade_frontalface_alt2.xml", False), ("haarcascade_profileface.xml", False),
                       ("haarcascade_profileface.xml", True)):
        cascade = cv2.CascadeClassifier(cv2.data.haarcascades + name)
        if cascade.empty():
            continue
        image = cv2.flip(gray, 1) if flip else gray
        for (x, y, w, h) in cascade.detectMultiScale(image, scaleFactor=1.08, minNeighbors=6, minSize=minimum):
            if flip:
                x = image.shape[1] - x - w
            found.append((x, y, w, h))
    # A face shows skin: boxes where few pixels have a skin tone (windows, table tops, patterned walls) are dropped.
    # The YCrCb range is wide enough for every skin tone.
    ycc = cv2.cvtColor(numpy.asarray(photo.convert("RGB").resize(small.size), dtype=numpy.uint8), cv2.COLOR_RGB2YCrCb)
    skin = cv2.inRange(ycc, (0, 133, 77), (255, 180, 135))

    def skin_share(box):
        x, y, w, h = box
        inner = skin[y + h // 5: y + h - h // 5, x + w // 5: x + w - w // 5]
        return inner.mean() / 255 if inner.size else 0
    def detail(box):
        x, y, w, h = box
        return float(gray[y + h // 4: y + 3 * h // 4, x + w // 4: x + 3 * w // 4].std())
    # Stone walls and window frames can pass the skin test, but a face has eyes, brows and a mouth: real faces measured
    # 30-71 here (15 Dec 2026), flat false hits 9-14.
    found = [f for f in found if skin_share(f) >= 0.3 and detail(f) >= 22]
    if not found:
        return None
    biggest = max(w * h for (_x, _y, w, h) in found)
    found = [f for f in found if f[2] * f[3] >= biggest * 0.12]   # drop tiny false hits next to a real face
    # The same face found by more than one detector (front and profile) becomes one averaged box.
    faces = []
    for f in sorted(found, key=lambda b: -b[2] * b[3]):
        for i, g in enumerate(faces):
            ix = max(0, min(f[0] + f[2], g[0] + g[2]) - max(f[0], g[0]))
            iy = max(0, min(f[1] + f[3], g[1] + g[3]) - max(f[1], g[1]))
            if ix * iy > 0.3 * min(f[2] * f[3], g[2] * g[3]):
                faces[i] = tuple((a + b) / 2 for a, b in zip(f, g))
                break
        else:
            faces.append(f)
    clip = lambda v, hi: max(0, min(hi, v / scale))

    def union(grow, group):
        boxes = [(x - grow[0] * w, y - grow[1] * h, x + w + grow[0] * w, y + h + grow[2] * h) for (x, y, w, h) in group]
        return (clip(min(b[0] for b in boxes), photo.width), clip(min(b[1] for b in boxes), photo.height),
                clip(max(b[2] for b in boxes), photo.width), clip(max(b[3] for b in boxes), photo.height))
    # What must stay on screen (every face, with room for hair and chin) and what the crop centres on (head and
    # shoulders); "people" holds the same pair for each face, largest first, for crops on one person at a time.
    def pair(group):
        return {"keep": union((0.1, 0.5, 0.25), group), "centre": union((0.7, 0.55, 1.6), group)}
    people = [pair([f]) for f in sorted(faces, key=lambda f: -f[2] * f[3])]
    tight = {"keep": union((0.0, 0.1, 0.05), faces), "centre": union((0.3, 0.3, 0.6), faces)}
    return {**pair(faces), "people": people if len(faces) > 1 else [], "tight": tight}


def _place(photo, crop_w, crop_h, subject, lean):
    """A crop box of the given size that keeps `subject` inside the part of the crop that stays on screen while the
    shot drifts (the frame shows 1/PAN of the prepared shot). `lean` 0..1 slides it within the room it has.
    None when the subject cannot fit."""
    margin_x = crop_w * (1 - 1 / PAN) * 1.05
    margin_y = crop_h * (1 - 1 / PAN) * 1.05
    sx0, sy0, sx1, sy1 = subject["keep"]
    lo_x, hi_x = max(0, sx1 + margin_x - crop_w), min(photo.width - crop_w, sx0 - margin_x)
    lo_y, hi_y = max(0, sy1 + margin_y - crop_h), min(photo.height - crop_h, sy0 - margin_y)
    if crop_w > photo.width or crop_h > photo.height:
        return None
    # Edges of the photo: the subject may touch them; the crop simply cannot go further.
    if sx0 - margin_x < 0:
        hi_x = max(hi_x, 0)
    if sx1 + margin_x > photo.width:
        lo_x = min(lo_x, photo.width - crop_w)
    if sy0 - margin_y < 0:
        hi_y = max(hi_y, 0)
    if sy1 + margin_y > photo.height:
        lo_y = min(lo_y, photo.height - crop_h)
    if lo_x > hi_x + 0.5 or lo_y > hi_y + 0.5:
        return None
    # Centre on head and shoulders, then slide by `lean` within a quarter of the room either side.
    cx0, cy0, cx1, cy1 = subject["centre"]
    x = (cx0 + cx1) / 2 - crop_w / 2 + (lean - 0.5) * 0.5 * (hi_x - lo_x)
    x = max(lo_x, min(hi_x, x))
    # Vertically, faces sit in the upper part of a good frame.
    y = max(lo_y, min(hi_y, sy0 - margin_y - 0.12 * crop_h))
    x, y = round(max(0, min(x, photo.width - crop_w))), round(max(0, min(y, photo.height - crop_h)))
    return (x, y, x + crop_w, y + crop_h)


def _render(region, size):
    """Resize a crop to the prepared (PAN-enlarged) shot size; sharpen when it had to be enlarged a lot."""
    out = region.resize(size, Image.LANCZOS)
    if size[0] / region.width > 1.6:
        out = out.filter(ImageFilter.UnsharpMask(radius=2, percent=70, threshold=2))
    return out


def whole_on_backdrop(photo, size, tint=(17, 21, 33)):
    """The whole photo over a darkened blur of itself (no bars, no text). Sized so that no edge of the photo ever
    leaves the screen while the shot drifts."""
    width, height = size
    back = ImageOps.fit(photo, (max(1, width // 8), max(1, height // 8)), Image.LANCZOS).filter(ImageFilter.GaussianBlur(6))
    back = Image.blend(back.resize((width, height), Image.LANCZOS), Image.new("RGB", (width, height), tint), 0.35)
    scale = min(width / photo.width, height / photo.height) / PAN * 0.86
    front = _render(photo, (round(photo.width * scale), round(photo.height * scale)))
    back.paste(front, ((width - front.width) // 2, (height - front.height) // 2))
    return back


def close_on_backdrop(photo, size, box, tint=(17, 21, 33)):
    """A square part of the photo across the whole width of a portrait frame, over the soft backdrop. For photos too small to fill the
    frame: the preview of 25 Dec 2026 held one little landscape picture for 28 seconds."""
    width, height = size
    back = ImageOps.fit(photo, (max(1, width // 8), max(1, height // 8)), Image.LANCZOS).filter(ImageFilter.GaussianBlur(6))
    back = Image.blend(back.resize((width, height), Image.LANCZOS), Image.new("RGB", (width, height), tint), 0.35)
    back.paste(_render(photo.crop(box), (width, width)), (0, (height - width) // 2))
    return back


def plan_shots(photo, frame, count, tint=(17, 21, 33)):
    """`count` distinct still images (PAN-enlarged frame size) cut from one photo, in viewing order.

    Every crop keeps the people in the photo whole (subject_box) and never zooms in past about 1.4x the widest
    crop; when no crop of the frame's shape can hold them, that shot shows the whole photo instead. A photo
    without faces leans on the whole picture: one detail crop at most between whole views when its shape differs."""
    width, height = frame
    size = (round(width * PAN) // 2 * 2, round(height * PAN) // 2 * 2)
    ratio = width / height
    similar = 0.8 <= (photo.width / photo.height) / ratio <= 1.25
    subject = subject_box(photo)
    whole = lambda: whole_on_backdrop(photo, size, tint)
    shots, taken = [], []

    def crop(fraction, lean):
        cw, ch = _fit_crop(photo, ratio, fraction)
        if min(cw, ch * ratio) < MIN_CROP:
            return None
        if subject:
            box = _place(photo, cw, ch, subject, lean)
            for i in range(len(subject["people"])):   # too wide for everyone: one person at a time, in turn
                if box is not None and box not in taken:
                    break
                one = subject["people"][(len(taken) + i) % len(subject["people"])]
                box = _place(photo, cw, ch, one, lean)
            if box is None and fraction >= 0.99:
                # A face too tall for the frame's shape (a portrait photo in a landscape video): the faces alone,
                # forehead to chin, between whole views of the picture.
                box = _place(photo, cw, ch, subject["tight"], lean)
        else:
            found = _best_windows(photo, cw, ch, 1, taken if fraction < 0.9 else ())
            box = found[0] if found else None
        if box is None or (box in taken and fraction < 0.9):
            return None
        taken.append(box)
        return _render(photo.crop(box), size)

    def close(lean):
        """A square on the people or the busiest part; None when the photo is too small or cannot hold a face whole."""
        side = min(photo.width, photo.height)
        if side < MIN_CROP or photo.width <= photo.height:
            return None
        if subject:
            box = next((found for one in (subject, *subject["people"], subject["tight"])
                        if (found := _place(photo, side, side, one, lean)) is not None and found not in taken), None)
        else:
            boxes = _best_windows(photo, side, side, 1, taken)
            box = boxes[0] if boxes else None
        if box is None:
            return None
        taken.append(box)
        return close_on_backdrop(photo, size, box, tint)

    if similar:
        plan = [(1.0, 0.5), (0.8, 0.5), (0.9, 0.2), (0.72, 0.75), (0.86, 0.6), (0.95, 0.4)]
    elif subject:
        plan = [(1.0, 0.5), "whole", (0.9, 0.2), (1.0, 0.8), (0.9, 0.8), (1.0, 0.3), "whole"]
    elif ratio < 1:   # a Short's first frame fills the screen; the whole picture follows
        plan = [(1.0, 0.5), "whole", (1.0, 0.2), "whole"]
    else:
        plan = ["whole", (1.0, 0.5), "whole"]
    have_whole = last_whole = False
    for step in plan:
        if len(shots) >= count:
            break
        if step == "whole":
            if last_whole:   # never the same view twice in a row
                continue
            shot, have_whole = whole(), True
        else:
            shot = crop(*step)
            if shot is None and ratio < 1:
                shot = close(step[1])
            if shot is None and not similar and not have_whole:
                step = "whole"
                shot, have_whole = whole(), True   # the whole picture once, when a crop cannot hold the people
        if shot is not None:
            shots.append(shot)
            last_whole = step == "whole"
    if not shots:
        shots.append(whole())
    unique = len(shots)
    while len(shots) < count:   # reuse in order; each reuse gets a different drift
        shots.append(shots[len(shots) % unique])
    return shots[:count]


def shot_count(seconds):
    return max(1, round(seconds / SHOT_SECONDS))


def gallery_shots(photos, frame, first, count, cache, tint=(17, 21, 33)):
    """`count` stills of a story told with several photos, from its shot number `first` on: two shots on one photo, then the next.
    `cache` keeps what was already cut, so a photo that comes round again shows other parts of itself."""
    stills = []
    for number in range(first, first + count):
        pair, side = divmod(number, 2)
        index = pair % len(photos)
        if index not in cache:
            cache[index] = plan_shots(photos[index], frame, 4, tint)
        stills.append(cache[index][(pair // len(photos) * 2 + side) % 4])
    return stills


def with_clips(stills, clips, first, seconds, every=6, start=3):
    """Put a free video clip in place of every sixth still, from the fourth shot on. `clips` is used up in order; a clip shorter
    than `seconds` (the shot with its fade) would freeze, so it is passed over."""
    out = list(stills)
    for index in range(len(out)):
        if (first + index) % every != start:
            continue
        while clips:
            clip = clips.pop(0)
            if clip_seconds(clip) >= seconds:
                out[index] = clip
                break
    return out


def clip_seconds(path):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                                check=True, capture_output=True, text=True).stdout)


def drift(index, seconds):
    """Pan expressions for crop x/y; the direction changes from shot to shot."""
    d = f"{max(seconds, 0.1):.3f}"
    return [
        (f"(iw-ow)*t/{d}", "(ih-oh)/2"),
        (f"(iw-ow)*(1-t/{d})", f"(ih-oh)*t/{d}"),
        ("(iw-ow)/2", f"(ih-oh)*(1-t/{d})"),
        (f"(iw-ow)*t/{d}", f"(ih-oh)*(1-t/{d})"),
    ][index % 4]


def encode_sequence(images, frame, wav, seconds, out, fps=25, overlay=None, crf=19, words=None):
    """Encode stills as a cross-faded sequence of drifting shots under one narration track. `words`: an ASS caption file."""
    width, height = frame
    count = len(images)
    each = seconds / count
    inputs, chains = [], []
    for index, image in enumerate(images):
        length = each + (FADE if index < count - 1 else 0)
        if str(image).endswith(".mp4"):   # a video clip fills the frame and moves by itself
            inputs += ["-t", f"{length:.3f}", "-i", str(image)]
            chains.append(f"[{index}:v]scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,crop={width}:{height},"
                          f"setsar=1,fps={fps},format=yuv420p[s{index}]")
            continue
        inputs += ["-loop", "1", "-framerate", str(fps), "-t", f"{length:.3f}", "-i", str(image)]
        x, y = drift(index, length)
        chains.append(f"[{index}:v]crop={width}:{height}:x='{x}':y='{y}',setsar=1,fps={fps},format=yuv420p[s{index}]")
    graph = ";".join(chains)
    last = "s0"
    for index in range(1, count):
        graph += f";[{last}][s{index}]xfade=transition=fade:duration={FADE}:offset={each * index:.3f}[x{index}]"
        last = f"x{index}"
    audio_index = count
    shown = f",ass={words.name}" if words else ""   # run beside the file, so its path needs no escaping
    if overlay:
        inputs += ["-loop", "1", "-framerate", str(fps), "-t", f"{seconds:.3f}", "-i", str(overlay)]
        graph += f";[{count}:v]format=rgba[ov];[{last}][ov]overlay=0:0{shown},format=yuv420p[v]"
        audio_index = count + 1
    else:
        graph += f";[{last}]null{shown},format=yuv420p[v]"
    graph += f";[{audio_index}:a]apad[a]"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *inputs, "-i", str(wav),
                    "-filter_complex", graph, "-map", "[v]", "-map", "[a]", "-t", f"{seconds:.3f}", "-r", str(fps),
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-profile:v", "high", "-level", "5.1",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", str(out)],
                   check=True, cwd=words.parent if words else None)
    return seconds
