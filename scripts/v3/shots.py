"""Turn one still photo into several moving, full-frame shots.

Sello's review (15 Dec 2026): videos held one photo for a whole story, and Shorts showed a small landscape picture
on a blurred backdrop. Each still now becomes a short sequence: a full-frame establishing shot, then detail shots
cropped around the busiest parts of the picture, each with its own slow drift, joined with short cross-fades and
changing about every 4-5 seconds. Shorts fill the portrait frame with full-height crops of the photo; the whole
picture on a soft backdrop appears only as one shot among several, never for a whole story.
No text is ever drawn.
"""

import subprocess

import numpy
from PIL import Image, ImageFilter, ImageOps

PAN = 1.10          # each shot is prepared 10% larger than the frame and drifts across it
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


def _render(region, size):
    """Resize a crop to the prepared (PAN-enlarged) shot size; sharpen when it had to be enlarged a lot."""
    out = region.resize(size, Image.LANCZOS)
    if size[0] / region.width > 1.6:
        out = out.filter(ImageFilter.UnsharpMask(radius=2, percent=70, threshold=2))
    return out


def whole_on_backdrop(photo, size, tint=(17, 21, 33)):
    """The whole photo over a darkened blur of itself (no bars, no text)."""
    width, height = size
    back = ImageOps.fit(photo, (max(1, width // 8), max(1, height // 8)), Image.LANCZOS).filter(ImageFilter.GaussianBlur(6))
    back = Image.blend(back.resize((width, height), Image.LANCZOS), Image.new("RGB", (width, height), tint), 0.35)
    scale = min(width / photo.width, height / photo.height) / PAN * 0.96
    front = _render(photo, (round(photo.width * scale), round(photo.height * scale)))
    back.paste(front, ((width - front.width) // 2, (height - front.height) // 2))
    return back


def plan_shots(photo, frame, count, tint=(17, 21, 33)):
    """`count` distinct still images (PAN-enlarged frame size) cut from one photo, in viewing order."""
    width, height = frame
    size = (round(width * PAN) // 2 * 2, round(height * PAN) // 2 * 2)
    ratio = width / height
    photo_ratio = photo.width / photo.height
    similar = 0.8 <= photo_ratio / ratio <= 1.25
    shots = []
    if similar:
        shots.append(ImageOps.fit(photo, size, Image.LANCZOS))
        fractions = (0.68, 0.6, 0.74, 0.55)
    else:
        # Different shape (e.g. a landscape photo in a Short): lead with a full-height crop on the busiest area.
        fractions = (1.0, 0.86, 1.0, 0.8)
    taken = []
    for fraction in fractions:
        if len(shots) >= count:
            break
        cw, ch = _fit_crop(photo, ratio, fraction)
        if min(cw, ch * ratio) < MIN_CROP and shots:
            continue
        found = _best_windows(photo, cw, ch, 1, taken)
        if not found:
            continue
        taken.append(found[0])
        shots.append(_render(photo.crop(found[0]), size))
        if not similar and len(shots) == 1 and count > 1:
            shots.append(whole_on_backdrop(photo, size, tint))   # one look at the whole picture, early on
    if not similar and len(shots) < 2:
        shots.append(whole_on_backdrop(photo, size, tint))
    unique = len(shots)
    while len(shots) < count:   # a small photo: reuse its shots in order; each reuse gets a different drift
        shots.append(shots[len(shots) % unique])
    return shots[:count]


def shot_count(seconds):
    return max(1, round(seconds / SHOT_SECONDS))


def drift(index, seconds):
    """Pan expressions for crop x/y; the direction changes from shot to shot."""
    d = f"{max(seconds, 0.1):.3f}"
    return [
        (f"(iw-ow)*t/{d}", "(ih-oh)/2"),
        (f"(iw-ow)*(1-t/{d})", f"(ih-oh)*t/{d}"),
        ("(iw-ow)/2", f"(ih-oh)*(1-t/{d})"),
        (f"(iw-ow)*t/{d}", f"(ih-oh)*(1-t/{d})"),
    ][index % 4]


def encode_sequence(images, frame, wav, seconds, out, fps=25, overlay=None, crf=19):
    """Encode stills as a cross-faded sequence of drifting shots under one narration track."""
    width, height = frame
    count = len(images)
    each = seconds / count
    inputs, chains = [], []
    for index, image in enumerate(images):
        length = each + (FADE if index < count - 1 else 0)
        inputs += ["-loop", "1", "-framerate", str(fps), "-t", f"{length:.3f}", "-i", str(image)]
        x, y = drift(index, length)
        chains.append(f"[{index}:v]crop={width}:{height}:x='{x}':y='{y}',setsar=1,fps={fps},format=yuv420p[s{index}]")
    graph = ";".join(chains)
    last = "s0"
    for index in range(1, count):
        graph += f";[{last}][s{index}]xfade=transition=fade:duration={FADE}:offset={each * index:.3f}[x{index}]"
        last = f"x{index}"
    audio_index = count
    if overlay:
        inputs += ["-loop", "1", "-framerate", str(fps), "-t", f"{seconds:.3f}", "-i", str(overlay)]
        graph += f";[{count}:v]format=rgba[ov];[{last}][ov]overlay=0:0,format=yuv420p[v]"
        audio_index = count + 1
    else:
        graph += f";[{last}]format=yuv420p[v]"
    graph += f";[{audio_index}:a]apad[a]"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *inputs, "-i", str(wav),
                    "-filter_complex", graph, "-map", "[v]", "-map", "[a]", "-t", f"{seconds:.3f}", "-r", str(fps),
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-profile:v", "high", "-level", "5.1",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", str(out)],
                   check=True)
    return seconds
