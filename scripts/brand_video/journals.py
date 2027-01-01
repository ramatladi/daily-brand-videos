"""Plan journal episodes using the published article and its original picture."""

import argparse
import hashlib
import io
import json
import re
import subprocess
from dataclasses import dataclass
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, unquote, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree

from PIL import Image

from scripts.v3.quality import past_date
from scripts.v3.script_text import clean_credit
from scripts.v3.shortlinks import posted as already_posted

from .places import patient


class JournalImageUnavailable(ValueError):
    """The article cannot currently supply an exact, publishable thumbnail."""


@dataclass(frozen=True)
class JournalSite:
    title: str
    origin: str
    listing: str
    topic: str
    feed: str | None = None
    sitemap: str | None = None   # for a listing that shows only its newest page: older articles come from here, after the listed ones
    slug: str = r"[a-z\d]+(?:-[a-z\d]+)*"
    pictures: bool = True
    section_pages: bool = False   # True: every section shows the page that section links to; False: the guide's first link
    whole: bool = False   # True: how-to pages, whose sections are told in full so no step is missing
    also: tuple[tuple[str, str], ...] = ()   # (listing, slug) of further sections, read after the main one
    dated: bool = True   # False: the pages carry no publication date; a listed page is already public

    def article_url(self, value):
        url = urlsplit(urljoin(self.origin, value))
        if url.scheme != "https" or url.netloc != urlsplit(self.origin).netloc:
            return None
        for listing, slug in ((self.listing, self.slug), *self.also):
            if re.fullmatch(re.escape(listing.rstrip("/")) + "/" + slug + "/?", url.path):
                return self.origin + url.path.rstrip("/") + ("/" if listing.endswith("/") else "")
        return None


SITES = {
    "mutualchapter": JournalSite("MutualChapter", "https://mutualchapter.com", "/dating-tips/", "dating advice", "/dating-tips/feed.xml"),
    "glaciermodels": JournalSite("Glacier Models", "https://glaciermodels.com", "/journal", "modeling advice", sitemap="/sitemap.xml"),
}

# The demo brands' own guides (scripts.brand_video.guides), used once every tool demo is on the channel.
GUIDES = {
    "nunagaming": JournalSite("Nuna Gaming", "https://nunagaming.com", "/articles/", "game guides"),
    "frontier36": JournalSite("Frontier36", "https://frontier36.com", "/guides", "browser tool guides", pictures=False, dated=False),
    "contifield": JournalSite("Contifield", "https://contifield.com", "/guides", "how-to guides", pictures=False, section_pages=True, whole=True,
                              also=(("/this-week", r"\d{4}-w\d{2}/[a-z]+(?:-[a-z]+)*"),)),
}

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
EXCLUDED = {"aside", "footer", "nav"}
LAYOUT_CLASSES = {"tip-cta", "tip-byline", "tip-lede", "tip-related", "related", "caption"}
COVER_CLASSES = {"article-image", "article-cover", "article-hero", "journal-hero", "journal-cover", "page-hero", "tip-cover", "tip-hero"}
SHARED_ART = re.compile(r"(?:^|[/._-])(?:og-image|default|placeholder|favicon|social-card|logo|wordmark)(?:$|[/._-])", re.I)
PRIVATE_ART = {"admin", "api", "app", "applicant", "applicants", "applications", "booking", "dashboard", "member", "members", "profile", "profiles", "storage-private"}
IMAGE_HOSTS = {"images.unsplash.com", "images.pexels.com", "upload.wikimedia.org", "thumb.wikimedia.org"}
# MutualChapter's tips articles carry no images (Sello, 13 Nov 2026), so its videos take a credited Pexels photo from
# this pool instead (Sello, 15 Dec 2026). The photo appears only in the video, credited in the description.
VIDEO_ONLY_POOLS = {"mutualchapter": Path(__file__).with_name("pools") / "mutualchapter-pexels.json"}
# One photo held for a whole video looked frozen, and a Belgian story showed a Turkish flag (Sello, 28 Dec 2026). So a video now
# changes between several photos, and a country's story shows real places in that country, from Wikimedia Commons.
PLACES = {"mutualchapter": Path(__file__).with_name("pools") / "mutualchapter-places.json"}
COUNTRY_LINK = re.compile(r"^(?:https://mutualchapter\.com)?/dating/([a-z-]+)/[a-z-]+/$")
# Glacier Models held the article's one cover for a whole video (Sello, 31 Dec 2026: several pictures always, free videos where they
# fit). The cover still comes first; reviewed studio photos follow it, and both journal brands get short free clips in between.
COVER_THEN_POOL = {"glaciermodels": Path(__file__).with_name("pools") / "glaciermodels-pexels.json"}
CLIP_POOL = Path(__file__).with_name("pools") / "clips-pixabay.json"
CLIP_HOST = "cdn.pixabay.com"
CLIPS = 3   # in one video at most
GALLERY = 7   # photos in one video at most; a Short uses the first few
POOL_TOPICS = [
    (r"text|messag|app|profile|online|first message|bio|photo", ["texting", "profile", "profile2"]),
    (r"first date|date ideas?|dinner|restaurant", ["date", "dinner", "coffee"]),
    (r"coffee|café|cafe|meet", ["coffee", "date"]),
    (r"walk|city|travel|weekend", ["walk", "park"]),
    (r"career|work|busy|schedule|professional|ambition", ["profile", "profile2", "coffee"]),
    (r"laugh|fun|humou?r|chemistry", ["laughing"]),
    (r"break|conflict|argu|boundar|end|ghost|space", ["park", "coffee"]),
]
IMAGE_FORMATS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}


def clean(value):
    return " ".join(value.split())


def cover_attribution(props):
    credit = clean_credit(props.get("data-image-credit") or "")
    source = (props.get("data-image-source") or "").strip()
    license_url = (props.get("data-image-license") or "").strip()
    if not any((credit, source, license_url)):
        return None
    if not credit or len(credit) > 160:
        raise JournalImageUnavailable("The published picture needs a concise creator credit")
    for link in (source, license_url):
        url = urlsplit(link)
        if (url.scheme != "https" or not url.hostname or url.username or url.password
                or len(link) > 600 or any(character.isspace() for character in link)):
            raise JournalImageUnavailable("The published picture needs public source and license links")
    return {"credit": credit, "source": source, "license": license_url}


def image_url(value, site, *, allow_proxy=True):
    if not isinstance(value, str) or not value:
        return None
    url = urlsplit(urljoin(site.origin, value))
    path = unquote(url.path)
    if (
        url.scheme != "https"
        or url.netloc not in {urlsplit(site.origin).netloc, *IMAGE_HOSTS}
        or SHARED_ART.search(path)
        or PRIVATE_ART.intersection(path.lower().split("/"))
        or path.lower().endswith(".svg")
        or not path.strip("/")
    ):
        return None
    if path == "/_next/image" and url.netloc == urlsplit(site.origin).netloc:
        embedded = parse_qs(url.query).get("url", [])
        return image_url(embedded[0], site, allow_proxy=False) if allow_proxy and len(embedded) == 1 else None
    return url._replace(fragment="").geturl()


def fetch_public(url, *, media=False):
    allowed = {urlsplit(site.origin).netloc for site in (*SITES.values(), *GUIDES.values())}
    if media:
        allowed |= IMAGE_HOSTS

    def accept(value):
        parsed = urlsplit(value)
        path = unquote(parsed.path)
        return (
            parsed.scheme == "https" and parsed.netloc in allowed
            and not (media and PRIVATE_ART.intersection(path.lower().split("/")))
        )

    class SiteRedirect(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if not accept(newurl) or urlsplit(req.full_url).netloc != urlsplit(newurl).netloc:
                raise ValueError("Journal resource redirected away from its published host")
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    if not accept(url):
        raise ValueError("Journal resource requires an approved public host")
    limit = 12_000_000 if media else 4_000_000
    request = Request(url, headers={"User-Agent": "BrandVideos/1.0"})
    with patient(lambda: build_opener(SiteRedirect()).open(request, timeout=25)) as response:
        if media and not response.headers.get_content_type().startswith("image/"):
            raise JournalImageUnavailable("The article's image URL returned a non-image response")
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Journal response exceeded the download limit")
    return data


class JournalPage(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack = []
        self.meta = {}
        self.links = []
        self.article_links = []   # (section heading, link)
        self.canonical = ""
        self.published = ""
        self.title = ""
        self.sections = {}
        self.image_candidates = []
        self.section = ""
        self.capture = None
        self.buffer = []

    def handle_starttag(self, tag, attrs):
        props = dict(attrs)
        classes = set((props.get("class") or "").split())
        if self.capture == "li" and tag in {"a", "br", "span", "small"} and self.buffer and self.buffer[-1][-1:].isalnum():
            self.buffer.append(" ")   # "State Flag Day" and the link after it were read as "State Flag DayAzerbaijan"
        if tag not in VOID:
            attribution = cover_attribution(props) if tag == "figure" and classes & COVER_CLASSES else None
            self.stack.append((tag, classes, attribution))
        in_article = any(name == "article" for name, _, _ in self.stack)
        in_layout = any(name in EXCLUDED or bits & LAYOUT_CLASSES for name, bits, _ in self.stack)
        if tag == "meta":
            self.meta[props.get("property") or props.get("name")] = props.get("content") or ""
        elif tag == "link" and props.get("rel") == "canonical":
            self.canonical = props.get("href") or ""
        elif tag == "a" and props.get("href"):
            self.links.append(props["href"])
            if in_article and not in_layout:
                self.article_links.append((self.section, props["href"]))
        elif tag == "time" and not self.published:
            self.published = props.get("datetime") or ""
        elif tag == "img" and not in_layout:
            in_hero = any(bits & COVER_CLASSES for _, bits, _ in self.stack) or bool(classes & COVER_CLASSES)
            if in_article or in_hero:
                attribution = next((credit for _, _, credit in reversed(self.stack) if credit), None)
                for value in (props.get("src"), props.get("data-src")):
                    if value:
                        self.image_candidates.append((value, props.get("alt") or "", in_hero, attribution))
        elif (tag == "h1" and not self.title) or (in_article and not in_layout and tag in {"h2", "p", "li"}):
            self.capture = tag
            self.buffer = []

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                break
        if self.capture == tag:
            value = clean("".join(self.buffer))
            if tag == "h1":
                self.title = value
            elif tag == "h2":
                self.section = value
            elif self.section and value:
                self.sections.setdefault(self.section, []).append(value)
            self.capture = None
            self.buffer = []

    def handle_data(self, data):
        if self.capture:
            self.buffer.append(data)


def parse_page(data):
    page = JournalPage()
    page.feed(data.decode("utf-8"))
    page.close()
    return page


def article_source(site, url, page, day):
    """The identity of a complete, already published article: everything but its picture."""
    canonical = site.article_url(url)
    if not canonical or site.article_url(page.canonical) != canonical or not page.title or not page.sections:
        raise ValueError("Journal page did not identify a complete canonical article")
    stamp = (page.meta.get("article:published_time") or page.published)[:10]
    published = date.fromisoformat(stamp) if stamp or site.dated else day
    if published > day:
        raise ValueError("Journal page is dated after the edition date")
    if over := past_date(page.title, day):
        raise ValueError(f"Journal page is about dates that ended on {over}")
    synopsis = clean(page.meta.get("description") or page.meta.get("og:description") or "")
    if not synopsis:
        raise ValueError("Journal page has no published article synopsis")
    return {
        "url": canonical,
        "title": page.title,
        "published": published.isoformat(),
        "synopsis": synopsis,
        "article_sha256": hashlib.sha256(json.dumps([page.title, synopsis, page.sections], ensure_ascii=False).encode()).hexdigest(),
    }


def read_journal(site, url, page, day):
    article = article_source(site, url, page, day)
    canonical, published = article["url"], date.fromisoformat(article["published"])
    social_image = image_url(page.meta.get("og:image"), site)
    candidates = {}
    for reference, alt, is_cover, attribution in page.image_candidates:
        hosted = image_url(reference, site)
        if hosted and (is_cover or hosted == social_image) and (hosted not in candidates or attribution):
            candidates[hosted] = (alt, attribution)
    if social_image in candidates:
        photo = social_image
    elif len(candidates) == 1 and not social_image:
        photo = next(iter(candidates))
    elif brand_key(site) in VIDEO_ONLY_POOLS:
        return pooled_source(site, canonical, page, published)
    else:
        raise JournalImageUnavailable(f"No unambiguous article-specific image on {canonical}")
    alt, attribution = candidates[photo]
    more = {}
    if brand_key(site) in COVER_THEN_POOL:
        pool = json.loads(COVER_THEN_POOL[brand_key(site)].read_text(encoding="utf-8"))["photos"]
        more = {"gallery": [{"image": photo, "alt": alt, "attribution": attribution},
                            *(pexels_photo(p) for p in turned(pool, canonical)[:GALLERY - 1])],
                "clips": free_clips(brand_key(site), canonical)}
    return {
        **article,
        **more,
        "image": photo,
        "image_alt": alt,
        "image_attribution": attribution,
        "credit": attribution["credit"] if attribution else f"Image as published by {site.title}",
    }


def brand_key(site):
    return next((key for key, value in SITES.items() if value is site), None)


def pexels_photo(photo):
    return {
        "image": f"https://images.pexels.com/photos/{photo['id']}/pexels-photo-{photo['id']}.jpeg?auto=compress&cs=tinysrgb&w=1920",
        "alt": photo["alt"],
        "attribution": {"credit": f"{photo['photographer']} / Pexels", "source": f"https://www.pexels.com/photo/{photo['id']}/",
                        "license": "https://www.pexels.com/license/"},
    }


def place_photo(photo):
    return {
        "image": photo["image"],
        "alt": photo["alt"],
        "attribution": {"credit": f"{photo['author']}, {photo['license']}, via Wikimedia Commons", "source": photo["source"],
                        "license": photo["license_url"]},
    }


def article_country(page):
    """The country a story is about: it links to at least three of that country's cities."""
    slugs = [match[1] for _, link in page.article_links if (match := COUNTRY_LINK.match(link))]
    return next((slug for slug in dict.fromkeys(slugs) if slugs.count(slug) >= 3), None)


def turned(photos, canonical):
    """Every photo or clip once, in an order that belongs to this article."""
    return sorted(photos, key=lambda photo: hashlib.sha256(f"{canonical}{photo['id']}".encode()).hexdigest())


def free_clips(brand, canonical):
    """Up to CLIPS reviewed free clips for each format."""
    pool = turned(json.loads(CLIP_POOL.read_text(encoding="utf-8"))["brands"].get(brand, []), canonical)
    chosen = {clip["id"] for kind in ("video", "short") for clip in [c for c in pool if kind in c["formats"]][:CLIPS]}
    return [{"video": clip["url"], "formats": clip["formats"], "alt": clip["alt"],
             "attribution": {"credit": f"{clip['photographer']} / Pixabay", "source": f"https://pixabay.com/videos/id-{clip['id']}/",
                             "license": "https://pixabay.com/service/license-summary/"}} for clip in pool if clip["id"] in chosen]


def clips_shown(clips, kind):
    return [clip for clip in clips if kind in clip["formats"]][:CLIPS]


def pooled_gallery(brand, canonical, page, synopsis):
    """The credited photos of one video, stable per article: people that suit the topic and, for a country's story, its places
    first and in between. A country without photos of its own shows people only, never another country's sights."""
    pool = json.loads(VIDEO_ONLY_POOLS[brand].read_text(encoding="utf-8"))["photos"]
    text = f"{page.title} {synopsis}".lower()
    tags = [t for pattern, ts in POOL_TOPICS if re.search(pattern, text) for t in ts]

    matching = [p for p in pool if p["tag"] in tags]
    people = [pexels_photo(p) for p in turned(matching, canonical) + turned([p for p in pool if p not in matching], canonical)]
    country = article_country(page)
    places = json.loads(PLACES[brand].read_text(encoding="utf-8"))["countries"].get(country, []) if brand in PLACES else []
    places = [place_photo(p) for p in places]
    gallery = []
    while len(gallery) < GALLERY and (places or people):
        source = places if places and (len(gallery) % 2 == 0 or not people) else people
        gallery.append(source.pop(0))
    return gallery


def pooled_source(site, canonical, page, published):
    """Credited pool photos for a brand whose articles have no images, chosen by topic and country and stable per article."""
    synopsis = clean(page.meta.get("description") or page.meta.get("og:description") or "")
    if not synopsis:
        raise ValueError("Journal page has no published article synopsis")
    gallery = pooled_gallery(brand_key(site), canonical, page, synopsis)
    first = gallery[0]
    return {
        "url": canonical,
        "title": page.title,
        "image": first["image"],
        "image_alt": first["alt"],
        "image_attribution": first["attribution"],
        "image_origin": "video-only pool",
        "gallery": gallery,
        # a country's story shows real places in that country, so a beach from anywhere would mislead there
        "clips": [] if article_country(page) else free_clips(brand_key(site), canonical),
        "credit": first["attribution"]["credit"],
        "published": published.isoformat(),
        "synopsis": synopsis,
        "article_sha256": hashlib.sha256(json.dumps([page.title, synopsis, page.sections], ensure_ascii=False).encode()).hexdigest(),
    }


def fetch_clip(url, path):
    """Download one reviewed clip and make sure it is a whole video."""
    if urlsplit(url).netloc != CLIP_HOST or not url.startswith("https://"):
        raise ValueError(f"Not a reviewed clip address: {url}")
    subprocess.run(["curl", "-sSLf", "--retry", "3", "-m", "240", "--proto", "=https", "-o", str(path), url], check=True)
    subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width", str(path)], check=True, capture_output=True)


def verified_image(url, reader):
    try:
        data = reader(url, media=True)
        with Image.open(io.BytesIO(data)) as photo:
            details = {
                "sha256": hashlib.sha256(data).hexdigest(),
                "width": photo.width,
                "height": photo.height,
                "format": IMAGE_FORMATS[photo.format],
            }
            photo.verify()
    except (OSError, KeyError, Image.DecompressionBombError) as error:
        raise JournalImageUnavailable(f"Published image could not be verified: {url}") from error
    return data, details


def discover(site, reader):
    links = parse_page(reader(site.origin + site.listing)).links
    for listing, _ in site.also:
        links = links + parse_page(reader(site.origin + listing)).links
    feed_links = []
    if site.feed:
        try:
            feed = ElementTree.fromstring(reader(site.origin + site.feed))
            feed_links = [entry.text or "" for entry in feed.findall(".//item/link")]
        except (OSError, ElementTree.ParseError):
            pass
    older = []
    if site.sitemap:   # Glacier Models lists 24 articles a page; 40 more were never looked at (25 Dec 2026)
        try:
            tree = ElementTree.fromstring(reader(site.origin + site.sitemap))
            older = [entry.text.strip() for entry in tree.findall(".//{*}loc") if entry.text]
        except (OSError, ElementTree.ParseError) as error:
            print(f"::warning::The {site.title} sitemap could not be read, so only its newest articles were looked at: {error}")
    return list(dict.fromkeys(url for link in feed_links + links + older if (url := site.article_url(link))))


def episode_plan(brand, source, page, focus="", whole=False):
    from .journals_editorial import episode_cuts

    video, short = episode_cuts(brand, source, page.sections, focus, whole)
    attribution = source["image_attribution"]
    if source.get("gallery"):
        for kind, cut in (("video", video), ("short", short)):   # one block, so the full script goes above it (scripts.v3.script_text)
            shown = [("Photo", photo["attribution"]) for photo in source["gallery"] if photo["attribution"]]
            shown += [("Video", clip["attribution"]) for clip in clips_shown(source.get("clips", []), kind)]
            credits = [credit for _, credit in shown]
            cut["description"] += ("\n\n" + "\n".join(f"{what}: {credit['credit']}, {credit['source']}" for what, credit in shown)
                                   + "\nLicenses: " + " ".join(dict.fromkeys(credit["license"] for credit in credits)))
    elif attribution:
        for cut in (video, short):
            cut["description"] += (
                f"\n\nPhoto: {attribution['credit']}\n"
                f"Image source: {attribution['source']}\nLicense: {attribution['license']}"
            )
    return {
        "brand": brand,
        "source": source,
        "video": video,
        "short": short,
        "qa": {"public_article_only": True, "canonical_verified": True, "exact_article_image": True, "no_member_images": True},
    }


def real_searches(demand, title, about):
    """The searches a title answers, best first; a plain function offers at most one."""
    if searches := getattr(demand, "searches", None):
        return searches(title, about)
    return iter([search] if (search := demand(title, about)) else [])


def covered_plan(brand, source, page, search, others):
    """The plan for the first real search that the article's own text covers, with that search. "Hearing no" and "steady gaze"
    came first for two Glacier Models articles, no section covered them, and the other searches were never tried (31 Dec 2026)."""
    from .journals_editorial import NotCovered

    try:
        return episode_plan(brand, source, page, search or ""), search
    except NotCovered as first:
        for other in others:
            try:
                return episode_plan(brand, source, page, other), other
            except NotCovered:
                continue
        raise first


def select_journal(brand, day, *, article_url=None, used_urls=(), used_titles=(), demand=None, reader=fetch_public):
    """Select an unused published story that answers a real search (demand.py); hold the pair if article art is absent."""
    from scripts.v3.history import normal_title

    from .demand import lead_with

    site = SITES[brand]
    day = date.fromisoformat(day) if isinstance(day, str) else day
    seen = {site.article_url(url) for url in used_urls} | set(used_urls)
    urls = [site.article_url(article_url)] if article_url else discover(site, reader)
    if article_url and not urls[0]:
        raise ValueError("Use a public journal article URL on the selected brand's website")
    image_error, reasons, unsearched = None, [], 0
    fresh = [url for url in urls if not already_posted(url, seen)][:60 if demand else 12]
    for url in fresh:
        try:
            page = parse_page(reader(url))
            offered = real_searches(demand, page.title, " ".join(page.sections)) if demand else iter(())
            search = next(offered, None)
            if demand and not search:
                unsearched += 1
                continue
            source = read_journal(site, url, page, day)
            _, source["image_details"] = verified_image(source["image"], reader)
            plan, search = covered_plan(brand, source, page, search, offered)
            if search:
                lead_with(plan, search, plan["video"]["framing"]["brand"])
                if any(normal_title(plan[kind]["title"]) in used_titles for kind in ("video", "short")):
                    reasons.append(f"{urlsplit(url).path}: title already on the channel")
                    continue
            return plan
        except JournalImageUnavailable as error:
            image_error = image_error or error
            reasons.append(f"{urlsplit(url).path}: {clean(str(error))}")
        except (OSError, ValueError) as error:
            if article_url:
                raise
            reasons.append(f"{urlsplit(url).path}: {clean(str(error))}")
    if article_url and image_error:
        raise image_error
    # Glacier Models, 25 Dec 2026: the log named one article without a photo and hid that nothing else was in stock.
    raise (JournalImageUnavailable if image_error else ValueError)(
        f"No eligible unpublished journal article for {site.title} ({len(urls)} listed, {len(urls) - len(fresh)} already posted or not read, "
        f"{unsearched} without a real search). " + "; ".join(reasons[:8]))


def capture_journal(plan, output, *, reader=fetch_public):
    """Stage the original image bytes after rechecking article and image provenance."""
    site = SITES[plan["brand"]]
    expected = plan["source"]
    current = read_journal(site, expected["url"], parse_page(reader(expected["url"])), date.fromisoformat(expected["published"]))
    if (current["image"] != expected["image"] or current["article_sha256"] != expected["article_sha256"]
            or current["image_attribution"] != expected.get("image_attribution")):
        raise JournalImageUnavailable("Published article or thumbnail changed after episode planning")
    data, details = verified_image(current["image"], reader)
    if details != expected["image_details"]:
        raise JournalImageUnavailable("Published thumbnail bytes changed after episode planning")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    path = output / f"journal-original.{details['format']}"
    path.write_bytes(data)
    gallery = [str(path)]
    for number, photo in enumerate(expected.get("gallery", [])[1:], 1):   # one missing photo must not cost the day's video
        try:
            data, extra = verified_image(photo["image"], reader)
        except (JournalImageUnavailable, ValueError) as error:
            print(f"::warning::Photo left out of the video: {error}")
            continue
        extra_path = output / f"journal-photo-{number}.{extra['format']}"
        extra_path.write_bytes(data)
        gallery.append(str(extra_path))
    clips = []
    for number, clip in enumerate(expected.get("clips", []), 1):   # nor may a missing clip
        clip_path = output / f"journal-clip-{number}.mp4"
        try:
            fetch_clip(clip["video"], clip_path)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            print(f"::warning::Clip left out of the video: {error}")
            continue
        clips.append({"path": str(clip_path), "formats": clip["formats"]})
    return {"image": str(path), "gallery": gallery, "clips": clips, "sha256": details["sha256"], "source_url": current["image"], "verified": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("brand", choices=SITES)
    parser.add_argument("day", type=date.fromisoformat)
    parser.add_argument("--article-url")
    parser.add_argument("--output", type=Path)
    arguments = parser.parse_args()
    try:
        plan = select_journal(arguments.brand, arguments.day, article_url=arguments.article_url)
        if arguments.output:
            plan["capture"] = capture_journal(plan, arguments.output)
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from error
    print(json.dumps(plan, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
