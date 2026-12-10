"""Editorial plans for demos backed by public production interactions."""

from datetime import date

from .contifield_extra import EXTRA_CAPTURES, extra_catalog


BRAND_NAMES = {
    "contifield": "Contifield",
    "frontier36": "Frontier36",
    "nunagaming": "Nuna Gaming",
}

ROTATION = {
    "contifield": ("prayer-calculator", "hijri-converter", "ethiopian-calendar", *EXTRA_CAPTURES),
    "frontier36": ("audio-studio", "qr-studio"),
    "nunagaming": ("pulse-orchard", "orbit-snap"),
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
            ("input", "Choose Gregorian, then type the year, month, and day you want to convert."),
            ("result", f"Here is the equivalent {target} date. Read the three values under Year, Month, and Day before copying it.")),
    )


CATALOG = {
    "prayer-calculator": (
        "Prayer-time calculator", "https://contifield.com/prayer-times/calculator", (
            cut("How to calculate prayer times from coordinates | Contifield",
                "Use Johannesburg as a worked example. Set the coordinates, time zone and date, then read the calculated prayer schedule and Qibla bearing.",
                ["prayer time calculator", "Johannesburg prayer times", "Qibla bearing", "Contifield"],
                ("tool", "Here is how to calculate prayer times for a place by coordinates. We will use Johannesburg as the example and check the time zone before we read the results."),
                ("input", "Enter latitude and longitude separately. The minus sign on Johannesburg's latitude places it south of the equator. Set the IANA time zone to Africa slash Johannesburg so the clock times are local."),
                ("input", "Choose the date you are planning for. We are using the Muslim World League method in this example. The method is listed with the result so you can see which settings produced the timetable."),
                ("result", "The result shows the local date and time zone, then Fajr, Dhuhr, Asr, Maghrib and Isha. Sunrise is included for reference. The Qibla reading below is measured clockwise from true north."),
                ("result", "These are calculated times for the settings on screen. Your local mosque can confirm the timetable it follows.")),
            cut("Johannesburg prayer times from coordinates | Contifield",
                "See a Johannesburg example on Contifield's prayer-time calculator, with a matching IANA time zone.",
                ["Johannesburg prayer times", "Contifield prayer calculator"],
                ("input", "Enter Johannesburg's coordinates, set the zone to Africa slash Johannesburg, and choose a local date."),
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
            cut("How to turn text into speech with Frontier36 Audio Studio",
                "See a real script go from the editor to audio. Choose the Heart voice, check the pace, and find the WAV download in Frontier36 Audio Studio.",
                ["text to speech", "Frontier36 Audio Studio", "WAV voiceover", "American English voice"],
                ("tool", "Here is how a short script becomes spoken audio in Frontier36 Audio Studio. We will use a travel introduction to see where the voice and pace settings fit into the process."),
                ("input", "Paste the script into the text editor. Short sentences and clear punctuation make it easier to review the rhythm of the recording once it is ready."),
                ("input", "In the voice menu, choose Heart, an American English female voice. You can adjust the speaking pace. For this sample, we will leave it at the displayed default."),
                ("result", "Choose Create audio. When the result is ready, the player lets you review the recording. The download button gives you a WAV file for editing or reuse.")),
            cut("Text to speech with the Heart voice | Frontier36",
                "See Frontier36 generate a real WAV from a typed script using the Heart voice.",
                ["Frontier36 text to speech", "Heart American English voice"],
                ("input", "Paste a short script, choose the American English Heart voice, then click Create audio."),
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
            cut("Make a link QR code in Frontier36 QR Studio",
                "Turn a real website address into a QR code and export it as a PNG.",
                ["create QR code for a link", "Frontier36 QR code"],
                ("input", "In QR Studio, choose the link option and paste a full website address."),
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
                ("result", "See the white line? Wait until the note gets there, then press the number for its lane. The score confirms the hit."),
                ("result", "Keep your eyes near the line. As soon as the score changes, look for the lane of the next falling note so your finger is ready before it reaches the line.")),
        )),
    "orbit-snap": (
        "Orbit Snap", "https://nunagaming.com/games/orbit-snap/", (
            cut("Orbit Snap gameplay | How to time the lime window",
                "See a real Orbit Snap run on Nuna Gaming and learn when to press Space or tap the board.",
                ["Orbit Snap gameplay", "Nuna Gaming", "browser timing game", "arcade reflex game"],
                ("tool", "Orbit Snap gives you one action. Press Space or tap the board when the moving white spark is inside the lime arc."),
                ("input", "Watch the spark for a moment before pressing. The smaller window rewards a well-timed tap, and the arc can move after a successful snap."),
                ("result", "The score and snap counter confirm a good hit. After that, follow the spark toward the new arc and time the next press from what you see.")),
            cut("Orbit Snap | Wait for the white spark",
                "A quick, real Orbit Snap gameplay clip showing the lime arc timing window.",
                ["Orbit Snap", "Nuna Gaming arcade"],
                ("result", "Let the white spark enter the lime arc, then press Space or tap. The score tells you the timing was right."),
                ("result", "Watch where the arc moves after a successful snap. Follow the white spark until it reaches the next window before pressing again.")),
        )),
}


CATALOG.update(extra_catalog(cut))


def select_demo(brand, day, *, offering=None):
    """Return fresh serializable metadata. Only confirmed adapters enter the rotation."""
    day = date.fromisoformat(day) if isinstance(day, str) else day
    offerings = ROTATION.get(brand)
    if not offerings:
        raise ValueError(f"No capture rotation for {brand}")
    if offering is None:
        offering = offerings[(day - ROTATION_START).days % len(offerings)]
    if offering not in offerings:
        raise ValueError(f"{offering} is not a verified demo adapter for {brand}")
    title, url, cuts = CATALOG[offering]
    video, short = cuts
    return {
        "brand": brand,
        "date": day.isoformat(),
        "offering": offering,
        "source": {"title": title, "url": url, "credit": BRAND_NAMES[brand], "image": None},
        "video": {**video, "description": f"{video['description']}\n\nOpen the demo: {url}",
                  "tags": list(video["tags"]), "beats": [dict(beat) for beat in video["beats"]]},
        "short": {**short, "description": f"{short['description']}\n\nTry it: {url}",
                  "tags": list(short["tags"]), "beats": [dict(beat) for beat in short["beats"]]},
        "qa": {"capture_verified": False, "thumbnail_provenance": "live_result"},
    }
