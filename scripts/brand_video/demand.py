"""Brand videos are made only when their title answers a search people really type (Sello, 25 Dec 2026).

Why: "Gregorian to Ethiopian in Three Steps" got 219 views against a channel median of 32, while titles nobody types
got almost none. YouTube's own search box suggests what people type, so a title counts as a real search when the box
offers a search that (1) covers most of the title's subject words, (2) has at least two of them, and (3) adds nothing
the video doesn't cover. If nothing in a brand's list qualifies, that slot stays empty: that is correct, not a fault.
If the search box cannot be read the run fails loudly; it never publishes unchecked and never skips quietly.

    python -m scripts.brand_video.demand "Gregorian to Ethiopian in Three Steps" ["another title" ...]
"""

import json
import re
import sys
import time
import urllib.parse
import urllib.request

COVER = 0.6            # share of a title clause's subject words the real search must contain
MIN_SUGGESTIONS = 3    # the box must know the subject, not just echo one stray query
FILLER = set("""a an and are as at be been before by can could do does for from get getting give go had has have how i if in into is it
its just make me my new not of off on one only or our out over own really should so that the their them then there these they this to too
up use using vs was we what when where which while who why will with without would you your here help every any all more most
quick quickly simple simply easy fast three two four five six seven step steps minute minutes seconds guide tip tips explained review
idea ideas thing things way ways know need needs best free online try live see right first specs spec mean matter matters buy
journal article read watch today day days""".split())


LIMITS = {"week", "weekend", "month", "today", "tomorrow", "tonight"}
# "How to do the Asr prayer" is not answered by "where the Asr prayer begins": the kind of question must be the title's own.
QUESTIONS = set("how what when where which who why can does is are should vs".split())
# A game's own name ("Harbor City") is often a place or another product, and part of one ("play ball") is
# another thing altogether: the search must hold the whole name and say it is a game.
GAMES = set("game games online play browser puzzle gameplay 3d".split())


class SearchBoxUnavailable(RuntimeError):
    """YouTube's search suggestions could not be read."""


class NoSearch(RuntimeError):
    """Nothing this brand could publish now answers a real search."""


def stem(word):
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith("es") and word[-3] in "sxz":
        return word[:-2]
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def tokens(text):
    # One word, two spellings: the box writes "wifi", so "How to make a Wi-Fi QR code" was refused beside its own search (30 Dec 2026).
    text = re.sub(r"\bwi[-‑ ]fi\b", "wifi", text, flags=re.I)
    return re.findall(r"[a-z0-9]+(?:\.[0-9]+)?", text.lower().replace("’", "'").replace("'", ""))


def subject(text, skip=()):
    return {stem(word) for word in tokens(text) if word not in FILLER and word not in skip}


def clauses(title):
    """The parts of a title a person could type: before and after a colon, comma, dash or question mark. A list is not a phrase:
    "Chair, rail and mirror", on working with stylists, passed as "chair rail", a strip of wood on a wall (preview, 25 Dec 2026)."""
    title = re.sub(r"#shorts", "", title.split(" | ")[0], flags=re.I)
    return [part.strip(" .,!") for part in re.split(r"\s[–—-]\s|[:?!;|]\s*|[.,]\s+", title) if part.strip(" .,!")]


def queries(clause):
    """The clause as typed, then shorter beginnings of it (the box completes what has been typed so far)."""
    words = re.sub(r"[^\w\s.'’&+-]", " ", clause).split()
    found = [" ".join(words[:n]) for n in (len(words), 7, 5, 4, 3, 2) if n <= len(words)]
    return list(dict.fromkeys(query.lower() for query in found if len(query) > 3))


def search_box(query):
    """What YouTube's search box offers for these words."""
    url = "https://suggestqueries.google.com/complete/search?" + urllib.parse.urlencode(
        {"client": "firefox", "ds": "yt", "hl": "en", "gl": "us", "oe": "utf-8", "q": query})
    problem = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=20) as answer:
                return [str(item) for item in json.loads(answer.read().decode("utf-8", "replace"))[1]]
        except (OSError, ValueError, IndexError) as error:
            problem = error
            time.sleep(2 * (attempt + 1))
    raise SearchBoxUnavailable(f"YouTube's search suggestions could not be read: {problem}")


class Demand:
    """demand(title, about) -> the real search the title answers, or None. ``about`` is what the video also covers."""

    def __init__(self, box=search_box, brand=""):
        self.box, self.cache, self.brand = box, {}, set(tokens(brand)) | {brand.lower()}
        self.passed, self.refused = [], []

    def ask(self, query):
        if query not in self.cache:
            self.cache[query] = self.box(query)
        return self.cache[query]

    def __call__(self, title, about=""):
        return next(self.searches(title, about), None)

    def searches(self, title, about=""):
        """Every real search the title answers, the best one first. Each passes the same test; a later one is only needed when
        the article's text does not cover the first (Glacier Models, 31 Dec 2026)."""
        covered = subject(f"{title} {about}", self.brand)
        asked = set(tokens(title))
        limits = {word for word in asked if word in LIMITS}   # "Public holidays this week" does not answer "public holidays in 2026"
        games, found = "gaming" in self.brand, []
        if games:
            covered |= {stem(word) for word in GAMES}
        for clause in clauses(title):
            wanted = subject(clause, self.brand)
            if len(wanted) < 2:
                continue
            for query in queries(clause):
                offered = self.ask(query)
                if len(offered) < MIN_SUGGESTIONS:
                    continue
                for real in offered:
                    words, said = subject(real, self.brand), set(tokens(real))
                    if (said & QUESTIONS) - asked or (limits and not limits & said) or (games and (not said & GAMES or not wanted - {stem(w) for w in GAMES} <= words)):
                        continue
                    if (len(words & wanted) >= max(2, COVER * len(wanted)) and words <= covered
                            and not self.brand & said):
                        if real not in found:
                            found.append(real)
                            self.passed.append((title, real))
                            yield real
        if not found:
            self.refused.append(title)

    def report(self, limit=8):
        return (f"no real search for {len(self.refused)} candidate title(s): "
                + "; ".join(f"'{title}'" for title in self.refused[:limit]))


def headline(search, title):
    """The search in title case, keeping the spelling the article uses (I, SRT, ThinkPad)."""
    own = {re.sub(r"[^\w]", "", word).lower(): word.strip(".,:;!?\"“”()") for word in title.split()}
    small = {"a", "an", "and", "at", "for", "in", "of", "on", "or", "the", "to", "with", "vs", "from"}
    out = []
    for number, word in enumerate(search.split()):
        kept = own.get(re.sub(r"[^\w]", "", word).lower(), word)
        if any(letter.isupper() for letter in kept[1:]) or kept == "I":
            out.append(kept)
        elif number and word in small:
            out.append(word)
        else:
            out.append(word[:1].upper() + word[1:])
    return " ".join(out)


def lead_with(plan, search, publisher):
    """Name an article's Short after the search it answers and tag both with it."""
    from .journals_editorial import short_title

    short, video = plan["short"], plan["video"]
    if short.pop("auto_title", None):
        article = plan["source"]["title"]
        name = headline(search, article)
        if subject(search) - subject(article):   # the search says more than the article's title does: keep the article's own words
            name = max(clauses(article), key=lambda part: len(subject(part) & subject(search)))
            name = name[:1].upper() + name[1:]
        short["title"] = short_title([name], [short["beats"][1]["heading"]], publisher, video["title"])
    for cut in (short, video):
        cut["tags"] = [search, *cut["tags"]]
    return plan


if __name__ == "__main__":
    demand = Demand()
    for given in sys.argv[1:]:
        print(f"{'YES' if (answer := demand(given)) else 'no '}  {given}" + (f"  <-  {answer}" if answer else ""))
