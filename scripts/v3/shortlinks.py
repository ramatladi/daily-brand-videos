"""Short links for YouTube descriptions, so the app no longer cuts them off (Sello, 24 Dec 2026; is.gd approved by him).

The name of each link is worked out from the full address, so a picker can still tell that an article was already
posted (`posted`). Every link is checked before it is used. If is.gd is down or refuses, the full address stays: a
description is never held back by this. Home pages stay in full, because the address itself is the brand.
The same file is used in daily-brand-videos (scripts/v3) and videosyndication (skincare-daily).
"""

import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

URL = re.compile(r"https?://[^\s)\"'<>]+")
SHOWN = 25          # about what the YouTube app shows before it cuts a link
API = "https://is.gd/"
KEEP = ("is.gd", "youtube.com", "www.youtube.com", "youtu.be")


def same(url):
    return url.rstrip("/")


def alias(url):
    return "y" + hashlib.sha256(same(url).encode()).hexdigest()[:8]


def short(url):
    return API + alias(url)


def posted(url, used):
    """Whether an address is among links found on a channel, in full or shortened."""
    return url in used or short(url) in used


def needs_short(url):
    parts = urllib.parse.urlsplit(url)
    return len(url) > SHOWN and parts.hostname not in KEEP and (parts.path.strip("/") or parts.query)


def ask(page, **query):
    request = urllib.request.Request(API + page + "?" + urllib.parse.urlencode({"format": "json", **query}),
                                     headers={"User-Agent": "daily-brand-videos link shortener"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            status, body = response.status, response.read(20000)
    except urllib.error.HTTPError as error:
        status, body = error.code, error.read(20000)
    try:
        return json.loads(body)
    except ValueError:
        text = " ".join(re.sub(r"<(script|style).*?</\1>|<[^>]+>", " ", body.decode("utf-8", "replace"), flags=re.S).split())
        raise ConnectionError(f"is.gd answered HTTP {status}: {text[:150]}") from None


def expand(url, ask=ask):
    """The full address behind one of these links; any other address as it is."""
    if not url.startswith(API):
        return url
    return ask("forward.php", shorturl=url[len(API):])["url"]


def make(url, ask=ask):
    """The checked short link for an address, or None when that name cannot be used."""
    answer = ask("create.php", url=url, shorturl=alias(url))
    if answer.get("errorcode") in (3, 4):
        raise ConnectionError(answer.get("errormessage", "is.gd is not available"))
    if answer.get("shorturl") != short(url) and answer.get("errorcode") != 2:   # 2: the name exists, ours from before
        return None
    return short(url) if same(expand(short(url), ask)) == same(url) else None


def shorten(text, keep=(), ask=ask, pause=1.5, cache={}):
    """The description with its long links shortened; full links stay wherever that fails."""
    links = {}
    for found in URL.findall(text):
        url = found.rstrip(".,")
        if url in links or url in keep or not needs_short(url):
            continue
        if url not in cache:
            try:
                cache[url] = make(url, ask)
                time.sleep(pause)
            except Exception as error:   # never block an upload for a shorter link
                print(f"::warning title=Short links::Full links kept: {type(error).__name__} {str(error)[:220]}")
                break
        if cache[url]:
            links[url] = cache[url]
    return URL.sub(lambda m: links.get(m.group().rstrip(".,"), m.group().rstrip(".,")) + m.group()[len(m.group().rstrip(".,")):], text)
