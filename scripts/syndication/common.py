"""Shared configuration and response checks for direct uploads."""
import os
import re
import time

from .http import Failure, require


def setting(name):
    value = os.getenv("SYNDICATION_" + name, "").strip()
    require(value, "missing-" + name.lower().replace("_", "-"))
    return value


def identifier(value, pattern=r"[a-zA-Z0-9_-]{1,80}"):
    require(isinstance(value, (str, int)) and not isinstance(value, bool)
            and re.fullmatch(pattern, str(value)), "missing-or-invalid-id")
    return str(value)


class Destination:
    def __init__(self, target):
        self.target = target


def wait_for(probe, done, failed, attempts=20):
    for i in range(attempts):
        if i:
            time.sleep(5)
        state = probe()
        if state in done:
            return
        if state in failed:
            raise Failure("media-rejected")
    raise Failure("processing-timeout")


def caption(clip, limit):
    link = "https://www.youtube.com/watch?v=" + clip.youtube
    body = clip.title + "\n\n" + clip.description
    if len(body) + len(link) + 2 > limit:
        # Link back to the full description and image credits instead of splitting a source URL.
        body = clip.title + "\n\nFull description and credits"
    text = body + "\n" + link
    require(len(text) <= limit, "caption-too-long")
    return text
