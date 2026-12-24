"""Find current, illustrated articles in their original Global Newsflix editions."""

import base64
import binascii
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.error import HTTPError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


SITE = "https://globalnewsflix.com"
EDITION_NAMES = {
    "WW": "Global", "AE": "United Arab Emirates", "AT": "Austria", "AU": "Australia",
    "CA": "Canada", "CH": "Switzerland", "DE": "Germany", "DK": "Denmark",
    "GB": "United Kingdom", "HK": "Hong Kong", "IE": "Ireland", "IL": "Israel",
    "IS": "Iceland", "LU": "Luxembourg", "MC": "Monaco", "NL": "Netherlands",
    "NO": "Norway", "NZ": "New Zealand", "SG": "Singapore", "US": "United States",
    "ZA": "South Africa",
}
ARTICLE = re.compile(r"/a/([a-f0-9]{16})(?:/[^/?#]+)?/?\Z")
ARTICLE_ID = re.compile(r"[a-f0-9]{16}\Z")
PHOTO = re.compile(r"/media/photos/([a-f0-9]{64})(?:\.(?:jpg|png|webp)|/w(?:400|800|1200|1600)\.webp)\Z")
PHOTO_PROXY = re.compile(r"/img/\d+/[A-Za-z0-9_-]+/([A-Za-z0-9_-]+)\Z")
LANGUAGE = re.compile(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*\Z")
MAX_CANDIDATES = 16
NEWS_WINDOW_MS = 48 * 60 * 60 * 1000  # The publisher's news-freshness.js window.
# Small editions (DK, HK, LU, MC) often have no own-edition story inside the 48-hour window, so their channels stayed
# empty (Sello, 15 Dec 2026: post where nothing is public yet). Callers may accept a story whose freshness window
# ended up to this long ago; the videos never call such a story "latest" or "breaking".
STALE_FALLBACK_MS = 5 * 24 * 60 * 60 * 1000


def edition_url(edition):
    if edition not in EDITION_NAMES:
        raise ValueError(f"Unknown Global Newsflix edition {edition}")
    return SITE + ("/?global=1" if edition == "WW" else f"/{edition.lower()}/")


def site_url(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = urlsplit(urljoin(SITE, value))
    except ValueError:
        return None
    if parsed.scheme == "https" and parsed.netloc.lower() == "globalnewsflix.com":
        return parsed._replace(netloc="globalnewsflix.com", fragment="").geturl()
    return None


def image_identity(value, *, allow_proxy=True):
    """Identify the original photo behind a site's responsive or signed rendition."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = urlsplit(urljoin(SITE, value))
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None:
            return None
    except ValueError:
        return None
    if site_url(value):
        if parsed.path in {"", "/"} or parsed.path.startswith("/brand/"):
            return None
        if match := PHOTO.fullmatch(parsed.path):
            return "photo", match[1]
        if allow_proxy and (match := PHOTO_PROXY.fullmatch(parsed.path)):
            token = match[1]
            try:
                original = base64.b64decode(token + "=" * (-len(token) % 4), altchars=b"-_", validate=True).decode()
            except (binascii.Error, UnicodeError):
                return None
            if not original.startswith(("https://", "http://")):
                return None
            return image_identity(original, allow_proxy=False)
    return "url", parsed._replace(netloc=parsed.netloc.lower(), fragment="").geturl()


class SiteRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not site_url(newurl):
            raise ValueError("Global Newsflix redirected outside its publishing site")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, limit=3_000_000):
    url = site_url(url)
    if not url:
        raise ValueError("A verified Global Newsflix URL is required")
    request = Request(url, headers={"User-Agent": "GlobalNewsflix-EditionVideo/1.0", "Purpose": "prefetch"})
    with build_opener(SiteRedirects()).open(request, timeout=25) as response:
        payload = response.read(limit + 1)
    if len(payload) > limit:
        raise ValueError("Response exceeds the edition video source size limit")
    return payload


class EditionPage(HTMLParser):
    def __init__(self):
        super().__init__()
        self.articles = {}

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        href = site_url(dict(attrs).get("href") or "")
        if href and (match := ARTICLE.fullmatch(urlsplit(href).path)):
            self.articles.setdefault(match[1], href)


class ArticlePage(HTMLParser):
    def __init__(self):
        super().__init__()
        self.info = {}
        self.image = None
        self.lead_image = None
        self.canonical = None
        self.section = None
        self.lang = None
        self.valid_until = 0
        self.published_ms = 0
        self.article_id = None
        self.in_article = False
        self.article_closed = False
        self.in_figure = False
        self.story_depth = 0
        self.capture = None
        self.buffer = []
        self.credit = ""
        self.dek = ""
        self.paragraphs = []
        self.sources = []
        self.source_link = False

    def handle_starttag(self, tag, attrs):
        props = dict(attrs)
        if tag == "link" and not self.article_id and "canonical" in (props.get("rel") or "").lower().split():
            self.canonical = site_url(props.get("href"))
        if tag == "meta" and not self.article_id:
            if props.get("property") == "og:image":
                self.image = props.get("content")
            if props.get("property") == "article:published_time":
                try:
                    self.published_ms = int(datetime.fromisoformat(
                        (props.get("content") or "").replace("Z", "+00:00")).timestamp() * 1000)
                except ValueError:
                    self.published_ms = 0
            if props.get("property") == "article:section":
                self.section = " ".join((props.get("content") or "").split()) or None
        if tag == "article" and props.get("data-article") and not self.article_id:
            self.article_id = props["data-article"]
            self.lang = props.get("data-lang")
            expires = props.get("data-news-until") or ""
            self.valid_until = int(expires) if re.fullmatch(r"[0-9]{1,15}", expires) else 0
            self.in_article = True
        if not self.in_article:
            return
        if tag == "button" and props.get("id") == "saveBtn":
            try:
                metadata = json.loads(props.get("data-save") or "{}")
                self.info = metadata if isinstance(metadata, dict) else {}
            except ValueError:
                self.info = {}
        if tag == "div" and (self.story_depth or props.get("id") == "story"):
            self.story_depth += 1
        if tag == "figure" and not self.lead_image and not self.credit and not self.story_depth:
            self.in_figure = True
        if tag == "img" and self.in_figure and not self.lead_image:
            self.lead_image = props.get("src")
        if tag == "figcaption" and self.in_figure:
            self.capture = ("figcaption", "credit")
        if tag == "p" and self.article_id:
            classes = (props.get("class") or "").split()
            if "dek" in classes:
                self.capture = ("p", "dek")
            elif self.story_depth:
                self.capture = ("p", "paragraph")
            elif "source-reference" in classes:
                self.source_link = True
        if tag == "a" and self.source_link:
            href = props.get("href") or ""
            parsed = urlsplit(href)
            if parsed.scheme == "https" and parsed.hostname and not parsed.username:
                self.sources.append(href)

    def handle_endtag(self, tag):
        if tag == "article" and self.in_article:
            self.in_article = False
            self.article_closed = True
            self.in_figure = False
            self.story_depth = 0
            self.source_link = False
            self.capture = None
            self.buffer.clear()
        if tag == "figure":
            self.in_figure = False
        if tag == "div" and self.story_depth:
            self.story_depth -= 1
        if tag == "p":
            self.source_link = False
        if not self.capture or self.capture[0] != tag:
            return
        content = " ".join("".join(self.buffer).split())
        if self.capture[1] == "paragraph":
            if content:
                self.paragraphs.append(content)
        else:
            setattr(self, self.capture[1], content)
        self.capture = None
        self.buffer.clear()

    def handle_data(self, data):
        if self.capture:
            self.buffer.append(data)


@dataclass(frozen=True)
class Story:
    id: str
    country: str
    language: str
    title: str
    synopsis: str
    paragraphs: list[str]
    image: str
    credit: str
    canonical: str
    sources: list[str]
    published_at: str | None = None
    fresh_until: str | None = None
    section: str | None = None


def article_photo(article):
    original = image_identity(article.info.get("i"))
    if original is None or (article.lead_image and image_identity(article.lead_image) != original):
        return None
    for candidate in (article.image, article.lead_image):
        if site_url(candidate) and image_identity(candidate) == original:
            return site_url(candidate)
    return None


def read_story(html, article_id, edition, now_ms, stale_ms=0, why=None):
    """The article as a story, or None. `why` (reason -> article ids) collects the reason, so an empty day can be explained."""
    article = ArticlePage()
    article.feed(html)
    article.close()
    metadata = article.info
    title = metadata.get("t")
    picture = article_photo(article)
    fresh = now_ms < article.valid_until <= now_ms + NEWS_WINDOW_MS
    # After its window the page drops data-news-until (0); the fallback then dates it by article:published_time.
    recent = stale_ms and (now_ms - stale_ms < article.valid_until <= now_ms + NEWS_WINDOW_MS or (
        not article.valid_until and now_ms - NEWS_WINDOW_MS - stale_ms < article.published_ms <= now_ms))
    if (
        article.article_id != article_id or metadata.get("id") != article_id or not article.article_closed
        or metadata.get("c") != edition or not (fresh or recent)
        or not article.canonical or not isinstance(title, str) or not title.strip()
        or not picture or not article.credit or not LANGUAGE.fullmatch(article.lang or "") or not article.paragraphs
    ):
        if why is not None:
            reason = ("another edition's story" if metadata.get("c") not in (None, edition) else
                      "too old" if not (fresh or recent) else
                      "no credited photo on the site" if not picture or not article.credit else "incomplete page")
            why.setdefault(reason, set()).add(article_id)
        return None
    canonical_id = ARTICLE.fullmatch(urlsplit(article.canonical).path)
    if not canonical_id or canonical_id[1] != article_id:
        return None
    synopsis = article.dek or article.paragraphs[0]
    until = article.valid_until or (article.published_ms + NEWS_WINDOW_MS)
    expires = datetime.fromtimestamp(until / 1000, timezone.utc).isoformat()
    reported = (datetime.fromtimestamp((until - NEWS_WINDOW_MS) / 1000, timezone.utc).isoformat()
                if until > NEWS_WINDOW_MS else None)
    return Story(article_id, edition, article.lang, " ".join(title.split()), synopsis,
                 article.paragraphs, picture, article.credit, article.canonical,
                 list(dict.fromkeys(article.sources)), reported, expires, article.section)


def _download_story(url, article_id, edition, now_ms, download, stale_ms=0, why=None):
    try:
        return read_story(download(url).decode("utf-8"), article_id, edition, now_ms, stale_ms, why)
    except HTTPError as error:
        if error.code not in {404, 410}:
            raise
    return None


def get_story_by_id(edition, article_id, download=fetch, now=None):
    if edition not in EDITION_NAMES or not isinstance(article_id, str) or not ARTICLE_ID.fullmatch(article_id):
        raise ValueError("A verified edition and article ID are required")
    now = now or datetime.now(timezone.utc)
    return _download_story(f"{SITE}/a/{article_id}", article_id, edition, int(now.timestamp() * 1000), download)


def base_language(value):
    return value.split("-", 1)[0].casefold() if isinstance(value, str) else ""


def substantial(story):
    """Prefer a source that can support the long cut and a fact-driven Short."""
    body = " ".join(dict.fromkeys(story.paragraphs))
    if base_language(story.language) == "zh":
        return len(re.findall(r"[\u3400-\u9fff]", body)) >= 95
    return len(re.findall(r"[^\W_]+", body)) >= 65


def edition_feed(edition, download, now, *, language=None, stale_ms=0, why=None):
    """Use the publisher's public article list if the front page offers no eligible item."""
    try:
        rows = json.loads(download(f"{SITE}/api/articles.json?country={edition}"))
    except (HTTPError, ValueError):
        return
    if not isinstance(rows, list):
        return
    for row in rows:
        if not isinstance(row, dict) or row.get("country") != edition:
            continue
        if not image_identity(row.get("image")):   # Luxembourg, 23 Dec 2026: five of its six new stories had no photo
            if why is not None:
                why.setdefault("no credited photo on the site", set()).add(row.get("id"))
            continue
        if language and base_language(row.get("lang")) not in {"", language}:
            continue
        url = site_url(row.get("url"))
        match = ARTICLE.fullmatch(urlsplit(url).path) if url else None
        if not match or match[1] != row.get("id"):
            continue
        try:
            reported = datetime.fromisoformat(row.get("reported") or "")
        except (TypeError, ValueError):
            continue
        if reported.tzinfo and 0 <= (now - reported).total_seconds() < (NEWS_WINDOW_MS + stale_ms) / 1000:
            yield match[1], url


def iter_stories(edition, download=fetch, now=None, *, exclude=(), language=None, stale_ms=0, depth=MAX_CANDIDATES, why=None):
    """Read the edition's front page once, then try its article feed if needed."""
    front_page = edition_url(edition)
    now = now or datetime.now(timezone.utc)
    page = EditionPage()
    page.feed(download(front_page).decode("utf-8"))
    page.close()
    inspected = set(exclude)
    now_ms = int(now.timestamp() * 1000)
    for candidates in (page.articles.items(), edition_feed(edition, download, now, language=language, stale_ms=stale_ms, why=why)):
        checked = 0
        for article_id, url in candidates:
            if article_id in inspected:
                continue
            inspected.add(article_id)
            story = _download_story(url, article_id, edition, now_ms, download, stale_ms, why)
            if story and why is not None and not substantial(story):
                why.setdefault("too short", set()).add(article_id)
            if story and (not language or base_language(story.language) == language) and substantial(story):
                yield story
            checked += 1
            if checked >= depth:
                break


def get_story(edition, download=fetch, now=None, *, exclude=(), language=None):
    return next(iter_stories(edition, download, now, exclude=exclude, language=language), None)
