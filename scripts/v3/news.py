"""Global Newsflix v3: 4K, narrator-only news Shorts and videos.

The screen shows the official Global Newsflix logo, the story photographs and the narrator's words as captions
(scripts.v3.captions; Sello, 25 Dec 2026). No headlines, tags or credits are written on screen; titles, sources and
image credits go in the YouTube description instead.

Shorts are 2160x3840 and at most 2 min 59 s; videos are 3840x2160 and at most 5 min.
One Short and one video a day per edition (Sello, 16 Dec 2026). Since the YouTube audit (25 Dec 2026):
- both open on the story itself, picture and voice from the first frame, with no silent logo card and no greeting;
- a Short covers several stories (Sello chose to keep this on 25 Dec 2026), each told in up to 35 s and ended on what happens next;
- the video tells the edition's other stories: nothing is told in both;
- nothing is translated (Sello, 25 Dec 2026: "just post in English"). An edition short of English stories of its own takes
  English stories about its country from the other editions, and then world stories;
- every story passes scripts.v3.quality first. An uncertain one is held, with its reason in the log and in result.json.
"""

import argparse
import dataclasses
import io
import json
import re
import subprocess
import time
from functools import lru_cache
from urllib.error import HTTPError, URLError
from datetime import datetime
from pathlib import Path

import numpy
from PIL import Image, ImageFilter, ImageOps

from scripts.edition_video.publish import TIMEZONE
from scripts.edition_video.render import VOICE, read_english_script, speech_assets
from urllib.parse import urlsplit

from scripts.edition_video.source import (ARTICLE, EDITION_NAMES, STALE_FALLBACK_MS, _download_story, base_language,
                                          edition_feed, edition_url, fetch, iter_stories, substantial)
from scripts.v3 import captions as on_screen, quality
from scripts.v3.script_text import MAX_BYTES, clean_credit, public, size
from scripts.v3.shortlinks import posted
from scripts.v3.shots import encode_sequence, plan_shots, shot_count

BRAND = Path(__file__).resolve().parents[2] / "assets" / "brand" / "globalnewsflix"
NAVY = (17, 21, 33)
SIZE = {"video": (3840, 2160), "short": (2160, 3840)}
LIMIT = {"video": 295.0, "short": 175.0}  # hard caps 300 s and 179 s, with margin
TOLD = 35.0  # seconds one story may take in a Short
STORIES = {"video": 10, "short": 8}  # as many as fit the time limit, up to this
MIN_STORIES = 2  # every upload covers several stories; a lone story waits for the next day
SENTENCES = {"video": 4}
MORE_SENTENCES = {"video": 7}  # with few stories, each is told in more detail to use the time
ENOUGH = 8  # fresh stories after which older ones are not looked for
DEPTH = 40  # articles read per list: one batch now needs more stories than the older single-story videos
FPS = 25
GAP = 0.12  # seconds of breath between sentences
PAN = 1.10  # photo is prepared 10% larger than the frame and panned slowly


# What makes a headline local: a Short leads with it. On the NZ and ZA channels the local stories did best (Wellington football, Beitbridge).
LOCAL = {
    "US": r"US|U\.S\.|America\w*|Congress|Senate|White House|New York|California|Texas|Florida|Washington|Chicago|Los Angeles|NFL|NBA",
    "GB": r"UK|Brit\w+|England|English|Scot\w+|Wales|Welsh|London|Manchester|NHS|Belfast|Birmingham|Liverpool|Leeds|MPs?|Downing Street|BBC|ITV|RNLI|Phillipson|Ofcom|Met Office|Whitehall",
    "CA": r"Canad\w+|Ontario|Quebec|Québec|Alberta|Toronto|Vancouver|Montreal|Ottawa|Calgary|B\.C\.|Raptors|Oilers|Manitoba|Saskatchewan|Nova Scotia",
    "ZA": r"South Africa\w*|SA|Johannesburg|Joburg|Cape Town|Durban|Pretoria|Gauteng|KwaZulu\w*|KZN|Limpopo|Beitbridge|Eskom|Sars|Nsfas|Springboks?|Proteas|"
          r"Bafana|Pirates|Chiefs|Sundowns|Soweto|Free State|Mpumalanga|Eastern Cape|Western Cape|Rand|SABC|Home Affairs",
    "AU": r"Australia\w*|Sydney|Melbourne|Brisbane|Perth|Adelaide|Canberra|Victoria|Queensland|NSW|Tasmania|Darwin|AFL|Bondi|HSC",
    "NZ": r"New Zealand\w*|NZ|Kiwis?|Auckland|Wellington|Christchurch|Hamilton|Dunedin|Tauranga|Queenstown|Otago|Waikato|Canterbury|All Blacks|Black Caps|"
          r"White Ferns|M[aā]ori|Westpac NZ|Hurricanes|Bluff|Napier|Rotorua",
    "IE": r"Ireland|Irish|Dublin|Cork|Galway|Limerick|Waterford|Donegal|Kerry|D[aá]il|Taoiseach|Garda\w*|Leinster|Munster|Mayo|HSE",
    "DE": r"German\w*|Berlin|Munich|Hamburg|Cologne|Frankfurt|Saxony\w*|Bavaria\w*|Bundes\w+|AfD|SPD|CDU", "AT": r"Austria\w*|Vienna|Graz|Salzburg|Tyrol|Linz|ÖVP|FPÖ|ÖFB",
    "CH": r"Swiss|Switzerland|Zurich|Zürich|Geneva|Basel|Bern|St\.? Gallen|Lausanne|Federal Council", "NL": r"Dutch|Netherlands|Amsterdam|Rotterdam|The Hague|Utrecht|PSV|Ajax|Feyenoord",
    "LU": r"Luxembourg\w*|Esch", "DK": r"Danish|Denmark|Danes?|Copenhagen|Aarhus|Odense", "NO": r"Norw\w+|Oslo|Bergen|Trondheim|Stavanger|Storting|Ødegaard|Haaland",
    "IS": r"Iceland\w*|Reykjav[ií]k\w*|Keflav[ií]k|Althing\w*|Akureyri", "IL": r"Israel\w*|Jerusalem|Tel Aviv|Haifa|Knesset|IDF",
    "AE": r"UAE|Emirat\w+|Dubai|Abu Dhabi|Sharjah|Etihad", "HK": r"Hong Kong\w*|Kowloon|MTR|LegCo|Tung Chung", "SG": r"Singapore\w*|HDB|BTO|MRT|Changi|CapitaLand|Tuas",
    "MC": r"Monaco|Mon[eé]gasque|Monte[- ]Carlo|Prince Albert",
}


def logo(name, width):
    image = Image.open(BRAND / name).convert("RGBA")
    return image.resize((width, round(image.height * width / image.width)), Image.LANCZOS)


def bug_overlay(kind):
    """Small GN circle in a corner that no YouTube or Shorts control covers."""
    width, height = SIZE[kind]
    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    size = 200 if kind == "video" else 230
    mark = logo("gn-circle-512.png", size)
    # Shorts: top-left, below the status bar and clear of the top-right search/menu icons.
    position = (90, 80) if kind == "video" else (110, 330)
    layer.alpha_composite(mark, position)
    return layer


def ident_card(kind):
    """Official white wordmark centred on Global Newsflix navy. No other text."""
    width, height = SIZE[kind]
    card = Image.new("RGB", (width, height), NAVY)
    mark = logo("wordmark-white.png", int(width * (0.5 if kind == "video" else 0.74)))
    card.paste(mark, ((width - mark.width) // 2, (height - mark.height) // 2), mark)
    return card


def thumbnail(photo, kind, out):
    """Custom YouTube thumbnail: the lead story's photo, whole and sharp, with the GN circle. No text."""
    size = (1280, 720) if kind == "video" else (1080, 1920)
    frame = ImageOps.fit(plan_shots(photo, SIZE[kind], 1, NAVY)[0], size, Image.LANCZOS).convert("RGBA")
    mark = logo("gn-circle-512.png", 150 if kind == "video" else 190)
    frame.alpha_composite(mark, (36, 30) if kind == "video" else (60, 170))
    frame.convert("RGB").save(out, quality=90)
    if out.stat().st_size > 2_000_000:
        frame.convert("RGB").save(out, quality=78)
    return out


def frame_photo(photo, kind):
    """The whole photo, never cut off: if its shape differs from the frame's, it is
    fitted inside the frame over a soft, darkened blur of itself (no bars, no text)."""
    width, height = (round(v * PAN) for v in SIZE[kind])
    frame_ratio, photo_ratio = width / height, photo.width / photo.height
    if 0.8 <= photo_ratio / frame_ratio <= 1.25:
        return ImageOps.fit(photo, (width, height), Image.LANCZOS)
    back = ImageOps.fit(photo, (width // 8, height // 8), Image.LANCZOS).filter(ImageFilter.GaussianBlur(6))
    back = back.resize((width, height), Image.LANCZOS)
    back = Image.blend(back, Image.new("RGB", back.size, NAVY), 0.35)
    scale = min(width / photo.width, height / photo.height) / PAN * 0.98  # stays whole while panning
    front = photo.resize((round(photo.width * scale), round(photo.height * scale)), Image.LANCZOS)
    back.paste(front, ((width - front.width) // 2, (height - front.height) // 2))
    return back


# "St. Gallen", "U.S. officials", "Dr. Smith" and "No. 5" are not ends of sentences: scripts used to stop at "in St."
ABBREVIATION = re.compile(r"(?:\b(?:St|Dr|Mr|Mrs|Ms|Prof|Sen|Gov|Gen|Lt|Sgt|Rev|Jr|Sr|vs|No|Mt|Ft|Inc|Ltd|Co|Corp|Jan|Feb|Aug|Sept?|Oct|Nov|Dec|approx|"
                          r"e\.g|i\.e|[A-Z])|\b(?:[A-Za-z]\.)+[A-Za-z])\.$")


def sentences(text):
    found = []
    for part in re.split(r"(?<=[.!?])\s+|(?<=[.!?][\"”])\s+(?=[\"“A-Z])", text or ""):
        if found and ABBREVIATION.search(found[-1]) and not (re.search(r"\b[AaPp]\.[Mm]\.$", found[-1]) and part[:1].isupper()):
            found[-1] += " " + part
        elif part.strip():
            found.append(part)
    return [s.strip() for s in found]


def seconds_of(path):
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                          "csv=p=0", str(path)]).decode())


def encode(kind, background, wav, out, index, still, overlay=None):
    width, height = SIZE[kind]
    seconds = seconds_of(wav) + 0.5
    if still:
        video = f"[0:v]scale={width}:{height},setsar=1"
    else:
        # Slow, steady pan across the enlarged photo; direction alternates between stories.
        x = ["(iw-ow)*t/{d}", "(iw-ow)*(1-t/{d})", "(iw-ow)/2"][index % 3].format(d=f"{seconds:.2f}")
        y = ["(ih-oh)/2", "(ih-oh)/2", "(ih-oh)*t/{d}".format(d=f"{seconds:.2f}")][index % 3]
        video = f"[0:v]crop={width}:{height}:x='{x}':y='{y}',setsar=1"
    inputs = ["-loop", "1", "-framerate", str(FPS), "-t", f"{seconds:.2f}", "-i", str(background)]
    if overlay:
        inputs += ["-loop", "1", "-framerate", str(FPS), "-t", f"{seconds:.2f}", "-i", str(overlay)]
        graph = f"{video}[bg];[1:v]format=rgba[ov];[bg][ov]overlay=0:0,format=yuv420p[v];[2:a]apad[a]"
        audio = 2
    else:
        graph = f"{video},format=yuv420p[v];[1:a]apad[a]"
        audio = 1
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *inputs, "-i", str(wav),
                    "-filter_complex", graph.replace("[2:a]", f"[{audio}:a]"), "-map", "[v]", "-map", "[a]",
                    "-t", f"{seconds:.2f}", "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
                    "-profile:v", "high", "-level", "5.1", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
                    "-ar", "48000", "-ac", "2", str(out)], check=True)
    return seconds


def load_photo(url):
    photo = Image.open(io.BytesIO(fetch(url, limit=12_000_000))).convert("RGB")
    return photo if photo.width >= 480 else None


def reviewed_story(edition, script_path, now):
    """A non-English edition's story, narrated from its approved English script."""
    record = read_english_script(script_path)
    if record.get("review_status") != "approved" or record.get("edition") != edition:
        raise ValueError("The English script is not approved for this edition")
    story = _download_story(record["article_url"], record["article_id"], edition, int(now.timestamp() * 1000), fetch)
    if story is None:
        raise ValueError("The reviewed story is no longer available on Global Newsflix")
    paragraphs = record["paragraphs"]
    if isinstance(paragraphs, str):
        paragraphs = json.loads(paragraphs)
    return dataclasses.replace(story, title=record["title"], synopsis=record["synopsis"], paragraphs=paragraphs)


_TRANSLATOR = None
HELD = []   # [{"id", "title", "url", "reasons"}] of this run: logged, and kept in result.json


def held(story, reasons):
    row = {"id": story.id, "title": story.title, "url": story.canonical, "reasons": list(dict.fromkeys(reasons))}
    if all(row["id"] != other["id"] for other in HELD):
        HELD.append(row)
        print("V3_HOLD " + json.dumps(row, ensure_ascii=False))


def english_story(story):
    """Sello (12 Dec 2026): every edition is narrated in English.

    The small local model (M2M100) no longer reaches a channel. It swapped who did what, countries and crimes in sentences that read
    well ("The ECB holds birds and water courses for the rectum" was the harmless kind), so no text check can be trusted to catch them. A non-English story is
    therefore told only from an approved English script (--script), or from a translator whose work a second, separate reading
    has checked against the original (translate.llm_translation, when its keys are set). Otherwise it is held."""
    global _TRANSLATOR
    if story.language.lower().split("-")[0] == "en":
        return story
    from scripts.edition_video import translate

    if _TRANSLATOR is None:
        _TRANSLATOR = translate.llm_translation()
    if getattr(_TRANSLATOR, "second_reading", None) is None:
        held(story, ["only an unchecked machine translation is available; needs an approved English script"])
        return None
    try:
        draft = translate.translated_draft(story, _TRANSLATOR)
    except ValueError as error:
        held(story, [f"translation failed: {error}"])
        return None
    bad = set(draft["machine_translation"]["numeric_check_segments"])
    if 0 in bad or 1 in bad:
        held(story, ["figures in the translated headline or summary differ from the original"])
        return None
    kept = [index for index in range(len(draft["paragraphs"])) if index + 2 not in bad]
    paragraphs = [draft["paragraphs"][index] for index in kept]
    original = [story.title, story.synopsis, *(story.paragraphs[index] for index in kept)]
    english = [draft["title"], draft["synopsis"], *paragraphs]
    faults = [fault for one, other in zip(original, english) for fault in quality.translation_faults(one, other, story.language)]
    try:
        faults += _TRANSLATOR.second_reading(story.language, original, english) if not faults else []
    except ValueError as error:
        faults.append(f"the second reading failed: {error}")
    if faults:
        held(story, faults)
        return None
    return dataclasses.replace(story, title=draft["title"], synopsis=draft["synopsis"], paragraphs=paragraphs)


def source_reader():
    """Reuse one snapshot within this edition. Retry slow reads and dropped connections (Singapore lost
    both items of 30 Dec 2026 to one reset connection), never bypass access errors."""
    @lru_cache(maxsize=96)
    def read(url):
        for attempt in range(2):
            try:
                return fetch(url)
            except (TimeoutError, ConnectionError, URLError) as exc:
                if isinstance(exc, HTTPError):
                    if exc.code not in (408, 502, 503, 504):
                        raise
                elif isinstance(exc, URLError) and not isinstance(exc.reason, (TimeoutError, ConnectionError)):
                    raise
                if attempt:
                    if not ARTICLE.fullmatch(urlsplit(url).path):
                        raise
                    print("::warning::One article is unavailable after two reads. Checking other stories.")
                    # An empty page cannot pass the existing article metadata and image checks.
                    return b""
                time.sleep(2)
    return read


ENGLISH = ("WW", "GB", "US", "IE", "AU", "CA", "NZ", "ZA", "SG", "IS")   # editions written in English, or partly


WORLD_EXTRA_MS = 2 * 24 * 3600 * 1000   # world news may be up to four days old; an overtaken story is held by quality.overdue


def elsewhere(edition, download, now, inspected, world=None, stale_ms=0):
    """English stories the other editions carry, for an edition short of its own. world=None: about this edition's country, from any
    of them. world="global": the Global edition's stories. world="others": the last resort, stories of the other editions that are not
    about their own country (the Dutch channel once told of British sea swims, 25 Dec 2026). The address holds the headline, so
    only likely pages are opened. World news starts at a different place for each channel, so that they do not all lead with one story."""
    now_ms = int(now.timestamp() * 1000)
    if not world and edition not in LOCAL:   # the Global edition has no country of its own
        return
    for other in ENGLISH:
        if other == edition or (world == "global" and other != "WW") or (world == "others" and other == "WW"):
            continue
        try:
            rows = list(edition_feed(other, download, now, language="en", stale_ms=stale_ms))
        except (OSError, ValueError) as error:
            print(f"::warning::The {other} list is unavailable: {error}")
            continue
        if world and rows:
            turn = sorted(EDITION_NAMES).index(edition) % len(rows)
            rows = rows[turn:] + rows[:turn]
        opened = 0
        for article_id, url in rows:
            if article_id in inspected or opened >= DEPTH:
                continue
            slug = urlsplit(url).path.rstrip("/").rpartition("/")[2].replace("-", " ")
            if not world and not re.search(rf"\b(?:{LOCAL[edition]})\b", slug, re.I):
                continue
            opened += 1
            story = _download_story(url, article_id, other, now_ms, download, stale_ms)
            if not story or base_language(story.language) != "en" or not substantial(story):
                continue
            if about(edition, story) if not world else world == "global" or not about(other, story):
                yield story


def pick_stories(edition, now, count, scripts, used=None):
    """Fresh illustrated stories first; anything this channel already narrated (by link or title) is skipped.
    An edition with too few of its own is topped up in rounds: English stories about its country from the other editions,
    its own from the past week (Sello, 15 Dec 2026: those channels had nothing public), then world news."""
    from scripts.v3.history import normal_title

    used = used or {"urls": [], "titles": []}
    seen_urls = {u.rstrip("/") for u in used["urls"]}
    seen_titles = set(used["titles"])
    picked, inspected, passed_over = [], set(), {"already on the channel": 0, "no usable photo": 0, "held by the editorial check": 0, "told already in other words": 0}
    download = source_reader()
    unusable = {}   # reason -> article ids the site offers but a round-up cannot use

    def candidates(stale_ms):
        if scripts:
            if not stale_ms:
                for path in scripts:
                    yield reviewed_story(edition, path, now)
            return
        yield from iter_stories(edition, download=download, now=now, language="en", exclude=inspected,
                                stale_ms=stale_ms, depth=DEPTH, why=unusable if stale_ms else None)

    # Its own fresh stories, those the other editions tell about its country, both again over the past week, then world news.
    rounds = [("own", lambda: candidates(0))]
    if not scripts:
        rounds += [("country", lambda: elsewhere(edition, download, now, inspected)), ("week", lambda: candidates(STALE_FALLBACK_MS)),
                   ("country-week", lambda: elsewhere(edition, download, now, inspected, stale_ms=STALE_FALLBACK_MS)),
                   ("world", lambda: elsewhere(edition, download, now, inspected, "global")),
                   ("world-days", lambda: elsewhere(edition, download, now, inspected, "global", WORLD_EXTRA_MS)),
                   ("others", lambda: elsewhere(edition, download, now, inspected, "others"))]
    for name, found in rounds:
        before = len(picked)
        for story in found():
            if story is None or story.id in inspected:
                continue
            inspected.add(story.id)
            if posted((story.canonical or "").rstrip("/"), seen_urls) or normal_title(story.title) in seen_titles:
                passed_over["already on the channel"] += 1
                continue
            if any(quality.same_story(story.title, other) for other in [*seen_titles, *(s.title for s, _ in picked)]):
                passed_over["told already in other words"] += 1
                continue
            lines = [getattr(story, "synopsis", "") or "", *(getattr(story, "paragraphs", None) or [])]
            if faults := quality.story_faults(story.title, lines, day=now.date() if now else None):
                held(story, faults)
                passed_over["held by the editorial check"] += 1
                continue
            try:
                photo = load_photo(story.image)
            except Exception:
                photo = None
            if photo is not None:
                picked.append((story, photo))
                seen_urls.add((story.canonical or "").rstrip("/"))
                seen_titles.add(normal_title(story.title))
            else:
                passed_over["no usable photo"] += 1
            if len(picked) >= (count if name == "own" else min(count, ENOUGH)):
                break
        print(f"V3_ROUND {edition} {name}: {len(picked) - before} story(ies)")
        if len(picked) >= min(count, ENOUGH):
            break
    print(f"V3_PICKED {edition}: {len(picked)} new; passed over " + ", ".join(f"{n} {why}" for why, n in passed_over.items()))
    if len(picked) < MIN_STORIES and unusable:
        print(f"V3_UNUSABLE {edition}: " + ", ".join(f"{len(ids)} {why}" for why, ids in sorted(unusable.items())))
    return picked



def spoken(story, count):
    """The headline plus up to `count` sentences of the story."""
    body = []
    for line in [*sentences(story.synopsis), *[s for p in story.paragraphs for s in sentences(p)]]:
        if 3 <= len(line.split()) <= 45 and line not in body and line != story.title:
            body.append(line)
        if len(body) >= count:
            break
    return " ".join([spoken_headline(story.title), *body])


def spoken_headline(title):
    return title if title.endswith(("?", "!")) else title.rstrip(".") + "."


# A sentence that tells the viewer what it means or what comes next: the pay-off a Short ends on.
PAYOFF = re.compile(r"\b(?:will|would|could|expected|due|until|next|from (?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|January|February|March|"
                    r"April|May|June|July|August|September|October|November|December)|means|because|so that|in order to|deadline|plans? to|set to)\b", re.I)
UNCLEAR_START = re.compile(r"^(?:He|She|They|It|This|That|These|Those|But|And|However|Meanwhile|The (?:latter|former))\b")


SPEAKER = re.compile(r"^([A-Z][\w’'-]+) (?:has |had |also )?(?:said|says|told|tells|added|adds|hoped|called|warned|believes?|thinks?|explained|noted)\b")


SAID = re.compile(r"\b(?:said|says|told|tells|added|adds|wrote|asked|according to)\b")


def short_script(story, limit=None):
    """One story of a Short: the headline as the hook, the facts, then the pay-off. Only the article's own sentences are used,
    in the article's order; a sentence that leans on one that was left out ("He said...") is never the pay-off."""
    room = (limit or TOLD) - 3   # breaths between sentences, and names the narrator takes slowly
    hook = spoken_headline(story.title)
    lines, follows, today = [], True, datetime.now(TIMEZONE).date()
    for line in [*sentences(story.synopsis), *[s for p in story.paragraphs for s in sentences(p)]]:
        known = quality.subject(" ".join([hook, *lines]))
        own = quality.subject(line)
        stranger = SPEAKER.match(line)   # "Bailey said ..." when nobody has been told who Bailey is
        nameless = line[:1] in "\"“'‘" and not SAID.search(line)   # a quotation, and no word of whose it is
        clear = not nameless and not quality.overdue(line, today) and (follows or not UNCLEAR_START.match(line)) and not (stranger and not quality.subject(stranger[1]) & known)
        follows = clear and 4 <= len(line.split()) <= 34 and line not in lines and len(own - known) >= max(3, 0.45 * len(own))   # nothing twice
        if follows:
            lines.append(line)
    if not lines:
        return hook
    def tell(payoff):
        told = []
        for line in lines:
            if line == payoff:
                continue
            if narration_seconds(" ".join([hook, *told, line, payoff or ""])) > room:
                break   # facts stay in the article's order, with no gap
            told.append(line)
        return told

    for payoff in reversed(lines[1:]):
        if not PAYOFF.search(payoff) or UNCLEAR_START.match(payoff) or narration_seconds(f"{hook} {lines[0]} {payoff}") > room:
            continue
        told, speaker = tell(payoff), SPEAKER.match(payoff)
        if not speaker or quality.subject(speaker[1]) & quality.subject(" ".join([hook, *told])):   # introduced in what is really told
            return " ".join([hook, *told, payoff])
    return " ".join([hook, *tell(None)])


def narration_seconds(text):
    """A little slower than the narrator really speaks. A figure ("$10bn", "17-24") is one word written and several spoken."""
    words = text.split()
    return (len(words) + 0.8 * sum(any(c.isdigit() for c in word) for word in words)) / 2.5


def closing(edition):
    return f"Read every story at global newsflix dot com, and subscribe to Global Newsflix {EDITION_NAMES[edition]}."


def entry(story, text):
    credit = clean_credit(story.credit)
    credit = credit if credit.lower().startswith("photo") else f"Photo: {credit}"
    return {"id": story.id, "title": story.title, "url": story.canonical, "credit": credit, "script": text}


def fits_description(edition, kind, used):
    """The description carries the whole script (Sello, 24 Dec 2026), so what is said must also fit YouTube's 5,000 bytes."""
    longest_day = datetime(2026, 9, 30, tzinfo=TIMEZONE)
    return size(metadata(edition, longest_day, kind, used)["description"]) <= MAX_BYTES


def sentence_count(kind, stories, edition="ZA"):
    """The most detail per story that still leaves room for every story, in the time and in the description."""
    for count in range(MORE_SENTENCES[kind], SENTENCES[kind], -1):
        texts = [(story, spoken(story, count)) for story, _ in stories]
        if (12 + sum(narration_seconds(text) + 0.5 for _, text in texts) <= LIMIT[kind]
                and fits_description(edition, kind, [entry(*item) for item in texts])):
            return count
    return SENTENCES[kind]


def render(kind, edition, stories, folder, model):
    import soundfile

    width, height = SIZE[kind]
    bug = folder / f"{kind}-bug.png"
    bug_overlay(kind).save(bug)
    ident = folder / f"{kind}-ident.png"
    ident_card(kind).save(ident)
    parts, used, captions, total = [], [], [], 0.0

    def add(label, text, background, index, still, overlay=None):
        nonlocal total
        audio, rate = model.create(text, voice=VOICE, speed=1.0, lang="en-us")
        wav = folder / f"{kind}-{label}.wav"
        soundfile.write(wav, audio, rate)
        out = folder / f"{kind}-{label}.mp4"
        total += encode(kind, background, wav, out, index, still, overlay)
        parts.append(out)

    def add_story(label, text, photo, overlay):
        """Several moving, full-frame shots cut from the story's own photo (Sello, 15 Dec 2026), not one still.
        Spoken sentence by sentence, so each caption's time is measured and not estimated."""
        nonlocal total
        pieces, rate, clock, begin = [], None, total, total
        for line in sentences(text):
            audio, rate = model.create(line, voice=VOICE, speed=1.0, lang="en-us")
            pieces += [audio, numpy.zeros(int(rate * GAP), dtype=audio.dtype)]
            captions.append((clock, clock + len(audio) / rate, line))
            clock += len(audio) / rate + GAP
        audio = numpy.concatenate(pieces)
        wav = folder / f"{kind}-{label}.wav"
        soundfile.write(wav, audio, rate)
        seconds = len(audio) / rate + 0.5 - GAP
        words = folder / f"{kind}-{label}.ass"
        words.write_text(on_screen.ass(kind, [(a - begin, b - begin, line) for a, b, line in captions if a >= begin]), encoding="utf-8")
        images = []
        for index, still in enumerate(plan_shots(photo, (width, height), shot_count(seconds), NAVY)):
            path = folder / f"{kind}-{label}-shot{index}.jpg"
            still.save(path, quality=93)
            images.append(path)
        out = folder / f"{kind}-{label}.mp4"
        total += encode_sequence(images, (width, height), wav, seconds, out, FPS, overlay, words=words)
        parts.append(out)

    stories = stories[:STORIES[kind]]
    count = sentence_count(kind, stories, edition) if kind == "video" else 0
    each = max(18.0, min(TOLD, (LIMIT["short"] - 2) / len(stories)))
    for number, (story, photo) in enumerate(stories, 1):
        text = spoken(story, count) if kind == "video" else short_script(story, each)
        item = entry(story, text)
        if total + narration_seconds(text) + (8 if kind == "video" else 0) > LIMIT[kind] or not fits_description(edition, kind, [*used, item]):
            continue   # a later, shorter story may still fit
        add_story(f"story{number}", text, photo, bug)
        used.append(item)
        if len(used) == 1:
            thumbnail(photo, kind, folder / f"{kind}-thumb.jpg")
        if len(used) >= STORIES[kind]:
            break
    if not used:
        raise ValueError(f"No illustrated story fits the {kind}")
    if kind == "video":   # a Short ends on its pay-off; the invitation is in the description
        captions.append((total, total + narration_seconds(closing(edition)), closing(edition)))
        add("outro", closing(edition), ident, 0, True)
    (folder / f"{kind}.vtt").write_text(vtt(captions), encoding="utf-8")   # the same captions as a file, for review
    listing = folder / f"{kind}.txt"
    listing.write_text("".join(f"file '{p.name}'\n" for p in parts))
    output = folder / f"{kind}.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i",
                    listing.name, "-c", "copy", "-movflags", "+faststart", output.name], check=True, cwd=folder)
    seconds = seconds_of(output)
    if not 15 <= seconds <= (300 if kind == "video" else 179):
        raise ValueError(f"The {kind} runs {seconds:.1f} s, outside its limit")
    return output, seconds, used


def vtt(captions):
    stamp = lambda t: f"{int(t // 3600):02}:{int(t // 60) % 60:02}:{t % 60:06.3f}"
    return "WEBVTT\n\n" + "\n".join(f"{stamp(start)} --> {stamp(end)}\n{line}\n" for start, end, line in captions)


def replacement_stories(edition, now, urls):
    """The exact stories an earlier upload carried (scripts.v3.replace), in its order, each with its photo.
    A story that is no longer on Global Newsflix is left out."""
    picked = []
    now_ms = int(now.timestamp() * 1000)
    for url in urls:
        found = ARTICLE.fullmatch(urlsplit(url).path)
        if not found:
            continue
        story = _download_story(url, found[1], edition, now_ms, fetch, STALE_FALLBACK_MS)
        story = english_story(story) if story else None
        if story is None:
            print(f"V3_REPLACE_MISSING {url}")
            continue
        try:
            photo = load_photo(story.image)
        except Exception:
            photo = None
        if photo is not None:
            picked.append((story, photo))
    return picked


def about(edition, story):
    """Whether the headline or summary is about the edition's own country (LOCAL)."""
    return bool(edition in LOCAL and re.search(rf"\b(?:{LOCAL[edition]})\b", f"{story.title} {getattr(story, 'synopsis', '')}"))


def allocate(edition, stories, kinds):
    """{kind: its stories}. Both uploads cover several stories, and none is told in both (122 of 129 days repeated at least one,
    11-25 Dec 2026). Stories about the edition's own country come first and are dealt out in turn, so both can open on one.
    With too few for two round-ups, the Short gets them all and the video waits."""
    rest = sorted(stories, key=lambda item: not about(edition, item[0]))   # stable: the site's own order otherwise
    if len(rest) < MIN_STORIES:
        return {kind: [] for kind in kinds}
    if not {"short", "video"} <= set(kinds):
        return {kind: rest for kind in kinds}
    if len(rest) < 2 * MIN_STORIES:
        return {"short": rest, "video": []}
    short = rest[::2][:STORIES["short"]]
    return {"short": short, "video": [item for item in rest if all(item is not other for other in short)]}


def metadata(edition, now, kind, used):
    name = EDITION_NAMES[edition]
    day = f"{now:%d %B %Y}".lstrip("0")
    slot = "morning" if now.hour < 12 else "evening"
    lead = used[0]["title"]
    suffix = " | Global Newsflix" + (f" {name}" if edition != "WW" else "")
    title = lead.rstrip(".")   # one finished headline: no "+ 6 more" and never cut off
    title = next((title + end for end in (suffix, " | Global Newsflix") if len(title + end) <= 100), title)
    lines = [f"Global Newsflix {name}, {day}.", "", "In this " + ("Short" if kind == "short" else "bulletin") + ": full script", ""]
    for index, item in enumerate(used, 1):   # each story's words open with its headline
        lines += [f"{index}. {item['script']}", f"   {item['url']}", ""]
    if kind == "video":
        lines += [closing(edition), ""]
    lines += [f"Read more {name} news on Global Newsflix:", edition_url(edition), "", "Image credits"]
    lines += [f"{index}. {item['credit']}" for index, item in enumerate(used, 1)]
    lines += ["", f"Subscribe to Global Newsflix {name} for new Shorts and bulletins every day."]
    tags = [f"{name} news", "Global Newsflix", f"Global Newsflix {name}", f"{name} news today",
            f"gnf-v3-{edition.lower()}-{now:%Y%m%d}-{slot}-{kind}"]
    return {"title": title, "description": public("\n".join(lines)), "tags": tags}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edition", choices=EDITION_NAMES)
    parser.add_argument("output", type=Path)
    parser.add_argument("--kinds", default="short", help="short, video or short,video")
    parser.add_argument("--used", type=Path, help="Channel history from scripts.v3.history")
    parser.add_argument("--script", type=Path, action="append", default=[],
                        help="Approved English script (non-English editions); repeatable")
    parser.add_argument("--replace", type=Path, help="Re-render the stories of one earlier upload (scripts.v3.replace)")
    args = parser.parse_args()
    from scripts.speech import Kokoro   # says years, money, acronyms and names as people do

    now = datetime.now(TIMEZONE)
    folder = args.output.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    kinds = [k.strip() for k in args.kinds.split(",") if k.strip()]
    model = Kokoro(*speech_assets(Path("voice-assets")))
    model.home = None if args.edition == "WW" else args.edition   # whose names are likely: an unlisted German name is read as German in DE
    used = json.loads(args.used.read_text()) if args.used and args.used.exists() else None
    if args.replace:
        swap = json.loads(args.replace.read_text())
        kind = swap["kind"]
        stories = [item for item in replacement_stories(args.edition, now, swap["urls"])
                   if not (faults := quality.story_faults(item[0].title, [item[0].synopsis, *item[0].paragraphs], day=now.date())) or held(item[0], faults)][:STORIES[kind]]
        result = {"edition": args.edition, "date": now.date().isoformat()}
        if not stories:
            result["skipped"] = "the earlier upload's stories are no longer available"
            print("V3_SKIPPED the earlier upload's stories are no longer available; it is kept")
        else:
            path, seconds, used_stories = render(kind, args.edition, stories, folder, model)
            meta = metadata(args.edition, now, kind, used_stories)
            meta["tags"][-1] = f"gnf-v3-{args.edition.lower()}-redo-{swap['id']}"   # never matches the old slot
            result[kind] = {"file": path.name, "seconds": round(seconds, 1), "thumbnail": f"{kind}-thumb.jpg",
                            "replaces": swap["id"], **meta}
            print("V3_RENDERED " + json.dumps({kind: round(seconds, 1)}))
        (folder / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        return
    stories = pick_stories(args.edition, now, sum(STORIES[k] for k in kinds), args.script, used)
    result = {"edition": args.edition, "date": now.date().isoformat()}
    if HELD:
        result["held"] = HELD
    if len(stories) < MIN_STORIES:   # nothing is used up, so tomorrow can carry it
        result["skipped"] = f"{len(stories)} illustrated story(ies), too few" + (f"; {len(HELD)} held by the editorial check" if HELD else "")
        (folder / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"V3_SKIPPED {result['skipped']}")
        return
    for kind, own in allocate(args.edition, stories, kinds).items():
        if not own:
            print(f"V3_SKIPPED {kind}: " + "too few stories for a second round-up, and none is told twice")
            continue
        path, seconds, used_stories = render(kind, args.edition, own, folder, model)
        print(f"V3_STORIES {kind}: {len(used_stories)} stories in {seconds:.0f} s")
        result[kind] = {"file": path.name, "seconds": round(seconds, 1), "thumbnail": f"{kind}-thumb.jpg",
                        **metadata(args.edition, now, kind, used_stories)}
    (folder / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print("V3_RENDERED " + json.dumps({k: v["seconds"] for k, v in result.items() if isinstance(v, dict)}))


if __name__ == "__main__":
    main()
