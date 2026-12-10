"""Find current, illustrated articles in their original Global Newsflix editions."""

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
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
MAX_CANDIDATES = 16


def site_url(value):
    url = urljoin(SITE, value)
    parsed = urlsplit(url)
    return url if parsed.scheme == "https" and parsed.netloc == "globalnewsflix.com" else None


class SiteRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not site_url(newurl):
            raise ValueError("Global Newsflix redirected outside its publishing site")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, limit=3_000_000):
    if not site_url(url):
        raise ValueError("A verified Global Newsflix URL is required")
    request = Request(url, headers={"User-Agent": "GlobalNewsflix-EditionVideo/1.0"})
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
        self.canonical = None
        self.lang = None
        self.valid_until = 0
        self.article_id = None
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
        if tag == "article" and props.get("data-article"):
            self.article_id = props["data-article"]
            self.lang = props.get("data-lang")
            expires = props.get("data-news-until") or ""
            self.valid_until = int(expires) if expires.isdigit() else 0
        if tag == "link" and props.get("rel") == "canonical":
            self.canonical = site_url(props.get("href") or "")
        if tag == "meta" and props.get("property") == "og:image":
            self.image = site_url(props.get("content") or "")
        if tag == "button" and props.get("id") == "saveBtn":
            try:
                metadata = json.loads(props.get("data-save") or "{}")
                self.info = metadata if isinstance(metadata, dict) else {}
            except ValueError:
                self.info = {}
        if tag == "div" and (self.story_depth or props.get("id") == "story"):
            self.story_depth += 1
        if tag == "figcaption" and self.article_id and not self.credit:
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


def read_story(html, article_id, edition, now_ms):
    article = ArticlePage()
    article.feed(html)
    article.close()
    metadata = article.info
    title = metadata.get("t")
    picture = metadata.get("i")
    picture_path = site_url(picture) if isinstance(picture, str) and picture else None
    if (
        article.article_id != article_id or metadata.get("id") != article_id
        or metadata.get("c") != edition or article.valid_until <= now_ms
        or not article.canonical or not isinstance(title, str) or not title.strip()
        or not picture_path or not article.image or urlsplit(article.image).path.startswith("/brand/")
        or not article.credit or not article.lang or not article.paragraphs
    ):
        return None
    canonical_id = ARTICLE.fullmatch(urlsplit(article.canonical).path)
    if not canonical_id or canonical_id[1] != article_id:
        return None
    synopsis = article.dek or article.paragraphs[0]
    return Story(article_id, edition, article.lang, " ".join(title.split()), synopsis,
                 article.paragraphs, article.image, article.credit, article.canonical,
                 list(dict.fromkeys(article.sources)))


def get_story(edition, download=fetch, now=None):
    if edition not in EDITION_NAMES:
        raise ValueError(f"Unknown Global Newsflix edition {edition}")
    now = now or datetime.now(timezone.utc)
    path = "/?global=1" if edition == "WW" else f"/{edition.lower()}/"
    page = EditionPage()
    page.feed(download(SITE + path).decode("utf-8"))
    for article_id, url in list(page.articles.items())[:MAX_CANDIDATES]:
        story = read_story(download(url).decode("utf-8"), article_id, edition, int(now.timestamp() * 1000))
        if story:
            return story
    return None
