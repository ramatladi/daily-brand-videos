"""Correct descriptions already on a brand channel: add the full spoken script and repair "null" photo credits.

Sello, 24 Dec 2026. Older uploads did not keep their narration, so it is rebuilt from the same source by the same
code, and used only when the rebuilt title and every rebuilt description block match the live upload exactly and the
script's length suits the video's. Anything else keeps its description (only a "null" credit is repaired) and is
reported. Titles, tags and every other field stay as they are.

    python -m scripts.v3.backfill BRAND [--apply] [--max 40]
"""

import argparse
import json
import re
from datetime import datetime
from pathlib import Path

from scripts.brand_video.demos_catalog import ROTATION, select_demo
from scripts.brand_video.guides import guide_pages
from scripts.brand_video.journals import GUIDES, SITES, article_source, episode_plan, fetch_public, parse_page
from scripts.edition_video.publish import TIMEZONE, load_api
from scripts.v3.replace import article_link
from scripts.v3.shortlinks import shorten
from scripts.v3.script_text import HEADING, clean_credit, with_script

CHANNELS = json.loads((Path(__file__).resolve().parent.parent / "channels.json").read_text())
KEEP = ("title", "categoryId", "tags", "defaultLanguage", "defaultAudioLanguage")
PACE = (1.9, 3.6)   # spoken words a second, logo cards included


def iso_seconds(value):
    hours, minutes, seconds = (int(part or 0) for part in re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", value).groups())
    return hours * 3600 + minutes * 60 + seconds


def fix_credits(description):
    return "\n".join(clean_credit(line) if line.startswith("Photo:") else line for line in description.split("\n"))


def shown_title(cut, kind):
    return (cut["title"] if kind == "video" else cut["title"][:91].rstrip() + " #shorts")[:100]


def article_plan(brand, url, day, reader=fetch_public):
    site = SITES.get(brand) or GUIDES[brand]
    page = parse_page(reader(url))
    source = {**article_source(site, url, page, day), "image_attribution": None}
    if getattr(site, "section_pages", False):
        pages = guide_pages(site, page)
        page.sections = {name: lines for name, lines in page.sections.items() if name in pages and name.lower() != "sources"}
    return episode_plan(brand, source, page)


def plans(brand, video, reader=fetch_public):
    day = datetime.fromisoformat(video["snippet"]["publishedAt"].replace("Z", "+00:00")).astimezone(TIMEZONE).date()
    for offering in ROTATION.get(brand, ()):
        yield select_demo(brand, day, offering=offering)
    if url := article_link(video["snippet"].get("description", "")):
        yield article_plan(brand, url, day, reader)


def narration_for(brand, video, reader=fetch_public):
    snippet = video["snippet"]
    kind = "short" if "#shorts" in snippet["title"].lower() else "video"
    live = snippet.get("description", "").split("\n\n")
    for plan in plans(brand, video, reader):
        cut = plan[kind]
        if shown_title(cut, kind) != snippet["title"] or any(b not in live for b in cut["description"].split("\n\n")):
            continue
        lines = [beat["narration"] for beat in cut["beats"]]
        pace = sum(len(line.split()) for line in lines) / max(1, iso_seconds(video["contentDetails"]["duration"]) - 4.8)
        if PACE[0] <= pace <= PACE[1]:
            return lines
    return None


def corrected(brand, video, reader=fetch_public):
    """(description, what changed) for one upload."""
    old = video["snippet"].get("description", "")
    new, changes = fix_credits(old), []
    if new != old:
        changes.append("credit")
    if HEADING + "\n" not in new and "Full narration\n" not in new:
        try:
            lines = narration_for(brand, video, reader)
            if lines:
                new, changes = with_script(new, lines), [*changes, "script"]
            else:
                changes.append("no exact script")
        except Exception as error:
            changes.append(f"no exact script ({type(error).__name__}: {str(error)[:120]})")
    return new, changes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("brand", choices=CHANNELS["brands"])
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--max", type=int, default=40, help="Most updates in one run (50 quota units each)")
    parser.add_argument("--links", action="store_true", help="Also shorten long links")
    args = parser.parse_args()
    from scripts.launch_polish.polish import public_uploads

    api = load_api()
    mine = api.channels().list(part="id,contentDetails", mine=True).execute(num_retries=3)["items"]
    channel = CHANNELS["brands"][args.brand]
    if len(mine) != 1 or mine[0]["id"] != channel:
        raise SystemExit("The stored sign-in does not select this channel")
    done = 0
    for video in public_uploads(api, mine[0]["contentDetails"]["relatedPlaylists"]["uploads"], channel):
        snippet = video["snippet"]
        description, changes = corrected(args.brand, video)
        if args.links and (not args.apply or done < args.max):
            linked = shorten(description)
            if linked != description:
                description, changes = linked, [*changes, "links"]
        changed = description != snippet.get("description", "")
        if changed and args.apply and done < args.max:
            body = {**{field: snippet[field] for field in KEEP if field in snippet}, "description": description}
            answer = api.videos().update(part="snippet", body={"id": video["id"], "snippet": body}).execute(num_retries=3)
            if re.sub(r"\s+", " ", answer["snippet"]["description"]).strip() != re.sub(r"\s+", " ", description).strip():
                raise SystemExit(f"YouTube did not keep the new description of {video['id']}")
            done += 1
            state = "updated"
        else:
            state = "waiting" if changed and args.apply else "would update" if changed else "unchanged"
        print("V3_BACKFILL " + json.dumps({"id": video["id"], "state": state, "changes": changes,
                                            "title": snippet["title"]}, ensure_ascii=False))
    print(f"V3_BACKFILL_DONE {args.brand}: {done} updated")


if __name__ == "__main__":
    main()
