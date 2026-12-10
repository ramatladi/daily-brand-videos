"""Original journal adaptations and an article-backed fallback for other issues."""

import re
from textwrap import shorten
from urllib.parse import urlsplit


VALID_SENTENCE = re.compile(r'(?<=[.!?])\s+(?=[A-Z“"0-9])')
HIGH_STAKES = re.compile(r"\b(?:laws?|legal|permits?|visas?|immigration|tax(?:es|ation)?|diagnos\w*|therapy|treatment|police|scam|fraud|\d+\s*(?:%|percent|per cent))\b", re.I)
SOURCE_TOPICS = {"mutualchapter": ("MutualChapter", "Dating advice"), "glaciermodels": ("Glacier Models", "Modeling advice")}


def beat(title, narration, evidence):
    return {"heading": title, "narration": narration, "action": "show_original_journal_picture", "evidence": evidence}


def cut(title, summary, tags, beats, article, reading=()):
    description = f"{summary}\n\nRead the original journal\n{article}"
    if reading:
        description += "\n\nSources mentioned\n" + "\n".join(reading)
    return {"title": shorten(title, width=100, placeholder="…"), "description": description, "tags": list(tags), "beats": beats}


def love_you(source):
    article = source["url"]
    research = "https://doi.org/10.1177/02654075221075264"
    reading = ("Watkins et al. (2022), Journal of Social and Personal Relationships. " + research,)
    tags = ("when to say I love you", "relationship communication", "dating advice", "MutualChapter")
    video = [
        beat("Look at how you are together", "When should you say I love you for the first time? A better clue than the calendar is how you and the other person show up on ordinary days. Start by thinking about the last time your plans fell through or you disagreed. Did you both listen and find a way forward? That tells you something a great date on its own cannot.", article),
        beat("Use the study as context", "A study published in the Journal of Social and Personal Relationships looked at first declarations of love across seven countries. Men in the heterosexual relationships surveyed more often reported saying it first, with no clear difference in France. The result describes that sample. Your decision can come from knowing this person and feeling ready to be honest with them.", research),
        beat("Find a moment with room to respond", "Choose a quiet time when neither person has to rush off. Say what you feel without asking for an immediate declaration in return. You can keep it to three words, or add a detail that's genuinely yours. You might say that the way this person showed up for you on a difficult day helped you see what the relationship means to you.", article),
        beat("Give the reply time", "If you hear the words before you feel ready to say them, acknowledge what the other person just shared. Try something like, ‘I’m glad you told me. I care about you, and I want to say it when I’m sure.’ A pause can give both of you time to think. You can be affectionate and honest without making a promise you can't keep.", article),
        beat("Try the quiet yes test", "Before you bring it up, imagine the other person saying, ‘I’m still figuring out how I feel.’ If you could hear that answer and still feel glad you were honest, you have room for a real conversation. The full MutualChapter journal is linked below, including the study and more ways to talk about affection.", article),
    ]
    short = [
        beat("Check your own reason", "Before you say I love you, picture one reply: ‘I care about you, but I’m not there yet.’ Would you still be glad you said it? That’s a better question than wondering how many weeks you’re supposed to wait.", article),
        beat("Leave room for an honest reply", "Pick a quiet moment. Tell them what you feel, then let them take their time. If you’re on the receiving end, try: ‘I’m glad you told me. I care about you, and I want to be honest about where I am.’", article),
        beat("Read the full article", "MutualChapter’s journal has the research on timing and more examples for this conversation.", article),
    ]
    return (
        cut("When to Say ‘I Love You’ and How to Say It | MutualChapter", "Wondering when to say I love you? Learn how to recognize your own readiness, choose a private moment, and respond honestly if one of you needs more time.", tags, video, article, reading),
        cut("Ready to Say ‘I Love You’? Ask This First", "One question to ask yourself before saying I love you for the first time, plus a warm reply for when you need time.", tags, short, article),
    )


def toronto_camera(source):
    article = source["url"]
    membership = "https://www.harthousecameraclub.ca/membership/"
    walks = "https://harthouse.ca/events/camera-club-photo-walks"
    tags = ("University of Toronto modeling", "modeling camera practice", "Hart House Camera Club", "Glacier Models")
    video = [
        beat("Practice before the casting", "If you’re studying at the University of Toronto and want to try modeling, start with one small photo session rather than a polished portfolio. You’re learning how to take direction and how the camera reads movement. Here’s a simple way to get that practice in before you think about applying.", article),
        beat("Find a low-pressure camera group", "The Hart House Camera Club accepts newcomers who have no prior photography experience or portfolio. Take a look at its photo walks and membership details. If someone on a walk is looking for a subject, ask whether you can sit for a few portraits. Take turns, and agree which pictures you’ll each receive and where either person can share them.", membership),
        beat("Change one thing per photo", "Start in daylight with a plain background. Ask for three frames with the same lighting: face the camera, turn just a little, and then shift your weight. Look at the results together. Notice what changed in your shoulders and expression. Repeat the exercise with the camera at a different distance. That gives you useful feedback you can bring to a new shoot.", article),
        beat("Borrow a rehearsal habit", "The journal also looks beyond photography. If theatre, dance or singing suits you, practice taking one instruction from someone else and immediately trying it. In front of a lens, being comfortable with small adjustments can be as useful as having a pose ready. Keep a short note of which directions felt natural and which ones you want to try again.", article),
        beat("Prepare a simple introduction", "Save a few clear, recent images, keep exam weeks free and explain when you actually have time. Glacier Models is independent of the University of Toronto. Its article explains what adults can submit and what to ask before a first session. An application doesn't guarantee representation or paid work.", article),
    ]
    short = [
        beat("A three-photo exercise", "Want to get more comfortable modeling at the University of Toronto? Start with three photographs in the same light. Face the camera. Turn slightly. Shift your weight, then see what changed.", article),
        beat("Find practice close by", "Hart House Camera Club welcomes beginners, and its photo walks are a place to meet people learning too. If someone takes your picture, agree beforehand what you’ll both get and where it can be shared.", walks),
        beat("Read the original journal", "Open the Glacier Models journal below for the full Toronto practice guide and tips on putting together your first natural photos.", article),
    ]
    return (
        cut("University of Toronto Modeling Practice for Beginners | Glacier Models", "A practical Toronto camera practice plan for adult students. Find beginner-friendly places to practice, try a three-frame exercise, and prepare for a first modeling application.", tags, video, article, (membership, walks)),
        cut("Modeling at U of T? Try This Three-Photo Exercise", "A camera practice exercise for University of Toronto students starting to model, with a first-party Hart House resource.", tags, short, article, (walks,)),
    )


CURATED = {
    ("mutualchapter", "when-to-say-i-love-you"): love_you,
    ("glaciermodels", "darkroom-nights-and-photo-walks-camera-practice-for-u-of-t-students"): toronto_camera,
}


def episode_cuts(brand, source, sections):
    slug = urlsplit(source["url"]).path.strip("/").rsplit("/", 1)[-1]
    adapter = CURATED.get((brand, slug))
    if adapter and source["published"] == "2026-12-10":
        return adapter(source)

    publisher, topic = SOURCE_TOPICS[brand]
    evidence = source["url"]
    clean_sections = []
    for heading, paragraphs in sections.items():
        if HIGH_STAKES.search(heading) or heading.lower().startswith(("meet people", "more dating tips")):
            continue
        lines = [line for paragraph in paragraphs for line in VALID_SENTENCE.split(paragraph)
                 if 8 <= len(line.split()) <= 32 and not HIGH_STAKES.search(line)]
        if lines:
            clean_sections.append((heading, lines))
    if len(clean_sections) < 3:
        raise ValueError("Journal article needs three substantive, verifiable sections for an episode")
    takeaways = clean_sections[:5]
    synopsis = source["synopsis"]
    if HIGH_STAKES.search(synopsis):
        synopsis = f"The {publisher} journal looks at practical questions, including {takeaways[0][0].rstrip('.?!').lower()}."
    video = [beat("What the journal covers", synopsis, evidence)]
    for heading, lines in takeaways:
        video.append(beat(heading, f'{heading.rstrip(".?!")}. ' + " ".join(lines[:3]), evidence))
    video.append(beat("Read the original", f"The full {publisher} journal is linked in the description. It gives you more examples and the context behind each point.", evidence))
    heading, lines = takeaways[0]
    short = [
        beat("One point to try", f"Here’s one idea from the {publisher} journal. {heading.rstrip('.?!')}.", evidence),
        beat(heading, " ".join(lines[:2]), evidence),
        beat("Read the full guide", f"For the rest of the guide, open the original article linked below.", evidence),
    ]
    tags = (publisher, topic, shorten(source["title"], width=70))
    return (
        cut(f"{source['title']} | {publisher}", synopsis, tags, video, evidence),
        cut(f"{shorten(source['title'], width=58)} | One Journal Tip", f"A focused takeaway from {publisher} on {heading.rstrip('.?!').lower()}.", tags, short, evidence),
    )
