"""What happens on screen while a Contifield how-to guide is told: the tool is used, with the guide's own example.

The first render (26 Dec 2026) only scrolled down each tool's page, so nobody saw a value typed or a result appear.
A guide's script is guide_scripts/<slug>.json (how to write one: docs/GUIDES.md in the contifield repository), a list of (cue, action, ...): the action happens when the narration reaches the cue's words. Every result is
checked before the recording counts, so a video never shows an error or a different answer from the one being told.
"""

import json
import time
from pathlib import Path

TOOL, SHOW, FILL, PICK, RUN, EXAMPLE, RESULT, STEP = "tool", "show", "fill", "pick", "run", "example", "result", "step"
RUNS = "[data-basic-run], [data-run], [data-world-time-run], [data-specialist-tool] button.button:not(.secondary)"
OUTPUTS = ("[data-basic-output], #ft-output, [data-world-time-result], [data-stat-report], [data-fh-result], [data-eng-output], "
           "[data-science-output]")
ZOOM = {"short": 1.5, "video": 1.25}   # the page itself is enlarged, so its text stays sharp and can be read on a phone
PACE = 2.2   # words a second: slower than the narrator, so the renderer only ever shortens a scene and keeps it in step

GUIDE = "guide"   # the guide itself, at the section being told: for steps that happen in someone else's app
SCRIPTS = Path(__file__).with_name("guide_scripts")   # one <slug>.json per guide: {heading: [[cue, action, ...], ...]}

# Runs before a page draws: it stays blank until it is enlarged and scrolled into place, so no advert or small text flashes by.
# Set as properties, because the site's security policy refuses an added style sheet.
ARRIVE = """(() => { const hold = () => { const root = document.documentElement; if (!root) return requestAnimationFrame(hold);
  root.style.zoom = ZOOM; root.style.visibility = 'hidden'; setTimeout(() => root.style.visibility = '', 9000); }; hold(); })()"""
READY = "() => { document.documentElement.style.visibility = ''; return Number(getComputedStyle(document.documentElement).zoom); }"
CURSOR = """() => { if (document.getElementById('demo-cursor')) return;
  const c = document.createElement('div'); c.id = 'demo-cursor'; c.setAttribute('aria-hidden', 'true');
  c.innerHTML = '<svg width="34" height="34" viewBox="0 0 24 24"><path d="M4 2l15 12-7 .8L8.500 21z" fill="#0a1322" stroke="#fff" stroke-width="1.8" stroke-linejoin="round"/></svg>';
  c.style.cssText = 'position:fixed;left:60%;top:60%;z-index:2147483647;pointer-events:none;transition:left .45s ease,top .45s ease,transform .12s';
  document.body.append(c); }"""
PROBLEMS = "main [role=alert], main .notice.warning, main [data-basic-error], main [aria-invalid=true]"


def scripts(url):
    path = SCRIPTS / (url.rstrip("/").rsplit("/", 1)[-1] + ".json")
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def script_faults(url, plan):
    """Why this guide's videos would fall below the standard; an empty list means every told section uses its tool."""
    own, faults, answers = scripts(url), [], 0
    if not own:
        return ["it has no screen script yet (guide_scripts)"]
    for kind in ("video", "short"):
        for beat in plan[kind]["beats"][1:]:
            script, told = own.get(beat["heading"]), " ".join(beat["narration"].split())
            if not script or script[0][0] != "" or script[0][1] not in (TOOL, GUIDE):
                faults.append(f"{beat['heading']!r} has no script that opens a page")
                continue
            faults += [f"{beat['heading']!r}: nobody says {cue!r}" for cue, *_ in script if cue and cue not in told]
            shown = sum(action[0] in (RESULT, "hour") for _, *action in script)
            answers += kind == "video" and shown > 0
            if kind == "short" and not shown:
                faults.append(f"the Short's section {beat['heading']!r} never shows a result")
    if answers < 3:
        faults.append(f"only {answers} sections show a result, not 3")
    return faults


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
        page.add_init_script(ARRIVE.replace("ZOOM", str(zoom)))

    def open(self, path, heading=""):
        address = self.guide if path == GUIDE else self.origin + path
        if self.page.url.split("#")[0].split("?")[0] != address:
            response = self.page.goto(address, wait_until="domcontentloaded", timeout=45000)
            if not response or not response.ok:
                raise ValueError(f"A page the guide shows did not load: {address}")
            self.cities = set()
            self.page.wait_for_load_state("load", timeout=30000)
        self.page.evaluate(CURSOR)
        title = self.page.locator("h1").first
        title.wait_for(state="attached", timeout=30000)
        place = self.page.locator("article h2", has_text=heading).first if path == GUIDE and heading else title
        self.center(place, 0.14, jump=True)
        if self.page.evaluate(READY) != self.zoom:
            raise ValueError(f"{address} could not be enlarged, so its text is too small for a phone")

    def center(self, locator, share=0.34, jump=False):
        box = locator.bounding_box(timeout=15000) if hasattr(locator, "first") else locator.bounding_box()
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
            button = page.locator(RUNS).first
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
        output = page.locator(OUTPUTS).first
        output.wait_for(state="visible", timeout=15000)
        for _ in range(40):   # some tools work out the answer a moment after the click
            words = " ".join(output.evaluate("e => e.value ?? e.innerText").split())
            if expected in words:
                break
            page.wait_for_timeout(100)
        if not expected or expected not in words:
            raise ValueError(f"The tool on {page.url} did not show {expected!r}: {words[:120]!r}")
        if wrong := [text for text in page.locator(PROBLEMS).all_inner_texts() if text.strip()]:
            raise ValueError(f"The tool on {page.url} shows a problem: {wrong[0][:120]!r}")
        self.center(output, 0.22)
        # The exact line being told must be on screen: a table's answer can sit far below the first row of results.
        found = output.evaluate_handle("""(e, want) => { if (e.value !== undefined) return e; const flat = x => x.innerText.replace(/\\s+/g, ' ');
          let at = e; for (let next = e; next; ) { at = next; next = [...at.children].find(x => x.innerText && flat(x).includes(want)); } return at; }""", expected).as_element()
        box = found.bounding_box()
        if box and box["y"] + min(box["height"], 60) > page.viewport_size["height"] * 0.8:
            self.center(found, 0.4)
        self.point(found if box and box["height"] < 200 else output, 0.4, aside=True)   # beside the answer, not on it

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
