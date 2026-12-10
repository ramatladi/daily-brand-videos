"""Build source-grounded news cuts and YouTube metadata."""

import hashlib
import json
import re
import textwrap
from dataclasses import dataclass, replace
from urllib.parse import urlsplit

from .source import ARTICLE, edition_url, site_url


WORD = re.compile(r"[\w]+(?:['’\-][\w]+)*")
BOUNDARY = re.compile(r"""[.!?]["'”’)\]]*\s+(?=["'“‘(\[]?[A-Z0-9])""")
ABBREVIATION = re.compile(
    r"(?:\b(?:Mr|Mrs|Ms|Dr|St|Jr|Sr|Sen|Rep|Gov|Gen|Prof|etc|Inc|Ltd|No|vs)|\b(?:[A-Z]\.)+[A-Z])\.$",
    re.IGNORECASE,
)
BOILERPLATE = re.compile(r"^(?:read (?:more|also|the full)|click here|follow us|subscribe|photo credit)\b", re.I)
NEXT_STEP = re.compile(
    r"\b(?:is scheduled to|is expected to|is set to|will take effect|will begin|will open|"
    r"will meet|will vote|will return|deadline|scheduled for)\b",
    re.I,
)
REPORTED_VALUE = re.compile(
    r"\b\d[\d,.]*\s?(?:%|percent\b|million\b|billion\b|trillion\b|"
    r"days?\b|months?\b|years?\b|kilomet(?:er|re)s?\b|miles?\b)"
    r"|[€£$]\s?\d[\d,.]*(?:\s(?:million|billion|trillion))?",
    re.I,
)
DEPENDENT_START = re.compile(r"^(?:he|she|they|it|this|these|those|however|also|the latter)\b", re.I)
STOP_WORDS = frozenset((
    "a", "an", "and", "are", "as", "at", "be", "been", "but", "by", "for", "from", "has",
    "have", "how", "in", "is", "it", "its", "may", "new", "of", "on", "or", "out", "says",
    "said", "the", "their", "this", "to", "was", "were", "what", "when", "which", "who",
    "will", "with", "would", "year",
))
METADATA_VERSION = 2
READ_FULL_REPORT = "Read the full report"
# Keep a conservative writing budget. The renderer checks the full measured narration and MP4.
REPORT_WORD_BUDGET = {"video": 570, "short": 300}


@dataclass(frozen=True)
class Scene:
    section: str
    narration: str
    on_screen: str | None = None

    @property
    def reported_value(self):
        value = REPORTED_VALUE.search(self.narration)
        return value.group().rstrip(" .") if value else None


def source_fingerprint(story):
    report = {field: getattr(story, field) for field in ("title", "synopsis", "paragraphs", "sources", "image", "credit")}
    encoded = json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def normalize(text):
    return " ".join(text.split())


def words(text):
    return WORD.findall(text)


def sentences(paragraph):
    paragraph = normalize(paragraph)
    start = 0
    for match in BOUNDARY.finditer(paragraph):
        if ABBREVIATION.search(paragraph[start:match.start() + 1]):
            continue
        yield paragraph[start:match.end()].rstrip()
        start = match.end()
    if tail := paragraph[start:]:
        yield tail


def facts_from(paragraphs):
    """Select complete reporting sentences, removing repeated lead copy."""
    facts = []
    observed = []
    for paragraph in paragraphs:
        for sentence in sentences(paragraph):
            tokens = words(sentence)
            if not 6 <= len(tokens) <= 64 or BOILERPLATE.match(sentence):
                continue
            if not re.search(r"""[.!?]["'”’)\]]*$""", sentence):
                continue
            keywords = {token.casefold() for token in tokens} - STOP_WORDS
            if len(keywords) < 3:
                continue
            if any(len(keywords & previous) / len(keywords | previous) >= 0.88 for previous in observed):
                continue
            facts.append(sentence)
            observed.append(keywords)
    return facts


def within_word_budget(facts, budget):
    selected = []
    for fact in facts:
        count = len(words(fact))
        if budget < count:
            break
        selected.append(fact)
        budget -= count
    return selected


def short_facts(facts, budget):
    if not facts:
        return []
    lead = facts[0]
    lead_words = len(words(lead))
    if lead_words > budget:
        return []
    budget -= lead_words
    for detail in facts[1:]:
        if DEPENDENT_START.match(detail) or len(words(detail)) > budget:
            continue
        if lead_words + len(words(detail)) >= 25 and (REPORTED_VALUE.search(detail) or NEXT_STEP.search(detail)):
            return [lead, detail]
    return [lead, *within_word_budget(facts[1:], budget)]


def briefing_lines(edition, format_):
    region = "world news" if edition == "Global" else edition
    opening = f"Here's your {region} briefing from Global Newsflix."
    if format_ == "short":
        closing = "Visit Global Newsflix dot com for the full report and more stories from this edition."
    else:
        closing = "Read the full report and explore more news from this edition using the Global Newsflix links below."
    return opening, closing


def with_briefing(scenes, edition, format_, landing_url):
    """Bookend the source narration without changing its reporting scenes or fact counts."""
    opening, closing = briefing_lines(edition, format_)
    lead = scenes[0]
    return [replace(lead, narration=f"{opening} {lead.narration}", on_screen=lead.narration),
            *scenes[1:], Scene(READ_FULL_REPORT, closing, landing_url)]


def plan_story(synopsis, paragraphs, *, edition=None):
    facts = facts_from([synopsis, *paragraphs])
    bookend_words = {
        kind: sum(len(words(line)) for line in briefing_lines(edition, kind)) if edition else 0
        for kind in REPORT_WORD_BUDGET
    }
    detailed = within_word_budget(facts, REPORT_WORD_BUDGET["video"] - bookend_words["video"])
    detailed_words = sum(len(words(fact)) for fact in detailed)
    brief = short_facts(detailed, min(REPORT_WORD_BUDGET["short"] - bookend_words["short"], max(0, detailed_words - 25)))
    opening = 2 if len(detailed) >= 5 else 1
    context_start = opening + (2 if len(detailed) >= 6 else 1)
    context_section = (
        "Context and next steps"
        if any(NEXT_STEP.search(text) for text in detailed[context_start:]) else "Wider context"
    )
    scenes = []
    for index, sentence in enumerate(detailed):
        section = "What happened" if index < opening else "Key details"
        if index >= context_start:
            section = context_section
        scenes.append(Scene(section, sentence))
    plans = {
        "video": scenes,
        "short": [Scene("In brief" if index == 0 else "Key detail", fact) for index, fact in enumerate(brief)],
    }
    return plans


def verify_plan(plans):
    video = [scene.narration for scene in plans["video"]]
    short = [scene.narration for scene in plans["short"]]
    counts = {"video": sum(len(words(fact)) for fact in video), "short": sum(len(words(fact)) for fact in short)}
    if len(video) < 4 or counts["video"] < 75:
        raise ValueError("An edition video needs at least four distinct reporting sentences and 75 words")
    if len(short) < 2 or counts["short"] < 25:
        raise ValueError("A Short needs at least two distinct reporting sentences and 25 words")
    if short == video or counts["video"] < counts["short"] + 25:
        raise ValueError("The regular video must add at least 25 words of source-backed coverage beyond the Short")
    return counts


def topic_terms(title, lead):
    """Use recognizable terms shared by the original headline and the lead."""
    head = words(title)
    lead_terms = [token.casefold() for token in words(lead)]
    terms = []
    covered = set()
    for size in (3, 2, 1):
        for start in range(len(head) - size + 1):
            original = head[start:start + size]
            phrase = [token.casefold() for token in original]
            if phrase[0] in STOP_WORDS or phrase[-1] in STOP_WORDS:
                continue
            if set(phrase) & covered or (size == 1 and len(phrase[0]) < 3):
                continue
            if any(lead_terms[i:i + size] == phrase for i in range(len(lead_terms) - size + 1)):
                terms.append(" ".join(original))
                covered.update(phrase)
                if len(terms) == 2:
                    return terms
    return terms


def public_copy(text):
    return text.replace("<", "‹").replace(">", "›")


def public_title(headline, edition, format_):
    headline = public_copy(normalize(headline)).rstrip(" .!?")
    edition_news = "World News" if edition == "Global" else f"{edition} News"
    suffixes = (f" | {edition_news}", "") if format_ == "video" else (f" | {edition_news} Brief", " | News Brief")
    for suffix in suffixes:
        if len(headline) + len(suffix) <= 100:
            return headline + suffix
    suffix = suffixes[-1]
    width = 100 - len(suffix)
    shortened = textwrap.shorten(headline, width=width, placeholder="…")
    return (headline[:width - 1] + "…" if shortened == "…" else shortened) + suffix


def chapter_mark(seconds):
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes:02}:{seconds:02}"


def full_https_link(value):
    if (not isinstance(value, str) or not value.startswith("https://")
            or value.lower().endswith(("...", "%e2%80%a6"))
            or any(character in "<>…" or character.isspace() or not character.isprintable() for character in value)):
        return False
    try:
        target = urlsplit(value)
        return bool(target.hostname and target.username is None)
    except ValueError:
        return False


def verify_discovery_links(description, article, edition):
    """Require the canonical report and exact edition URLs as complete description lines."""
    urls = {line for line in description.splitlines() if line.startswith(("https://", "http://"))}
    canonical = ARTICLE.fullmatch(urlsplit(article).path) if full_https_link(article) and site_url(article) == article else None
    if (not canonical or urlsplit(article).query or article not in urls or edition_url(edition) not in urls
            or not all(full_https_link(link) for link in urls)):
        raise ValueError("Edition metadata requires complete HTTPS links to its original report and edition")


def make_metadata(story, edition, headline, scenes, format_, chapters):
    main_facts = [scene.narration for scene in scenes]
    intro = main_facts[0]
    brief = format_ == "short"
    details = main_facts[1:3 if brief else 5]
    body = "\n".join(f"• {fact}" for fact in details)
    edition_news = "world news" if edition == "Global" else f"{edition} news"
    landing = edition_url(story.country)
    description = [intro, f"{READ_FULL_REPORT} on Global Newsflix\n{story.canonical}",
                   f"{'In this Short' if brief else 'What this briefing covers'}\n{body}",
                   f"Follow more {edition_news} on Global Newsflix\n{landing}"]
    if chapters:
        timeline = "\n".join(f"{chapter_mark(chapter['start_seconds'])} {chapter['title']}" for chapter in chapters)
        description.append(timeline)
    description.append(f"Image credit\n{story.credit}")
    credited_links = ["Reporting sources"]
    for source in dict.fromkeys(story.sources):
        if full_https_link(source) and source not in {story.canonical, landing}:
            candidate = "\n\n".join([*description, "\n".join([*credited_links, source])])
            if len(public_copy(candidate).encode("utf-8")) > 5000:
                continue
            credited_links.append(source)
    if len(credited_links) > 1:
        description.append("\n".join(credited_links))
    title = public_title(headline, edition, format_)
    result = {
        "title": title,
        "description": public_copy("\n\n".join(description)),
        "tags": [*topic_terms(title, f"{intro} {body}"), "Global Newsflix", edition_news],
        "chapters": chapters,
    }
    if not result["title"] or len(result["title"]) > 100 or len(result["description"].encode("utf-8")) > 5000:
        raise ValueError("Edition metadata exceeds YouTube text limits")
    verify_discovery_links(result["description"], story.canonical, story.country)
    return result
