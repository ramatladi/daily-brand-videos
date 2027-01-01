"""Original journal adaptations and an article-backed fallback for other issues."""

import re
from textwrap import shorten
from urllib.parse import urlsplit

from scripts.v3.quality import shorter, subject, title_faults

from .demand import clauses
from .editorial import BRAND_NAMES, branded_title, editorial_cut


VALID_SENTENCE = re.compile(r'(?<=[.!?])\s+(?=[A-Z“"0-9])')
HIGH_STAKES = re.compile(r"\b(?:laws?|legal|permits?|visas?|immigration|tax(?:es|ation)?|diagnos\w*|therapy|treatment|police|scam|fraud|\d+\s*(?:%|percent|per cent))\b", re.I)
SOURCE_TOPICS = {"mutualchapter": "Dating advice", "glaciermodels": "Modeling advice", "nunagaming": "Browser game guide",
                 "frontier36": "Free browser tools", "contifield": "Files, dates and numbers"}
JOURNAL_HUBS = {"mutualchapter": "https://mutualchapter.com/dating-tips/", "glaciermodels": "https://glaciermodels.com/journal",
                "nunagaming": "https://nunagaming.com/articles/", "frontier36": "https://frontier36.com/guides",
                "contifield": "https://contifield.com/guides"}


class NotCovered(ValueError):
    """The article's own text does not answer this search."""


NOUNS = {"nunagaming": "guide", "frontier36": "guide", "contifield": "guide"}   # what each site calls its pieces


def beat(title, narration, evidence):
    return {"heading": title, "narration": narration, "action": "show_original_journal_picture", "evidence": evidence}


def journal_cut(brand, title, summary, tags, beats, article, *, cta, details, reading=()):
    publisher = BRAND_NAMES[brand]
    noun = NOUNS.get(brand)
    journal_link = (f"More {publisher} {noun}s" if noun else f"Browse the {publisher} Journal", JOURNAL_HUBS[brand])
    return editorial_cut(brand, title, summary, article,
                         f"Read the Full {publisher} {noun.title()}" if noun else f"Read the Full {publisher} Journal Article",
                         cta, beats, tags, details=details, links=(journal_link, *reading))


def love_you(source):
    article = source["url"]
    research = "https://doi.org/10.1177/02654075221075264"
    reading = (("Watkins et al. (2022), Journal of Social and Personal Relationships", research),)
    tags = ("when to say I love you", "relationship communication", "dating advice", "MutualChapter")
    video = [
        beat("Look at how you are together", "When should you say I love you for the first time? In this MutualChapter journal, we’ll start with what happens on ordinary days. Think about the last time your plans fell through or you disagreed. Did you both listen and find a way forward? That can tell you how ready you feel to talk about love.", article),
        beat("Use the study as context", "A study published in the Journal of Social and Personal Relationships looked at first declarations of love across seven countries. Men in the heterosexual relationships surveyed more often reported saying it first, with no clear difference in France. The result describes that sample. Your decision can come from knowing this person and feeling ready to be honest with them.", research),
        beat("Find a moment with room to respond", "Choose a quiet time when neither person has to rush off. Say what you feel without asking for an immediate declaration in return. You can keep it to three words, or add a detail that's genuinely yours. You might say that the way this person showed up for you on a difficult day helped you see what the relationship means to you.", article),
        beat("Give the reply time", "If you hear the words before you feel ready to say them, acknowledge what the other person just shared. Try something like, ‘I’m glad you told me. I care about you, and I want to say it when I’m sure.’ A pause can give both of you time to think. You can be affectionate and honest without making a promise you can't keep.", article),
        beat("Try the quiet yes test", "Before you bring it up, imagine the other person saying, ‘I’m still figuring out how I feel.’ If you could hear that answer and still feel glad you were honest, you have room for a real conversation.", article),
    ]
    short = [
        beat("Check your own reason", "Before you say I love you, try this question from MutualChapter. If the other person said they care about you but need more time, would you still be glad you said it?", article),
        beat("Leave room for an honest reply", "Pick a quiet moment. Tell them what you feel, then let them take their time. If you’re on the receiving end, try: ‘I’m glad you told me. I care about you, and I want to be honest about where I am.’", article),
    ]
    return (
        journal_cut("mutualchapter", "When to Say ‘I Love You’ and How to Say It",
                    "Wondering when to say ‘I love you’ for the first time? This MutualChapter dating journal explores how to tell when you feel ready, pick a private moment, and respond honestly if one person needs more time.",
                    tags, video, article,
                    cta="Read the full dating journal at MutualChapter dot com and try its reflection question before you start the conversation.",
                    details=("Think about how you handle everyday disagreement, then choose a moment with room for a reply. The journal includes an example of what to say when you care about someone and need more time.",
                             "The episode also discusses a study of first declarations of love across seven countries and how to put its findings in context."),
                    reading=reading),
        journal_cut("mutualchapter", "Ready to Say ‘I Love You’? Ask This First",
                    "Before saying ‘I love you’, use this MutualChapter reflection to decide whether you’re ready for an honest conversation.",
                    tags, short, article,
                    cta="Visit MutualChapter dot com for the full dating journal and more ways to start the conversation.",
                    details=("Imagine an affectionate reply from someone who needs more time. Can you leave them room to respond in their own words? The journal gives examples for both sides of that conversation.",)),
    )


def toronto_camera(source):
    article = source["url"]
    membership = "https://www.harthousecameraclub.ca/membership/"
    walks = "https://harthouse.ca/events/camera-club-photo-walks"
    tags = ("University of Toronto modeling", "modeling camera practice", "Hart House Camera Club", "Glacier Models")
    video = [
        beat("Practice before the casting", "Start with three photos and see how small adjustments change what the camera captures. In this Glacier Models journal, we’ll walk through a camera practice session for adults studying at the University of Toronto.", article),
        beat("Find a low-pressure camera group", "The Hart House Camera Club accepts newcomers who have no prior photography experience or portfolio. Take a look at its photo walks and membership details. If someone on a walk is looking for a subject, ask whether you can sit for a few portraits. Take turns, and agree which pictures you’ll each receive and where either person can share them.", membership),
        beat("Change one thing per photo", "Start in daylight with a plain background. Ask for three frames with the same lighting: face the camera, turn just a little, and then shift your weight. Look at the results together. Notice what changed in your shoulders and expression. Repeat the exercise with the camera at a different distance. That gives you useful feedback you can bring to a new shoot.", article),
        beat("Borrow a rehearsal habit", "The journal also looks beyond photography. If theatre, dance or singing suits you, practice taking one instruction from someone else and immediately trying it. In front of a lens, being comfortable with small adjustments can be as useful as having a pose ready. Keep a short note of which directions felt natural and which ones you want to try again.", article),
        beat("Prepare a simple introduction", "Save a few clear, recent images, keep exam weeks free and explain when you actually have time. Glacier Models is independent of the University of Toronto. The journal explains what adults can submit and what to ask before a first session. An application does not guarantee representation or paid work.", article),
    ]
    short = [
        beat("A three-photo exercise", "Want to get more comfortable in front of a camera? Try this three-photo exercise from Glacier Models. In the same light, face the camera, turn slightly, then shift your weight and see what changed.", article),
        beat("Find practice close by", "Hart House Camera Club welcomes beginners, and its photo walks are a place to meet people learning too. If someone takes your picture, agree beforehand what you’ll both get and where it can be shared.", walks),
    ]
    return (
        journal_cut("glaciermodels", "University of Toronto Modeling Practice for Beginners",
                    "Start modeling camera practice as an adult student at the University of Toronto. This Glacier Models journal shows how to find low-pressure practice, try a three-frame exercise, and prepare clear, recent photos for a first application.",
                    tags, video, article,
                    cta="Try the three-photo exercise, then read the full Toronto guide at Glacier Models dot com for practical questions to ask before your first session.",
                    details=("Use daylight and a plain background. Take one photo facing the camera, turn slightly for the next, and shift your weight for the third. Compare the pictures before changing your lighting or background.",
                             "The journal covers Hart House Camera Club resources and a rehearsal habit you can bring to a shoot. Glacier Models is independent of the University of Toronto."),
                    reading=(("Hart House Camera Club membership", membership), ("Hart House Camera Club photo walks", walks))),
        journal_cut("glaciermodels", "Modeling at U of T? Try This Three-Photo Exercise",
                    "Practice changing your angle and weight on camera with this simple Glacier Models exercise for University of Toronto students.",
                    tags, short, article,
                    cta="Find the full Toronto modeling practice guide at Glacier Models dot com and try the exercise with someone you trust.",
                    details=("Keep the light the same for all three pictures. Compare how a small turn and a weight shift change the picture. If you practice with someone else, agree how each person can share the photos.",),
                    reading=(("Hart House Camera Club photo walks", walks),)),
    )


HOW_TO = re.compile(r"\b(?:the goal|goal|step by step|first round|how to|steps|getting started|controls)\b", re.I)
CURATED = {
    ("mutualchapter", "when-to-say-i-love-you"): love_you,
    ("glaciermodels", "darkroom-nights-and-photo-walks-camera-practice-for-u-of-t-students"): toronto_camera,
}


def short_title(names, headings, publisher, taken):
    """The first finished title that is not the video's: the subject, the subject with its takeaway, or the takeaway."""
    choices = [name for name in names if name] + [f"{name}: {heading}" for name in names if name and ":" not in name for heading in headings] + list(headings)
    for choice in choices:
        choice = choice[:1].upper() + choice[1:].rstrip(".")
        try:
            title = branded_title(choice, publisher)
        except ValueError:
            continue
        if title.lower() != taken.lower() and title.startswith(choice) and not title_faults(title):
            return title
    raise ValueError("No finished title for the Short")


def episode_cuts(brand, source, sections, focus="", whole=False):
    """whole: a how-to's sections are told in full. Three long sentences each once left out the step with the answer."""
    slug = urlsplit(source["url"]).path.strip("/").rsplit("/", 1)[-1]
    adapter = CURATED.get((brand, slug))
    if adapter and source["published"] == "2026-12-10":
        return adapter(source)

    publisher, topic = BRAND_NAMES[brand], SOURCE_TOPICS[brand]
    evidence = source["url"]
    clean_sections = []
    for heading, paragraphs in sections.items():
        if HIGH_STAKES.search(heading) or heading.lower().startswith(("meet people", "more dating tips")):
            continue
        lines = [line for paragraph in paragraphs for line in VALID_SENTENCE.split(paragraph)
                 if (3 if whole else 8) <= len(line.split()) <= 32 and line.rstrip("”’\"')")[-1:] in {".", "!", "?"} and not HIGH_STAKES.search(line)]
        if lines:
            clean_sections.append((heading, lines))
    if len(clean_sections) < 3:
        raise ValueError("Journal article needs three substantive, verifiable sections for an episode")
    takeaways = clean_sections[:5]
    noun = NOUNS.get(brand, "journal")
    synopsis = source["synopsis"]
    if HIGH_STAKES.search(synopsis):
        synopsis = f"The {publisher} {noun} looks at practical questions, including {takeaways[0][0].rstrip('.?!').lower()}."
    video = [beat(f"What the {noun} covers", synopsis, evidence)]   # the subject first: no greeting
    for heading, lines in takeaways:
        video.append(beat(heading, f'{heading.rstrip(".?!")}. ' + " ".join(lines if whole else lines[:3]), evidence))
    # The Short tells the section its title names. "Independence Day Timor Leste" once told a 1949 petition in Road Town.
    wanted = subject(focus or source["title"])
    covered = [len(wanted & subject(f"{heading} {' '.join(lines)}")) for heading, lines in clean_sections]
    if focus and max(covered) < max(1, len(wanted) / 2):
        raise NotCovered(f"No section of the article covers {focus!r}")
    heading, lines = clean_sections[covered.index(max(covered))]
    if re.match(r"how to\b", focus, re.I):   # a how-to starts with doing it, not with whichever section repeats the words most
        heading, lines = next(((name, told) for name, told in clean_sections if HOW_TO.search(name)), (heading, lines))
    hook = heading.rstrip(".") + ("" if heading.endswith(("?", "!")) else ".")
    if focus and not wanted & subject(heading):
        topic = max(clauses(source["title"]), key=lambda part: len(subject(part) & wanted)).rstrip("?.!")   # the article's own spelling
        topic = topic[:1].upper() + topic[1:]
        hook = f"{topic}." if len(heading.split()) <= 3 else f"{topic}? {hook}"
    told = lines[:2]
    for line in lines[2:]:   # 15 seconds at least, and well under 35
        if (not whole and len(" ".join([hook, *told]).split()) >= 38) or len(" ".join([hook, *told, line]).split()) > (90 if whole else 74):
            break
        told.append(line)
    short = [beat("The point", hook, evidence), beat(heading, " ".join(told), evidence)]
    whole = branded_title(source["title"], publisher)
    parts = [part for part in clauses(source["title"]) if len(subject(part)) >= 2 or len(part.split()) >= 4]
    title = short_title([shorter(source["title"], 60), *sorted(parts, key=lambda part: -len(subject(part) & wanted))], [heading], publisher, whole)
    tags = (publisher, topic, shorten(source["title"], width=70))
    sections = f"In the {noun}\n" + "\n".join(f"• {title}" for title, _ in takeaways)
    cta = f"Read the full article at {publisher} dot com and pick one idea you can put into practice."
    return (
        journal_cut(brand, source["title"], synopsis, tags, video, evidence, cta=cta, details=(sections,)),
        {**journal_cut(brand, title.removesuffix(f" | {publisher}"),
                    f"{hook} From the {publisher} {noun}.",
                    tags, short, evidence, cta=f"The full {noun if noun != 'journal' else 'article'} is at {publisher} dot com.",
                      details=(lines[0],)), "auto_title": True},
    )
