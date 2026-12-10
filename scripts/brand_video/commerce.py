"""Create a specs-based TenthCommerce review backed by a live storefront capture."""

import argparse
import json
import os
import re
import time
from datetime import date
from pathlib import Path
from textwrap import shorten
from urllib.parse import urljoin, urlsplit

from scripts.edition_video.render import SIZES

from .editorial import editorial_cut


SITE = "https://tenthcommerce.com"
PRODUCT = re.compile(r"/p/[a-z\d]+(?:-[a-z\d]+)*/?\Z")
FEATURED = SITE + "/p/dell-pro-16-plus-intel-core-ultra-5-236v-notebook-bto201-pb16250-emea-bto201-pb16250-emea/"
SPEC_HEADING = re.compile(r"^(?:(?:technical|product) )?specifications$", re.I)
ABOUT = re.compile(r"^about this product$", re.I)
IDENTITY = r"[\w-]+(?:\.[\w-]+)*"


FACT_PATTERNS = (
    ("Processor", re.compile(r"\b(?:Intel\s+)?Core\s+(?:Ultra\s+[3579]\s+\d{3}[A-Z]{0,2}|i[3579][ -]\d{4,6}[A-Z]{0,2})\b|\b(?:AMD\s+)?Ryzen\s+(?:AI\s+)?[3579]\s+(?:HX\s+)?\d{3,5}[A-Z]{0,3}\b", re.I)),
    ("Memory", re.compile(r"\b\d{1,3}\s*GB\s+(?:of\s+)?(?:(?:LP)?DDR[345]X?(?:\s+RAM)?|RAM)\b|\b(?:RAM|memory)\s*:\s*\d{1,3}\s*GB\b", re.I)),
    ("Storage", re.compile(r"\b\d{1,4}(?:\.\d)?\s*(?:TB|GB)\s+(?:(?:PCIe\s+)?NVMe\s+)?(?:SSD|HDD|solid[- ]state drive|hard drive)\b|\bstorage\s*:\s*\d{1,4}(?:\.\d)?\s*(?:TB|GB)\b", re.I)),
    ("Display", re.compile(r'\b\d{1,2}(?:\.\d)?\s*(?:[”\"]|[- ]?inch(?:es)\b)(?:\s+(?:FHD|QHD|4K|WUXGA|OLED|IPS))?', re.I)),
    ("Resolution", re.compile(r"\b(?:[1-7]\d{3})\s*[×x]\s*(?:[7-9]\d{2}|[1-4]\d{3})\b", re.I)),
    ("Refresh rate", re.compile(r"\b(?:[6-9]\d|[1-5]\d{2})\s*Hz\b", re.I)),
    ("Graphics", re.compile(r"\b(?:NVIDIA\s+)?GeForce\s+RTX\s+\d{4}(?:\s+Ti)?\b|\b(?:AMD\s+)?Radeon\s+RX\s+\d{4}(?:\s+XT)?\b", re.I)),
    ("Networking", re.compile(r"\bWi[- ]?Fi\s+[567]E?\b", re.I)),
)

FIELD_NAMES = {
    "Processor": {"processor", "processor model", "CPU"},
    "Memory": {"memory", "internal memory", "installed memory", "RAM"},
    "Storage": {"storage", "total storage capacity", "total SSD capacity", "SSD capacity"},
    "Display": {"display", "display diagonal", "screen size"},
    "Resolution": {"display resolution", "resolution"},
    "Refresh rate": {"refresh rate", "maximum refresh rate"},
    "Graphics": {"graphics", "discrete graphics card model", "on-board graphics card model"},
    "Networking": {"Wi-Fi standards", "top Wi-Fi standard"},
}


USE_CASE = {
    "Processor": "Check the exact processor suffix against the applications you run. A shared brand or processor family doesn't make two listings equivalent.",
    "Memory": "Think about the browser tabs, meetings and documents you need open at the same time. Memory supports those active tasks, while the drive stores your files.",
    "Storage": "Allow space for your operating system and apps as well as local files. If you keep large project folders offline, make a quick estimate before you choose a capacity.",
    "Display": "Compare screen size with the desk space or bag you actually use. Check resolution and brightness separately if either matters to your work.",
    "Resolution": "Match a display's pixel count to the workspace you want. Think about text size and display scaling if you read or write for long periods.",
    "Refresh rate": "Check whether the device driving the screen supports the listed refresh rate at the resolution you plan to use.",
    "Graphics": "Look up this exact graphics model against your software's requirements. The model name alone doesn't tell you frame rates, temperature or fan noise.",
    "Networking": "If wireless speed matters, check whether your router supports the same standard and whether your workspace gets a strong signal.",
}


def product_url(value):
    url = urlsplit(urljoin(SITE, value))
    if url.scheme == "https" and url.netloc == "tenthcommerce.com" and PRODUCT.fullmatch(url.path):
        return SITE + url.path.rstrip("/") + "/"
    return None


def one_line(value):
    return " ".join(value.split())


def extract_facts(title, about, specifications, definitions=()):
    """Match only visible, product-local text. Similar products never enter this function."""
    facts = []
    text_sources = (("Specifications", specifications), ("Product title", title), ("About this product", about))
    for label, pattern in FACT_PATTERNS:
        fields = {name.casefold() for name in FIELD_NAMES[label]}
        structured = next((one_line(value) for name, value in definitions
                           if one_line(name).rstrip(":").casefold() in fields
                           and len(one_line(value)) <= 100
                           and one_line(value).casefold() not in {"", "-", "n/a", "no", "none", "not specified"}), None)
        if structured:
            facts.append({"label": label, "value": structured, "evidence": "Specifications"})
        else:
            for evidence, text in text_sources:
                if match := pattern.search(one_line(text)):
                    facts.append({"label": label, "value": match.group(), "evidence": evidence})
                    break
    if len(facts) < 3:
        raise ValueError("The live listing must show at least three substantive technical specifications")
    return facts


def section_data(heading):
    return heading.evaluate(r"""heading => {
      const section = heading.closest('section, details');
      const parts = [];
      if (section && section.querySelectorAll('h1,h2,h3').length === 1) {
        parts.push(section);
      } else {
        for (let node = heading.nextElementSibling; node; node = node.nextElementSibling) {
          if (/^H[1-6]$/.test(node.tagName) || node.querySelector('h1,h2,h3')) break;
          parts.push(node);
        }
      }
      const definitions = [];
      for (const part of parts) {
        for (const term of part.querySelectorAll('dt')) {
          const definition = term.nextElementSibling;
          if (definition?.tagName === 'DD' && term.getClientRects().length && definition.getClientRects().length) {
            definitions.push([term.innerText, definition.innerText]);
          }
        }
        for (const row of part.querySelectorAll('tr')) {
          const [key, value] = row.cells;
          if (value && key.getClientRects().length && value.getClientRects().length) definitions.push([key.innerText, value.innerText]);
        }
      }
      return {text: parts.map(part => part.innerText).join('\n'), definitions};
    }""")


def product_detail(page, expected_url):
    if product_url(page.url) != expected_url:
        raise ValueError("The storefront redirected away from the selected listing")
    main = page.locator("main").first
    title = one_line(main.locator("h1").first.inner_text(timeout=15_000))
    if not title:
        raise ValueError("The listing doesn't display a product title")
    specs = main.get_by_role("heading", name=SPEC_HEADING).first
    specs.wait_for(state="visible", timeout=15_000)
    about_heading = main.get_by_role("heading", name=ABOUT).first
    about = section_data(about_heading)["text"] if about_heading.count() else ""
    specification = section_data(specs)
    facts = extract_facts(title, about, specification["text"], specification["definitions"])
    photo = main.get_by_role("img", name=title, exact=True).first
    photo.wait_for(state="visible", timeout=10_000)
    photo.scroll_into_view_if_needed()
    image = photo.evaluate("""async img => {
      await Promise.race([img.decode().catch(() => {}), new Promise(resolve => setTimeout(resolve, 8000))]);
      return img.complete && img.naturalWidth > 0 ? {selected: img.currentSrc, declared: img.src} : null;
    }""")
    if not image or urlsplit(image["selected"]).scheme != "https" or not urlsplit(image["selected"]).hostname:
        raise ValueError("The exact product photograph didn't load")
    image_id = image["declared"] if urlsplit(image["declared"]).scheme == "https" else image["selected"]
    mpn = re.search(r"\b(?:MPN|part number)\s*:?\s+(" + IDENTITY + r")", specification["text"], re.I)
    return {
        "url": expected_url, "title": title, "image": image["selected"], "image_id": image_id,
        "credit": "Product image as shown in the TenthCommerce listing",
        "facts": facts, "mpn": mpn.group(1) if mpn else None,
    }


def review_plan(source):
    headline = source["title"]
    model = headline.split(",", 1)[0]
    name = shorten(model, width=60, placeholder="") or model[:60]
    facts = source["facts"]
    listing = source["url"]
    if product_url(listing) != listing or len({fact["label"] for fact in facts}) < 3:
        raise ValueError("Review requires one exact listing and three distinct observed specifications")
    first_three = facts[:3]
    listed_values = ", ".join(fact["value"] for fact in first_three)
    beats = [{
        "heading": "Find the exact listing",
        "narration": f"Same model name, different specs. If you’re comparing the {name}, this TenthCommerce walkthrough shows what to check on the exact listing before you shop.",
        "action": "show_live_product_page", "evidence": listing,
    }]
    for fact in facts[:5]:
        beats.append({
            "heading": fact["label"],
            "narration": f"For {fact['label'].lower()}, the page lists {fact['value']}. {USE_CASE[fact['label']]}",
            "action": "show_live_specifications", "evidence": {"url": listing, **fact},
        })
    identity = f" Use part number {source['mpn']} when you compare configurations." if source.get("mpn") else ""
    beats.append({
        "heading": "Compare like with like",
        "narration": "Make a shortlist with one row for each configuration. Check which specs change before you compare prices." + identity,
        "action": "show_live_product_page", "evidence": listing,
    })
    short_beats = [
        {"heading": "Check the configuration", "narration": f"Comparing the {name}? Check the exact configuration on its TenthCommerce listing before you make a shortlist.", "action": "show_live_product_page", "evidence": listing},
        {"heading": "Three listed specs", "narration": f"This listing shows {listed_values}. {USE_CASE[facts[0]['label']]}", "action": "show_live_specifications", "evidence": {"url": listing, "facts": first_three}},
    ]
    tags = [name, "TenthCommerce", "tech specs review", *(fact["label"] for fact in first_three)]
    video_facts = "Listed configuration\n" + "\n".join(f"• {fact['label']}: {fact['value']}" for fact in facts[:5])
    short_facts = "Three specs from the listing\n" + "\n".join(f"• {fact['label']}: {fact['value']}" for fact in first_three)
    comparison = "Use these details to compare the configuration with your software, workspace, and budget. The review examines published specifications. Check the listing for current availability and product details."
    if source.get("mpn"):
        comparison += f" Match the manufacturer part number {source['mpn']} when comparing listings."
    return {
        "brand": "tenthcommerce", "source": source,
        "video": editorial_cut("tenthcommerce", f"{name} Specs Review",
                               f"Review the listed specifications for the {name} on TenthCommerce. See the exact configuration and how to compare it with the way you work.",
                               listing, "View the Exact TenthCommerce Listing",
                               "Check the current listing at TenthCommerce dot com and compare the configurations on your shortlist.",
                               beats, tags, details=(video_facts, comparison)),
        "short": editorial_cut("tenthcommerce", f"{name}: Three Specs to Check",
                               f"Compare the {name} by checking three specifications on this TenthCommerce listing before you shop.",
                               listing, "View the Exact TenthCommerce Listing",
                               "Find the exact model at TenthCommerce dot com and check these three specs before you buy.",
                               short_beats, tags, details=(short_facts, USE_CASE[first_three[0]["label"]])),
        "qa": {"exact_storefront_listing": True, "observed_substantive_spec_count": len(facts), "review_method": "Published specifications", "live_capture_required": True},
    }


def storefront_links(page):
    page.goto(SITE, wait_until="domcontentloaded", timeout=22_000)
    if urlsplit(page.url).netloc != "tenthcommerce.com":
        raise ValueError("TenthCommerce homepage redirected away from the expected store")
    return list(dict.fromkeys(
        url for href in page.locator("main a[href]").evaluate_all("links => links.map(link => link.href)")
        if (url := product_url(href))
    ))


def select_commerce(day, *, product_url_override=None, used_urls=(), headless=True):
    """Find an unused TenthCommerce product with enough visible specs for a review."""
    from playwright.sync_api import TimeoutError as BrowserTimeout, sync_playwright

    day = date.fromisoformat(day) if isinstance(day, str) else day
    explicit = product_url(product_url_override) if product_url_override else None
    if product_url_override and not explicit:
        raise ValueError("Expected an exact /p/ product listing on TenthCommerce")
    seen = {product_url(url) for url in used_urls}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=headless, executable_path=os.environ.get("CHROME"))
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 720}, locale="en-US")
            if explicit:
                urls = [explicit]
            else:
                urls = storefront_links(page)
                if urls:
                    offset = day.toordinal() % len(urls)
                    urls = urls[offset:] + urls[:offset]
            last_error = None
            for url in [url for url in urls if url not in seen][:8]:
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=22_000)
                    return review_plan(product_detail(page, url))
                except (BrowserTimeout, ValueError) as error:
                    last_error = error
            raise ValueError(f"No unused, sufficiently documented TenthCommerce product: {last_error or 'no product links'}")
        finally:
            browser.close()


def capture_commerce(plan, output, *, kind="video", headless=True):
    """Record the actual product listing and its Specifications navigation."""
    from playwright.sync_api import sync_playwright

    from .demos import video_properties

    source = plan["source"]
    url = product_url(source["url"])
    if not url:
        raise ValueError("Cannot capture an unverified product URL")
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=headless, executable_path=os.environ.get("CHROME"))
        try:
            viewport = dict(zip(("width", "height"), SIZES[kind]))
            context = browser.new_context(viewport=viewport, record_video_dir=output, record_video_size=viewport, locale="en-US")
            try:
                page = context.new_page()
                started = time.monotonic()
                urls = storefront_links(page)
                if url in urls:
                    path = urlsplit(url).path
                    link = page.locator(f'main a[href={json.dumps(path)}], main a[href={json.dumps(url)}]').first
                    if link.count():
                        link.click(timeout=12_000)
                        page.wait_for_url(re.compile(re.escape(url.rstrip("/")) + r"/?(?:\?|$)"), timeout=15_000)
                    else:
                        page.goto(url, wait_until="domcontentloaded", timeout=22_000)
                else:
                    page.goto(url, wait_until="domcontentloaded", timeout=22_000)
                current = product_detail(page, url)
                # A responsive image can select a different resolution from the same declaration.
                if (current["title"], current["facts"], current["image_id"], current["mpn"]) != (
                        source["title"], source["facts"], source.get("image_id", source["image"]), source["mpn"]):
                    raise ValueError("Visible product facts or image changed after review planning")
                hero = output / "product-listing.png"
                specs = output / "product-specifications.png"
                main = page.locator("main").first
                main.locator("h1").first.scroll_into_view_if_needed()
                listing_at = time.monotonic() - started
                page.screenshot(path=hero, animations="disabled")
                page.wait_for_timeout(1600)
                heading = main.get_by_role("heading", name=SPEC_HEADING).first
                specs_at = time.monotonic() - started
                heading.evaluate("element => window.scrollBy({top: element.getBoundingClientRect().top - 95, behavior: 'instant'})")
                box = heading.bounding_box()
                if not box or box["y"] < -2 or box["y"] + box["height"] > viewport["height"]:
                    raise ValueError("Specifications did not come into view during the site demonstration")
                page.screenshot(path=specs, animations="disabled")
                if hero.read_bytes() == specs.read_bytes():
                    raise ValueError("The product and specifications captures must show different screen states")
                page.wait_for_timeout(1800)
                finished_at = time.monotonic() - started
                video = page.video
            finally:
                context.close()
            recording = output / "product-walkthrough.webm"
            video.save_as(recording)
            video.delete()
            duration = video_properties(recording, SIZES[kind])
        finally:
            browser.close()
    return {"verified": True, "source_url": url, "footage": str(recording), "stills": [str(hero), str(specs)],
            "facts": current["facts"], "dimensions": list(SIZES[kind]),
            "frames": {"show_live_product_page": {"start": listing_at, "end": min(specs_at, duration)},
                       "show_live_specifications": {"start": specs_at, "end": min(finished_at, duration)}}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("day", type=date.fromisoformat)
    parser.add_argument("--product-url")
    parser.add_argument("--output", type=Path)
    arguments = parser.parse_args()
    try:
        plan = select_commerce(arguments.day, product_url_override=arguments.product_url)
        if arguments.output:
            plan["capture"] = capture_commerce(plan, arguments.output)
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from error
    print(json.dumps(plan, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
