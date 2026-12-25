"""The editorial gate every title and script passes before it is rendered, and again before it is uploaded.

A story that is uncertain is held and the reason is logged; it is never repaired by guessing. The gate finds faults that can
be proved from the text itself or from the article behind it. It cannot prove that a story is true, or that a fluent
translation is right: that is why translations by the small local model are held outright (scripts.v3.news.english_story).

    python -m scripts.v3.quality "A title to check" ["another" ...]
"""

import re
import sys
import unicodedata
from datetime import date

SUFFIXES = re.compile(r"\s*(?:#shorts\b|\|\s*(?:Global Newsflix.*|Contifield|Frontier36|Nuna Gaming|TenthCommerce|MutualChapter|Glacier Models))\s*",
                      re.I)
COUNT = re.compile(r"\s*\+\s*\d*(?:\s*more)?\s*(?:\.{2,}|…)?\s*$")
GENERIC = re.compile(r"\s[–—-]\s(?:one\s)?(?:journal|quick)\s+tips?$|:\s*one tip$", re.I)
GREETING = re.compile(r"^(?:this is global newsflix|welcome (?:back )?to|hello|hi everyone|in this [\w ]{2,40}(?:journal|guide|article), here[’']s|"
                      r"here[’']s one idea from the)", re.I)
# Words no finished title ends in, and words that end one only in a question or a "... to pair it with" phrase.
NEVER_LAST = set("a an the and or but nor than because whose their your our its my every if while when whether although".split())
RARELY_LAST = set("of for from into with to in on at by as is are was were be after before between during about over under".split())
OPEN_CLAUSE = re.compile(r"\b(?:when|while|because|until) (?:the|a|an|his|her|its|their|your|this|these) [\w’'-]+$", re.I)
# The replacement character, SentencePiece's "unknown" sign, control and invisible characters, private-use code points.
BROKEN = re.compile("[\ufffd\u2047\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff\ue000-\uf8ff\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
MOJIBAKE = re.compile(r"Ã[\x80-\xbf©¨¼¶¤±³ª«®¯°²´µ¸¹º»½¾¿]|â€|Â[ £©®°·»«]|ï¿½|&(?:amp|quot|lt|gt|nbsp|#\d+);")
NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
         "twelve": 12, "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10}
BAD_TIME = re.compile(r"\b(?:1[3-9]|2[0-4])(?::\d\d)?\s*(?:[ap]\.?m\b)|\b(?:[ap]\.m\.\s*){2}", re.I)
MONTHS = "January February March April May June July August September October November December".split()
BAD_DATE = re.compile(rf"\b(?:3[2-9]|[4-9]\d)(?:st|nd|rd|th)? (?:{'|'.join(MONTHS)})\b|\b(?:{'|'.join(MONTHS)}) (?:3[2-9]|[4-9]\d)\b(?!,? ?\d)|"
                      r"\b3[01] February\b|\bFebruary 3[01]\b|\b31 (?:April|June|September|November)\b|\b(?:April|June|September|November) 31\b")
STOP = set("""a an and are as at be been by for from had has have he her his how in into is it its new no not of on or over she that the their them they
this to up was were what when where which who why will with after before says said say than more most one two three first second""".split())


def bare(title):
    """The headline itself: no channel name, hashtag or "+ 2 more"."""
    return COUNT.sub("", SUFFIXES.sub(" ", title).strip()).strip()


def text_faults(text):
    """Broken characters anywhere in a title, script or description."""
    faults = []
    if found := BROKEN.search(text):
        faults.append(f"broken character U+{ord(found[0]):04X} ({unicodedata.name(found[0], 'unnamed')})")
    if found := MOJIBAKE.search(text):
        faults.append(f"wrongly decoded text {found[0]!r}")
    foreign = [c for c in text if c.isalpha() and not unicodedata.name(c, "").startswith(("LATIN", "MODIFIER", "FEMININE", "MASCULINE", "GREEK", "MICRO"))]
    if foreign:
        faults.append(f"untranslated letters {''.join(foreign[:12])!r}")
    if found := BAD_TIME.search(text):
        faults.append(f"impossible time {found[0].strip()!r}")
    if found := BAD_DATE.search(text):
        faults.append(f"impossible date {found[0]!r}")
    return faults


def title_faults(title, source_title=""):
    """Why this title is unfinished or unusable. `source_title` is the full headline it was made from."""
    faults = text_faults(title)
    if not 0 < len(title) <= 100:
        faults.append(f"{len(title)} characters, YouTube allows 100")
    if re.search(r"\.{2,}|…", title):
        faults.append("cut off with dots")
    if GENERIC.search(SUFFIXES.sub(" ", title).strip()):
        faults.append("generic ending instead of the subject")
    stem = GENERIC.sub("", bare(title)).strip()
    words = re.findall(r"[\w’'-]+", stem)
    if len(words) < 2:
        return [*faults, "no complete headline"]
    last, question = words[-1].lower(), re.match(r"(?:how|what|where|who|why|which)\b", stem, re.I) or stem.endswith("?")
    if last in NEVER_LAST or (last in RARELY_LAST and not question and not re.search(r"\bto \w+ (?:it |them )?\w+$", stem, re.I)):
        faults.append(f"unfinished: ends in {words[-1]!r}")
    elif not question and (found := OPEN_CLAUSE.search(stem)):
        faults.append(f"unfinished clause {found[0]!r}")
    if re.search(r"[,;:–—(/&-]$", stem):
        faults.append("unfinished: ends in punctuation")
    for left, right in ("()", "[]", "“”", "«»"):
        if stem.count(left) != stem.count(right):
            faults.append(f"unmatched {left if stem.count(left) > stem.count(right) else right}")
    if stem.count('"') % 2:
        faults.append('unmatched "')
    if (pair := re.fullmatch(r"(.+?) (?:vs\.?|versus|or) (.+)", stem, re.I)) and pair[1].lower() == pair[2].lower():
        faults.append("compares a thing with itself")   # "Dell Alienware 16 vs Dell Alienware 16", preview of 25 Dec 2026
    source = " ".join(source_title.split())
    if source and source != stem and source.lower().startswith(stem.lower()) and not re.match(r"\s*(?:[:;,.!?(|]|[–—-]\s)", source[len(stem):]):
        faults.append("cut from the middle of its headline")
    return faults


def shorter(title, limit, minimum=3):
    """`title`, or its longest complete part of at most `limit` characters: its beginning up to a clause end, or what follows a
    colon or question. None when there is no such part."""
    title = " ".join(title.split())
    if len(title) <= limit:
        return title
    parts = []
    for match in re.finditer(r"[:;,.!?](?=\s)|\s[–—-]\s", title):
        parts.append(title[: match.start() + (match[0] in "!?")].strip())
        if match[0].strip() in (":", "?", "!", ".", "–", "—", "-"):
            rest = title[match.end():].strip()
            parts.append(rest[:1].upper() + rest[1:])
    parts = [part for part in parts if len(part) <= limit and len(part.split()) >= minimum and not title_faults(part)]
    return max(parts, key=len) if parts else None


def plain(raw):
    """"1,200" -> "1200" and "2.50" -> "2.5"; "100" stays "100"."""
    number = raw.replace(",", "")
    return number.rstrip("0").rstrip(".") if "." in number else number


def values(text):
    """The numbers in English text, words up to twelve included, so "third" and "3" agree."""
    return {plain(raw) for raw in NUMBER.findall(text)} | {str(WORDS[word]) for word in re.findall(r"[a-z]+", text.lower()) if word in WORDS}


def claim_faults(title, body):
    """Figures in a headline that its own story never mentions."""
    stem = bare(title)
    missing = sorted({plain(raw) for raw in NUMBER.findall(stem)} - values(body))
    faults = [f"headline figure(s) not in the story: {', '.join(missing)}"] if missing else []
    marks = {"€": r"€|\beuros?\b|\bEUR\b", "£": r"£|\bpounds?\b|\bGBP\b", "%": r"%|per ?cent|percentage"}
    faults += [f"headline says {mark} but the story does not" for mark, told_as in marks.items() if mark in stem and not re.search(told_as, body, re.I)]
    return faults


def past_date(title, day):
    """The last day a dated headline is about ("this week: 9–15 November 2026"), when that day is over; else None."""
    found = re.findall(rf"(\d{{1,2}}) ({'|'.join(MONTHS)})(?: (20\d\d))?", title)
    if not found or not re.search(r"\b(?:this|next) (?:week|weekend|month)\b|\d\s?[–—-]\s?\d", title, re.I):
        return None
    try:
        last = date(int(found[-1][2] or day.year), MONTHS.index(found[-1][1]) + 1, int(found[-1][0]))
    except ValueError:
        return None
    return last if last < day else None


MONTH_WORD = "|".join(f"{m[:3]}(?:{m[3:]})?\\.?" if len(m) > 3 else m for m in MONTHS).replace("Sep(?:tember)?", "Sept?(?:ember)?")
A_DAY = re.compile(rf"\b(?:(\d{{1,2}})(?:st|nd|rd|th)? ({MONTH_WORD})|({MONTH_WORD}) (\d{{1,2}})(?:st|nd|rd|th)?)\b(?:,? (20\d\d))?")
AHEAD = re.compile(r"\b(?:due|will|scheduled|awaits?|expected|set (?:to|for)|planned|upcoming|can|ahead of|next)\b", re.I)


def overdue(sentence, day):
    """The date a sentence speaks of as still to come although it has passed; None when it names none or has a later one too."""
    if not day or not AHEAD.search(sentence):
        return None
    days = []
    for d1, m1, m2, d2, year in A_DAY.findall(sentence):
        month = next(n for n, name in enumerate(MONTHS, 1) if name[:3] == (m1 or m2)[:3])
        try:
            found = date(int(year or day.year), month, int(d1 or d2))
        except ValueError:
            continue
        if not year and (day - found).days > 183:   # "2 January", said in December, is next year's
            found = found.replace(year=day.year + 1)
        days.append(found)
    return max(days) if days and max(days) < day else None


def subject(text):
    words = re.findall(r"[^\W_]+(?:['’][^\W_]+)?", unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower())
    return {re.sub(r"(?:'s|’s|s)$", "", word) if len(word) > 3 else word for word in words if word not in STOP and len(word) > 1}


def promise_fault(title, script):
    """The narration must be about what the title names ("Independence Day Timor Leste" told a 1949 petition in Road Town)."""
    wanted, told = subject(bare(title)), subject(script)
    if wanted and len({w for w in wanted if w in told or any(t.startswith(w[:5]) for t in told if len(w) >= 5)}) < max(1, len(wanted) * 0.4):
        return [f"the script never covers the title ({', '.join(sorted(wanted - told)[:5])})"]
    return []


def same_story(one, other):
    """Two headlines about one event, worded differently. Tuned on two weeks of real uploads (quality_test.py)."""
    a, b = subject(bare(one)), subject(bare(other))
    shared = a & b
    return len(shared) >= 4 and len(shared) / min(len(a), len(b)) >= 0.6 or (bool(a) and a == b)


# What a correct translation must contain, for words that were mistranslated on the channels (11-25 Dec 2026) and for the
# facts that matter most: countries, institutions, death and guilt.
# One tuple per language: (pattern in the original, pattern the English must match).
TERMS = {
    "de": [
        (r"\bSchweiz(?:er\w*)?\b", r"Switzerland|Swiss"), (r"\bÖsterreich", r"Austria"), (r"\bDeutschland\b", r"German"),
        (r"Großbritannien", r"Britain|British|UK"), (r"Schlagzeuger", r"drummer"), (r"-Stufen?\b|\bRaketenstufe", r"stage|booster"),
        (r"\bStrom(?:preis|störung|ausfall|netz)", r"electric|power|energy"), (r"\bSprengstoff", r"explosive"), (r"Einbruch", r"burglar|break-in|broke|robbery|collapse|slump"),
        (r"\bMaut", r"toll"), (r"Lawine", r"avalanche"), (r"\bsperrt\b", r"ban|suspend|block|clos|lock"), (r"\btritt\b.*\bzurück\b", r"resign|step|quit"),
        (r"\bgibt\b.*\beinen Korb\b", r"reject|turn|rebuff|snub"), (r"Tötungsdelikt", r"homicide|killing|murder"), (r"\bÖVP\b", r"ÖVP|People"),
        (r"Täter", r"perpetrator|suspect|culprit|offender|thie|robber|burglar"), (r"abgebrochen", r"abandon|call|stop|halt|cut short|broken off"),
        (r"\bverurteilt\b", r"sentence|convict|condemn"), (r"\bRausch\b", r"intoxicat|influence|drunk|drug"), (r"\bCo-Vorsitz", r"co-(?:chair|leader)"),
        (r"\bverklagt\b", r"su(?:e|ing)|lawsuit|legal action"), (r"\bteilnahmslos", r"indifferen|apath|uninvolved|detached|disengaged"),
        (r"Geschwister", r"sibling|brother|sister"), (r"wirft\b.*\bvor\b", r"accus|alleg|criticis|criticiz|reproach|blam")],
    "fr": [(r"\brecto\b", r"front|obverse|face"), (r"\boiseaux\b", r"bird"), (r"\bBCE\b", r"ECB|European Central Bank"), (r"\bcours d['’]eau\b", r"river|waterway|stream"),
           (r"16es? de finale", r"round of 32|last 32"), (r"\breçoit\b", r"host|receive|welcom|home|face|play")],
    "nl": [(r"\bomgevallen\b", r"fall|fell|toppl"), (r"[Dd]ikste", r"thickest|largest|widest|biggest"), (r"\baapje\b", r"monkey|macaque|ape"),
           (r"[Ss]troomstoring", r"power|electric|outage|blackout"), (r"\boverleden\b", r"die|dead|death|late|passed"), (r"\bcao\b", r"collective|pay|labour|labor|agreement"),
           (r"\bzetel\b", r"headquarter|head office|seat|base"), (r"\bboete\b", r"fine"), (r"\bstaatssecretaris\b", r"state secretary|minister"),
           (r"verzekerden\b", r"polic|insured|customer|member"), (r"\bHof:", r"court")],
    "no": [(r"\bsaksøkes\b", r"sue|lawsuit|legal action"), (r"\bStortingspresident", r"Storting|parliament|speaker"), (r"\bsikta\b|\bsiktet\b", r"charge|suspect|accus"),
           (r"\bjaktstart", r"pursuit"), (r"\buten bom\b", r"clean|without (?:a )?miss|no miss"), (r"\butbrudd\b", r"outbreak|eruption|break"), (r"\bstreik", r"strike"),
           (r"\bsamboer\b", r"partner|cohabit|girlfriend|boyfriend"), (r"\barver\b", r"inherit"), (r"\btelt\b", r"tent")],
    "da": [(r"\bCopenhell\b", r"Copenhell"), (r"\bmellemrunden\b", r"main round|intermediate|second round")],
    "he": [(r"לפיד", r"Lapid"), (r"בן גביר", r"Ben[ -]Gvir"), (r"סיסוקו", r"Sissoko"), (r"בזוגיות", r"relationship|couple|dating|together"),
           (r"פיקוד העורף", r"Home Front"), (r"פריים טיים", r"prime[ -]time"), (r"שר הפנים", r"Interior")],
    "ar": [(r"الضيافة", r"hospitality"), (r"القدرة", r"endurance")],
    "zh": [(r"煤氣", r"gas"), (r"大婚|婚宴", r"wedding|marri"), (r"施永青", r"Shih Wing[ -]ching")],
}
TERMS["nb"] = TERMS["nn"] = TERMS["no"]
DECIMAL_COMMA = {"de", "fr", "nl", "no", "nb", "nn", "da", "is", "lb"}
NEGATIONS = {"de": r"\b(?:nicht|kein\w*|nie|ohne)\b", "nl": r"\b(?:niet|geen|nooit|zonder)\b", "no": r"\b(?:ikke|ingen|aldri|uten)\b", "da": r"\b(?:ikke|ingen|aldrig|uden)\b",
             "fr": r"\b(?:ne|n['’]\w+|aucun\w*|jamais|sans)\b"}
NOT = r"\b(?:not|no|never|none|without|nor|neither|cannot|fail\w*|refus\w*|reject\w*|rul\w* out|un\w{4,})\b|n['’]t\b"
SIGNS = {"€": r"€|\bEUR\b|\beuros?\b", "$": r"\$|\bUSD\b|\bdollars?\b", "£": r"£|\bGBP\b|\bpounds?\b"}
SOURCE_SIGNS = {"€": r"€|\bEUR\b|\beuro'?s?\b", "$": r"\$|\bUSD?\b|dollars?\b", "£": r"£|\bGBP\b|\b[Pp]fund\b|\bponden\b|\bpund\b"}


def translation_faults(source, english, language):
    """Facts of the original that the English lost or changed. An empty list does not prove the translation right."""
    language = language.lower().split("-")[0]
    faults = text_faults(english)
    for pattern, wanted in TERMS.get(language, ()):
        if (found := re.search(pattern, source)) and not re.search(wanted, english, re.I):
            faults.append(f"{found[0]!r} is missing or mistranslated")
    if language in NEGATIONS and re.search(NEGATIONS[language], source, re.I) and not re.search(NOT, english, re.I):
        faults.append("a negation was lost")
    for sign, pattern in SIGNS.items():
        if re.search(pattern, english, re.I) and not re.search(SOURCE_SIGNS[sign], source, re.I) and any(
                re.search(other, source, re.I) for key, other in SOURCE_SIGNS.items() if key != sign):
            faults.append(f"currency changed to {sign}")
    if language not in {"he", "ar", "zh"}:
        # A name written with a capital inside a sentence and a mark or a second capital survives translation unchanged.
        for name in re.findall(r"(?<=[\w,] )([A-ZÄÖÜÅØÆ][\w-]*[A-Z][\w-]*)", source):
            if len(name) > 3 and name.isalpha() and not name.isupper() and name.lower() not in english.lower():
                faults.append(f"name {name!r} is missing")
    return list(dict.fromkeys(faults))


def story_faults(title, sentences, source_title="", day=None):
    """Everything wrong with one news story as it would be narrated on `day`."""
    body = " ".join(sentences)
    late = next((found for line in (title, *sentences[:1]) if (found := overdue(line, day))), None)
    return [*title_faults(title, source_title), *text_faults(body), *claim_faults(title, body),
            *([f"out of date: speaks of {late} as still to come"] if late else [])]


def item_faults(meta, narration=(), source_title=""):
    """The last check before upload: a finished title, sound text and a script about what the title promises."""
    script = " ".join(narration)
    faults = [*title_faults(meta["title"], source_title), *text_faults(meta.get("description", "").replace("‹", "").replace("›", ""))]
    if script:
        faults += promise_fault(meta["title"], script)
        if GREETING.match(script):
            faults.append("opens with a greeting instead of the subject")
    # Photo credits may carry an agency's own name in Hebrew, Arabic or Chinese.
    credits = meta.get("description", "").partition("Image credits")[2]
    return [f for f in dict.fromkeys(faults) if not (f.startswith("untranslated letters") and credits and not text_faults(
        meta["title"] + meta["description"].partition("Image credits")[0]))]


if __name__ == "__main__":
    bad = 0
    for given in sys.argv[1:]:
        found = title_faults(given)
        bad += bool(found)
        print(("HOLD " if found else "ok   ") + given + ("  <-  " + "; ".join(found) if found else ""))
    sys.exit(bool(bad))
