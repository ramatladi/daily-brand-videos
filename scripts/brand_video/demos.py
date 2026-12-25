"""Record real public product usage and gameplay for the daily brand videos."""

import argparse
from contextlib import contextmanager
import copy
from datetime import date, timedelta
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
from urllib.parse import parse_qs, urlsplit
import wave

from .contifield_extra import EXTRA_CAPTURES
from .frontier36_extra import CAPTURES as FRONTIER36_CAPTURES
from .nuna_extra import CAPTURES as NUNA_CAPTURES
from .demos_catalog import ROTATION, select_demo


VIEWPORTS = {"wide": (1280, 720), "vertical": (720, 1280)}


class DemoError(RuntimeError):
    """The site did not produce the interaction evidence required for publication."""


class Evidence:
    def __init__(self, page, folder):
        self.page = page
        self.folder = folder
        self.started = time.monotonic()
        self.clips = {}

    @contextmanager
    def frame(self, name, locator=None, *, dwell=800):
        start = time.monotonic() - self.started
        if locator is not None:
            locator.scroll_into_view_if_needed()
        yield
        still = self.folder / f"{name}.png"
        self.page.screenshot(path=still)
        self.page.wait_for_timeout(dwell)
        self.clips[name] = {"file": still.name, "start": round(start, 3),
                            "end": round(time.monotonic() - self.started, 3)}


def prayer_calculator(page, proof, day):
    from playwright.sync_api import expect

    heading = page.get_by_role("heading", name="Prayer-time calculator", exact=True)
    expect(heading).to_be_visible()
    with proof.frame("tool", heading):
        pass
    chosen_day = day + timedelta(days=1)
    zone = "Africa/Johannesburg"
    method = "Muslim World League calculation"
    with proof.frame("input", page.locator('input[name="lat"]')):
        page.get_by_label("Latitude", exact=True).fill("-26.2041")
        page.get_by_label("Longitude", exact=True).fill("28.0473")
        page.get_by_label(re.compile("IANA time zone", re.I)).fill(zone)
        page.get_by_label("Local date", exact=True).fill(chosen_day.isoformat())
        page.get_by_label("Calculation method", exact=True).select_option(label=method)
    submit = page.get_by_role("button", name="Calculate times", exact=True)
    result = page.locator("[data-live-result]")
    times = {}
    with proof.frame("result", submit):
        submit.click()
        result.scroll_into_view_if_needed()
        expect(result.get_by_role("heading", name=re.compile(rf"\b{chosen_day.day} {chosen_day:%B %Y}\b"))).to_be_visible()
        expect(result).to_contain_text(zone)
        expect(result).to_contain_text(method)
        expect(result).to_contain_text(re.compile(r"\bCoordinates:\s*-26\.2041,\s*28\.0473"))
        observed = result.inner_text()
        for prayer in ("Fajr", "Dhuhr", "Asr", "Maghrib", "Isha"):
            match = re.search(rf"\b{prayer}\s+([0-2]\d:[0-5]\d)\b", observed)
            if not match:
                raise DemoError(f"No calculated {prayer} time appeared in the result")
            times[prayer] = match[1]
        if not re.search(r"Qibla bearing:\s*\d+(?:\.\d+)?°", observed):
            raise DemoError("No Qibla bearing appeared for the submitted coordinates")
    return {"date": chosen_day.isoformat(), "zone": zone, "method": method, "prayer_times": times}


def calendar_converter(page, proof, day, *, ethiopian=False):
    from playwright.sync_api import expect

    heading = page.get_by_role("heading", name="Ethiopian calendar" if ethiopian else "Hijri date converter", exact=True)
    expect(heading).to_be_visible()
    with proof.frame("tool", heading):
        pass
    chosen_day = day + timedelta(days=7)
    with proof.frame("input", page.locator('select[name="from"]')):
        page.locator('select[name="from"]').select_option("gregorian")
        for field, value in (("year", chosen_day.year), ("month", chosen_day.month), ("day", chosen_day.day)):
            page.locator(f'input[name="{field}"]').fill(str(value))
    result = page.locator("[data-live-result]")
    page.get_by_role("button", name=re.compile(r"^convert(?: date)?$", re.I)).click()
    expected = {"from": ["gregorian"], "year": [str(chosen_day.year)],
                "month": [str(chosen_day.month)], "day": [str(chosen_day.day)]}
    page.wait_for_url(lambda url: all(parse_qs(urlsplit(url).query).get(k) == v for k, v in expected.items()))
    expect(result).to_contain_text("Ethiopian (Amete Mihret)" if ethiopian else "Umm al-Qura Hijri")
    if page.locator("[data-live-error]").is_visible():
        raise DemoError("The submitted calendar date was not converted")
    with proof.frame("result", result):
        values = result.locator(".result-numbers strong").all_inner_texts()
        if len(values) != 3 or not all(value.isdigit() for value in values):
            raise DemoError("The converter did not return a calendar year, month and day")
        if ethiopian:
            expect(page.locator(f'[data-live-grid] [aria-current="date"][aria-label*="{chosen_day}"]')).to_be_visible()
    return {"input_date": chosen_day.isoformat(), "result": dict(zip(("year", "month", "day"), values))}


def product_download(page, button, output):
    with page.expect_download(timeout=15000) as download_info:
        button.click()
    download = download_info.value
    download.save_as(output)
    return output


def wav_evidence(path):
    with wave.open(str(path), "rb") as stream:
        rate = stream.getframerate()
        frame_count = stream.getnframes()
        if frame_count < rate or stream.getsampwidth() != 2:
            raise DemoError("Audio Studio did not produce a usable WAV recording")
        while block := stream.readframes(rate):
            if any(abs(int.from_bytes(block[i:i + 2], "little", signed=True)) > 256
                   for i in range(0, len(block), 2)):
                return {"output_format": "WAV", "sample_rate": rate, "audio_seconds": round(frame_count / rate, 2)}
    raise DemoError("The downloaded WAV is silent")


def audio_studio(page, proof, day):
    from playwright.sync_api import expect

    editor = page.get_by_role("textbox", name="Text to convert", exact=True)
    expect(editor).to_be_visible(timeout=180000)
    with proof.frame("tool", editor):
        pass
    scripts = (
        "On a clear morning, take the path to the lookout and watch the sun rise over the hills.",
        "The market opens early. Take your time, try a cup of local coffee, and look for the seasonal stalls.",
        "Leave the town square, walk toward the river, and stop at the old stone bridge for a view of the water.",
    )
    with proof.frame("input", editor):
        editor.fill(scripts[day.toordinal() % len(scripts)])
        voice = page.get_by_label("Speech voice", exact=True)
        voice.select_option("af_heart")
        expect(voice).to_have_value("af_heart")
    page.get_by_role("button", name="Create audio", exact=True).click()
    download = page.get_by_role("button", name=re.compile(r"^Download WAV\b", re.I))
    expect(download).to_be_visible(timeout=180000)
    with proof.frame("result", download, dwell=1200):
        output = product_download(page, download, proof.folder / "verified-sample.wav")
        facts = wav_evidence(output)
    return {"voice": "Heart, American English female", **facts}


def qr_studio(page, proof, _day):
    from PIL import Image
    from playwright.sync_api import expect

    link_mode = page.get_by_role("button", name="Link", exact=True)
    field = page.get_by_placeholder("https://example.com", exact=True)
    try:
        expect(link_mode).to_be_visible(timeout=90_000)
        if link_mode.get_attribute("aria-pressed") != "true":
            link_mode.click()
        expect(field).to_be_visible(timeout=30_000)
    except AssertionError as error:
        raise DemoError(f"The QR Studio link editor did not load at {urlsplit(page.url).path} ({page.title()})") from error
    preview = page.get_by_role("img", name="QR code preview", exact=True)
    expect(preview).to_be_visible()
    with proof.frame("tool", field):
        previous = preview.evaluate("canvas => canvas.toDataURL()")
    destination = "https://frontier36.com/text-to-speech"
    with proof.frame("input", field):
        field.fill(destination)
    page.wait_for_function("""initial => {
        const canvas = document.querySelector('canvas[aria-label="QR code preview"]');
        return !!canvas && canvas.toDataURL() !== initial;
    }""", arg=previous)
    download = page.get_by_role("button", name=re.compile(r"^PNG$|^Download PNG\b", re.I))
    expect(download).to_be_visible()
    with proof.frame("result", preview):
        output = product_download(page, download, proof.folder / "verified-qr.png")
        with Image.open(output) as image:
            if image.format != "PNG" or min(image.size) < 128 or len(set(image.convert("L").getextrema())) < 2:
                raise DemoError("QR Studio did not generate a nonblank PNG")
            size = list(image.size)
    page.get_by_role("button", name="Read QR code", exact=True).click()
    page.locator('input[type="file"][accept="image/*"]').set_input_files(output)
    decoded = page.locator(".qr-result pre")
    expect(decoded).to_have_text(destination)
    with proof.frame("verification", decoded):
        pass
    return {"destination": destination, "format": "PNG", "image_size": size, "decoded_match": True}


PULSE_LANE = """canvas => {
    const ctx = canvas.getContext('2d');
    const y = Math.round(374 * canvas.height / 480);
    for (let lane = 0; lane < 4; lane++) {
        const x = Math.round((207 + lane * 100) * canvas.width / 720);
        const [r, g, b] = ctx.getImageData(x, y, 1, 1).data;
        if (r + g + b > 273 && Math.max(r, g, b) - Math.min(r, g, b) > 35) return String(lane + 1);
    }
    return '';
}"""

ORBIT_WINDOW = """canvas => {
    const ctx = canvas.getContext('2d');
    let spark = -1;
    const lime = [];
    const count = 120;
    for (let i = 0; i < count; i++) {
        const angle = i * Math.PI * 2 / count;
        const x = Math.round((360 + Math.cos(angle) * 155) * canvas.width / 720);
        const y = Math.round((235 + Math.sin(angle) * 155) * canvas.height / 480);
        const [r, g, b] = ctx.getImageData(x, y, 1, 1).data;
        if (r > 220 && g > 210 && b > 220) spark = i;
        lime.push(r > 145 && g > 172 && b < 192 && g - b > 38);
    }
    return spark >= 0 && lime[(spark - 3 + count) % count] && lime[(spark + 3) % count] ? 'Space' : '';
}"""


def play_game(page, proof, *, title, sensor):
    from playwright.sync_api import expect

    player_link = page.get_by_role("link", name=f"Play {title}", exact=True)
    expect(player_link).to_be_visible()
    player_link.click()
    dialog = page.get_by_role("dialog", name=title, exact=True)
    expect(dialog.get_by_text("FREE PLAY", exact=True)).to_be_visible()
    board = dialog.get_by_role("img", name=re.compile(rf"^{re.escape(title)} game board", re.I))
    score = dialog.locator("#game-score")
    expect(score).to_have_text("0")
    with proof.frame("tool", board):
        pass
    with proof.frame("input", board):
        dialog.get_by_role("button", name="Start game", exact=True).click()
    with proof.frame("result", board, dwell=600):
        samples, pressed, points = [], 0, 0
        started = time.monotonic()
        last_input = started - 1
        while time.monotonic() - started < 24:
            key = board.evaluate(sensor)
            if key and time.monotonic() - last_input > 0.33:
                page.keyboard.press(key)
                pressed += 1
                last_input = time.monotonic()
            current = int(re.sub(r"[^0-9]", "", score.inner_text()) or "0")
            if current > points:
                samples.append(current)
                points = current
            elapsed = time.monotonic() - started
            if len(samples) >= 3 and elapsed >= 9:
                break
            if dialog.locator("#game-overlay").is_visible():
                break
            page.wait_for_timeout(42)
        if len(samples) < 3:
            raise DemoError(f"No usable {title} recording: only {len(samples)} scored moves from {pressed} inputs")
    return {"mode": "free play", "scored_moves": len(samples), "peak_score": points, "inputs": pressed}


def finish_frontier_setup(page, action):
    from playwright.sync_api import TimeoutError as PlaywrightTimeout, expect

    setup = page.get_by_role("dialog", name="Setting Up", exact=True)
    download = setup.get_by_role("button", name=re.compile(r"^Download language tools\b"))
    retry = setup.get_by_role("button", name="Try again", exact=True)
    if action == "audio-studio":
        editor = page.get_by_role("textbox", name="Text to convert", exact=True)
    else:
        editor = page.get_by_role("button", name="Link", exact=True)
    available = editor.or_(download).or_(retry).first
    try:
        available.wait_for(state="visible", timeout=180_000)
        if retry.is_visible():
            retry.click()
            expect(retry).to_be_hidden(timeout=5_000)
            available.wait_for(state="visible", timeout=180_000)
        if download.is_visible() and download.is_enabled():
            download.click()
        expect(editor).to_be_visible(timeout=300_000)
    except (AssertionError, PlaywrightTimeout) as error:
        detail = " ".join(setup.inner_text(timeout=1_000).split())[:320] if setup.is_visible() else page.title()
        raise DemoError(f"Frontier36 did not finish its normal setup: {detail}") from error


def run_offering(page, proof, plan):
    day = date.fromisoformat(plan["date"])
    action = plan["offering"]
    if action in EXTRA_CAPTURES:
        return EXTRA_CAPTURES[action](page, proof, day)
    if action in FRONTIER36_CAPTURES:
        return FRONTIER36_CAPTURES[action](page, proof, day)
    if action in NUNA_CAPTURES:
        return NUNA_CAPTURES[action](page, proof, day)
    if action in {"audio-studio", "qr-studio"}:
        finish_frontier_setup(page, action)
    if action in {"hijri-converter", "ethiopian-calendar"}:
        return calendar_converter(page, proof, day, ethiopian=action == "ethiopian-calendar")
    if action in {"pulse-orchard", "orbit-snap"}:
        return play_game(page, proof, title=plan["source"]["title"],
                         sensor=PULSE_LANE if action == "pulse-orchard" else ORBIT_WINDOW)
    return {"prayer-calculator": prayer_calculator, "audio-studio": audio_studio,
            "qr-studio": qr_studio}[action](page, proof, day)


def video_properties(path, size):
    inspected = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                "stream=width,height:format=duration", "-of", "json", str(path)],
                               check=True, capture_output=True, text=True)
    data = json.loads(inspected.stdout)
    stream = data["streams"][0]
    duration = float(data["format"]["duration"])
    if (stream["width"], stream["height"]) != size or duration < 3:
        raise DemoError("The recording has the wrong frame size or is too short")
    return duration


def capture_demo(plan, output, *, headless=True, aspect="wide", chromium_executable=None):
    """Capture a continuous, unmodified browser recording and the visible evidence for a demo."""
    from playwright.sync_api import TimeoutError as PlaywrightTimeout, sync_playwright

    brand, day, offering = (plan[key] for key in ("brand", "date", "offering"))
    trusted = select_demo(brand, day, offering=offering)
    url = "https://nunagaming.com/" if brand == "nunagaming" else trusted["source"]["url"]
    size = VIEWPORTS[aspect]
    viewport = {"width": size[0], "height": size[1]}
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    configured_browser = chromium_executable or os.environ.get("CHROME")
    use_firefox = brand == "frontier36" and os.environ.get("FRONTIER_CAPTURE_BROWSER") == "firefox" and not chromium_executable
    launch_options = {"headless": headless, "executable_path": configured_browser}
    if use_firefox:
        launch_options.pop("executable_path")
    elif brand == "frontier36":
        # Its normal setup uses Chrome's official on-device language downloads.
        launch_options["ignore_default_args"] = ["--disable-background-networking", "--disable-component-update"]
    with tempfile.TemporaryDirectory(prefix="capture-", dir=output) as workspace:
        folder = Path(workspace)
        with sync_playwright() as runner:
            browser_engine = runner.firefox if use_firefox else runner.chromium
            browser = browser_engine.launch(**launch_options)
            context = browser.new_context(viewport=viewport, record_video_size=viewport,
                                          record_video_dir=folder / "raw", locale="en-US",
                                          timezone_id="Africa/Johannesburg", accept_downloads=True)
            page = context.new_page()
            proof = Evidence(page, folder)
            try:
                if offering in EXTRA_CAPTURES or offering in FRONTIER36_CAPTURES or offering in NUNA_CAPTURES:
                    # Prime the recording before navigation so later evidence keeps its timestamps.
                    page.screenshot()
                response = page.goto(url, wait_until="domcontentloaded", timeout=45000)
                if not response or not response.ok:
                    raise DemoError(f"The public demo page did not load successfully ({response.status if response else 'no response'})")
                if urlsplit(page.url).hostname != urlsplit(url).hostname:
                    raise DemoError("The public demo redirected to an unexpected site")
                # Privacy banners can appear late and cover the demo; dismiss them whenever they show.
                consent = page.get_by_role("button", name=re.compile(r"^(Reject analytics|Reject all|Decline|Decline all)$"))
                try:
                    page.add_locator_handler(consent.first, lambda button: button.click(timeout=3000))
                except AttributeError:
                    pass
                try:
                    consent.first.click(timeout=4000)
                except PlaywrightTimeout:
                    pass
                observed = run_offering(page, proof, trusted)
                if urlsplit(page.url).hostname != urlsplit(url).hostname:
                    raise DemoError("The result appeared on a different site from the demo")
            finally:
                context.close()
            raw = folder / "recording.webm"
            page.video.save_as(raw)
            browser.close()
        duration = video_properties(raw, size)
        for clip in proof.clips.values():
            clip["end"] = min(clip["end"], duration)
            if clip["end"] <= clip["start"]:
                raise DemoError("A required evidence segment is missing from the recording")
        if not all(beat["evidence"] in proof.clips for cut in ("video", "short") for beat in trusted[cut]["beats"]):
            raise DemoError("The recording is missing a scene required by the editorial plan")
        manifest = copy.deepcopy(trusted)
        manifest["source"]["image"] = "result.png"
        manifest["source"]["observed"] = observed
        manifest["qa"]["capture_verified"] = True
        manifest["capture"] = {"recording": raw.name, "seconds": duration, "aspect": aspect,
                               "frames": proof.clips, "dimensions": list(size)}
        for filename in [raw.name, *(frame["file"] for frame in proof.clips.values())]:
            (folder / filename).replace(output / filename)
        (folder / "demo.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (folder / "demo.json").replace(output / "demo.json")
        return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("brand", choices=ROTATION)
    parser.add_argument("day", type=date.fromisoformat)
    parser.add_argument("--offering")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--aspect", choices=VIEWPORTS, default="wide")
    parser.add_argument("--plan-only", action="store_true")
    args = parser.parse_args()
    plan = select_demo(args.brand, args.day, offering=args.offering)
    if not args.plan_only:
        if not args.output:
            parser.error("--output is required to capture a demo")
        plan = capture_demo(plan, args.output, aspect=args.aspect)
    print(json.dumps(plan, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
