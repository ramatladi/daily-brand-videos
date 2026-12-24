"""The full spoken script in every YouTube description (Sello, 24 Dec 2026: "Every video/short must have full script").

YouTube allows 5,000 bytes. The script, the first two blocks (what the item is, and its link) and any photo credit
are never cut; optional blocks give way first. If those alone do not fit, it raises instead of cutting the script.
"""

import re

HEADING = "Full script"
MAX_BYTES = 5000
CREDIT = ("Photo:", "Image credit", "Image source:")
EMPTY_NAME = re.compile(r"(?<![^\s:.])(?:null|undefined)\s+(?=\S)")


def size(text):
    return len(text.encode("utf-8"))


def public(text):
    """YouTube refuses angle brackets."""
    return text.replace("<", "‹").replace(">", "›")


def clean_credit(text):
    """"null kaboompics / Pexels" -> "kaboompics / Pexels": a photo site's empty first or last name printed as a word."""
    text = EMPTY_NAME.sub("", text)
    return " ".join(re.sub(r"\s+(?:null|undefined)(?=\s*(?:/|$))", "", text).split())


def with_script(description, lines, limit=MAX_BYTES):
    """The description with the narration in it, before the photo credit."""
    script = HEADING + "\n" + "\n\n".join(public(" ".join(line.split())) for line in lines if line.strip())
    blocks = [block for block in description.split("\n\n") if block.strip()]
    credits = [block for block in blocks if block.startswith(CREDIT)]
    body = [block for block in blocks if block not in credits]
    fixed, optional = body[:2], body[2:]

    def build():
        return "\n\n".join([*fixed, *optional, script, *credits])

    while optional and size(build()) > limit:
        optional.pop()
    if size(build()) > limit:
        raise ValueError(f"The full script does not fit the description ({size(build())} of {limit} bytes)")
    return build()
