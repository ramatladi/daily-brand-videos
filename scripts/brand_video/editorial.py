"""Build and qualify source-linked titles, descriptions, and calls to action."""

import re
from urllib.parse import urlsplit

from scripts.v3.quality import GREETING, shorter


BRAND_NAMES = {
    "contifield": "Contifield",
    "frontier36": "Frontier36",
    "nunagaming": "Nuna Gaming",
    "tenthcommerce": "TenthCommerce",
    "mutualchapter": "MutualChapter",
    "glaciermodels": "Glacier Models",
}
PUBLIC_URL = re.compile(r"https?://\S+")


def branded_title(topic, publisher):
    suffix = f" | {publisher}"
    limit = 100 - len(suffix)
    topic = " ".join(topic.replace("<", "").replace(">", "").split())
    whole = shorter(topic, limit)   # a long title ends at a complete clause, never in the middle of one
    if not whole:
        raise ValueError(f"The title cannot be shortened to a complete headline: {topic}")
    return whole + suffix


def editorial_cut(brand, topic, summary, url, action, spoken_action, beats, tags, *, details, links=()):
    publisher = BRAND_NAMES[brand]
    description = "\n\n".join((summary, f"{action}\n{url}", *details,
                                 *(f"{label}\n{address}" for label, address in links)))
    scenes = [dict(beat) for beat in beats]
    scenes[-1]["narration"] = f"{scenes[-1]['narration']} {spoken_action}"
    return {"title": branded_title(topic, publisher), "description": description,
            "tags": list(tags), "beats": scenes, "framing": {"brand": publisher, "action": action}, "url": url}


def verify_brand_editorial(plan):
    publisher = BRAND_NAMES[plan["brand"]]
    url = plan["source"]["url"]
    target = urlsplit(url)
    if (target.scheme != "https" or target.netloc != f"{plan['brand']}.com" or target.path in {"", "/"}
            or any(char.isspace() for char in url) or "…" in url or "..." in url):
        raise ValueError("The video needs the complete public offering URL")
    for kind in ("video", "short"):
        cut = plan[kind]
        url = cut.get("url", plan["source"]["url"])
        target = urlsplit(url)
        if target.scheme != "https" or target.netloc != f"{plan['brand']}.com" or target.path in {"", "/"}:
            raise ValueError(f"The {kind} needs the complete public offering URL")
        beats, framing = cut["beats"], cut.get("framing", {})
        description, title = cut["description"], cut["title"]
        action = framing.get("action", "")
        if (not 0 < len(title) <= 100 or not title.endswith(f" | {publisher}")
                or not 0 < len(description.encode("utf-8")) <= 5000
                or f"\n\n{action}\n{url}\n\n" not in description
                or any("..." in link or "…" in link for link in PUBLIC_URL.findall(description))
                or framing.get("brand") != publisher or not action.strip()
                or len(beats) < 2 or not beats[0].get("narration", "").strip() or GREETING.match(beats[0]["narration"])
                or publisher not in beats[-1].get("narration", "")):
            raise ValueError(f"The {kind} needs an immediate hook on its subject, a complete offering link, and a spoken call to action")
    if any(plan["video"][field] == plan["short"][field] for field in ("title", "description", "beats")):
        raise ValueError("The video and Short need distinct editorial angles")
