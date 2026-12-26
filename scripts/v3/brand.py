"""Brand channels v3: 4K, narrator-only Shorts and videos with the channel's official logo.

Reuses the brand pipeline's topic selection, live-site capture and editorial check (scripts.brand_video),
then renders to Sello's standard (11-12 Dec 2026): Shorts 2160x3840 <= 2:59, videos 3840x2160 <= 5:00;
the first frame is the subject itself, with the narrator already speaking (YouTube audit, 25 Dec 2026: no silent logo card first);
the official logo (the channel's own YouTube avatar) is a small corner mark throughout and closes each video;
the site footage fills the frame; narration only, with no title cards or link cards on screen. An article's photo carries captions of the
narrator's words (Sello, 25 Dec 2026: "make captions, except where destructive"); a recording or screenshot does not, its own text would be covered.
Titles, links and details go in the description.
"""

import argparse
import json
import re
import subprocess
import tempfile
import urllib.request
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageOps

from scripts.brand_video.demand import Demand
from scripts.brand_video.editorial import BRAND_NAMES, verify_brand_editorial
from scripts.brand_video.fresh import NothingNew
from scripts.brand_video.preview import DEMOS, source_for
from scripts.edition_video.publish import TIMEZONE
from scripts.edition_video.render import VOICE, speech_assets
from scripts.v3 import captions as on_screen
from scripts.v3.quality import item_faults
from scripts.v3.script_text import with_script
from scripts.v3.shots import PAN, encode_sequence, plan_shots, shot_count, whole_on_backdrop

SIZE = {"video": (3840, 2160), "short": (2160, 3840)}
LIMIT = {"video": 300.0, "short": 179.0}
INK = (10, 19, 34)
FPS = 25
MIN_SECONDS = 10
# The site footage or photo sits in its own box; the logo mark sits in the margin, never on top of content.
BOX = {"video": (3302, 1858, 269, 151), "short": (1772, 3150, 194, 420)}   # width, height, left, top
MARK = {"video": (210, 30, 90), "short": (240, 960, 110)}                   # size, left, top
CHANNELS = json.loads((Path(__file__).resolve().parent.parent / "channels.json").read_text())["brands"]


def run(*args, cwd=None):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *map(str, args)], check=True, cwd=cwd)


def seconds_of(path):
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                          "csv=p=0", str(path)]).decode())


def official_logo(brand, folder):
    """The channel's own avatar (its official logo), from the public channel page, as a circle."""
    page = urllib.request.urlopen(urllib.request.Request(
        f"https://www.youtube.com/channel/{CHANNELS[brand]}", headers={"User-Agent": "Mozilla/5.0",
                                                                        "Accept-Language": "en"}), timeout=60).read()
    match = re.search(rb'<meta property="og:image" content="([^"]+)"', page)
    if not match:
        raise ValueError("The channel's official logo could not be found")
    url = re.sub(r"=s\d+[^\"]*$", "=s2048-no-rj", match.group(1).decode())
    path = folder / "logo.png"
    path.write_bytes(urllib.request.urlopen(url, timeout=60).read())
    image = Image.open(path).convert("RGBA")
    mask = Image.new("L", image.size, 0)
    ImageDraw.Draw(mask).ellipse((0, 0, image.width - 1, image.height - 1), fill=255)
    image.putalpha(mask)
    return image


def cards(kind, logo, folder):
    width, height = SIZE[kind]
    card = Image.new("RGB", (width, height), INK)
    size = int(min(width, height) * 0.55)
    mark = logo.resize((size, size), Image.LANCZOS)
    card.paste(mark, ((width - size) // 2, (height - size) // 2), mark)
    card.save(folder / f"{kind}-card.png")
    bug = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    size, left, top = MARK[kind]
    bug.alpha_composite(logo.resize((size, size), Image.LANCZOS), (left, top))
    bug.save(folder / f"{kind}-bug.png")


def thumbnail(kind, hero, logo, out):
    """Custom YouTube thumbnail: the item's own site still, whole, over a soft fill of itself, with the
    channel's logo in the corner. No text, so it never repeats or contradicts the title."""
    size = (1280, 720) if kind == "video" else (1080, 1920)
    still = Image.open(hero).convert("RGB")
    back = ImageOps.fit(still, (size[0] // 8, size[1] // 8), Image.LANCZOS).filter(ImageFilter.GaussianBlur(5))
    frame = back.resize(size, Image.LANCZOS).point(lambda v: int(v * 0.72)).convert("RGBA")
    inner = (int(size[0] * 0.9), int(size[1] * 0.78))
    front = ImageOps.contain(still, inner, Image.LANCZOS)
    frame.paste(front, ((size[0] - front.width) // 2, (size[1] - front.height) // 2))
    mark = logo.resize((140, 140) if kind == "video" else (180, 180), Image.LANCZOS)
    frame.alpha_composite(mark, (30, 26) if kind == "video" else (50, 60))
    frame.convert("RGB").save(out, quality=90)
    if out.stat().st_size > 2_000_000:
        frame.convert("RGB").save(out, quality=78)
    return out


def silent_card(kind, folder, name, seconds=2.4):
    out = folder / f"{kind}-{name}.mp4"
    run("-loop", 1, "-framerate", FPS, "-t", seconds, "-i", folder / f"{kind}-card.png",
        "-f", "lavfi", "-t", seconds, "-i", "anullsrc=r=48000:cl=stereo",
        "-vf", "format=yuv420p", "-r", FPS, "-c:v", "libx264", "-preset", "veryfast", "-crf", 19,
        "-c:a", "aac", "-b:a", "192k", "-shortest", out)
    return out


def render(kind, cut, capture, folder, voice):
    import soundfile

    recording, intervals, hero = capture
    width, height = SIZE[kind]
    parts, total = [], 0.0
    for index, (beat, interval) in enumerate(zip(cut["beats"], intervals, strict=True)):
        line = beat["narration"].strip()
        audio, rate = voice.create(line, voice=VOICE, speed=1.0, lang="en-us")
        wav = folder / f"{kind}-voice-{index}.wav"
        soundfile.write(wav, audio, rate)
        duration = len(audio) / rate + 0.35
        total += duration
        if total + 2.4 > LIMIT[kind] - 2:
            raise ValueError(f"The {kind} narration does not fit within its limit")
        bw, bh, left, top = BOX[kind]
        if not recording:
            # Journal brands (MutualChapter, Glacier Models): the article's one photo used to sit in a box for the
            # whole video. Sello (15 Dec 2026): it now fills the frame as several moving shots that change every
            # few seconds, each beat starting on a different part of the picture.
            photo = Image.open(interval or hero).convert("RGB")   # a guide has one picture per beat
            count = shot_count(duration)
            if interval:   # a game screenshot: always whole, because a crop cuts through its labels and score
                stills = [whole_on_backdrop(photo, tuple(round(v * PAN) // 2 * 2 for v in (width, height)), INK)] * count
            else:
                stills = plan_shots(photo, (width, height), count + index % 3, INK)[index % 3:][:count]
            images = []
            for number, still in enumerate(stills):
                path = folder / f"{kind}-beat-{index}-shot{number}.jpg"
                still.save(path, quality=93)
                images.append(path)
            words = None
            if not interval:
                words = folder / f"{kind}-beat-{index}.ass"
                words.write_text(on_screen.ass(kind, on_screen.spread(0.0, len(audio) / rate, line)), encoding="utf-8")
            out = folder / f"{kind}-beat-{index}.mp4"
            encode_sequence(images, (width, height), wav, duration, out, FPS, folder / f"{kind}-bug.png", words=words)
            parts.append(out)
            continue
        if recording:
            span = max(0.3, float(interval["end"]) - float(interval["start"]))
            source = ["-ss", interval["start"], "-i", recording]
            speed = min(1.0, duration / span)
            frame = (f"[0:v]trim=duration={span},setpts={speed}*(PTS-STARTPTS),"
                     f"scale={bw}:{bh}:force_original_aspect_ratio=decrease:flags=lanczos,"
                     f"pad={width}:{height}:{left}+({bw}-iw)/2:{top}+({bh}-ih)/2:color=0x0a1322,fps={FPS},"
                     f"tpad=stop_mode=clone:stop_duration={duration},setsar=1[s];")
        else:
            # A still: shown whole, drifting slowly, over a blurred, darkened fill of itself.
            source = ["-loop", 1, "-framerate", FPS, "-i", hero]
            zw, zh = int(bw * 1.06) // 2 * 2, int(bh * 1.06) // 2 * 2
            drift = "(iw-ow)*t/%.3f" % duration if index % 2 == 0 else "(iw-ow)*(1-t/%.3f)" % duration
            frame = (f"[0:v]split[a][b];[a]scale={width // 8}:{height // 8}:force_original_aspect_ratio=increase,"
                     f"crop={width // 8}:{height // 8},gblur=sigma=6,scale={width}:{height},"
                     f"eq=brightness=-0.28:saturation=0.8[bg];"
                     f"[b]scale={zw}:{zh}:force_original_aspect_ratio=decrease:flags=lanczos,"
                     f"crop=trunc(iw/1.06/2)*2:trunc(ih/1.06/2)*2:x='{drift}':y='(ih-oh)/2'[fg];"
                     f"[bg][fg]overlay=x='{left}+({bw}-w)/2':y='{top}+({bh}-h)/2',fps={FPS},setsar=1[s];")
        frame += "[s][1:v]overlay=0:0,format=yuv420p[v];[2:a]apad[a]"
        out = folder / f"{kind}-beat-{index}.mp4"
        run(*source, "-loop", 1, "-i", folder / f"{kind}-bug.png", "-i", wav, "-filter_complex", frame,
            "-map", "[v]", "-map", "[a]", "-t", duration, "-r", FPS, "-c:v", "libx264", "-preset", "veryfast",
            "-crf", 19, "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", 48000, "-ac", 2, out)
        parts.append(out)
    if kind == "video":
        parts.append(silent_card(kind, folder, "outro"))
    listing = folder / f"{kind}.txt"
    listing.write_text("".join(f"file '{p.name}'\n" for p in parts))
    output = folder / f"{kind}.mp4"
    run("-f", "concat", "-safe", 0, "-i", listing.name, "-c:v", "libx264", "-preset", "veryfast", "-crf", 19,
        "-profile:v", "high", "-level", "5.1", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart", output.name, cwd=folder)
    seconds = seconds_of(output)
    if not MIN_SECONDS <= seconds <= LIMIT[kind]:
        raise ValueError(f"The {kind} runs {seconds:.1f} s, outside its limit")
    return output, seconds


def fresh_brand(brand, day, kinds, used, folder, *, guides_only=False, demand=None):
    """({kind: cut}, {kind: capture}) of things this demo brand's channel does not have yet."""
    from scripts.brand_video.fresh import fresh_items
    from scripts.brand_video.guides import capture_guide, select_guide

    def demo_source(offering, target):
        plan, captures, _proof = source_for(brand, day, offering, target)
        verify_brand_editorial(plan)
        return plan, captures

    items = fresh_items(
        brand, day, kinds, used, folder, guides_only=guides_only, demand=demand, demo_source=demo_source,
        guide_plan=lambda taken, wanted: select_guide(brand, day, used_urls=taken["urls"], used_titles=taken["titles"], kinds=wanted, demand=demand),
        guide_capture=lambda plan, target, kind: capture_guide(plan, target, kind=kind))
    return {kind: item[0] for kind, item in items.items()}, {kind: item[1] for kind, item in items.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("brand", choices=CHANNELS)
    parser.add_argument("output", type=Path)
    parser.add_argument("--kinds", default="short")
    parser.add_argument("--offering", default="")
    parser.add_argument("--used", type=Path, help="Channel history from scripts.v3.history")
    parser.add_argument("--replace", type=Path, help="Re-render the article of one earlier upload (scripts.v3.replace)")
    parser.add_argument("--guides", action="store_true", help="Demo brands: the site's newest guide, not a tool demo")
    args = parser.parse_args()
    swap = json.loads(args.replace.read_text()) if args.replace else None
    if swap:   # the same article, the same kind; nothing else is rendered
        args.offering, args.kinds = swap["urls"][0], swap["kind"]
    from kokoro_onnx import Kokoro

    # Diagnostic branch only: which articles could be used today. Renders and publishes nothing.
    from scripts.brand_video import journals as J
    site, day = J.SITES[args.brand], datetime.now(TIMEZONE).date()
    demand, reader = Demand(brand=BRAND_NAMES[args.brand]), J.fetch_public
    urls = J.discover(site, reader)
    print("STOCK listed", len(urls))
    import re
    raw = reader(site.origin + site.listing).decode()
    print("STOCK pagelinks", sorted(set(re.findall(r'href="([^"]*(?:page|journal\?|journal/page|archive|category)[^"]*)"', raw)))[:30])
    for path in ("/robots.txt", "/sitemap.xml", "/journal/feed.xml", "/feed.xml", "/journal?page=2"):
        try:
            text = reader(site.origin + path).decode()
            found = [u for u in dict.fromkeys(re.findall(r"https?://[^<\s\"']+|/journal/[a-z0-9-]+", text)) if site.article_url(u)]
            print("STOCK path", path, len(text), "articles", len(set(map(site.article_url, found))), "| maps", re.findall(r"Sitemap: (\S+)|<loc>([^<]*sitemap[^<]*)</loc>", text)[:5])
            urls += [u for u in map(site.article_url, found) if u not in urls]
        except (OSError, ValueError) as error:
            print("STOCK path", path, type(error).__name__, error)
    urls = list(dict.fromkeys(urls))[24:]
    for url in urls[:140]:
        try:
            page = J.parse_page(reader(url))
            search = demand(page.title, " ".join(page.sections))
            if not search:
                print("STOCK no-search", url, "|", page.title); continue
            source = J.read_journal(site, url, page, day)
            _, source["image_details"] = J.verified_image(source["image"], reader)
            J.episode_plan(args.brand, source, page, search)
            print("STOCK OK", source["published"], url, "|", page.title, "|", search)
        except (OSError, ValueError) as error:
            print("STOCK refused", url, "|", page.title, "|", type(error).__name__, str(error)[:200])
    raise SystemExit(0)
    now = datetime.now(TIMEZONE)
    folder = args.output.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    kinds = [k.strip() for k in args.kinds.split(",") if k.strip()]
    slot = "morning" if now.hour < 12 else "evening"
    extra = {}
    if args.brand == "tenthcommerce":
        # Four rotating themes (Review, Compare, Pairings, Spec Decoder): the morning Short, the video and the
        # evening Short each get their own theme and product. Only the requested formats are captured.
        extra = {"slots": ("short-morning" if slot == "morning" else "short-evening", "video"), "kinds": tuple(kinds)}
    used = json.loads(args.used.read_text()) if args.used and args.used.exists() else {"urls": [], "titles": []}
    if args.brand not in DEMOS and not swap:
        extra["used_urls"] = tuple(used["urls"])   # journals and products: never a story already posted
    day, capture_folder = now.date().isoformat(), Path(tempfile.mkdtemp(prefix="brand-v3-")) / "capture"
    # Sello, 25 Dec 2026: only titles that answer a real search (demand.py). A named offering or a redo is his own choice.
    demand = None if swap or args.offering else Demand(brand=BRAND_NAMES[args.brand])
    try:
        if args.brand in DEMOS and not swap and not args.offering:
            plan, captures = fresh_brand(args.brand, day, kinds, used, capture_folder, guides_only=args.guides, demand=demand)
        else:
            if args.brand not in DEMOS and not swap:
                extra["used_titles"] = tuple(used["titles"])
                extra["demand"] = demand
            plan, captures, _proof = source_for(args.brand, day, args.offering, capture_folder, **extra)
            verify_brand_editorial(plan)
        kinds = [kind for kind in kinds if kind in captures]
    except (ValueError, NothingNew):
        if not demand or demand.passed or not demand.refused:
            raise   # a real fault: something qualified but could not be made, or there was nothing to look at
        reason = demand.report()
        (folder / "result.json").write_text(json.dumps({"brand": args.brand, "date": day, "skipped": reason}, ensure_ascii=False, indent=1),
                                            encoding="utf-8")
        print(f"V3_BRAND_SKIPPED {reason}")
        return
    if demand:
        print("V3_SEARCHES " + json.dumps(demand.passed, ensure_ascii=False) + " refused " + str(len(demand.refused)))
    result = {"brand": args.brand, "date": now.date().isoformat()}
    for kind in list(kinds):   # the last look before a long render: an uncertain item is held, with its reason
        if faults := item_faults(plan[kind], [beat["narration"] for beat in plan[kind]["beats"]]):
            result.setdefault("held", []).append({"kind": kind, "title": plan[kind]["title"], "url": plan[kind].get("url"), "reasons": faults})
            print("V3_HOLD " + json.dumps(result["held"][-1], ensure_ascii=False))
            kinds.remove(kind)
    if not kinds:
        result["skipped"] = "held by the editorial check: " + "; ".join(r for item in result["held"] for r in item["reasons"])
        (folder / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"V3_BRAND_SKIPPED {result['skipped']}")
        return
    voice = Kokoro(*speech_assets(Path("voice-assets")))
    logo = official_logo(args.brand, folder)
    for kind in kinds:
        cards(kind, logo, folder)
        path, seconds = render(kind, plan[kind], captures[kind], folder, voice)
        thumbnail(kind, captures[kind][2], logo, folder / f"{kind}-thumb.jpg")
        cut = plan[kind]
        title = cut["title"] + (" #shorts" if kind == "short" and len(cut["title"]) <= 91 else "")   # never cut to fit the hashtag
        result[kind] = {"file": path.name, "seconds": round(seconds, 1), "title": title[:100],
                        "thumbnail": f"{kind}-thumb.jpg",
                        "description": with_script(cut["description"], [beat["narration"] for beat in cut["beats"]]),
                        "tags": list(cut.get("tags", []))[:12] + [f"brand-v3-{args.brand}-{now:%Y%m%d}-{slot}-{kind}"
                                                                    if not swap else f"brand-v3-{args.brand}-redo-{swap['id']}"]}
        if swap:
            result[kind]["replaces"] = swap["id"]
        if cut.get("theme"):
            result[kind]["theme"] = cut["theme"]
    (folder / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print("V3_BRAND_RENDERED " + json.dumps({k: v["seconds"] for k, v in result.items() if isinstance(v, dict)}))


if __name__ == "__main__":
    main()
