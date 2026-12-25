"""Editorial plans for demos backed by public production interactions."""

from datetime import date

from .contifield_extra import EXTRA_CAPTURES, extra_catalog
from .editorial import BRAND_NAMES, editorial_cut

ROTATION = {
    "contifield": ("prayer-calculator", "hijri-converter", "ethiopian-calendar", *EXTRA_CAPTURES),
    "frontier36": ("audio-studio", "qr-studio", "word-counter", "csv-to-json"),
    "nunagaming": ("pulse-orchard", "orbit-snap", "towers-of-hanoi", "wolf-goat-cabbage"),
}

ROTATION_START = date(2026, 12, 10)


def cut(title, description, tags, *beats):
    return {"title": title, "description": description, "tags": tags,
            "beats": [{"evidence": step, "narration": line} for step, line in beats]}


def calendar_cuts(name, target, topic, detail):
    tags = [f"{topic} date converter", "Gregorian date conversion", "Contifield"]
    return (
        cut(f"Convert a Gregorian date to the {target} calendar | Contifield",
            f"Convert a Gregorian date using Contifield's {name} and see how to read the result.", tags,
            ("tool", f"If you have a Gregorian date and need its {target} equivalent, here is how to convert it using Contifield."),
            ("input", "Start with Gregorian as the input calendar. Set the year, month, and day in their own fields. This is the date you want the tool to translate into the other calendar."),
            ("result", f"Read the {target} conversion in the result panel. The year, month, and day are shown separately, so you can copy the date even if the month name is unfamiliar."),
            ("result", detail)),
        cut(f"Gregorian to {target} in three steps | Contifield",
            f"A quick {target} date conversion on Contifield, from the input calendar to the result.", tags,
            ("input", f"Need a {target} date? In Contifield, choose Gregorian, then enter the year, month, and day."),
            ("result", f"Here is the equivalent {target} date. Read the three values under Year, Month, and Day before copying it.")),
    )


CATALOG = {
    "prayer-calculator": (
        "Prayer-time calculator", "https://contifield.com/prayer-times/calculator", (
            cut("Prayer Time Calculator: Johannesburg Prayer Times & Qibla | Contifield",
                "Calculate Johannesburg prayer times from latitude and longitude with Contifield’s prayer-time calculator. This walkthrough shows how to choose the local time zone, date, and calculation method, then read the five daily prayer times and Qibla bearing.",
                ["prayer time calculator", "Johannesburg prayer times", "Qibla bearing", "Contifield"],
                ("tool", "Coordinates in, local prayer times out. In this Contifield demo, we’ll use Johannesburg to show you how to calculate a daily prayer schedule and find the Qibla bearing."),
                ("input", "Enter latitude and longitude separately. The minus sign on Johannesburg's latitude places it south of the equator. Choose the Johannesburg time zone so the clock times are local."),
                ("input", "Choose the date you are planning for. We are using the Muslim World League method in this example. The method is listed with the result so you can see which settings produced the timetable."),
                ("result", "The result shows the local date and time zone, then Fajr, Dhuhr, Asr, Maghrib and Isha. Sunrise is included for reference. The Qibla reading below is measured clockwise from true north."),
                ("result", "These are calculated times for the settings on screen. Your local mosque can confirm the timetable it follows.")),
            cut("Johannesburg Prayer Times by Coordinates | Contifield",
                "How do you calculate Johannesburg prayer times? This Contifield demo sets the coordinates, checks the IANA time zone, and reads Fajr through Isha from the calculator.",
                ["Johannesburg prayer times", "Contifield prayer calculator"],
                ("input", "Want prayer times for a specific place? On Contifield, enter Johannesburg’s coordinates, pick the Johannesburg time zone, and choose a local date."),
                ("result", "Check the result header for the zone and calculation method. Then read the five prayer times and the Qibla bearing below.")),
        )),
    "hijri-converter": (
        "Hijri date converter", "https://contifield.com/hijri-converter",
        calendar_cuts("Hijri date converter", "Hijri", "Hijri",
                      "The tool names the calendar source below the result. This converter uses published Umm al Qura dates. A Hijri day begins at sunset on the evening before the corresponding Gregorian day.")),
    "ethiopian-calendar": (
        "Ethiopian calendar", "https://contifield.com/ethiopian-calendar",
        calendar_cuts("Ethiopian calendar tool", "Ethiopian", "Ethiopian",
                      "The month grid gives a second way to check the date. It highlights the selected Ethiopian day and shows the Gregorian equivalent underneath it.")),
    "audio-studio": (
        "Audio Studio", "https://frontier36.com/text-to-speech", (
            cut("Text to Speech with Audio Studio: Create and Download a WAV",
                "See a real script go from the editor to audio. Choose the Heart voice, check the pace, and find the WAV download in Frontier36 Audio Studio.",
                ["text to speech", "Frontier36 Audio Studio", "WAV voiceover", "American English voice"],
                ("tool", "Here is how a short script becomes spoken audio in Frontier36 Audio Studio. We will use a travel introduction to see where the voice and pace settings fit into the process."),
                ("input", "Paste the script into the text editor. Short sentences and clear punctuation make it easier to review the rhythm of the recording once it is ready."),
                ("input", "In the voice menu, choose Heart, an American English female voice. You can adjust the speaking pace. For this sample, we will leave it at the displayed default."),
                ("result", "Choose Create audio. When the result is ready, the player lets you review the recording. The download button gives you a WAV file for editing or reuse.")),
            cut("Text to speech with the Heart voice | Frontier36",
                "See Frontier36 generate a real WAV from a typed script using the Heart voice.",
                ["Frontier36 text to speech", "Heart American English voice"],
                ("input", "Turn a script into a voiceover in Frontier36 Audio Studio. Paste the text, choose the American English Heart voice, then click Create audio."),
                ("result", "When the recording is ready, preview it here and use Download WAV to keep a copy.")),
        )),
    "qr-studio": (
        "QR Studio", "https://frontier36.com/qr-code-generator", (
            cut("Make a website QR code and download a PNG | Frontier36",
                "A working website QR code in Frontier36 QR Studio, from entering the destination to downloading the PNG.",
                ["website QR code generator", "download QR code PNG", "Frontier36 QR Studio"],
                ("tool", "If you need to put a website link on a poster or printed sign, here is how to make a QR code for it in Frontier36 QR Studio."),
                ("input", "Choose the link option and paste the full page address. This example links to Frontier36 Audio Studio. A specific page takes anyone scanning the code straight to the tool."),
                ("result", "Check the preview and download the PNG. A clear image with generous space around the code makes it easier to scan from a printed copy."),
                ("verification", "Open the QR reader and choose that same PNG. A successful scan should display the original website address, as it does here. Now we can confirm the exported image contains the intended link.")),
            cut("Make a Link QR Code and Save It as a PNG | Frontier36",
                "Turn a real website address into a QR code and export it as a PNG.",
                ["create QR code for a link", "Frontier36 QR code"],
                ("input", "Need a scannable link? In Frontier36 QR Studio, choose the link option and paste the full website address."),
                ("result", "Check the preview and choose Download PNG. Scan the exported code before you print or share it.")),
        )),
    "pulse-orchard": (
        "Pulse Orchard", "https://nunagaming.com/games/pulse-orchard/", (
            cut("Pulse Orchard gameplay | How to time your rhythm hits",
                "Watch a real free-play run of Pulse Orchard on Nuna Gaming. See the four lanes, the harvest line and how timed inputs earn points.",
                ["Pulse Orchard gameplay", "Nuna Gaming", "browser rhythm game", "rhythm game timing"],
                ("tool", "Pulse Orchard is a rhythm game on Nuna Gaming. Four lanes send notes toward the same white line. The goal is to hit each note in the correct lane at the right moment."),
                ("input", "Use one through four on a keyboard, or tap the lane on a touch screen. Use the white line as your timing mark. Hitting a key as soon as you see a note is too early."),
                ("result", "Watch the note cross the line and listen for the rhythm. The score goes up on a successful hit. The feedback tells you when you caught the note cleanly."),
                ("result", "Try following one note through the full drop first. Once that feels natural, look ahead to the next lane so your hand is ready before the note reaches the line.")),
            cut("Pulse Orchard | Hit the note at the harvest line",
                "Real Pulse Orchard footage showing when to press the numbered lane in this browser rhythm game.",
                ["Pulse Orchard", "Nuna Gaming rhythm game"],
                ("result", "Pulse Orchard on Nuna Gaming is all about the white line. Wait until the note gets there, then press the number for its lane. The score confirms the hit."),
                ("result", "Keep your eyes near the line. As soon as the score changes, look for the lane of the next falling note so your finger is ready before it reaches the line.")),
        )),
    "orbit-snap": (
        "Orbit Snap", "https://nunagaming.com/games/orbit-snap/", (
            cut("Orbit Snap gameplay | How to time the lime window",
                "See a real Orbit Snap run on Nuna Gaming and learn when to press Space or tap the board.",
                ["Orbit Snap gameplay", "Nuna Gaming", "browser timing game", "arcade reflex game"],
                ("tool", "Follow the spark and make your tap count. This is Orbit Snap on Nuna Gaming. Press Space or tap the board when the moving white spark is inside the lime arc."),
                ("input", "Watch the spark for a moment before pressing. The smaller window rewards a well-timed tap, and the arc can move after a successful snap."),
                ("result", "The score and snap counter confirm a good hit. After that, follow the spark toward the new arc and time the next press from what you see.")),
            cut("Orbit Snap | Wait for the white spark",
                "A quick, real Orbit Snap gameplay clip showing the lime arc timing window.",
                ["Orbit Snap", "Nuna Gaming arcade"],
                ("result", "In Orbit Snap on Nuna Gaming, let the white spark enter the lime arc, then press Space or tap. The score tells you the timing was right."),
                ("result", "Watch where the arc moves after a successful snap. Follow the white spark until it reaches the next window before pressing again.")),
        )),
}


CATALOG.update(extra_catalog(cut))
from .frontier36_extra import catalog as _frontier36_catalog  # noqa: E402

CATALOG.update(_frontier36_catalog(cut))
from .nuna_extra import catalog as _nuna_catalog  # noqa: E402

CATALOG.update(_nuna_catalog(cut))


PROMOTION = {
    "prayer-calculator": (
        "Try the Contifield Prayer-Time Calculator",
        "Try the prayer-time calculator at Contifield dot com with your own coordinates and check the displayed settings.",
        ("Follow the demo with latitude −26.2041 and longitude 28.0473. Set the time zone to Africa/Johannesburg, choose a local date, and select the Muslim World League method. The results list Fajr, Dhuhr, Asr, Maghrib, and Isha. Sunrise is shown for reference, and Qibla is measured clockwise from true north.",
         "Compare the displayed calculation method with the method used for your location. Your local mosque can confirm its timetable."),
        ("Enter your coordinates, match the time zone to your location, and choose a date. Read the calculation method beside the results and look below for the Qibla bearing.",),
        (("Browse prayer timetables by city and country", "https://contifield.com/prayer-times"),),
    ),
    "hijri-converter": (
        "Convert a Date with Contifield",
        "Try the Hijri date converter at Contifield dot com with a date you want to look up.",
        ("Set Gregorian as your input calendar, enter the year, month, and day, and run the date conversion. Read the Hijri date in the result panel and check the Umm al-Qura source shown below it.",
         "For observances, check when the Hijri day begins. It starts at sunset on the evening before the corresponding Gregorian day, and local announcements can differ."),
        ("Set Gregorian as the input calendar, enter a date, and read the Hijri year, month, and day. The result identifies its Umm al-Qura calendar source.",), (),
    ),
    "ethiopian-calendar": (
        "Convert a Date with Contifield",
        "Try the Ethiopian calendar at Contifield dot com and check your date in the month grid.",
        ("Enter a Gregorian year, month, and day. The tool returns the Ethiopian date and highlights it in the Amete Mihret month grid.",
         "Use the month grid to check your selected day and its Gregorian equivalent side by side."),
        ("Select Gregorian, submit the date you have, and read its Ethiopian calendar equivalent in the result panel.",), (),
    ),
    "audio-studio": (
        "Try Frontier36 Audio Studio",
        "Turn a few lines of your own into a voiceover at Frontier36 dot com. Preview it, then download the WAV.",
        ("Follow a short travel script from the text editor through voice selection, audio generation, and preview. The walkthrough uses the Heart American English female voice and the default speaking pace.",
         "Use Download WAV to save the result. Try a short script first so you can check its pacing and punctuation before making a longer recording."),
        ("Choose the Heart voice, generate speech, listen to the result, and save a WAV for your editing project.",), (),
    ),
    "qr-studio": (
        "Make a QR Code with Frontier36",
        "Give your link a scannable shortcut. Try QR Studio at Frontier36 dot com and scan the PNG before printing it.",
        ("Choose the website link option, paste a full destination URL, and download the preview as a PNG. The test code points to Frontier36 Audio Studio.",
         "The walkthrough scans the exported PNG and checks the decoded address. Do the same with your own download before putting the code on a sign or sharing it."),
        ("Pick the link option, paste your destination URL, and download the PNG. Scan it once before sharing so visitors go to the intended page.",),
        (("See the link used in the demo", "https://frontier36.com/text-to-speech"),),
    ),
    "pulse-orchard": (
        "Play Pulse Orchard on Nuna Gaming",
        "Follow the beat, then try to score your own clean hits. Play Pulse Orchard at Nuna Gaming dot com.",
        ("This free-play recording shows four lanes and the white harvest line. Press 1–4 on a keyboard or tap the matching lane as the note reaches the line.",
         "Watch the score after each hit. Once you can follow one note all the way down, check the next lane before the next note reaches the line."),
        ("Watch the white harvest line and tap the numbered lane when a note reaches it. The game’s score shows which hits landed.",), (),
    ),
    "orbit-snap": (
        "Play Orbit Snap on Nuna Gaming",
        "One well-timed tap is all it takes to start scoring. Play Orbit Snap at Nuna Gaming dot com and try the next lime window.",
        ("In this browser arcade run, the spark moves around the board. Press Space or tap as it enters the lime arc. Use the snap counter and score to check a successful hit.",
         "Watch the spark after each hit because the lime window may move. Time the next tap to its new position."),
        ("Follow the white spark into the lime arc before you press Space or tap. After a hit, watch for the arc’s next position.",), (),
    ),
    "jsonl-to-csv": (
        "Convert JSON Lines to CSV with Contifield",
        "Turn your own JSON Lines export into a table. Try the JSON Lines to CSV converter at Contifield dot com.",
        ("The demo uses one JSON object per line and shows how a key appearing in a later record becomes a CSV column. The typed cell option keeps a null value, an empty string, and a missing field distinct.",
         "Download the result as a CSV. If you need the original value types later, use an import process that understands the JSON-encoded cells."),
        ("Paste one JSON object per line, choose JSON-encoded cells if value types matter, and download the CSV output.",), (),
    ),
    "json-flatten": (
        "Flatten and Restore JSON with Contifield",
        "Try the JSON flatten tool at Contifield dot com. Save the path document if you want to restore your original JSON.",
        ("Flatten a nested object into a path document with JSON Pointer. The sample includes a slash in a key, arrays, and an empty array, so you can see how the output stores each of those details.",
         "Choose Restore Contifield path document and paste the downloaded result to rebuild the original structure. The demo compares the restored output with the input."),
        ("Run Flatten JSON, keep the path document, and use Restore Contifield path document to recover the keys and arrays.",), (),
    ),
    "csv-delimiter-converter": (
        "Change CSV Separators with Contifield",
        "Keep the contents of your cells intact. Try the CSV delimiter converter at Contifield dot com with your own file.",
        ("Set the current delimiter to comma and the new delimiter to semicolon. The live test preserves comma and semicolon punctuation inside one quoted cell and a line break inside another.",
         "Download the converted CSV, then choose semicolon as the separator when you import the output."),
        ("Set the input and output delimiters, run the tool, and download the result. Check that quoted notes and multi-line values still occupy the right cells.",), (),
    ),
    "srt-to-vtt": (
        "Convert Subtitles with Contifield",
        "Try the SRT and WebVTT converter at Contifield dot com with your own subtitle file.",
        ("The demo converts three SubRip cues to WebVTT. The header is added and the millisecond separator changes from a comma to a period, while the cue times and text stay the same.",
         "Download the WebVTT file and add it to your web player as a subtitle track. Convert back to SRT the same way if an editor needs it."),
        ("Paste the SRT, choose WebVTT, run the tool and download the file.",), (),
    ),
    "vtt-to-srt": (
        "Convert Captions with Contifield",
        "Try the SRT and WebVTT converter at Contifield dot com with your own caption file.",
        ("The demo turns three WebVTT cues into numbered SRT cues. The WEBVTT header is removed and the millisecond separator changes from a period to a comma.",
         "Import the downloaded SRT into your editor and check the first and last cue against the video."),
        ("Paste the WebVTT text, choose SRT, run the tool and download the file.",), (),
    ),
    "subtitle-earlier": (
        "Move Subtitles Earlier with Contifield",
        "Fix late subtitles with the subtitle time shift at Contifield dot com.",
        ("The demo uses an offset of minus one second on three subtitle cues. The gaps between lines and the text stay the same.",
         "If only part of the file is late, the delay is not constant and a single offset will not fix every line."),
        ("Paste the subtitles, enter a negative offset, run the tool and download the file.",), (),
    ),
    "semicolon-to-comma": (
        "Convert a Semicolon CSV with Contifield",
        "Try the CSV delimiter converter at Contifield dot com with your own export.",
        ("The sample has decimal commas in its price column. After the conversion those prices are quoted, so they are not split into two columns.",
         "The tool changes the separator only. It does not change number formats, names or dates."),
        ("Choose semicolon as the current delimiter and comma as the new delimiter, then run the tool.",), (),
    ),
    "csv-to-tsv": (
        "Make Tab-Separated Text with Contifield",
        "Try the CSV delimiter converter at Contifield dot com and choose tab as the new delimiter.",
        ("The sample keeps lists such as Mon, Wed, Fri inside one cell while the columns change from commas to tabs.",
         "Use the output when a spreadsheet or form expects tab-separated values."),
        ("Paste CSV, choose tab as the new delimiter, run the tool and copy or download the result.",), (),
    ),
    "subtitle-time-shift": (
        "Shift Subtitles with Contifield",
        "Fix out-of-sync subtitles. Try the subtitle time shift at Contifield dot com with your own file.",
        ("The demo moves three subtitle cues two and a half seconds later. A timing multiplier of one keeps the gaps between lines unchanged.",
         "Use a negative offset when subtitles appear too late, then play the result against your video to check it."),
        ("Paste the subtitles, enter the offset in seconds, run the tool and download the shifted file.",), (),
    ),
}

from .frontier36_extra import PROMOTION as _FRONTIER36_PROMOTION  # noqa: E402

PROMOTION.update(_FRONTIER36_PROMOTION)
from .nuna_extra import PROMOTION as _NUNA_PROMOTION  # noqa: E402

PROMOTION.update(_NUNA_PROMOTION)


def _normal(title):
    from scripts.v3.history import normal_title

    return normal_title(title)


def unposted_demos(brand, day, used_titles, kinds=("video", "short")):
    """Today's position first, then the rest of the rotation: only offerings none of whose requested kinds is on the
    channel. Empty when the cycle is finished (scripts.brand_video.fresh then turns to the site's guides)."""
    day = date.fromisoformat(day) if isinstance(day, str) else day
    offerings = ROTATION[brand]
    start = (day - ROTATION_START).days % len(offerings)
    seen = {_normal(title) for title in used_titles}
    return [name for name in offerings[start:] + offerings[:start]
            if not any(_normal(cut_data["title"]) in seen
                       for kind, cut_data in zip(("video", "short"), CATALOG[name][2]) if kind in kinds)]


def select_demo(brand, day, *, offering=None, used_titles=()):
    """Return fresh serializable metadata. Only confirmed adapters enter the rotation.

    With ``used_titles`` (the channel's recent upload titles), the rotation starts at today's position but moves on
    to the first offering whose video and Short titles are not on the channel yet, so a finished cycle does not render
    a duplicate that publishing would only skip. When every offering is already posted, today's position is kept."""
    day = date.fromisoformat(day) if isinstance(day, str) else day
    offerings = ROTATION.get(brand)
    if not offerings:
        raise ValueError(f"No capture rotation for {brand}")
    if offering is None:
        offering = next(iter(unposted_demos(brand, day, used_titles)),
                        offerings[(day - ROTATION_START).days % len(offerings)])
    if offering not in offerings:
        raise ValueError(f"{offering} is not a verified demo adapter for {brand}")
    title, url, cuts = CATALOG[offering]
    action, spoken_action, video_details, short_details, links = PROMOTION[offering]
    publisher = BRAND_NAMES[brand]
    metadata = {}
    for kind, cut_data, details in zip(("video", "short"), cuts, (video_details, short_details), strict=True):
        topic = cut_data["title"].removesuffix(f" | {publisher}")
        metadata[kind] = editorial_cut(brand, topic, cut_data["description"], url, action, spoken_action,
                                       cut_data["beats"], cut_data["tags"], details=details, links=links)
    return {
        "brand": brand,
        "date": day.isoformat(),
        "offering": offering,
        "source": {"title": title, "url": url, "credit": publisher, "image": None},
        **metadata,
        "qa": {"capture_verified": False, "thumbnail_provenance": "live_result"},
    }
