"""Captions on the news pictures (Sello, 25 Dec 2026: "make captions, except where destructive").

They are the narrator's own words, timed from the voice, a few words at a time, low in the frame and clear of the buttons
YouTube puts over a Short. The brand videos made from an article's photo (scripts.v3.brand) carry them too. Website recordings,
game screenshots and product shelves get none: there the page itself is what the viewer reads,
and a caption would cover it. Caption files are not uploaded: each costs 400 of the 10,000 daily units all channels share,
which would stop uploads.
"""

import re

# frame: text size, letters in a caption, space left at the sides and below, in 4K pixels
LAYOUT = {"short": ((2160, 3840), 118, 44, 230, 960), "video": ((3840, 2160), 104, 74, 420, 150)}
FONT = "DejaVu Sans"


def pieces(line, letters):
    """The sentence in readable pieces; a break after a comma is preferred, and no single short word is left for last."""
    out, now = [], []
    for word in line.split():
        if now and len(" ".join([*now, word])) > letters:
            out.append(now)
            now = []
        now.append(word)
        if word[-1] in ",;:" and len(" ".join(now)) >= letters * 0.6:
            out.append(now)
            now = []
    if now:
        if out and len(now) == 1 and len(out[-1]) > 2:
            now.insert(0, out[-1].pop())
        out.append(now)
    return [" ".join(words) for words in out]


def cues(lines, letters):
    """[(start, end, text)] from [(start, end, sentence)], each piece given its share of the sentence's measured time."""
    found = []
    for start, end, line in lines:
        parts = pieces(line, letters)
        whole, clock = sum(len(part) + 1 for part in parts), start
        for part in parts:
            until = clock + (end - start) * (len(part) + 1) / whole
            found.append((clock, until, part))
            clock = until
    return found


def spread(start, end, text):
    """[(start, end, sentence)] for a paragraph spoken in one go: each sentence gets the share of the time its letters take."""
    lines = re.split(r"(?<=[a-z0-9)\"'’”][.?!])\s+(?=[A-Z0-9\"'“])", " ".join(text.split()))
    whole, clock, found = sum(len(line) + 1 for line in lines), start, []
    for line in lines:
        until = clock + (end - start) * (len(line) + 1) / whole
        found.append((clock, until, line))
        clock = until
    return found


def stamp(seconds):
    hundredths = round(seconds * 100)
    return f"{hundredths // 360000}:{hundredths // 6000 % 60:02}:{hundredths // 100 % 60:02}.{hundredths % 100:02}"


def ass(kind, lines):
    """An ASS subtitle script for one story of a Short or video, its times counted from the story's first word."""
    (width, height), size, letters, side, below = LAYOUT[kind]
    safe = lambda text: re.sub(r"[{}\\\r\n]+", " ", text)
    return "\n".join([
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {width}", f"PlayResY: {height}", "WrapStyle: 0", "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]", "Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, BorderStyle, Outline, Shadow, Alignment, "
        "MarginL, MarginR, MarginV", f"Style: Words,{FONT},{size},&H00FFFFFF,&H00211511,&H80211511,-1,1,{size // 14},{size // 30},2,{side},{side},{below}", "",
        "[Events]", "Format: Layer, Start, End, Style, Text",
        *(f"Dialogue: 0,{stamp(start)},{stamp(end)},Words,{safe(text)}" for start, end, text in cues(lines, letters)), ""])
