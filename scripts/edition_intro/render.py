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
SCALE = {"video": 1.5, "short": 2}
ROOT = Path(__file__).resolve().parents[2]
BRAND = ROOT / "assets" / "brand" / "globalnewsflix"
NAVY = (17, 21, 33)
SANS_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FPS = 25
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


def dismiss_location(page):
    prompt = page.get_by_text(re.compile(r"Is this your location|Est-ce votre emplacement|Ist das Ihr Standort|votre emplacement", re.I)).first
    if not (prompt.count() and prompt.is_visible()):
        return
    closers = page.locator("button").filter(has_text=re.compile(r"^\s*[\u2715\u00d7xX]\s*$"))
    named = page.get_by_role("button", name=re.compile(r"^(Close|Fermer|Schlie\u00dfen|Dismiss)$", re.I))
    for group in (closers, named):
        for index in range(group.count()):
            button = group.nth(index)
            if button.is_visible():
                try:
                    button.click(timeout=2000)
                    page.wait_for_timeout(400)
                except Exception:
                    pass
            if not prompt.is_visible():
                return
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    if prompt.is_visible():
        raise ValueError("The location prompt is still covering the page")


def capture(country, kind, folder):
    from playwright.sync_api import sync_playwright

    code = EDITION_CODE[country]
    home = f"{SITE}/{code.lower()}/"
    shots = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport=VIEWPORT[kind], device_scale_factor=SCALE[kind],
                                      locale="en-US", is_mobile=kind == "short", has_touch=kind == "short")
        page = context.new_page()
        page.goto(home, wait_until="domcontentloaded", timeout=60000)
        page.get_by_role("heading", name=re.compile(rf"\b{re.escape(country)}\b"), level=1).first.wait_for(timeout=15000)
        dismiss_consent(page)
        page.wait_for_timeout(1500)

        def shot(name):
            dismiss_consent(page)
            dismiss_location(page)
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
            earlier.evaluate("element => element.scrollIntoView({block: 'start'})")
            page.mouse.wheel(0, -90)
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(1500)
        shot("earlier")
        editions = page.get_by_role("heading", name=re.compile(r"^(Around the world|Autour du monde)$")).first
        if editions.count() and editions.is_visible():
            editions.scroll_into_view_if_needed()
            page.wait_for_timeout(1500)
        shot("country")
        letter = page.get_by_role("heading", name=re.compile(r"^(Your week in news|Votre semaine en actualités)")).first
        if letter.count() and letter.is_visible():
            letter.evaluate("element => element.scrollIntoView({block: 'start'})")
            page.mouse.wheel(0, -90)
            page.wait_for_timeout(1200)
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


def logo(name, width):
    image = Image.open(BRAND / name).convert("RGBA")
    return image.resize((width, round(image.height * width / image.width)), Image.LANCZOS)


def face(path, size):
    return ImageFont.truetype(path, size)


def ident(kind, country):
    width, height = SIZE[kind]
    layer = Image.new("RGBA", (width, height), NAVY + (255,))
    mark = logo("wordmark-white.png", int(width * (0.62 if kind == "video" else 0.82)))
    x, y = (width - mark.width) // 2, height // 2 - mark.height
    layer.alpha_composite(mark, (x, y))
    draw = ImageDraw.Draw(layer)
    draw.rectangle([x, y + mark.height + 26, x + mark.width, y + mark.height + 32], fill=RED)
    for text, size, top, colour in ((country.upper(), 36 if kind == "video" else 42, 52, "white"),
                                    ("EDITION TOUR", 22 if kind == "video" else 26, 104 if kind == "video" else 112, (248, 160, 160))):
        f = face(SANS_BOLD, size)
        draw.text(((width - draw.textlength(text, font=f)) // 2, y + mark.height + top), text, font=f, fill=colour)
    return layer


def outro(kind, country):
    width, height = SIZE[kind]
    layer = Image.new("RGBA", (width, height), NAVY + (255,))
    mark = logo("wordmark-white.png", int(width * (0.5 if kind == "video" else 0.78)))
    y = height // 2 - mark.height - (60 if kind == "video" else 140)
    layer.alpha_composite(mark, ((width - mark.width) // 2, y))
    draw = ImageDraw.Draw(layer)
    y += mark.height + 40
    url = f"globalnewsflix.com/{EDITION_CODE[country].lower()}/"
    for text, f, colour in ((f"Explore the {country} edition", face(SANS, 32 if kind == "video" else 36), (205, 210, 220)),
                            (url, face(SANS_BOLD, 44 if kind == "video" else 46), "white")):
        draw.text(((width - draw.textlength(text, font=f)) // 2, y), text, font=f, fill=colour)
        y += int(f.size * 1.5)
    button = f"Subscribe to Global Newsflix {country}"
    size = 26 if kind == "video" else 28
    f = face(SANS_BOLD, size)
    while draw.textlength(button, font=f) + 48 > width - 60:
        size -= 1
        f = face(SANS_BOLD, size)
    bw = draw.textlength(button, font=f) + 48
    bx, by = (width - bw) // 2, y + 24
    draw.rounded_rectangle([bx, by, bx + bw, by + f.size + 30], radius=(f.size + 30) // 2, fill=RED)
    draw.text((bx + 24, by + 14), button, font=f, fill="white")
    return layer


def caption_layer(kind, country, text):
    width, height = SIZE[kind]
    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    band = 230 if kind == "video" else 520
    top = height - band
    shade = Image.new("L", (1, band))
    for y in range(band):
        shade.putpixel((0, y), int(240 * min(1.0, (y / band) * 1.6)))
    layer.paste(Image.new("RGBA", (width, band), NAVY + (255,)), (0, top), shade.resize((width, band)))
    draw = ImageDraw.Draw(layer)
    tag = f"{country.upper()} EDITION \u00b7 SITE TOUR"
    tf = face(SANS_BOLD, 18 if kind == "video" else 22)
    margin = 40
    text_w = width - margin * 2 - (90 if kind == "video" else 140)
    size = 34 if kind == "video" else 40
    limit = 3 if kind == "video" else 6
    cf = face(SANS_BOLD, size)
    while len(wrap(draw, text, cf, text_w)) > limit and size > 24:
        size -= 2
        cf = face(SANS_BOLD, size)
    rows = wrap(draw, text, cf, text_w)
    if len(rows) > limit:
        raise ValueError(f"Caption does not fit: {text}")
    line_h = int(cf.size * 1.25)
    bottom = height - (36 if kind == "video" else 330)
    y = bottom - line_h * len(rows)
    panel = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    ImageDraw.Draw(panel).rounded_rectangle([margin - 18, y - tf.size - 44, width - margin + 18 - (0 if kind == "video" else 100), bottom + 16],
                                            radius=14, fill=NAVY + (232,))
    layer.alpha_composite(panel)
    bug = logo("gn-circle-512.png", 64 if kind == "video" else 76)
    panel_right = width - margin + 18 - (0 if kind == "video" else 100)
    layer.alpha_composite(bug, (panel_right - bug.width - 14, y - tf.size - 34))
    draw = ImageDraw.Draw(layer)
    tw = draw.textlength(tag, font=tf) + 24
    draw.rectangle([margin, y - tf.size - 28, margin + tw, y - 10], fill=RED)
    draw.text((margin + 12, y - tf.size - 22), tag, font=tf, fill="white")
    for row in rows:
        draw.text((margin, y), row, font=cf, fill="white")
        y += line_h
    return layer


def segment(kind, background, overlay, wav, out, still):
    width, height = SIZE[kind]
    seconds = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                             "csv=p=0", str(wav)]).decode()) + 0.5
    frames = int(seconds * FPS)
    if still:
        base = f"[0:v]scale={width}:{height},format=yuv420p[bg]"
        inputs = ["-loop", "1", "-t", f"{seconds:.2f}", "-i", str(background)]
    else:
        base = (f"[0:v]scale={width * 2}:{height * 2}:force_original_aspect_ratio=increase,crop={width * 2}:{height * 2},"
                f"zoompan=z='min(1+0.0006*on,1.06)':x='iw/2-(iw/zoom/2)':y='0':d={frames}:s={width}x{height}:fps={FPS}[bg]")
        inputs = ["-i", str(background)]
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *inputs, "-loop", "1", "-t", f"{seconds:.2f}",
                    "-i", str(overlay), "-i", str(wav), "-filter_complex",
                    f"{base};[1:v]format=rgba[ov];[bg][ov]overlay=0:0:shortest=1,format=yuv420p[v];[2:a]apad[a]",
                    "-map", "[v]", "-map", "[a]", "-t", f"{seconds:.2f}", "-r", str(FPS), "-c:v", "libx264",
                    "-preset", "veryfast", "-crf", "20", "-c:a", "aac", "-ar", "48000", "-ac", "2", str(out)], check=True)


def render(country, kind, folder, model):
    import soundfile

    shots = capture(country, kind, folder)
    parts = []
    for index, (step, line) in enumerate(lines_for(country, kind)):
        audio, rate = model.create(line, voice=VOICE, speed=1.02, lang="en-us")
        wav = folder / f"{kind}-{index}.wav"
        soundfile.write(wav, audio, rate)
        overlay = folder / f"{kind}-{index}.png"
        still = step in ("intro", "outro")
        layer = ident(kind, country) if step == "intro" else outro(kind, country) if step == "outro" else caption_layer(kind, country, line)
        layer.save(overlay)
        clip = folder / f"{kind}-{index}.mp4"
        segment(kind, overlay if still else shots[step], overlay, wav, clip, still)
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
    from kokoro_onnx import Kokoro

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
