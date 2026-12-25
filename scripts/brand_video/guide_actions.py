"""What happens on screen while a Contifield how-to guide is told: the tool is used, with the guide's own example.

The first render (26 Dec 2026) only scrolled down each tool's page, so nobody saw a value typed or a result appear.
A script is a list of (cue, action, ...): the action happens when the narration reaches the cue's words. Every result is
checked before the recording counts, so a video never shows an error or a different answer from the one being told.
"""

import re
import time

TOOL, SHOW, FILL, PICK, RUN, EXAMPLE, RESULT, STEP = "tool", "show", "fill", "pick", "run", "example", "result", "step"
ZOOM = {"short": 1.5, "video": 1.25}   # the page itself is enlarged, so its text stays sharp and can be read on a phone
PACE = 2.2   # words a second: slower than the narrator, so the renderer only ever shortens a scene and keeps it in step

ICS, VCF, DURATION, RATIO, SUBNET, FRACTION, GCD, SIMPLIFY, WEEK = (
    f"/tools/{slug}" for slug in ("ics-to-csv", "vcf-to-csv", "time-duration-calculator", "aspect-ratio-calculator", "ipv4-subnet-calculator",
                                  "decimal-to-fraction", "gcd-lcm-calculator", "ratio-simplifier", "iso-week-calculator"))
PLANNER, CLOCK = "/tools/world-time-planner", "/worldwide"
ROW = '.wc-row:has-text("%s")'
GUIDE = "guide"   # the guide itself, at the section being told: for steps that happen in someone else's app

SCRIPTS = {
    "export-google-calendar-to-excel": {
        "The export, step by step": [("", GUIDE), ("In Google Calendar", STEP, 1), ("Point to its name", STEP, 2), ("Under Calendar settings", STEP, 3), ("Load it into", TOOL, ICS), ("Load it into", EXAMPLE), ("set your dates", FILL, "from", "2026-01-01"),
                                     ("press Run tool", RUN), ("Download the CSV", RESULT, "Weekly planning")],
        "Choose the dates you want": [("", TOOL, ICS), ("", EXAMPLE), ("a first and last start date", SHOW, "#ft-from"), ("Set the first and last", FILL, "from", "2026-01-05"),
                                      ("for the period", FILL, "to", "2026-01-31"), ("Keep Detailed", SHOW, "#ft-format"), ("Press Run tool", RUN), ("check the output", RESULT, "2026-01-26")],
        "What happens to repeating events": [("", TOOL, ICS), ("", EXAMPLE), ("one entry with a rule", SHOW, "#ft-input"), ("The converter writes", RUN), ("leaves out the dates", RESULT, "2026-01-19")],
        "Open the CSV in Excel": [("", TOOL, ICS), ("", EXAMPLE), ("", RUN), ("Each event becomes", RESULT, "Weekly planning"), ("Use the world time planner", TOOL, PLANNER),
                                  ("to see what that hour", RUN), ("where you live", RESULT, "Johannesburg")],
    },
    "convert-vcf-to-csv": {
        "Get all your contacts in one file": [("", GUIDE), ("For any other VCF file", TOOL, VCF)],
        "Steps to convert the file": [("", TOOL, VCF), ("or paste its text", EXAMPLE), ("Leave the spreadsheet formula", SHOW, "#ft-safe"), ("Press Run tool", RUN), ("Download the CSV", RESULT, "Mina Example")],
        "Two phone numbers for one person": [("", TOOL, VCF), ("", EXAMPLE), ("The converter keeps both", RUN), ("adding numbered columns", RESULT, "EMAIL_2")],
        "Keep the zeros in phone numbers": [("", GUIDE), ("If your spreadsheet expects", TOOL, "/tools/csv-delimiter-converter"), ("run the result", EXAMPLE), ("CSV delimiter converter first", RUN)],
    },
    "calculate-hours-worked": {
        "A day shift, step by step": [("", TOOL, DURATION), ("from 8:30", FILL, "start", "2026-12-21T08:30:00Z"), ("Add the minutes", FILL, "end", "2026-12-21T17:15:00Z"),
                                      ("Check the shift length", RUN), ("in the time duration", RESULT, "8 hours, 45 minutes")],
        "Turn minutes into decimal hours": [("", TOOL, DURATION), ("", FILL, "start", "2026-12-21T08:30:00Z"), ("", FILL, "end", "2026-12-21T17:15:00Z"), ("So 8 hours", RUN), ("is 8.75", RESULT, "8.75")],
        "Night shifts that pass midnight": [("", TOOL, DURATION), ("type the start", FILL, "start", "2026-12-21T22:00:00Z"), ("Type the finish", FILL, "end", "2026-12-22T06:30:00Z"),
                                            ("Press Calculate duration", RUN), ("read 8.5", RESULT, "8.5")],
        "The night the clocks change": [("", TOOL, PLANNER), ("", PICK, "world-start-zone", "Europe/London"), ("", PICK, "world-end-zone", "Europe/London"), ("", FILL, "world-start-date", "2027-03-27"),
                                        ("", FILL, "world-start-time", "22:00:00"), ("", FILL, "world-end-date", "2027-03-28"), ("", FILL, "world-end-time", "06:00:00"),
                                        ("The world time planner", RUN), ("counts the hours", RESULT, "7")],
    },
    "calculate-aspect-ratio": {
        "A full HD video, step by step": [("", TOOL, RATIO), ("is 1920 pixels", FILL, "width", "1920"), ("1080 high", FILL, "height", "1080"), ("The aspect ratio is", RUN), ("The aspect ratio is", RESULT, "16:9")],
        "Resize without stretching": [("", TOOL, RATIO), ("A 4032 by", FILL, "width", "4032"), ("3024 phone", FILL, "height", "3024"), ("Choose New width", FILL, "target", "1200"), ("press Calculate", RUN),
                                      ("Use the matching height", RESULT, "900")],
        "Common shapes worth knowing": [("", TOOL, RATIO), ("A 1080 by", FILL, "width", "1080"), ("1350 portrait", FILL, "height", "1350"), ("is 4:5", RUN), ("is 4:5", RESULT, "4:5")],
        "Printing the picture": [("", TOOL, "/tools/dpi-print-calculator"), ("At 300 pixels", FILL, "dpi", "300"), ("a 3000 by", FILL, "width", "3000"), ("2400 image", FILL, "height", "2400"), ("makes a 10", RUN),
                                 ("by 8 inch", RESULT, "10")],
    },
    "calculate-subnet-mask": {
        "A /26 network, step by step": [("", TOOL, SUBNET), ("Fill whole groups", FILL, "value", "192.168.1.0/26"), ("so the mask is", RUN), ("so the mask is", RESULT, "255.255.255.192")],
        "Find the network range": [("", TOOL, SUBNET), ("Type 192.168.1.130/26", FILL, "value", "192.168.1.130/26"), ("Press Calculate subnet", RUN), ("to see the network", RESULT, "192.168.1.129 – 192.168.1.190")],
        "Pick a mask for the devices you have": [("", TOOL, SUBNET), ("A /26 has", FILL, "value", "192.168.1.0/26"), ("so 62 are free", RUN), ("so 62 are free", RESULT, "hosts: 62"),
                                                 ("because /27", FILL, "value", "192.168.1.0/27"), ("Test a few sizes", RUN), ("Test a few sizes", RESULT, "hosts: 30")],
        "Make sure two subnets do not clash": [("", TOOL, "/tools/cidr-overlap"), ("Put both networks", FILL, "a", "192.168.1.0/26"), ("CIDR overlap checker", FILL, "b", "192.168.1.64/26"), ("It shows that", RUN),
                                               ("sit side by side", RESULT, "Overlap: no")],
    },
    "convert-decimal-to-fraction": {
        "0.375 step by step": [("", TOOL, FRACTION), ("Count the decimal places", FILL, "value", "0.375"), ("Divide both by 125", RUN), ("and you have", RESULT, "3/8")],
        "Decimals bigger than one": [("", TOOL, FRACTION), ("For 2.4", FILL, "value", "2.4"), ("The answer is", RUN), ("The answer is", RESULT, "2 2/5")],
        "Repeating decimals need a different trick": [("", TOOL, FRACTION), ("If you enter 0.3333", FILL, "value", "0.3333"), ("the fraction tool", RUN), ("correctly answers", RESULT, "3333/10000")],
        "Simplifying larger numbers": [("", TOOL, GCD), ("Enter the top", FILL, "value", "375, 1000"), ("For 375", RUN), ("it returns 125", RESULT, "divisor: 125")],
    },
    "find-gcd-and-lcm": {
        "48 and 180, step by step": [("", TOOL, GCD), ("Divide 180 by 48", FILL, "value", "48, 180"), ("so 12 is the GCD", RUN), ("so 12 is the GCD", RESULT, "divisor: 12")],
        "Three numbers or more": [("", TOOL, GCD), ("take a list", FILL, "value", "12, 18, 30"), ("For 12, 18", RUN), ("it gives a GCD", RESULT, "divisor: 6")],
        "The prime factor method": [("", TOOL, GCD), ("48 is 2", FILL, "value", "48, 180"), ("That makes 720", RUN), ("the same answer", RESULT, "multiple: 720")],
        "Using the GCD to simplify": [("", TOOL, SIMPLIFY), ("", FILL, "a", "48"), ("", FILL, "b", "180"), ("The ratio simplifier", RUN), ("in one step", RESULT, "4:15")],
    },
    "simplify-ratios": {
        "Flour and water, step by step": [("", TOOL, SIMPLIFY), ("uses 450 parts", FILL, "a", "450"), ("600 parts", FILL, "b", "600"), ("Type 450", RUN), ("which goes straight", RESULT, "3:4")],
        "When the ratio has decimals": [("", TOOL, SIMPLIFY), ("Start with 1.5", FILL, "a", "1.5"), ("multiply both sides", FILL, "b", "2.25"), ("press Simplify ratio", RUN), ("to check", RESULT, "2:3")],
        "Fractions and three-part ratios": [("", TOOL, GCD), ("For 12:18:30", FILL, "value", "12, 18, 30"), ("says all three", RUN), ("divide by 6", RESULT, "divisor: 6")],
        "Share an amount in a given ratio": [("", TOOL, SIMPLIFY), ("Put 75", FILL, "a", "75"), ("and 125 back", FILL, "b", "125"), ("If it returns", RUN), ("If it returns", RESULT, "3:5")],
    },
    "find-week-number-of-a-date": {
        "The rule behind ISO weeks": [("", TOOL, WEEK), ("the week holding 4 January", FILL, "value", "2027-01-04"), ("The ISO week calculator", RUN), ("follows this rule", RESULT, "Week number: 1")],
        "26 December 2026, step by step": [("", TOOL, WEEK), ("choose Gregorian", SHOW, "[name=mode]"), ("Type the date", FILL, "value", "2026-12-26"), ("Press Convert", RUN), ("to see week 52", RESULT, "Week number: 52")],
        "Why New Year looks wrong": [("", TOOL, WEEK), ("1 January 2027", FILL, "value", "2027-01-01"), ("That makes it", RUN), ("week 53", RESULT, "Week number: 53")],
        "Work it out on paper": [("", TOOL, WEEK), ("For 26 December", FILL, "value", "2026-12-26"), ("and the sum gives", RUN), ("and the sum gives", RESULT, "Week number: 52"),
                                 ("Dates stored by Excel", TOOL, "/tools/excel-date-converter"), ("can be read", RUN), ("Excel date converter", RESULT, "2026")],
    },
    "convert-time-zones": {
        "Go through UTC every time": [("", TOOL, CLOCK), ("In January", "day", "2027-01-12"), ("So 15:00", "hour", 15), ("08:00 in New York", SHOW, ROW % "New York")],
        "A video call, step by step": [("", TOOL, CLOCK), ("add the cities", "city", "Kolkata"), ("Pick the day", "day", "2027-01-12"), ("then move", "hour", 9), ("until the hour", "hour", 15), ("Use Copy times", SHOW, "[data-wc-copy]")],
        "Watch the date as well as the hour": [("", TOOL, CLOCK), ("On Tuesday", "day", "2027-01-12"), ("13:00 UTC", "hour", 15), ("start of Wednesday", SHOW, ROW % "Sydney"), ("India adds", "city", "Kolkata"),
                                               ("The same moment", SHOW, ROW % "Kolkata")],
        "The weeks when clocks move": [("", TOOL, PLANNER), ("In 2027", FILL, "world-start-date", "2027-03-20"), ("and the United Kingdom", FILL, "world-end-date", "2027-03-20"),
                                       ("Between those dates", RUN), ("London is 4", RESULT, "London")],
    },
}

CURSOR = """zoom => { document.documentElement.style.zoom = zoom; const put = () => { if (document.getElementById('demo-cursor')) return;
  const c = document.createElement('div'); c.id = 'demo-cursor'; c.setAttribute('aria-hidden', 'true');
  c.innerHTML = '<svg width="34" height="34" viewBox="0 0 24 24"><path d="M4 2l15 12-7 .8L8.500 21z" fill="#0a1322" stroke="#fff" stroke-width="1.8" stroke-linejoin="round"/></svg>';
  c.style.cssText = 'position:fixed;left:60%;top:60%;z-index:2147483647;pointer-events:none;transition:left .45s ease,top .45s ease,transform .12s';
  document.body.append(c); }; document.body ? put() : addEventListener('DOMContentLoaded', put); }"""


def script_for(url, heading, page_path):
    """The actions for one section. A guide without a script of its own still shows its tool working on the site's example."""
    own = SCRIPTS.get(url.rstrip("/").rsplit("/", 1)[-1], {}).get(heading)
    if own is None and page_path.startswith("/tools/"):
        return [("", TOOL, page_path), ("", EXAMPLE), ("", RUN), ("", RESULT, "")]
    return own


def schedule(script, narration):
    """[(seconds, action)] : each action at its cue's first word, in order; a cue the narration lacks follows the action before it."""
    spoken, planned, at = " ".join(narration.split()), [], 0.0
    for cue, *action in script:
        found = spoken.find(cue) if cue else -1
        if found >= 0:
            at = max(at, len(spoken[:found].split()) / PACE)
        planned.append((at, action))
    return planned


class ToolDemo:
    """Uses the site's real controls at a pace people can follow, with a visible pointer."""

    def __init__(self, page, origin, guide, zoom=1.0):
        self.page, self.origin, self.guide, self.zoom, self.cities = page, origin, guide, zoom, set()

    def open(self, path, heading=""):
        address = self.guide if path == GUIDE else self.origin + path
        if self.page.url.split("#")[0].split("?")[0] != address:
            response = self.page.goto(address, wait_until="load", timeout=45000)
            if not response or not response.ok:
                raise ValueError(f"A page the guide shows did not load: {address}")
            self.cities = set()
        self.page.evaluate(CURSOR, self.zoom)
        title = self.page.locator("h1").first
        title.wait_for(state="visible", timeout=30000)
        place = self.page.locator("article h2", has_text=heading).first if path == GUIDE and heading else title
        self.center(place, 0.14, jump=True)

    def center(self, locator, share=0.34, jump=False):
        locator.wait_for(state="visible", timeout=15000)
        box = locator.bounding_box()
        self.page.evaluate("([by, jump]) => window.scrollBy({top: by, behavior: jump ? 'instant' : 'smooth'})",
                           [box["y"] - self.page.viewport_size["height"] * share, jump])
        self.page.wait_for_timeout(250 if jump else 650)

    def point(self, locator, share=0.34, aside=False):
        box = locator.bounding_box()
        height = self.page.viewport_size["height"]
        if not box or box["y"] < height * 0.12 or box["y"] + min(box["height"], 120) > height * 0.8:
            self.center(locator, share)
            box = locator.bounding_box()
        self.page.evaluate("([x, y]) => { const c = document.getElementById('demo-cursor'); if (c) { c.style.left = x + 'px'; c.style.top = y + 'px'; } }",
                           [(box["x"] + (box["width"] * 0.88 if aside else min(box["width"] * 0.6, 260))) / self.zoom, (box["y"] + min(box["height"] * 0.6, 60)) / self.zoom])
        self.page.wait_for_timeout(480)

    def press(self, locator):
        self.point(locator)
        self.page.evaluate("() => { const c = document.getElementById('demo-cursor'); if (c) { c.style.transform = 'scale(.8)'; setTimeout(() => c.style.transform = '', 160); } }")
        locator.click(timeout=15000)

    def field(self, name):
        return self.page.locator(f'main [name="{name}"], main #ft-{name}').first

    def act(self, action, heading):
        kind, *values = action
        page = self.page
        if kind in (TOOL, GUIDE):
            self.open(values[0] if values else GUIDE, heading)
        elif kind == SHOW:
            self.point(page.locator(values[0]).first)
        elif kind == STEP:   # the pointer follows the guide's own numbered steps
            self.point(page.locator("article h2", has_text=heading).first.locator(f"xpath=following-sibling::ol[1]/li[{values[0]}]"))
        elif kind == FILL:
            box = self.field(values[0])
            self.point(box)
            if box.get_attribute("type") in ("date", "time", "month"):
                box.fill(values[1])
            else:
                box.click()
                box.fill("")
                box.press_sequentially(values[1], delay=45)
        elif kind == PICK:
            box = self.field(values[0])
            self.point(box)
            box.select_option(values[1])
        elif kind == EXAMPLE:   # the calculators already hold an example; the file tools load theirs
            button = page.locator("[data-example]").first
            if button.count():
                self.press(button)
        elif kind == RUN:
            button = page.locator("[data-basic-run], [data-run], [data-world-time-run]").first
            if button.count():
                self.press(button)
        elif kind == RESULT:
            self.result(values[0])
        elif kind == "city" and values[0] not in self.cities:
            box = page.locator("[data-wc-add-input]")
            self.point(box)
            box.press_sequentially(values[0], delay=60)
            option = page.locator("#wc-options [role=option]", has_text=values[0]).first
            option.wait_for(state="visible", timeout=15000)
            self.press(option)
            page.locator(".wc-name", has_text=values[0]).first.wait_for(state="visible", timeout=10000)
            self.cities.add(values[0])
        elif kind == "day":
            box = page.locator("[data-wc-date]")
            self.point(box)
            box.fill(values[0])
        elif kind == "hour":
            box = page.locator("[data-wc-slider]")
            self.point(box)
            goal = values[0] * 4
            for _ in range(24):
                now = int(box.input_value())
                if now == goal:
                    break
                step = max(1, abs(goal - now) // 3)
                box.evaluate("(e, v) => { e.value = v; e.dispatchEvent(new Event('input', {bubbles: true})); }", now + (step if goal > now else -step))
                page.wait_for_timeout(70)

    def result(self, expected):
        page = self.page
        output = page.locator("[data-basic-output], #ft-output, [data-world-time-result]").first
        if not output.count():
            return
        output.wait_for(state="visible", timeout=15000)
        words = output.evaluate("e => e.value ?? e.innerText")
        if not words.strip() or expected not in words:
            raise ValueError(f"The tool on {page.url} did not show {expected!r}: {words[:120]!r}")
        self.center(output, 0.22)
        self.point(output, 0.22, aside=True)   # beside the answer, not on it

    def tell(self, script, heading, narration):
        """Act each step at its cue, then hold until the words are over. Returns when the scene is complete."""
        began = time.monotonic()
        for at, action in schedule(script, narration):
            wait = at - (time.monotonic() - began)
            if wait > 0:
                self.page.wait_for_timeout(wait * 1000)
            self.act(action, heading)
        left = len(narration.split()) / PACE - (time.monotonic() - began)
        self.page.wait_for_timeout(max(left, 1.2) * 1000)
