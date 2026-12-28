"""Second source for the demo brands: the site's own published guides, once every tool demo is on the channel.

The demo rotation is short (Nuna Gaming had two, Frontier36 four), so from 12 Dec 2026 those channels rendered titles
they already carried and publishing skipped them: Nuna Gaming's brand slots were empty every day. Each site publishes
new guides all the time, so a kind with no unposted demo is now made from the newest guide not yet on the channel.
Narration comes from the guide's own sentences (journals_editorial). Nuna Gaming shows the guide's real screenshots;
Frontier36 and Contifield guides carry no pictures, so their videos show a live recording of the pages they link to.
"""

import os
import re
import time
from datetime import date
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from scripts.v3.shortlinks import posted as already_posted

from .demand import lead_with
from .editorial import verify_brand_editorial
from .journals import (IMAGE_HOSTS, JournalImageUnavailable, article_source, clean, discover, episode_plan, fetch_public,
                       image_url, parse_page, verified_image)
from .journals import GUIDES
from .guide_actions import script_faults, scripts

WORDS_PER_SECOND = 2.6
SKIPPED_PAGES = re.compile(r"^/(?:$|privacy|terms|cookies?|legal|contact|about|search|login|sign|account|feed|sitemap)", re.I)


def guide_pages(site, page):
    """{section heading: the first public page of the same site that section links to}; '' is the guide's first link."""
    host = urlsplit(site.origin).netloc
    found = {}
    for section, href in page.article_links:
        url = urlsplit(urljoin(site.origin, href))
        if (url.scheme != "https" or url.netloc != host or SKIPPED_PAGES.match(url.path or "/")
                or url.path.rstrip("/") in {listing.rstrip("/") for listing in (site.listing, *(also for also, _ in site.also))} or site.article_url(url.geturl())):
            continue
        address = f"{site.origin}{url.path}"
        found.setdefault("", address)
        if section:
            found.setdefault(section, address)
    return found


def beat_pages(pages, beats, by_section):
    """The page on screen for each beat. By section, the picture always is what the narration is about; the opening
    line shows the page of the section that follows it."""
    if not by_section:
        return [pages[""]] * len(beats)
    own = [pages.get(beat["heading"]) for beat in beats]
    return [address or next((later for later in own[index:] if later), pages[""]) for index, address in enumerate(own)]


def guide_images(site, page):
    """The guide's own screenshots: hosted on the site, never a logo, placeholder or the title card made for sharing."""
    found, card = [], image_url(page.meta.get("og:image"), site)
    for reference, alt, _cover, _credit in page.image_candidates:
        hosted = image_url(reference, site)
        if hosted and urlsplit(hosted).netloc not in IMAGE_HOSTS and alt.strip() and hosted != card and hosted not in found:
            found.append(hosted)
    return found[:4]


def select_guide(brand, day, *, used_urls=(), used_titles=(), kinds=("video", "short"), demand=None, reader=fetch_public, limit=None):
    """Plan the newest guide whose link and titles are not on the channel yet. Every listed guide is looked at: a limit
    of 60 hid Nuna Gaming's older guides once its 60 newest answered no real search (27 Dec 2026)."""
    from scripts.v3.history import normal_title

    site = GUIDES[brand]
    day = date.fromisoformat(day) if isinstance(day, str) else day
    seen = {site.article_url(url) for url in used_urls} | set(used_urls)
    titles = {normal_title(title) for title in used_titles}
    reasons = []
    links = discover(site, reader)
    if site.whole and seen:   # with the channel's real history: how many guides are left to post (read by the task that writes them)
        left = [url.rsplit("/", 1)[-1] for url in links if tool_guide(brand, url) and not already_posted(url, seen)]
        print(f"V3_GUIDE_STOCK {brand} {len(left)} unposted: {' '.join(left)}", flush=True)
    for url in [url for url in links if not already_posted(url, seen)][:limit]:
        try:
            page = parse_page(reader(url))
            search = demand(page.title, " ".join(page.sections)) if demand else None
            if demand and not search:
                reasons.append(f"{urlsplit(url).path}: no real search")
                continue
            source = article_source(site, url, page, day)
            source.update(image=None, image_attribution=None, credit=f"Published by {site.title}")
            if site.pictures:
                source["images"] = guide_images(site, page)
                if not source["images"]:
                    raise JournalImageUnavailable("no screenshot of its own")
                for image in source["images"]:
                    verified_image(image, reader)
            else:
                pages = guide_pages(site, page)
                if site.section_pages:   # only sections with a page to show are told
                    page.sections = {name: lines for name, lines in page.sections.items()
                                     if name in pages and name.lower() != "sources"}
                if not pages:
                    raise JournalImageUnavailable("no page of the site to show")
                source["pages"] = pages
            plan = episode_plan(brand, source, page, search or "",
                                whole=site.whole and urlsplit(url).path.startswith(site.listing.rstrip("/") + "/"))
            plan["qa"] = {"public_article_only": True, "canonical_verified": True}
            if search:
                lead_with(plan, search, plan["video"]["framing"]["brand"])
            verify_brand_editorial(plan)
            if tool_guide(brand, url) and (faults := script_faults(url, plan)):   # the same standard for every guide, always
                raise ValueError("; ".join(faults[:3]))
        except (OSError, ValueError) as error:
            reasons.append(f"{urlsplit(url).path}: {clean(str(error))}")
            continue
        if any(normal_title(plan[kind]["title"]) in titles for kind in kinds):
            reasons.append(f"{urlsplit(url).path}: title already on the channel")
            continue
        return plan
    raise ValueError(f"No unposted {site.title} guide ({len(links)} listed, {len(reasons)} looked at, {len(seen)} links already used). "
                     + "; ".join(reasons[:8]))


def capture_guide(plan, output, *, kind, reader=fetch_public):
    """(recording, scenes, still) for scripts.v3.brand.render: one scene per beat."""
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    beats = plan[kind]["beats"]
    if images := plan["source"].get("images"):
        files = []
        for number, url in enumerate(images):
            data, details = verified_image(url, reader)
            path = output / f"guide-{number}.{details['format']}"
            path.write_bytes(data)
            files.append(path)
        return None, [files[index % len(files)] for index in range(len(beats))], files[0]
    return record_pages(beat_pages(plan["source"]["pages"], beats, GUIDES[plan["brand"]].section_pages), beats, output, kind,
                        guide=plan["source"]["url"] if tool_guide(plan["brand"], plan["source"]["url"]) else None)


def tool_guide(brand, url):
    """Contifield's how-to guides are about using a tool, so their videos use it (guide_actions)."""
    return GUIDES[brand].whole and urlsplit(url).path.startswith(GUIDES[brand].listing.rstrip("/") + "/")


def record_pages(targets, beats, output, kind, guide=None):
    """A continuous recording of each beat's page, from its heading down (the site's banners sit above it).
    guide: the address of a how-to guide, whose tools are used on screen instead."""
    from playwright.sync_api import Error as BrowserError, sync_playwright

    from .demos import VIEWPORTS, video_properties
    from .guide_actions import GUIDE, ZOOM, ToolDemo

    size = VIEWPORTS["wide" if kind == "video" else "vertical"]
    viewport = {"width": size[0], "height": size[1]}
    host = urlsplit(targets[0]).netloc
    firefox = os.environ.get("FRONTIER_CAPTURE_BROWSER") == "firefox"
    scenes, still = [], output / "still.png"
    with sync_playwright() as runner:
        browser = (runner.firefox.launch() if firefox else
                   runner.chromium.launch(executable_path=os.environ.get("CHROME")))
        try:
            context = browser.new_context(viewport=viewport, record_video_size=viewport, record_video_dir=output / "raw",
                                          locale="en-GB" if guide else "en-US", timezone_id="Africa/Johannesburg")
            page = context.new_page()
            started = time.monotonic()
            consent = page.get_by_role("button", name=re.compile(r"^(Reject analytics|Reject all|Decline|Decline all)$"))
            page.add_locator_handler(consent.first, lambda button: button.click(timeout=3000))
            shown, position = None, 0
            demo = ToolDemo(page, "https://" + host, guide, ZOOM[kind]) if guide else None
            if demo:
                demo.open(GUIDE)   # the guide's own title and summary open the video, while the narrator reads them
                page.wait_for_timeout(900)
            for index, beat in enumerate(beats):
                target = targets[index]
                script = scripts(guide)[beat["heading"]] if demo and index else None
                if demo:
                    if not index:
                        page.screenshot(path=still)
                    begin = time.monotonic() - started
                    demo.tell(script or [("", GUIDE)], beat["heading"] if index else "", beat["narration"])
                    scenes.append({"start": round(begin, 3), "end": round(time.monotonic() - started, 3)})
                    shown = None
                    continue
                if target != shown:
                    response = page.goto(target, wait_until="domcontentloaded", timeout=45000)
                    if not response or not response.ok or urlsplit(page.url).netloc != host:
                        raise ValueError(f"A page the guide links to did not load: {target}")
                    try:
                        page.wait_for_load_state("load", timeout=12000)
                    except BrowserError:
                        pass
                    page.locator("h1").first.wait_for(state="visible", timeout=30000)
                    page.wait_for_timeout(900)
                    position = page.locator("h1").first.evaluate("h => Math.max(0, h.getBoundingClientRect().top + scrollY - 170)")
                    page.evaluate("y => window.scrollTo({top: y, behavior: 'instant'})", position)
                    page.wait_for_timeout(600)
                    shown = target
                if index == 0:
                    page.screenshot(path=still)
                begin = time.monotonic() - started
                steps = max(4, round(len(beat["narration"].split()) / WORDS_PER_SECOND / 0.5))
                for _ in range(steps):
                    position += 9
                    page.evaluate("y => window.scrollTo({top: y, behavior: 'smooth'})", position)
                    page.wait_for_timeout(500)
                scenes.append({"start": round(begin, 3), "end": round(time.monotonic() - started, 3)})
            context.close()
            recording = output / "guide.webm"
            page.video.save_as(recording)
        finally:
            browser.close()
    duration = video_properties(recording, size)
    for scene in scenes:
        scene["end"] = min(scene["end"], duration)
        if scene["end"] <= scene["start"]:
            raise ValueError("A scene is missing from the guide recording")
    return recording, scenes, still
