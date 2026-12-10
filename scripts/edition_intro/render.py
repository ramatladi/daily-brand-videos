"""Render a clearly titled edition introduction (site walkthrough) video and Short.

Used only for an edition's first upload when it has no eligible illustrated local
article. It is not a news report: it demonstrates the edition's live features and
links to the edition page. News uploads keep their own editorial checks.
"""

import argparse
import json
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from scripts.edition_video.render import BOLD, FONT, VOICE, speech_assets

EDITIONS = {"LU": "Luxembourg", "SG": "Singapore", "MC": "Monaco"}
SITE = "https://globalnewsflix.com"
SIZE = {"video": (1280, 720), "short": (720, 1280)}
VIEWPORT = {"video": {"width": 1280, "height": 720}, "short": {"width": 412, "height": 732}}
RED = (225, 29, 42)
INK = (11, 15, 25)


def lines_for(country, kind):
    url = f"globalnewsflix.com/{EDITION_CODE[country].lower()}/"
    steps = [
        ("intro", f"Welcome to the Global Newsflix {country} edition. Here is a quick tour of what you can do on it."),
        ("home", f"The {country} front page opens on the latest local coverage, with the date and edition shown at the top."),
        ("sections", "The section bar takes you straight to policy, markets, the economy, lifestyle, crime and justice, cost of living and jobs."),
        ("search", "Use search to find news, people and places, and save stories to read later."),
        ("earlier", "Scroll down for earlier coverage, so you can catch up on the stories you missed."),
        ("country", "Switch to any other edition, or to global coverage, from the country button at the top."),
        ("newsletter", "Sign up for a free weekly roundup of the biggest stories, delivered every Wednesday morning in your time zone."),
        ("outro", f"Visit {url} to start reading. Subscribe to Global Newsflix {country} for new videos and Shorts."),
    ]
    if kind == "short":
        steps = [steps[0], steps[2], steps[4], steps[6], steps[7]]
    return steps


EDITION_CODE = {name: code for code, name in EDITIONS.items()}


def dismiss_consent(page):
    for name in ("Decline", "Reject", "Reject all", "Decline all", "Reject analytics"):
        button = page.get_by_role("button", name=name, exact=True)
        if button.count():
            try:
                button.first.click(timeout=2000)
                return
            except Exception:
                pass


def capture(country, kind, folder):
    from playwright.sync_api import sync_playwright

    code = EDITION_CODE[country]
    home = f"{SITE}/{code.lower()}/"
    shots = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport=VIEWPORT[kind], device_scale_factor=2 if kind == "short" else 1,
                                      locale="en-US", is_mobile=kind == "short", has_touch=kind == "short")
        page = context.new_page()
        page.goto(home, wait_until="networkidle", timeout=60000)
        dismiss_consent(page)
        page.wait_for_timeout(1500)

        def shot(name):
            path = folder / f"{kind}-{name}.png"
            page.screenshot(path=str(path))
            shots[name] = path

        shot("home")
        shot("intro")
        nav = page.get_by_role("link", name="Policy").first
        if nav.count():
            nav.scroll_into_view_if_needed()
        shot("sections")
        search = page.get_by_placeholder("Search for news, people, places")
        if search.count() and search.first.is_visible():
            search.first.click()
            search.first.type(country, delay=60)
            page.wait_for_timeout(800)
        shot("search")
        page.keyboard.press("Escape")
        earlier = page.get_by_text("Earlier", exact=True)
        if earlier.count():
            earlier.first.scroll_into_view_if_needed()
            page.mouse.wheel(0, 200)
            page.wait_for_timeout(800)
        shot("earlier")
        page.evaluate("window.scrollTo(0, 0)")
        picker = page.get_by_role("button", name=country)
        if picker.count() and picker.first.is_visible():
            try:
                picker.first.click(timeout=3000)
                page.wait_for_timeout(800)
            except Exception:
                pass
        shot("country")
        page.keyboard.press("Escape")
        letter = page.get_by_text("Your week in news", exact=False)
        if letter.count():
            letter.first.scroll_into_view_if_needed()
            page.wait_for_timeout(800)
        shot("newsletter")
        page.evaluate("window.scrollTo(0, 0)")
        page.wait_for_timeout(500)
        shot("outro")
        browser.close()
    return shots


def font(size, bold=False):
    return ImageFont.truetype(BOLD if bold else FONT, size)


def wrap(draw, text, face, width):
    words, rows, row = text.split(), [], ""
    for word in words:
        test = (row + " " + word).strip()
        if draw.textlength(test, font=face) <= width:
            row = test
        else:
            rows.append(row)
            row = word
    return rows + [row] if row else rows


def frame(kind, country, step, text, shot, out):
    width, height = SIZE[kind]
    canvas = Image.new("RGB", (width, height), INK)
    draw = ImageDraw.Draw(canvas)
    draw.rectangle([0, 0, width, 6], fill=RED)
    draw.text((32, 22), "GLOBAL NEWSFLIX", font=font(26 if kind == "video" else 30, True), fill="white")
    draw.text((32, 56 if kind == "video" else 60), f"{country.upper()} EDITION · SITE TOUR", font=font(18 if kind == "video" else 22, True), fill=(248, 160, 160))
    top = 96 if kind == "video" else 110
    caption_h = 150 if kind == "video" else 300
    if step in ("intro", "outro"):
        title = f"Global Newsflix {country}" if step == "intro" else f"globalnewsflix.com/{EDITION_CODE[country].lower()}/"
        sub = "A quick tour of the edition" if step == "intro" else "Start reading now"
        size = 54 if kind == "video" else 52
        y = height // 2 - 90
        text_w = width // 2 - 40 if kind == "video" else width - 80
        for row in wrap(draw, title, font(size, True), text_w):
            draw.text((40, y), row, font=font(size, True), fill="white"); y += size + 10
        draw.text((40, y + 10), sub, font=font(30, False), fill=(248, 160, 160))
        image = Image.open(shot).convert("RGB")
        thumb_w = width // 3 if kind == "video" else width - 80
        image.thumbnail((thumb_w, height // 3))
        if kind == "video":
            canvas.paste(image, (width - image.width - 40, height // 2 - image.height // 2))
        else:
            canvas.paste(image, (40, height - image.height - 120))
    else:
        image = Image.open(shot).convert("RGB")
        area = (width - 64, height - top - caption_h - 16)
        image.thumbnail(area)
        canvas.paste(image, ((width - image.width) // 2, top))
        face = font(28 if kind == "video" else 34)
        y = height - caption_h + 8
        for row in wrap(draw, text, face, width - 64)[:4]:
            draw.text((32, y), row, font=face, fill="white"); y += face.size + 8
    canvas.save(out)


def render(country, kind, folder, model):
    import soundfile

    shots = capture(country, kind, folder)
    parts = []
    for index, (step, line) in enumerate(lines_for(country, kind)):
        audio, rate = model.create(line, voice=VOICE, speed=1.02, lang="en-us")
        wav = folder / f"{kind}-{index}.wav"
        soundfile.write(wav, audio, rate)
        png = folder / f"{kind}-{index}.png"
        frame(kind, country, step, line, shots[step], png)
        clip = folder / f"{kind}-{index}.mp4"
        width, height = SIZE[kind]
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-loop", "1", "-i", str(png), "-i", str(wav),
                        "-af", "apad=pad_dur=0.45", "-shortest", "-r", "24", "-c:v", "libx264", "-preset", "veryfast",
                        "-pix_fmt", "yuv420p", "-vf", f"scale={width}:{height}", "-c:a", "aac", "-ar", "48000", "-ac", "2",
                        str(clip)], check=True)
        parts.append(clip)
    listing = folder / f"{kind}-list.txt"
    listing.write_text("".join(f"file '{part.name}'\n" for part in parts))
    output = folder / f"{kind}.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing),
                    "-c", "copy", "-movflags", "+faststart", str(output)], check=True, cwd=folder)
    duration = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                              "csv=p=0", str(output)]).decode())
    limit = 300 if kind == "video" else 179
    if not 10 < duration <= limit:
        raise ValueError(f"{kind} duration {duration:.1f}s is outside 10s-{limit}s")
    return output, duration


def metadata(country):
    code = EDITION_CODE[country]
    url = f"{SITE}/{code.lower()}/"
    base = (f"A quick tour of the Global Newsflix {country} edition: local coverage, sections from policy and markets "
            f"to cost of living and jobs, search, saved stories, earlier coverage and a free weekly newsletter.\n\n"
            f"Open the Global Newsflix {country} edition\n{url}\n\n")
    tour = ("What this tour covers\n• The {c} front page and its latest coverage\n• The section bar\n"
            "• Search and saved stories\n• Earlier coverage\n• Switching editions\n• The free weekly newsletter\n\n").format(c=country)
    end = (f"Explore global coverage too\n{SITE}/?global=1\n\nSubscribe to Global Newsflix {country} for new videos and Shorts.")
    tags = [f"{country} news", "Global Newsflix", f"Global Newsflix {country}", "news site tour"]
    return {
        "video": {"title": f"Global Newsflix {country}: Tour of the {country} Edition | Site Walkthrough",
                  "description": base + tour + end, "tags": tags + [f"gnf-edition-{code.lower()}-intro-video"]},
        "short": {"title": f"Global Newsflix {country} Edition in 30 Seconds | Site Tour",
                  "description": base + end, "tags": tags + [f"gnf-edition-{code.lower()}-intro-short"]},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edition", choices=EDITIONS)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    from kokoro_onnx import Kokoro

    country = EDITIONS[args.edition]
    args.output.mkdir(parents=True, exist_ok=True)
    model = Kokoro(*speech_assets(Path("voice-assets")))
    result = {}
    for kind in ("video", "short"):
        path, duration = render(country, kind, args.output, model)
        result[kind] = {"file": path.name, "seconds": round(duration, 1)}
    (args.output / "metadata.json").write_text(json.dumps(metadata(country), ensure_ascii=False, indent=1))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
