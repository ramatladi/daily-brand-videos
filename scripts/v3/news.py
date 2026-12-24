"""Global Newsflix v3: 4K, narrator-only news Shorts and videos.

The screen shows only the official Global Newsflix logo and the story photographs.
No narration, captions, headlines, tags or credits are written on screen; titles,
sources and image credits go in the YouTube description instead.

Shorts are 2160x3840 and at most 2 min 59 s; videos are 3840x2160 and at most 5 min.
One Short and one video a day per edition (Sello, 16 Dec 2026), each a round-up of several stories that fills
most of its time limit when the edition has enough news.
"""

import argparse
import dataclasses
import io
import json
import re
import subprocess
import time
from functools import lru_cache
from urllib.error import HTTPError, URLError
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps

from scripts.edition_video.publish import TIMEZONE
from scripts.edition_video.render import VOICE, read_english_script, speech_assets
from urllib.parse import urlsplit

from scripts.edition_video.source import (ARTICLE, EDITION_NAMES, STALE_FALLBACK_MS, _download_story, edition_url,
                                          fetch, iter_stories)
from scripts.v3.script_text import MAX_BYTES, clean_credit, public, size
from scripts.v3.shortlinks import posted
from scripts.v3.shots import encode_sequence, plan_shots, shot_count

BRAND = Path(__file__).resolve().parents[2] / "assets" / "brand" / "globalnewsflix"
NAVY = (17, 21, 33)
SIZE = {"video": (3840, 2160), "short": (2160, 3840)}
LIMIT = {"video": 295.0, "short": 175.0}  # hard caps 300 s and 179 s, with margin
STORIES = {"video": 10, "short": 8}  # as many as fit the time limit, up to this
MIN_STORIES = 2  # every daily upload covers several stories; a lone story waits for the next day
# A small edition gets only a few illustrated stories a day. Telling all of them at once left one or none for the next
# day, so its channel had uploads only every second day (ZA, IE, IS, SG and IL, 15-21 Dec 2026). With 4 to 7 stories,
# two still-fresh ones wait for tomorrow; fewer stories are each told in more detail (sentence_count).
SCARCE = range(4, 8)
SENTENCES = {"video": 4, "short": 2}
MORE_SENTENCES = {"video": 7, "short": 4}  # with few stories, each is told in more detail to use the time
DEPTH = 40  # articles read per list: one batch now needs more stories than the older single-story videos
FPS = 25
PAN = 1.10  # photo is prepared 10% larger than the frame and panned slowly


def logo(name, width):
    image = Image.open(BRAND / name).convert("RGBA")
    return image.resize((width, round(image.height * width / image.width)), Image.LANCZOS)


def bug_overlay(kind):
    """Small GN circle in a corner that no YouTube or Shorts control covers."""
    width, height = SIZE[kind]
    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    size = 200 if kind == "video" else 230
    mark = logo("gn-circle-512.png", size)
    # Shorts: top-left, below the status bar and clear of the top-right search/menu icons.
    position = (90, 80) if kind == "video" else (110, 330)
    layer.alpha_composite(mark, position)
    return layer


def ident_card(kind):
    """Official white wordmark centred on Global Newsflix navy. No other text."""
    width, height = SIZE[kind]
    card = Image.new("RGB", (width, height), NAVY)
    mark = logo("wordmark-white.png", int(width * (0.5 if kind == "video" else 0.74)))
    card.paste(mark, ((width - mark.width) // 2, (height - mark.height) // 2), mark)
    return card


def thumbnail(photo, kind, out):
    """Custom YouTube thumbnail: the lead story's photo, whole and sharp, with the GN circle. No text."""
    size = (1280, 720) if kind == "video" else (1080, 1920)
    frame = ImageOps.fit(plan_shots(photo, SIZE[kind], 1, NAVY)[0], size, Image.LANCZOS).convert("RGBA")
    mark = logo("gn-circle-512.png", 150 if kind == "video" else 190)
    frame.alpha_composite(mark, (36, 30) if kind == "video" else (60, 170))
    frame.convert("RGB").save(out, quality=90)
    if out.stat().st_size > 2_000_000:
        frame.convert("RGB").save(out, quality=78)
    return out


def frame_photo(photo, kind):
    """The whole photo, never cut off: if its shape differs from the frame's, it is
    fitted inside the frame over a soft, darkened blur of itself (no bars, no text)."""
    width, height = (round(v * PAN) for v in SIZE[kind])
    frame_ratio, photo_ratio = width / height, photo.width / photo.height
    if 0.8 <= photo_ratio / frame_ratio <= 1.25:
        return ImageOps.fit(photo, (width, height), Image.LANCZOS)
    back = ImageOps.fit(photo, (width // 8, height // 8), Image.LANCZOS).filter(ImageFilter.GaussianBlur(6))
    back = back.resize((width, height), Image.LANCZOS)
    back = Image.blend(back, Image.new("RGB", back.size, NAVY), 0.35)
    scale = min(width / photo.width, height / photo.height) / PAN * 0.98  # stays whole while panning
    front = photo.resize((round(photo.width * scale), round(photo.height * scale)), Image.LANCZOS)
    back.paste(front, ((width - front.width) // 2, (height - front.height) // 2))
    return back


def sentences(text):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text or "") if s.strip()]


def seconds_of(path):
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                          "csv=p=0", str(path)]).decode())


def encode(kind, background, wav, out, index, still, overlay=None):
    width, height = SIZE[kind]
    seconds = seconds_of(wav) + 0.5
    if still:
        video = f"[0:v]scale={width}:{height},setsar=1"
    else:
        # Slow, steady pan across the enlarged photo; direction alternates between stories.
        x = ["(iw-ow)*t/{d}", "(iw-ow)*(1-t/{d})", "(iw-ow)/2"][index % 3].format(d=f"{seconds:.2f}")
        y = ["(ih-oh)/2", "(ih-oh)/2", "(ih-oh)*t/{d}".format(d=f"{seconds:.2f}")][index % 3]
        video = f"[0:v]crop={width}:{height}:x='{x}':y='{y}',setsar=1"
    inputs = ["-loop", "1", "-framerate", str(FPS), "-t", f"{seconds:.2f}", "-i", str(background)]
    if overlay:
        inputs += ["-loop", "1", "-framerate", str(FPS), "-t", f"{seconds:.2f}", "-i", str(overlay)]
        graph = f"{video}[bg];[1:v]format=rgba[ov];[bg][ov]overlay=0:0,format=yuv420p[v];[2:a]apad[a]"
        audio = 2
    else:
        graph = f"{video},format=yuv420p[v];[1:a]apad[a]"
        audio = 1
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *inputs, "-i", str(wav),
                    "-filter_complex", graph.replace("[2:a]", f"[{audio}:a]"), "-map", "[v]", "-map", "[a]",
                    "-t", f"{seconds:.2f}", "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
                    "-profile:v", "high", "-level", "5.1", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
                    "-ar", "48000", "-ac", "2", str(out)], check=True)
    return seconds


def load_photo(url):
    photo = Image.open(io.BytesIO(fetch(url, limit=12_000_000))).convert("RGB")
    return photo if photo.width >= 480 else None


def reviewed_story(edition, script_path, now):
    """A non-English edition's story, narrated from its approved English script."""
    record = read_english_script(script_path)
    if record.get("review_status") != "approved" or record.get("edition") != edition:
        raise ValueError("The English script is not approved for this edition")
    story = _download_story(record["article_url"], record["article_id"], edition, int(now.timestamp() * 1000), fetch)
    if story is None:
        raise ValueError("The reviewed story is no longer available on Global Newsflix")
    paragraphs = record["paragraphs"]
    if isinstance(paragraphs, str):
        paragraphs = json.loads(paragraphs)
    return dataclasses.replace(story, title=record["title"], synopsis=record["synopsis"], paragraphs=paragraphs)


_TRANSLATOR = None


def english_story(story):
    """Sello (12 Dec 2026): every edition is narrated in English. A non-English story is machine-translated
    with the pinned local M2M100 model; any segment whose numbers differ from the source is dropped, and the
    story is skipped if its headline or synopsis fails that check."""
    global _TRANSLATOR
    if story.language.lower().split("-")[0] == "en":
        return story
    from scripts.edition_video import translate

    if _TRANSLATOR is None:
        _TRANSLATOR = translate.llm_translation()
    if _TRANSLATOR is None:
        from huggingface_hub import snapshot_download

        directory = snapshot_download(repo_id=translate.MODEL_REPO, revision=translate.MODEL_REVISION,
                                      allow_patterns=translate.MODEL_FILES, token=False)
        _TRANSLATOR = translate.local_translation(directory)
    try:
        draft = translate.translated_draft(story, _TRANSLATOR)
    except ValueError:
        return None
    bad = set(draft["machine_translation"]["numeric_check_segments"])
    if 0 in bad or 1 in bad:
        return None
    paragraphs = [text for index, text in enumerate(draft["paragraphs"], 2) if index not in bad]
    return dataclasses.replace(story, title=draft["title"], synopsis=draft["synopsis"], paragraphs=paragraphs)


def source_reader():
    """Reuse one snapshot within this edition. Retry slow reads, never bypass access errors."""
    @lru_cache(maxsize=96)
    def read(url):
        for attempt in range(2):
            try:
                return fetch(url)
            except (TimeoutError, URLError) as exc:
                if isinstance(exc, HTTPError):
                    if exc.code not in (408, 502, 503, 504):
                        raise
                elif isinstance(exc, URLError) and not isinstance(exc.reason, TimeoutError):
                    raise
                if attempt:
                    if not ARTICLE.fullmatch(urlsplit(url).path):
                        raise
                    print("::warning::One article is unavailable after two reads. Checking other stories.")
                    # An empty page cannot pass the existing article metadata and image checks.
                    return b""
                time.sleep(2)
    return read


def pick_stories(edition, now, count, scripts, used=None):
    """Fresh illustrated stories first; anything this channel already narrated (by link or title) is skipped.
    If the edition has too few stories inside the 48-hour window (common for DK, HK, LU, MC), the list is topped up
    with the edition's own stories from the past week (Sello, 15 Dec 2026: those channels had nothing public)."""
    from scripts.v3.history import normal_title

    used = used or {"urls": [], "titles": []}
    seen_urls = {u.rstrip("/") for u in used["urls"]}
    seen_titles = set(used["titles"])
    picked, inspected, passed_over = [], set(), {"already on the channel": 0, "no usable photo": 0, "failed the translation check": 0}
    download = source_reader()
    unusable = {}   # reason -> article ids the site offers but a round-up cannot use

    def candidates(stale_ms):
        if scripts:
            if not stale_ms:
                for path in scripts:
                    yield reviewed_story(edition, path, now)
            return
        yield from iter_stories(edition, download=download, now=now, language="en", exclude=inspected,
                                stale_ms=stale_ms, depth=DEPTH, why=unusable if stale_ms else None)
        # A feed can contain English stories but no usable pair after history and photo checks.
        if len(picked) < min(count, MIN_STORIES):
            for story in iter_stories(edition, download=download, now=now, exclude=inspected, stale_ms=stale_ms, depth=DEPTH,
                                      why=unusable if stale_ms else None):
                if story.id in inspected:
                    continue
                if posted((story.canonical or "").rstrip("/"), seen_urls):
                    inspected.add(story.id)
                    passed_over["already on the channel"] += 1   # Denmark, 23 Dec 2026: "0 new" without a reason
                    continue
                translated = english_story(story)
                if translated is None:
                    inspected.add(story.id)
                    passed_over["failed the translation check"] += 1   # Monaco, 23 Dec 2026: lost without a word
                else:
                    yield translated
                if len(picked) >= min(count, STORIES["short"]):
                    break

    for stale_ms in (0, STALE_FALLBACK_MS):
        for story in candidates(stale_ms):
            if story is None or story.id in inspected:
                continue
            inspected.add(story.id)
            if posted((story.canonical or "").rstrip("/"), seen_urls) or normal_title(story.title) in seen_titles:
                passed_over["already on the channel"] += 1
                continue
            try:
                photo = load_photo(story.image)
            except Exception:
                photo = None
            if photo is not None:
                picked.append((story, photo))
                seen_urls.add((story.canonical or "").rstrip("/"))
                seen_titles.add(normal_title(story.title))
            else:
                passed_over["no usable photo"] += 1
            if len(picked) >= count:
                return picked
        if stale_ms == 0 and picked and len(picked) >= min(count, STORIES["short"]):
            return picked
        if stale_ms == 0:
            print(f"V3_FALLBACK {edition}: {len(picked)} fresh story(ies); adding the edition's own stories from the past week")
    print(f"V3_PICKED {edition}: {len(picked)} new; passed over " + ", ".join(f"{n} {why}" for why, n in passed_over.items()))
    if len(picked) < MIN_STORIES and unusable:
        print(f"V3_UNUSABLE {edition}: " + ", ".join(f"{len(ids)} {why}" for why, ids in sorted(unusable.items())))
    return picked


def keep_for_tomorrow(stories):
    """(today's stories, the ones held back): what a small edition needs for a round-up on both days."""
    if len(stories) not in SCARCE:
        return stories, []
    latest = sorted(stories[1:], key=lambda item: item[0].fresh_until or "")[-MIN_STORIES:]   # the lead always runs today
    held = {story.id for story, _ in latest}
    return [item for item in stories if item[0].id not in held], latest


def spoken(story, count):
    """The headline plus up to `count` sentences of the story."""
    body = []
    for line in [story.synopsis, *[s for p in story.paragraphs for s in sentences(p)]]:
        if 3 <= len(line.split()) <= 45 and line not in body and line != story.title:
            body.append(line)
        if len(body) >= count:
            break
    return " ".join([story.title.rstrip(".") + ".", *body])


def narration_seconds(text):
    return len(text.split()) / 2.5   # a little slower than the narrator really speaks


def opening(edition):
    return f"This is Global Newsflix {EDITION_NAMES[edition]}."


def closing(edition):
    return f"Read every story at global newsflix dot com, and subscribe to Global Newsflix {EDITION_NAMES[edition]}."


def entry(story, text):
    credit = clean_credit(story.credit)
    credit = credit if credit.lower().startswith("photo") else f"Photo: {credit}"
    return {"id": story.id, "title": story.title, "url": story.canonical, "credit": credit, "script": text}


def fits_description(edition, kind, used):
    """The description carries the whole script (Sello, 24 Dec 2026), so what is said must also fit YouTube's 5,000 bytes."""
    longest_day = datetime(2026, 9, 30, tzinfo=TIMEZONE)
    return size(metadata(edition, longest_day, kind, used)["description"]) <= MAX_BYTES


def sentence_count(kind, stories, edition="ZA"):
    """The most detail per story that still leaves room for every story, in the time and in the description."""
    for count in range(MORE_SENTENCES[kind], SENTENCES[kind], -1):
        texts = [(story, spoken(story, count)) for story, _ in stories]
        if (12 + sum(narration_seconds(text) + 0.5 for _, text in texts) <= LIMIT[kind]
                and fits_description(edition, kind, [entry(*item) for item in texts])):
            return count
    return SENTENCES[kind]


def render(kind, edition, stories, folder, model):
    import soundfile

    width, height = SIZE[kind]
    bug = folder / f"{kind}-bug.png"
    bug_overlay(kind).save(bug)
    ident = folder / f"{kind}-ident.png"
    ident_card(kind).save(ident)
    parts, used, total = [], [], 0.0

    def add(label, text, background, index, still, overlay=None):
        nonlocal total
        audio, rate = model.create(text, voice=VOICE, speed=1.0, lang="en-us")
        wav = folder / f"{kind}-{label}.wav"
        soundfile.write(wav, audio, rate)
        out = folder / f"{kind}-{label}.mp4"
        total += encode(kind, background, wav, out, index, still, overlay)
        parts.append(out)

    def add_story(label, text, photo, overlay):
        """Several moving, full-frame shots cut from the story's own photo (Sello, 15 Dec 2026), not one still."""
        nonlocal total
        audio, rate = model.create(text, voice=VOICE, speed=1.0, lang="en-us")
        wav = folder / f"{kind}-{label}.wav"
        soundfile.write(wav, audio, rate)
        seconds = len(audio) / rate + 0.5
        images = []
        for index, still in enumerate(plan_shots(photo, (width, height), shot_count(seconds), NAVY)):
            path = folder / f"{kind}-{label}-shot{index}.jpg"
            still.save(path, quality=93)
            images.append(path)
        out = folder / f"{kind}-{label}.mp4"
        total += encode_sequence(images, (width, height), wav, seconds, out, FPS, overlay)
        parts.append(out)

    add("intro", opening(edition), ident, 0, True)
    count = sentence_count(kind, stories, edition)
    for number, (story, photo) in enumerate(stories, 1):
        text = spoken(story, count)
        item = entry(story, text)
        if total + narration_seconds(text) + 8 > LIMIT[kind] or not fits_description(edition, kind, [*used, item]):
            continue   # a later, shorter story may still fit
        add_story(f"story{number}", text, photo, bug)
        used.append(item)
        if len(used) == 1:
            thumbnail(photo, kind, folder / f"{kind}-thumb.jpg")
    if not used:
        raise ValueError(f"No illustrated story fits the {kind}")
    add("outro", closing(edition), ident, 0, True)
    listing = folder / f"{kind}.txt"
    listing.write_text("".join(f"file '{p.name}'\n" for p in parts))
    output = folder / f"{kind}.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i",
                    listing.name, "-c", "copy", "-movflags", "+faststart", output.name], check=True, cwd=folder)
    seconds = seconds_of(output)
    if not 15 <= seconds <= (300 if kind == "video" else 179):
        raise ValueError(f"The {kind} runs {seconds:.1f} s, outside its limit")
    return output, seconds, used


def replacement_stories(edition, now, urls):
    """The exact stories an earlier upload carried (scripts.v3.replace), in its order, each with its photo.
    A story that is no longer on Global Newsflix is left out."""
    picked = []
    now_ms = int(now.timestamp() * 1000)
    for url in urls:
        found = ARTICLE.fullmatch(urlsplit(url).path)
        if not found:
            continue
        story = _download_story(url, found[1], edition, now_ms, fetch, STALE_FALLBACK_MS)
        story = english_story(story) if story else None
        if story is None:
            print(f"V3_REPLACE_MISSING {url}")
            continue
        try:
            photo = load_photo(story.image)
        except Exception:
            photo = None
        if photo is not None:
            picked.append((story, photo))
    return picked


def running_order(stories, carried, leads):
    """A later upload opens with stories the earlier one did not carry, then repeats carried ones only to fill its
    time, with anything that already led an upload last."""
    return sorted(stories, key=lambda item: 2 if item[0].canonical in leads else item[0].canonical in carried)


def metadata(edition, now, kind, used):
    name = EDITION_NAMES[edition]
    day = f"{now:%d %B %Y}".lstrip("0")
    slot = "morning" if now.hour < 12 else "evening"
    lead = used[0]["title"]
    suffix = f" | Global Newsflix {name}"
    title = (lead if len(used) == 1 else f"{lead} + {len(used) - 1} more")
    title = (title[: 100 - len(suffix) - 3].rstrip() + "...") if len(title) + len(suffix) > 100 else title
    lines = [f"Global Newsflix {name}, {day}.", "",
             "In this " + ("Short" if kind == "short" else "bulletin") + ": full script", opening(edition), ""]
    for index, item in enumerate(used, 1):   # each story's words open with its headline
        lines += [f"{index}. {item['script']}", f"   {item['url']}", ""]
    lines += [closing(edition), "", f"Read more {name} news on Global Newsflix:", edition_url(edition), "", "Image credits"]
    lines += [f"{index}. {item['credit']}" for index, item in enumerate(used, 1)]
    lines += ["", f"Subscribe to Global Newsflix {name} for new Shorts and bulletins every day."]
    tags = [f"{name} news", "Global Newsflix", f"Global Newsflix {name}", f"{name} news today",
            f"gnf-v3-{edition.lower()}-{now:%Y%m%d}-{slot}-{kind}"]
    return {"title": title + suffix, "description": public("\n".join(lines)), "tags": tags}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edition", choices=EDITION_NAMES)
    parser.add_argument("output", type=Path)
    parser.add_argument("--kinds", default="short", help="short, video or short,video")
    parser.add_argument("--used", type=Path, help="Channel history from scripts.v3.history")
    parser.add_argument("--script", type=Path, action="append", default=[],
                        help="Approved English script (non-English editions); repeatable")
    parser.add_argument("--replace", type=Path, help="Re-render the stories of one earlier upload (scripts.v3.replace)")
    args = parser.parse_args()
    from kokoro_onnx import Kokoro

    now = datetime.now(TIMEZONE)
    folder = args.output.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    kinds = [k.strip() for k in args.kinds.split(",") if k.strip()]
    model = Kokoro(*speech_assets(Path("voice-assets")))
    used = json.loads(args.used.read_text()) if args.used and args.used.exists() else None
    if args.replace:
        swap = json.loads(args.replace.read_text())
        kind = swap["kind"]
        stories = replacement_stories(args.edition, now, swap["urls"])[:STORIES[kind]]
        result = {"edition": args.edition, "date": now.date().isoformat()}
        if not stories:
            result["skipped"] = "the earlier upload's stories are no longer available"
            print("V3_SKIPPED the earlier upload's stories are no longer available; it is kept")
        else:
            path, seconds, used_stories = render(kind, args.edition, stories, folder, model)
            meta = metadata(args.edition, now, kind, used_stories)
            meta["tags"][-1] = f"gnf-v3-{args.edition.lower()}-redo-{swap['id']}"   # never matches the old slot
            result[kind] = {"file": path.name, "seconds": round(seconds, 1), "thumbnail": f"{kind}-thumb.jpg",
                            "replaces": swap["id"], **meta}
            print("V3_RENDERED " + json.dumps({kind: round(seconds, 1)}))
        (folder / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        return
    stories = pick_stories(args.edition, now, sum(STORIES[k] for k in kinds), args.script, used)
    result = {"edition": args.edition, "date": now.date().isoformat()}
    if len(stories) < MIN_STORIES:   # too little news for a round-up: nothing is used up, so tomorrow can carry it
        result["skipped"] = f"{len(stories)} illustrated story(ies), too few for a round-up"
        (folder / "result.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
        print(f"V3_SKIPPED {result['skipped']}")
        return
    if not args.script:
        stories, held = keep_for_tomorrow(stories)
        if held:
            print(f"V3_HELD {len(held)} story(ies) kept for tomorrow's round-up: " + ", ".join(s.id for s, _ in held))
    carried, leads = set(), set()
    for kind in kinds:
        # The Short and the video must not open on the same story (same title = a duplicate upload):
        # each later kind starts with stories not used yet, and is dropped if only earlier leads are left.
        order = running_order(stories, carried, leads)
        if not order or order[0][0].canonical in leads:
            print(f"V3_SKIPPED {kind}: no fresh lead story left after the earlier upload")
            continue
        path, seconds, used_stories = render(kind, args.edition, order[:STORIES[kind]], folder, model)
        print(f"V3_STORIES {kind}: {len(used_stories)} stories in {seconds:.0f} s")
        leads.add(used_stories[0]["url"])
        carried |= {item["url"] for item in used_stories}
        result[kind] = {"file": path.name, "seconds": round(seconds, 1), "thumbnail": f"{kind}-thumb.jpg",
                        **metadata(args.edition, now, kind, used_stories)}
    (folder / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print("V3_RENDERED " + json.dumps({k: v["seconds"] for k, v in result.items() if isinstance(v, dict)}))


if __name__ == "__main__":
    main()
