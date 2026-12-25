"""Plan and photograph the weekly TenthCommerce store tour (Sello, 16 Dec 2026).

Once a week: one video and one Short that each walk through the whole store, every department, with a different angle
from each other and from the week before. Departments, product counts and brands are read from the live store, and each
page is photographed at the exact pixel size it has in the 4K frame, so text stays sharp while the camera glides.
"""

import os
import re
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from PIL import Image, ImageChops, ImageFilter, ImageOps, ImageStat

from .commerce import SITE, one_line, product_url
from .editorial import editorial_cut
from .store_tour_copy import ANGLES, DEPARTMENTS, PRODUCT_LINES, SERVICES, fill, spoken

SHOP = SITE + "/shop/"
# CSS viewport and pixel ratio: width x ratio = the site box in scripts.v3.brand (3302x1858, 1772x3150).
VIEW = {"video": (1321, 743, 2.5), "short": (443, 788, 4)}
MAX_SCREENS = 4.0       # how far down a page is photographed
DEPARTMENT = re.compile(r"/d/([a-z\d-]+)/?\Z")
HIDE = """
  nav[aria-label="App navigation"], [class*="cookie" i], [id*="cookie" i], [class*="consent" i] { display: none !important }
  header, [role="banner"] { position: static !important }
  html { scrollbar-width: none; scroll-behavior: auto !important } ::-webkit-scrollbar { display: none }
  *, *::before, *::after { animation-duration: 0s !important; transition: none !important }
"""


SAY = {"OKI": "Oki"}   # brand names the narrator would otherwise spell out


def choose(week):
    """(video angle, Short angle) for a running week number. Three apart, so they never match."""
    return ANGLES[week % len(ANGLES)], ANGLES[(week + 3) % len(ANGLES)]


def tour_titles(week):
    """This week's two titles without the live store's numbers (for the search check)."""
    video, short = choose(week)
    return [re.sub(r"\{\w+\}", "", title) for title in (video["title"], short["short_title"])]


def ordered(rule, departments):
    if rule == "listed":
        return list(departments)
    if rule in ("big", "small"):
        return sorted(departments, key=lambda d: d["count"], reverse=rule == "big")
    rank = {slug: n for n, slug in enumerate(rule)}
    return sorted(departments, key=lambda d: rank.get(d["slug"], len(rank)))   # a new department joins at the end


def line_for(kind, department, position, week):
    name, video, short = DEPARTMENTS.get(department["slug"]) or (None, None, None)
    if name is None:   # a department added after this was written: say only what the page shows
        plain = department["name"].replace("&", "and")
        return fill(f"{plain}. {{count}} listings" + (" to browse in this department." if kind == "video" else "."),
                    count=spoken(department["count"]))
    lines = list(video if kind == "video" else short)
    if not department["brands"]:
        lines = [line for line in lines if "{brands}" not in line]
    # `week // 6` moves the wording on when an angle comes round again.
    line = lines[(week + week // len(ANGLES) + position) % len(lines)]
    return fill(line, count=spoken(department["count"]), brands=" and ".join(department["brands"]))


def build_cut(kind, angle, store, week):
    values = {"departments": spoken(len(store["departments"])), "total": spoken(store["total"]),
              "total_digits": f"{store['total']:,}"}
    stops = [{"shot": "home", "chapter": "Welcome", "narration": fill(angle["hook" if kind == "video" else "short_hook"], **values)}]
    order = angle["order"] if kind == "video" else angle.get("short_order", angle["order"])
    for position, department in enumerate(ordered(order, store["departments"])):
        stops.append({"shot": "d:" + department["slug"], "chapter": department["name"],
                      "narration": line_for(kind, department, position, week)})
    services = [s for s in angle["services"] if s == "product" or s in store["services"]]
    if kind == "video":
        for service in services:
            if service == "product":
                stops.append({"shot": "product", "chapter": "Inside a product page",
                              "narration": PRODUCT_LINES[(week + week // len(ANGLES)) % len(PRODUCT_LINES)]})
            else:
                lines = SERVICES[service][3]
                stops.append({"shot": "s:" + service, "chapter": CHAPTERS[service],
                              "narration": lines[(week + week // len(ANGLES)) % len(lines)]})
    elif "shipping" in store["services"]:
        stops.append({"shot": "s:shipping", "chapter": "Delivery",
                      "narration": "Flat two hundred and fifty rand delivery per order, at home or abroad."})
    stops.append({"shot": "shelf", "chapter": "Start shopping",
                  "narration": fill(angle["outro" if kind == "video" else "short_outro"], **values)})
    digits = {**values, "departments": str(len(store["departments"]))}
    title = angle["title" if kind == "video" else "short_title"].format(**digits)
    listing = "\n".join(f"• {d['name']} ({d['count']:,}): {d['url']}" for d in ordered(order, store["departments"]))
    summary = (f"Take a full tour of TenthCommerce: {store['total']:,} laptops, monitors, printers, power, storage and "
               f"accessories across {digits['departments']} departments, shipped from Johannesburg to South Africa and worldwide."
               if kind == "video" else
               f"Every TenthCommerce department in one quick walk: {store['total']:,} tech products, "
               f"{digits['departments']} departments, shipped to South Africa and worldwide.")
    cut = editorial_cut("tenthcommerce", title, summary, SHOP, "Browse Every Department at TenthCommerce",
                        "Find it all at TenthCommerce dot com.", stops,
                        ["online tech store", "store tour", "tech store tour", "laptops", "desk setup", "computer accessories",
                         "TenthCommerce", angle["key"].replace("-", " ")],
                        details=("Departments in this tour\n" + listing,
                                 "Product counts are from the live store on the day this was made and change daily. "
                                 "Check each listing for current price and stock."))
    return {**cut, "angle": angle["key"], "accent": angle["accent"]}


CHAPTERS = {"shipping": "Delivery", "ordering": "How ordering works", "business": "Buying for an organisation",
            "compare": "Comparing products", "students": "Student study kits", "affiliates": "Affiliate programme"}


def settle(page, url):
    for attempt in range(3):
        try:
            answer = page.goto(url, wait_until="domcontentloaded", timeout=30_000)
            if not answer or answer.status >= 400:
                raise ValueError(f"{url} answered {answer.status if answer else 'nothing'}")
            break
        except Exception:
            if attempt == 2:
                raise
            page.wait_for_timeout(4000 * (attempt + 1))
    if urlsplit(page.url).netloc != "tenthcommerce.com" or urlsplit(page.url).path != urlsplit(url).path:
        raise ValueError(f"{url} redirected to {page.url}")
    page.locator("main h1").first.wait_for(state="attached", timeout=20_000)


def read_store(page):
    """Departments, live counts, leading brands and which service statements still hold."""
    settle(page, SITE + "/")
    tiles = page.locator("main a[href*='/d/']").evaluate_all("links => links.map(a => [a.href, a.innerText])")
    found = {}
    for href, text in tiles:
        target = urlsplit(href)
        match, count = DEPARTMENT.search(target.path), re.search(r"([\d\s,.  ]*\d)\s+products?\b", text)
        if match and count and not target.query and match[1] not in found:
            name = one_line(text[:count.start()])
            found[match[1]] = {"slug": match[1], "name": name, "count": int(re.sub(r"\D", "", count[1])),
                               "url": urljoin(SITE, target.path)}
    departments = list(found.values())
    if len(departments) < 8 or any(not d["name"] or not d["count"] for d in departments):
        raise ValueError(f"The store's department list did not read correctly: {departments}")
    for department in departments:
        settle(page, department["url"])
        boxes = page.get_by_role("complementary", name="Filters").locator("input[type=checkbox]").evaluate_all(
            """boxes => boxes.map(box => {
              const group = box.closest('details, fieldset, [role=group]');
              const title = group && group.querySelector('summary, legend');
              return [title ? title.innerText : '', box.closest('label') ? box.closest('label').innerText : ''];
            })""")
        brands = [re.match(r"(.+?)\s+([\d\s,]*\d)$", one_line(label)) for title, label in boxes
                  if one_line(title).casefold().startswith("brand")]
        brands = [m[1] for m in brands if m and m[1].casefold() not in {"generic", "other", "unbranded"}
                  and re.fullmatch(r"[A-Za-z][\w&.+ -]{1,18}", m[1])]
        brands = [SAY.get(brand, brand) for brand in brands]
        department["brands"] = brands[:2] if len(brands) > 1 else []
        cards = page.locator("main article a[href*='/p/']").evaluate_all("links => links.map(a => a.href)")
        department["products"] = list(dict.fromkeys(u for href in cards if (u := product_url(href))))
        if not department["products"]:
            raise ValueError(f"{department['name']} shows no products")
    services = []
    for key, (path, _heading, needed, _lines) in SERVICES.items():
        try:
            settle(page, SITE + path)
            text = one_line(page.locator("main").first.inner_text())
        except Exception as error:
            print(f"STORE_TOUR service {key} skipped: {error}")
            continue
        missing = [pattern for pattern in needed if not re.search(pattern, text)]
        if missing:
            print(f"STORE_TOUR service {key} skipped: the page no longer says {missing}")
        else:
            services.append(key)
    return {"departments": departments, "total": sum(d["count"] for d in departments), "services": services}


def plan_tour(store, week):
    video, short = choose(week)
    return {"brand": "tenthcommerce", "source": {"url": SHOP}, "week": week,
            "video": build_cut("video", video, store, week), "short": build_cut("short", short, store, week)}


def photograph(page, kind, path, target=None):
    """One tall, sharp picture of the page plus where the camera should glide to (in output pixels)."""
    width, height, ratio = VIEW[kind]
    # A constructed stylesheet: the store's own security policy (rightly) blocks injected <style> tags.
    page.evaluate("""css => { const sheet = new CSSStyleSheet(); sheet.replaceSync(css);
      document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet]; }""", HIDE)
    total = page.evaluate("document.documentElement.scrollHeight")
    for y in range(0, int(min(total, height * (MAX_SCREENS + 1))), int(height * 0.7)):
        page.evaluate("y => window.scrollTo(0, y)", y)
        page.wait_for_timeout(160)
    page.evaluate("""async () => {
      window.scrollTo(0, 0);
      const limit = new Promise(done => setTimeout(done, 9000));
      await Promise.race([limit, Promise.all([...document.images].filter(i => i.currentSrc && !i.complete)
        .map(i => i.decode().catch(() => {})))]);
      if (document.fonts) await Promise.race([limit, document.fonts.ready]);
    }""")
    page.wait_for_timeout(400)
    main_end = page.evaluate("(() => { const m = document.querySelector('main').getBoundingClientRect(); return m.bottom + scrollY })()")
    tall = max(height, min(total, int(height * MAX_SCREENS), max(height, int(main_end))))
    page.screenshot(path=path, full_page=True, clip={"x": 0, "y": 0, "width": width, "height": tall},
                    animations="disabled", type="png", timeout=90_000)
    top = None
    if target is not None and target.count():
        box = target.bounding_box()
        top = None if not box else int(max(0, box["y"] + page.evaluate("scrollY") - height * 0.06) * ratio)
    return {"image": str(path), "glide": top}


def shelf_photos(page):
    """The product photos on the current department page, for the closing shelf and the thumbnail."""
    return page.locator("main article img").evaluate_all(
        "images => images.filter(i => i.complete && i.naturalWidth >= 200).map(i => i.currentSrc)")


def clearest(context, sources, folder, name):
    """The sharpest of a few product photos (some listings only have a small, blown-up picture)."""
    best = None
    for number, source in enumerate(sources):
        path = folder / f"photo-{name}-{number}"
        try:
            path.write_bytes(context.request.get(source, timeout=30_000).body())
            grey = ImageOps.contain(Image.open(path).convert("RGB"), (400, 400)).convert("L")
        except Exception as error:
            print(f"STORE_TOUR photo skipped for {name}: {error}")
            continue
        small = grey.resize((max(1, grey.width // 2), max(1, grey.height // 2)), Image.BILINEAR).resize(grey.size, Image.BILINEAR)
        edges = ImageStat.Stat(grey.filter(ImageFilter.FIND_EDGES)).mean[0]
        score = ImageStat.Stat(ImageChops.difference(grey, small)).mean[0] / max(edges, 0.5)
        if min(Image.open(path).size) < 250:
            score /= 2
        if best is None or score > best[0]:
            best = (score, str(path))
    return best and best[1]


def comparison(browser, options, kind, department, path):
    """The store's compare page with four laptops ticked, in its own session so no other page shows the selection."""
    context = browser.new_context(**options)
    try:
        page = context.new_page()
        settle(page, department["url"])
        boxes = page.locator("main article").get_by_role("checkbox", name=re.compile("^Compare", re.I))
        for number in range(4):
            boxes.nth(number).check(timeout=10_000, force=True)
            page.wait_for_timeout(250)
        settle(page, SITE + "/compare/")
        page.locator("main a[href*='/p/']").nth(3).wait_for(state="attached", timeout=20_000)
        page.wait_for_timeout(800)
        return photograph(page, kind, path, None)
    finally:
        context.close()


def capture_tour(browser, plan, store, kind, folder, week):
    folder.mkdir(parents=True, exist_ok=True)
    width, height, ratio = VIEW[kind]
    options = {"viewport": {"width": width, "height": height}, "device_scale_factor": ratio, "locale": "en-US",
               "is_mobile": kind == "short", "has_touch": kind == "short", "reduced_motion": "reduce"}
    context = browser.new_context(**options)
    shots, photos = {}, []
    try:
        page = context.new_page()
        by_slug = {d["slug"]: d for d in store["departments"]}
        for number, stop in enumerate(plan[kind]["beats"]):
            key = stop["shot"]
            if key in shots or key == "shelf":
                continue
            path = folder / f"shot-{number:02}.png"
            if key == "home":
                settle(page, SITE + "/")
                shots[key] = photograph(page, kind, path, page.get_by_role("heading", name="Shop by department").first)
            elif key.startswith("d:"):
                department = by_slug[key[2:]]
                settle(page, department["url"])
                shots[key] = photograph(page, kind, path, page.locator("main article").first)
                found = shelf_photos(page)
                if found:   # a different product each week
                    turn = (week + number) % len(found)
                    photo = clearest(context, (found[turn:] + found[:turn])[:5], folder, department["slug"])
                    if photo:
                        photos.append(photo)
            elif key == "product":
                products = by_slug.get("laptops-tablets", store["departments"][0])["products"]
                for attempt in range(6):
                    try:
                        settle(page, products[(week + attempt) % len(products)])
                        heading = page.get_by_role("heading", name=re.compile("specifications", re.I)).first
                        heading.wait_for(state="visible", timeout=10_000)
                        shots[key] = photograph(page, kind, path, heading)
                        break
                    except Exception as error:
                        print(f"STORE_TOUR product page skipped: {error}")
                else:
                    raise ValueError("No product page could be photographed")
            elif key == "s:compare":
                shots[key] = comparison(browser, options, kind, by_slug.get("laptops-tablets", store["departments"][0]), path)
            else:
                settle(page, SITE + SERVICES[key[2:]][0])
                shots[key] = photograph(page, kind, path, None)
    finally:
        context.close()
    return shots, photos


def tour(folder, week, kinds=("video", "short")):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.environ.get("CHROME"))
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 900}, locale="en-US")
            store = read_store(page)
            page.close()
            plan = plan_tour(store, week)
            captures = {kind: capture_tour(browser, plan, store, kind, Path(folder) / kind, week) for kind in kinds}
        finally:
            browser.close()
    return plan, store, captures
