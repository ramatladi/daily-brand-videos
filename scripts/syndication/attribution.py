"""First-party destinations for organic posts. No ad credentials, pixels or event uploads."""
import re
from urllib.parse import urlencode

from .common import caption
from .http import require
from .routes import registry

# Paths come from the same public destinations used by the video editors.
# Never forward arbitrary hosts, signed URLs, query strings or fragments from copy.
BRANDS = {
    "tenthcommerce": ("TenthCommerce", r"/p/[a-z0-9-]+/?"),
    "mutualchapter": ("MutualChapter", r"/dating-tips/[a-z0-9-]+/?"),
    "glaciermodels": ("Glacier Models", r"/journal/[a-z0-9-]+/?"),
    "nunagaming": ("NUNA Gaming", r"/games/[a-z0-9-]+/?"),
    "frontier36": ("Frontier36", r"/(?:text-to-speech|qr-code-generator)/?"),
    "contifield": ("Contifield", r"/(?:tools/[a-z0-9-]+|prayer-times/calculator|hijri-converter)/?"),
}


def destination(clip, platform):
    key = clip.source
    require(key in registry() and platform in ("tumblr", "vimeo", "bluesky")
            and clip.kind in ("short", "video") and re.fullmatch(r"[A-Za-z0-9_-]{11}", clip.youtube),
            "bad-referral-source")
    if key in BRANDS:
        name, pattern = BRANDS[key]
        site = "https://" + key + ".com"
        path = next((url[len(site):] for url in clip.description.split()
                     if url.startswith(site) and len(url) <= 240
                     and re.fullmatch(pattern, url[len(site):])), "/")
        campaign = key
    else:
        require(re.fullmatch("[A-Z]{2}", key), "unknown-referral-brand")
        name, site = "GlobalNewsflix", "https://globalnewsflix.com"
        path = "/?global=1" if key == "WW" else f"/{key.lower()}/"
        campaign = "globalnewsflix-" + key.lower()
    query = urlencode({"utm_source": platform, "utm_medium": "social",
                       "utm_campaign": campaign, "utm_content": f"{clip.kind}-{clip.youtube}"})
    return "Visit " + name, site + path + ("&" if "?" in path else "?") + query


def bluesky_text(clip):
    # Facets use byte offsets. Keeping the labels short leaves room for the full title.
    label, href = destination(clip, "bluesky")
    text, facets = clip.title, []
    for title, url in ((label, href), ("YouTube and credits", "https://www.youtube.com/watch?v=" + clip.youtube)):
        text += "\n"
        start = len(text.encode("utf-8"))
        text += title
        facets.append({"index": {"byteStart": start, "byteEnd": len(text.encode("utf-8"))},
                       "features": [{"$type": "app.bsky.richtext.facet#link", "uri": url}]})
    require(len(text) <= 300 and len(text.encode("utf-8")) <= 3000, "caption-too-long")
    return {"text": text, "facets": facets}


def tumblr_link(clip):
    label, url = destination(clip, "tumblr")
    return {"type": "text", "text": label, "formatting": [
        {"type": "link", "start": 0, "end": len(label), "url": url}]}


def vimeo_description(clip):
    label, url = destination(clip, "vimeo")
    intro = f"{label}\n{url}\n\n"
    if len(intro) + len(clip.description) <= 5000:
        return intro + clip.description
    return intro + caption(clip, 5000 - len(intro))
