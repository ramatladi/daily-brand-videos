"""Render a clearly titled edition introduction (site walkthrough) video and Short.

Used only for an edition's first upload when it has no eligible illustrated local
article. It is not a news report: it demonstrates the edition's live features and
links to the edition page. News uploads keep their own editorial checks.
"""

import argparse
import json
import re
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
EDITION_STOPS = {
    "Luxembourg": (
        "The Luxembourg front page shows the edition and date above the earlier reports.",
        "Use the section bar to find politics, markets, cost of living and jobs. It also links to opportunities and public tenders.",
        "politics, markets, living costs and public tenders",
    ),
    "Singapore": (
        "The Singapore page can also feature stories from other Global Newsflix editions. Look for the place or edition shown with the story.",
        "Browse Business, Markets and the Economy, or use Cost of Living, Jobs and Opportunities to find practical information.",
        "business, markets, jobs and the cost of living",
    ),
    "Monaco": (
        "Check the Monaco edition name and date at the top, then scroll down to explore earlier stories.",
        "Browse Sport and Markets from the section bar. You can also open Biographies or Science and Technology.",
        "sport, markets, biographies and science",
    ),
}


def lines_for(country, kind):
    url = f"globalnewsflix.com/{EDITION_CODE[country].lower()}/"
    home, sections, _ = EDITION_STOPS[country]
    steps = [
        ("intro", f"Welcome to the Global Newsflix {country} edition. Here is a quick tour of what you can do on it."),
        ("home", home),
        ("sections", sections),
        ("search", "Use search to find news, people and places, and save stories to read later."),
        ("earlier", "Scroll down for earlier coverage, so you can catch up on the stories you missed."),
        ("country", "See Around the world to browse other country editions."),
        ("newsletter", "Sign up for a free weekly roundup of the biggest stories, delivered every Wednesday morning in your time zone."),
        ("outro", f"Visit {url} to start reading. Subscribe to Global Newsflix {country} for new videos and Shorts."),
    ]
    if kind == "short":
        steps = [steps[0], steps[2], steps[4], steps[6], steps[7]]
    return steps


EDITION_CODE = {name: code for code, name in EDITIONS.items()}


def dismiss_consent(page):
    for name in ("Decline", "Reject", "Reject all", "Decline all", "Reject analytics", "Tout refuser", "Refuser"):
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
        page.goto(home, wait_until="domcontentloaded", timeout=60000)
        page.get_by_role("heading", name=re.compile(rf"\b{re.escape(country)}\b"), level=1).first.wait_for(timeout=15000)
        dismiss_consent(page)
        page.wait_for_timeout(1500)

        def shot(name):
            path = folder / f"{kind}-{name}.png"
            page.screenshot(path=str(path))
            shots[name] = path

        shot("home")
        shot("intro")
        nav = page.get_by_role("link", name=re.compile(r"^(Politique|Sport|Business)$")).first
        if nav.count() and nav.is_visible():
            nav.scroll_into_view_if_needed()
        shot("sections")
        search = page.get_by_placeholder(re.compile(r"^(Search (?:for )?news|Rechercher des actualités)")).first
        if search.count() and search.is_visible():
            search.click()
            search.fill(country)
            page.wait_for_timeout(600)
        shot("search")
        page.keyboard.press("Escape")
        earlier = page.get_by_text(re.compile(r"^(Earlier|Older stories|Plus tôt|Articles plus anciens)$")).first
        if earlier.count() and earlier.is_visible():
            earlier.scroll_into_view_if_needed()
        shot("earlier")
        editions = page.get_by_role("heading", name=re.compile(r"^(Around the world|Autour du monde)$")).first
        if editions.count() and editions.is_visible():
            editions.scroll_into_view_if_needed()
        shot("country")
        letter = page.get_by_role("heading", name=re.compile(r"^(Your week in news|Votre semaine en actualités)")).first
        if letter.count() and letter.is_visible():
            letter.scroll_into_view_if_needed()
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
        sub = "A quick tour of the edition" if step == "intro" else "Visit the edition and subscribe"
        size = 54 if kind == "video" else 52
        y = height // 2 - 90
        text_w = width // 2 - 40 if kind == "video" else width - 80
        title_face = font(size, True)
        while step == "outro" and draw.textlength(title, font=title_face) > text_w:
            size -= 1
            title_face = font(size, True)
        for row in wrap(draw, title, title_face, text_w):
            draw.text((40, y), row, font=title_face, fill="white")
            y += size + 10
        draw.text((40, y + 10), sub, font=font(30), fill=(248, 160, 160))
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
    _, _, topics = EDITION_STOPS[country]
    base = (f"Explore the Global Newsflix {country} edition and find its sections on {topics}.\n\n"
            f"Open the Global Newsflix {country} edition\n{url}\n\n")
    tour = ("What this tour covers\n• The edition front page and section bar\n"
            "• Search and saved stories\n• Earlier coverage\n• Other editions\n• The free weekly newsletter\n\n")
    short_tour = "See the section bar, earlier coverage and where to sign up for the free weekly newsletter.\n\n"
    end = (f"Browse other editions\n{SITE}/\n\nSubscribe to Global Newsflix {country} for new videos and Shorts.")
    tags = [f"{country} news", "Global Newsflix", f"Global Newsflix {country}", "news site tour"]
    return {
        "video": {"title": f"Global Newsflix {country}: Tour of the {country} Edition | Site Walkthrough",
                  "description": base + tour + end, "tags": tags + [f"gnf-edition-{code.lower()}-intro-video"]},
        "short": {"title": f"Explore Global Newsflix {country} | Quick Edition Tour",
                  "description": base + short_tour + end, "tags": tags + [f"gnf-edition-{code.lower()}-intro-short"]},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edition", choices=EDITIONS)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    from scripts.speech import Kokoro   # says years, money, acronyms and names as people do

    country = EDITIONS[args.edition]
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    model = Kokoro(*speech_assets(Path("voice-assets")))
    result = {}
    for kind in ("video", "short"):
        path, duration = render(country, kind, output, model)
        result[kind] = {"file": path.name, "seconds": round(duration, 1)}
    (output / "metadata.json").write_text(json.dumps(metadata(country), ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
