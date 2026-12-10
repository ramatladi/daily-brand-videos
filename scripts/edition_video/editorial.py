"""Build source-grounded news cuts and YouTube metadata."""

import hashlib
import json
import re
import textwrap
from dataclasses import dataclass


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


@dataclass(frozen=True)
class Scene:
    section: str
    narration: str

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


def plan_story(synopsis, paragraphs):
    facts = facts_from([synopsis, *paragraphs])
    detailed = within_word_budget(facts, 285)
    detailed_words = sum(len(words(fact)) for fact in detailed)
    brief = short_facts(detailed, min(90, max(0, detailed_words - 25)))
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


def public_title(headline, format_):
    suffix = " | Explained" if format_ == "video" else " | Quick Brief"
    headline = public_copy(normalize(headline)).rstrip(" .!?")
    if len(headline) + len(suffix) <= 100:
        return headline + suffix
    if len(headline) <= 100 and format_ == "video":
        return headline
    return textwrap.shorten(headline, width=100 - len(suffix), placeholder="…") + suffix


def chapter_mark(seconds):
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes:02}:{seconds:02}"


def make_metadata(story, edition, headline, scenes, format_, chapters):
    main_facts = [scene.narration for scene in scenes]
    intro = main_facts[0]
    if format_ == "video":
        body = " ".join(main_facts[1:3])
        scope = f"Global Newsflix {edition} edition covers the key details and the wider context."
    else:
        body = main_facts[1]
        scope = f"A quick update from the Global Newsflix {edition} edition."
    description = [intro, body, scope, f"Full report\n{story.canonical}", f"Image credit\n{story.credit}"]
    if chapters:
        timeline = "\n".join(f"{chapter_mark(chapter['start_seconds'])} {chapter['title']}" for chapter in chapters)
        description.insert(3, timeline)
    if story.sources:
        credited_links = ["Reporting sources"]
        for source in story.sources:
            if len("\n\n".join(description + ["\n".join(credited_links + [source])]).encode("utf-8")) > 4950:
                break
            credited_links.append(source)
        if len(credited_links) > 1:
            description.append("\n".join(credited_links))
    result = {
        "title": public_title(headline, format_),
        "description": public_copy("\n\n".join(description)),
        "tags": topic_terms(headline, f"{intro} {body}"),
        "chapters": chapters,
    }
    if not result["title"] or len(result["title"]) > 100 or len(result["description"].encode("utf-8")) > 5000:
        raise ValueError("Edition metadata exceeds YouTube text limits")
    return result
