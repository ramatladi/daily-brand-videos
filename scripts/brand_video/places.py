"""Look up the photos chosen for each country on Wikimedia Commons and write pools/mutualchapter-places.json.

    python -m scripts.brand_video.places picks.json      ({"belgium": [page id, ...]}; countries already listed are kept)

Every photo is looked at by a person first: "Seoul" once found a bridge in Vietnam. Only licences that ask for a credit
at most are accepted, because a video built on a ShareAlike photo would have to carry that licence too."""

import html
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

POOL = Path(__file__).with_name("pools") / "mutualchapter-places.json"
API = "https://commons.wikimedia.org/w/api.php?"
AGENT = {"User-Agent": "BrandVideos/1.0"}
FREE = re.compile(r"^(?:CC0|Public domain|CC BY \d)")
PUBLIC = {"CC0": "https://creativecommons.org/publicdomain/zero/1.0/", "Public domain": "https://creativecommons.org/publicdomain/mark/1.0/"}
WIDTHS = (3840, 1920)   # sizes Wikimedia serves


def patient(open_url, tries=5, pause=time.sleep):
    """Wikimedia asks shared servers to wait (429, 503) and says for how long."""
    for attempt in range(tries):
        try:
            return open_url()
        except urllib.error.HTTPError as error:
            if error.code not in (429, 503) or attempt + 1 == tries:
                raise
            told = error.headers.get("Retry-After", "") if error.headers else ""
            pause(min(int(told) if told.isdigit() else 10 * 2 ** attempt, 120))


def plain(value):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", value or "")).split())


def entry(page):
    info = page["imageinfo"][0]
    meta = {key: value.get("value", "") for key, value in info["extmetadata"].items()}
    licence = plain(meta.get("LicenseShortName"))
    if not FREE.match(licence):
        raise ValueError(f"{page['title']} is under {licence}")
    author = plain(meta.get("Attribution")) or plain(meta.get("Artist")) or "Unknown author"
    author = re.sub(r"^This Photo was taken by (.+?) ?\. Feel free.*", r"\1", author).removeprefix("© ").split(" / http")[0]
    link = meta.get("LicenseUrl") or next((url for name, url in PUBLIC.items() if licence.startswith(name)), "")
    return {"id": page["pageid"], "alt": page["title"].removeprefix("File:").rsplit(".", 1)[0], "author": author[:80].strip(),
            "license": licence, "license_url": re.sub(r"^(?:https?:)?//", "https://", link),
            "source": "https://commons.wikimedia.org/wiki/" + urllib.parse.quote(page["title"].replace(" ", "_"), safe=":/,"),
            "image": (info["thumburl"] if info["width"] > info["thumbwidth"] else info["url"]).split("?")[0]}


def look_up(ids):
    found = {}
    for start in range(0, len(ids), 40):
        group = ids[start:start + 40]
        for width in WIDTHS:   # a photo narrower than 3840 is asked for again at 1920
            wanted = [i for i in group if i not in found]
            if not wanted:
                break
            query = urllib.parse.urlencode({
                "action": "query", "format": "json", "pageids": "|".join(map(str, wanted)), "prop": "imageinfo",
                "iiprop": "url|size|extmetadata", "iiurlwidth": width,
                "iiextmetadatafilter": "LicenseShortName|LicenseUrl|Artist|Attribution"})
            request = urllib.request.Request(API + query, headers=AGENT)
            with patient(lambda: urllib.request.urlopen(request, timeout=60)) as response:
                pages = json.load(response)["query"]["pages"]
            for page in pages.values():
                if page.get("imageinfo") and page["imageinfo"][0]["width"] >= width:
                    found[page["pageid"]] = entry(page)
    return found


def main():
    picks = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    pool = json.loads(POOL.read_text(encoding="utf-8")) if POOL.exists() else {
        "source": "Wikimedia Commons; each photo was looked at and picked by hand (28 Dec 2026). Used only in MutualChapter videos.",
        "countries": {}}
    found = look_up([i for ids in picks.values() for i in ids])
    for slug, ids in picks.items():
        if missing := [i for i in ids if i not in found]:
            print(f"::warning::{slug}: not found {missing}", file=sys.stderr)
        pool["countries"][slug] = [found[i] for i in ids if i in found]
    pool["countries"] = {slug: photos for slug, photos in sorted(pool["countries"].items()) if photos}
    POOL.write_text(json.dumps(pool, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
