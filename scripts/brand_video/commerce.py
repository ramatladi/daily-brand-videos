"""TenthCommerce channel items in four rotating themes (Review, Compare, Pairings, Spec Decoder), each
backed by a live browser walk through the exact listings it talks about."""

import argparse
import json
import os
import re
import time
from datetime import date
from pathlib import Path
from textwrap import shorten
from urllib.parse import urljoin, urlsplit

from scripts.edition_video.render import SIZES

from scripts.v3.shortlinks import posted as already_posted

from .editorial import editorial_cut


SITE = "https://tenthcommerce.com"
PRODUCT = re.compile(r"/p/[a-z\d]+(?:-[a-z\d]+)*/?\Z")
FEATURED = SITE + "/p/dell-pro-16-plus-intel-core-ultra-5-236v-notebook-bto201-pb16250-emea-bto201-pb16250-emea/"
SPEC_HEADING = re.compile(r"^(?:(?:technical|product) )?specifications$", re.I)
ABOUT = re.compile(r"^about this product$", re.I)
COMPARES = re.compile(r"^how it compares$", re.I)
PAIRS = re.compile(r"^goes well with$", re.I)
FOCUS = {"specs": SPEC_HEADING, "compares": COMPARES, "pairs": PAIRS}
IDENTITY = r"[\w-]+(?:\.[\w-]+)*"


FACT_PATTERNS = (
    ("Processor", re.compile(r"\b(?:Intel\s+)?(?:Core\s+)?Ultra\s+[3579]\s+\d{3}[A-Z]{0,2}\b|\b(?:Intel\s+)?Core\s+(?:Ultra\s+[3579]\s+\d{3}[A-Z]{0,2}|i[3579][ -]\d{4,6}[A-Z]{0,2})\b|\b(?:AMD\s+)?Ryzen\s+(?:AI\s+)?[3579]\s+(?:HX\s+)?\d{3,5}[A-Z]{0,3}\b", re.I)),
    ("Memory", re.compile(r"\b\d{1,3}\s*GB\s+(?:of\s+)?(?:(?:LP)?DDR[345]X?(?:\s+RAM)?|RAM)\b|\b(?:RAM|memory)\s*:\s*\d{1,3}\s*GB\b", re.I)),
    ("Storage", re.compile(r"\b\d{1,4}(?:\.\d)?\s*(?:TB|GB)\s+(?:(?:PCIe\s+)?NVMe\s+)?(?:SSD|HDD|solid[- ]state drive|hard drive)\b|\bstorage\s*:\s*\d{1,4}(?:\.\d)?\s*(?:TB|GB)\b", re.I)),
    ("Display", re.compile(r'\b\d{1,2}(?:\.\d)?\s*(?:[”\"]|[- ]?inch(?:es)\b)(?:\s+(?:FHD|QHD|4K|WUXGA|OLED|IPS))?', re.I)),
    ("Resolution", re.compile(r"\b(?:[1-7]\d{3})\s*[×x]\s*(?:[7-9]\d{2}|[1-4]\d{3})\b", re.I)),
    ("Refresh rate", re.compile(r"\b(?:[6-9]\d|[1-5]\d{2})\s*Hz\b", re.I)),
    ("Graphics", re.compile(r"\b(?:NVIDIA\s+)?GeForce\s+RTX\s+\d{4}(?:\s+Ti)?\b|\b(?:AMD\s+)?Radeon\s+RX\s+\d{4}(?:\s+XT)?\b", re.I)),
    ("Networking", re.compile(r"\bWi[- ]?Fi\s+[567]E?\b", re.I)),
)

FIELD_NAMES = {
    "Processor": {"processor", "processor model", "CPU"},
    "Memory": {"memory", "internal memory", "installed memory", "RAM"},
    "Storage": {"storage", "total storage capacity", "total SSD capacity", "SSD capacity"},
    "Display": {"display", "display diagonal", "screen size"},
    "Resolution": {"display resolution", "resolution"},
    "Refresh rate": {"refresh rate", "maximum refresh rate"},
    "Graphics": {"graphics", "discrete graphics card model", "on-board graphics card model"},
    "Networking": {"Wi-Fi standards", "top Wi-Fi standard"},
}


USE_CASE = {
    "Processor": "Check the exact processor suffix against the applications you run. A shared brand or processor family doesn't make two listings equivalent.",
    "Memory": "Think about the browser tabs, meetings and documents you need open at the same time. Memory supports those active tasks, while the drive stores your files.",
    "Storage": "Allow space for your operating system and apps as well as local files. If you keep large project folders offline, make a quick estimate before you choose a capacity.",
    "Display": "Compare screen size with the desk space or bag you actually use. Check resolution and brightness separately if either matters to your work.",
    "Resolution": "Match a display's pixel count to the workspace you want. Think about text size and display scaling if you read or write for long periods.",
    "Refresh rate": "Check whether the device driving the screen supports the listed refresh rate at the resolution you plan to use.",
    "Graphics": "Look up this exact graphics model against your software's requirements. The model name alone doesn't tell you frame rates, temperature or fan noise.",
    "Networking": "If wireless speed matters, check whether your router supports the same standard and whether your workspace gets a strong signal.",
}


def product_url(value):
    url = urlsplit(urljoin(SITE, value))
    if url.scheme == "https" and url.netloc == "tenthcommerce.com" and PRODUCT.fullmatch(url.path):
        return SITE + url.path.rstrip("/") + "/"
    return None


def one_line(value):
    return " ".join(value.split())


STRICT = {"Graphics", "Networking"}


def extract_facts(title, about, specifications, definitions=()):
    """Match only visible, product-local text. Similar products never enter this function."""
    facts = []
    text_sources = (("Specifications", specifications), ("Product title", title), ("About this product", about))
    for label, pattern in FACT_PATTERNS:
        fields = {name.casefold() for name in FIELD_NAMES[label]}
        structured = next((one_line(value) for name, value in definitions
                           if one_line(name).rstrip(":").casefold() in fields
                           and len(one_line(value)) <= 100
                           and one_line(value).casefold() not in {"", "-", "n/a", "no", "none", "not specified"}
                           and (label not in STRICT or pattern.search(one_line(value)))), None)
        if label == "Processor" and structured and not re.search(r"[A-Za-z]{2}", structured):
            family = next((one_line(value) for name, value in definitions
                           if one_line(name).rstrip(":").casefold() == "processor family"), "")
            structured = f"{family} {structured}".strip() if family else None
        if structured:
            facts.append({"label": label, "value": structured, "evidence": "Specifications"})
        else:
            for evidence, text in text_sources:
                if match := pattern.search(one_line(text)):
                    facts.append({"label": label, "value": match.group(), "evidence": evidence})
                    break
    if len(facts) < 3:
        raise ValueError("The live listing must show at least three substantive technical specifications")
    return facts


def section_data(heading):
    return heading.evaluate(r"""heading => {
      const section = heading.closest('section, details');
      const parts = [];
      if (section && section.querySelectorAll('h1,h2,h3').length === 1) {
        parts.push(section);
      } else {
        for (let node = heading.nextElementSibling; node; node = node.nextElementSibling) {
          if (/^H[1-6]$/.test(node.tagName) || node.querySelector('h1,h2,h3')) break;
          parts.push(node);
        }
      }
      const definitions = [];
      for (const part of parts) {
        for (const term of part.querySelectorAll('dt')) {
          const definition = term.nextElementSibling;
          if (definition?.tagName === 'DD' && term.getClientRects().length && definition.getClientRects().length) {
            definitions.push([term.innerText, definition.innerText]);
          }
        }
        for (const row of part.querySelectorAll('tr')) {
          const [key, value] = row.cells;
          if (value && key.getClientRects().length && value.getClientRects().length) definitions.push([key.innerText, value.innerText]);
        }
      }
      return {text: parts.map(part => part.innerText).join('\n'), definitions};
    }""")


def product_detail(page, expected_url):
    if product_url(page.url) != expected_url:
        raise ValueError("The storefront redirected away from the selected listing")
    main = page.locator("main").first
    title = one_line(main.locator("h1").first.inner_text(timeout=15_000))
    if not title:
        raise ValueError("The listing doesn't display a product title")
    specs = main.get_by_role("heading", name=SPEC_HEADING).first
    specs.wait_for(state="visible", timeout=15_000)
    about_heading = main.get_by_role("heading", name=ABOUT).first
    about = section_data(about_heading)["text"] if about_heading.count() else ""
    specification = section_data(specs)
    facts = extract_facts(title, about, specification["text"], specification["definitions"])
    photo = main.get_by_role("img", name=title, exact=True).first
    photo.wait_for(state="visible", timeout=10_000)
    photo.scroll_into_view_if_needed()
    image = photo.evaluate("""async img => {
      await Promise.race([img.decode().catch(() => {}), new Promise(resolve => setTimeout(resolve, 8000))]);
      return img.complete && img.naturalWidth > 0 ? {selected: img.currentSrc, declared: img.src} : null;
    }""")
    if not image or urlsplit(image["selected"]).scheme != "https" or not urlsplit(image["selected"]).hostname:
        raise ValueError("The exact product photograph didn't load")
    image_id = image["declared"] if urlsplit(image["declared"]).scheme == "https" else image["selected"]
    mpn = re.search(r"\b(?:MPN|part number)\s*:?\s+(" + IDENTITY + r")", specification["text"], re.I)
    return {
        "url": expected_url, "title": title, "image": image["selected"], "image_id": image_id,
        "credit": "Product image as shown in the TenthCommerce listing",
        "facts": facts, "mpn": mpn.group(1) if mpn else None,
        "compares": linked_products(main, COMPARES, expected_url),
        "pairings": linked_products(main, PAIRS, expected_url),
    }


def open_read_more(main):
    """"How it compares" and "Goes well with" sit in a collapsed "Read more" panel."""
    main.locator("details:not([open])").evaluate_all("panels => panels.forEach(panel => { panel.open = true; })")


def linked_products(main, name, own_url):
    """Product links the store itself lists under one heading ("How it compares" or "Goes well with")."""
    open_read_more(main)
    heading = main.get_by_role("heading", name=name).first
    if not heading.count():
        return []
    found = heading.evaluate(r"""heading => {
      const level = Number(heading.tagName.slice(1)) || 3;
      const stop = node => /^H[1-6]$/.test(node.tagName) && Number(node.tagName.slice(1)) <= level;
      let start = heading;
      while (start && !start.nextElementSibling && start.parentElement && start.parentElement.tagName !== 'MAIN') start = start.parentElement;
      const items = [];
      for (let node = start.nextElementSibling; node; node = node.nextElementSibling) {
        if (stop(node) || [...node.querySelectorAll('h1,h2,h3,h4')].some(h => Number(h.tagName.slice(1)) <= level && !h.closest('a') && !h.querySelector('a'))) break;
        for (const link of node.querySelectorAll('a[href*="/p/"]')) {
          if (!link.getClientRects().length) continue;
          const item = link.closest('li, article') || link.parentElement;
          items.push({href: link.href, name: link.innerText, context: item ? item.innerText : link.innerText});
        }
      }
      return items;
    }""")
    seen, result = {own_url}, []
    for item in found:
        url = product_url(item["href"])
        name_text = one_line(item["name"])
        if url and url not in seen and name_text:
            seen.add(url)
            context = one_line(item["context"]).casefold()
            label = "spend less" if "spend less" in context else "step up" if "step up" in context else ""
            result.append({"url": url, "name": name_text, "label": label})
    return result[:6]


SPEC_START = re.compile(r"\s(?:Intel|AMD|Core|Ultra|Ryzen|i[3579]-|\d+\s*(?:GB|TB)\b|\d+(?:\.\d)?[- ]?(?:inch|in)\b|Notebook,|Desktop PC,)", re.I)


def short_name(title, width=60):
    model = title.split(",", 1)[0]
    cut = SPEC_START.search(model)
    if cut and len(model[:cut.start()].split()) >= 3:
        model = model[:cut.start()]
    model = model.strip(" -–,")
    return shorten(model, width=width, placeholder="") or model[:width]


THEMES = ("review", "compare", "pairings", "decoder")
SLOTS = {"short-morning": 0, "video": 1, "short-evening": 2}
WORDS_PER_SECOND = 2.6

# What each kind of accessory adds. Only the store's own "Goes well with" links are used, so the
# pairing itself is the store's; these lines explain the role and say what to confirm on the listing.
ROLES = (
    (re.compile(r"keyboard.{0,30}mouse|mouse.{0,30}keyboard|desktop set", re.I),
     "a keyboard and mouse", "A wireless set clears cables off the desk, and a full-size keyboard is easier on your hands over a long day."),
    (re.compile(r"\b(?:backpack|bag|sleeve|briefcase|topload|case|cover|folio)\b", re.I),
     "a bag or case", "It protects the device on the move. Check the size range on its listing against your screen size."),
    (re.compile(r"\b(?:dock|docking|hub|port replicator)\b", re.I),
     "a dock", "One cable gives you external displays, wired network, extra USB ports and charging at your desk. Confirm your device's ports support the dock's connection type."),
    (re.compile(r"\b(?:mouse|mice)\b", re.I),
     "a mouse", "A proper mouse is easier on your wrist than a trackpad over a long day, and it frees up desk space when it's wireless."),
    (re.compile(r"\b(?:keyboard)\b", re.I),
     "a keyboard", "A full-size keyboard lets you raise the screen to eye level on a stand and still type comfortably."),
    (re.compile(r"\b(?:headset|headphones?|earbuds?|speakerphone)\b", re.I),
     "a headset", "Better audio for calls and meetings, and noise control when you need to focus."),
    (re.compile(r"\b(?:webcam|camera)\b", re.I),
     "a webcam", "A separate camera can sit at eye level on top of an external monitor for video calls."),
    (re.compile(r"\b(?:monitor|display)\b", re.I),
     "a monitor", "A second, larger screen gives you room for side-by-side work. Match the monitor's inputs to the ports you have."),
    (re.compile(r"\b(?:ups|surge|power bank|battery)\b", re.I),
     "backup power", "It keeps you working through short power cuts and gives you time to save and shut down safely."),
    (re.compile(r"\b(?:charger|adapter|power supply)\b", re.I),
     "a spare charger", "A second charger can live in your bag so the main one stays at your desk."),
    (re.compile(r"\b(?:ssd|hard drive|hdd|flash drive|memory card|microsd)\b", re.I),
     "extra storage", "Extra storage holds backups and large files. Check the interface and form factor on its listing."),
    (re.compile(r"\b(?:pen|stylus)\b", re.I),
     "a pen", "A pen turns the screen into a notepad and sketchbook. Check that it's listed as compatible with your model."),
    (re.compile(r"\b(?:printer|toner|ink)\b", re.I),
     "printing", "Printing for documents and labels. Check the cartridge or toner it uses."),
)

# Plain-language explanations of common specifications, for the Spec Decoder theme.
DECODE = (
    ("Processor", re.compile(r"\bUltra\s+[3579]\s+\d{3}V\b", re.I), "the Core Ultra V-series chip",
     "Intel's Core Ultra chips combine the processor, graphics and an NPU, a small engine built for AI features, on one chip. The V series is designed for thin, efficient laptops, and its memory sits right on the chip package, which saves power. The trade-off is that the memory can't be upgraded later, so choose the amount you need now."),
    ("Processor", re.compile(r"\bUltra\s+[3579]\s+\d{3}HX\b", re.I), "the HX processor",
     "The HX suffix marks Intel's highest-performance laptop chips. They draw more power to sustain heavy loads like gaming, 3D and big compiles, so expect a larger cooling system and a bigger charger."),
    ("Processor", re.compile(r"\bUltra\s+[3579]\s+\d{3}H\b", re.I), "the H-series processor",
     "The H suffix marks Intel's performance laptop chips. They have more cores and higher power limits than the low-power U series, which helps with heavy multitasking, code builds and creative apps."),
    ("Processor", re.compile(r"\bUltra\s+[3579]\s+\d{3}U\b", re.I), "the U-series processor",
     "The U suffix marks Intel's low-power laptop chips. They're tuned for long battery life and quiet running in everyday office work, rather than sustained heavy loads."),
    ("Processor", re.compile(r"\bRyzen\s+AI\b", re.I), "the Ryzen AI processor",
     "AMD's Ryzen AI chips put the processor, graphics and an NPU, a dedicated engine for AI features, on one chip, so tasks like background blur and live captions use less battery."),
    ("Processor", re.compile(r"\bUltra\s+[3579]\b", re.I), "the Core Ultra processor",
     "Intel's Core Ultra name means the chip includes an NPU, a small engine for AI features, alongside the main processor and graphics. The number after Ultra, five, seven or nine, tells you where it sits in the range."),
    ("Memory", re.compile(r"\bLPDDR5X?\b", re.I), "LPDDR5X memory",
     "LP stands for low power. This memory is soldered to the board, which saves power and space, but it can't be upgraded later. Buy the capacity you'll need for the life of the machine."),
    ("Memory", re.compile(r"\bDDR5\b", re.I), "DDR5 memory",
     "DDR5 is the current generation of system memory. On many machines it sits in slots you can upgrade, so check the listing or the manual if you might add more later."),
    ("Memory", re.compile(r"\b\d+\s*GB\b", re.I), "the memory size",
     "Memory is the workspace for everything open right now: browser tabs, meetings, spreadsheets. Sixteen gigabytes suits everyday office work, while thirty-two or more helps with heavy multitasking, large datasets and creative apps."),
    ("Storage", re.compile(r"\bNVMe\b", re.I), "the NVMe drive",
     "NVMe drives talk to the processor over PCI Express lanes, which makes them several times faster than older SATA drives. You notice it when booting, opening big files and installing apps."),
    ("Storage", re.compile(r"\d\s*(?:TB|GB)\b", re.I), "the storage capacity",
     "Storage is where your files, apps and operating system live. The system and updates take a share first, so leave headroom. If you work offline with large projects, size up, or plan for an external drive."),
    ("Display", re.compile(r"\bOLED\b", re.I), "the OLED screen",
     "On an OLED screen every pixel makes its own light, so blacks are truly black and contrast is very high. It's excellent for photos and video."),
    ("Display", re.compile(r"\d", re.I), "the screen size",
     "Screen size is measured diagonally. Larger screens give you room for two windows side by side, while smaller ones make the machine lighter and easier to carry every day."),
    ("Resolution", re.compile(r"\d", re.I), "the resolution",
     "Resolution is the number of pixels across and down. More pixels make text sharper and give you more workspace, but they also ask more of the graphics and the battery."),
    ("Refresh rate", re.compile(r"\d", re.I), "the refresh rate",
     "Refresh rate is how many times a second the screen redraws. Sixty hertz is standard; a hundred and twenty or more makes scrolling and games look smoother."),
    ("Graphics", re.compile(r"\bRTX\b", re.I), "the RTX graphics",
     "A dedicated RTX graphics card has its own memory and processing power for games, 3D, video editing and many AI tools. It also uses more power, so battery life is usually shorter under load."),
    ("Networking", re.compile(r"\bWi[- ]?Fi\s*7\b", re.I), "Wi-Fi 7",
     "Wi-Fi 7 is the newest wireless standard. It can use wider channels and several bands at once, but you only get the full benefit with a Wi-Fi 7 router."),
    ("Networking", re.compile(r"\bWi[- ]?Fi\s*6E\b", re.I), "Wi-Fi 6E",
     "Wi-Fi 6E adds the six gigahertz band, which is usually less crowded than older bands. You need a 6E router to use it."),
)


def role_of(name):
    for pattern, role, reason in ROLES:
        if pattern.search(name):
            return role, reason
    return "an add-on", "Check its listing to confirm it works with your exact model."


def decodable(facts):
    out, used = [], set()
    for fact in facts:
        for label, pattern, term, text in DECODE:
            if fact["label"] == label and label not in used and pattern.search(fact["value"]):
                out.append({**fact, "term": term, "explain": text})
                used.add(label)
                break
    return out


def theme_for(day, slot):
    """Three different themes a day; over four days every theme appears in every slot."""
    return THEMES[(day.toordinal() * 3 + SLOTS[slot]) % len(THEMES)]


def beat(stop, url, focus, narration, **evidence):
    return {"heading": stop, "narration": narration, "action": stop, "evidence": {"url": url, "focus": focus, **evidence}}


def number(beats):
    for index, item in enumerate(beats):
        item["action"] = f"b{index:02}-{item['evidence']['focus']}"
    return beats


def last_sentences(text, count):
    """The end of an explanation, where the advice is; a Short has no room for the whole of it."""
    return " ".join(re.split(r"(?<=[.!?])\s+", text)[-count:])


def first_sentence(text):
    return re.split(r"(?<=[.!?])\s+", text)[0]


def short_review(source):
    """One Short, one spec: what it is, and what to do about it."""
    name, url, fact = short_name(source["title"]), source["url"], source["facts"][0]
    label = fact["label"].lower()
    beats = [beat("top", url, "top", f"Before you buy the {name}, check one line: the {label}."),
             beat("spec", url, "specs", f"This one lists {fact['value']}. {USE_CASE[fact['label']]}", fact=fact),
             beat("close", url, "top", "If it doesn't match how you work, keep looking.")]
    return (f"{name}: Check the {fact['label']} First", f"One spec to check before you buy the {name}, read from its live TenthCommerce listing.",
            beats, (f"Spec covered\n• {fact['label']}: {fact['value']}",), [name, "review", "laptop review"])


def short_compare(source, rival, shared):
    """One Short, one difference. The names are long, so they are said once."""
    a, b = short_name(source["title"]), short_name(rival["title"], 50)
    fa, fb = next(((x, y) for x, y in shared if one_line(x["value"]).casefold() != one_line(y["value"]).casefold()), shared[0])
    label = fa["label"].lower()
    if one_line(fa["value"]).casefold() == one_line(fb["value"]).casefold():
        found, verdict = f"Both list {fa['value']}.", "On this spec they match, so compare price, stock and the rest of the listing."
    else:
        found = f"The first lists {fa['value']}. The second lists {fb['value']}. {first_sentence(USE_CASE[fa['label']])}"
        verdict = {"spend less": "The store lists the second as the one that costs less. If the first one's " + label + " won't change your day, keep the money.",
                   "step up": "The store lists the second as the step up. Pay for it only if its " + label + " helps the work you do."}.get(
                       rival.get("label"), f"Pick the {label} that fits the work you do.")
    beats = [beat("top", source["url"], "top", f"{a}, or {b}? Look at the {label} first."),
             beat("versus", source["url"], "specs", found, a=fa, b=fb),
             beat("verdict", rival["url"], "top", verdict)]
    return (f"{a} vs {b}", f"{a} and {b}: one spec compared, using both live TenthCommerce listings.", beats,
            (f"Head to head\n• {fa['label']}: {fa['value']} vs {fb['value']}", f"Compared with: {rival['title']}\n{rival['url']}"),
            [a, b, "comparison", "vs"])


def short_pairing(source, pair):
    name, url = short_name(source["title"]), source["url"]
    role, reason = role_of(pair["title"])
    beats = [beat("top", url, "top", f"Got the {name}? The store pairs it with {role}."),
             beat("pairing", pair["url"], "top", f"It's the {short_name(pair['title'], 50)}. {reason}", item=pair["url"]),
             beat("close", url, "top", "You don't need it on day one. Add it when you feel the gap.")]
    return (f"{name}: One Thing to Pair It With", f"One accessory TenthCommerce pairs with the {name}, and what it adds.", beats,
            (f"Paired on the listing\n• {pair['title']}\n  {pair['url']}",), [name, "accessories", "desk setup", "what to buy with"])


def review_cut(source, kind, extras):
    if kind == "short":
        return short_review(source)
    name, url, facts = short_name(source["title"]), source["url"], source["facts"]
    count = 5
    beats = [beat("top", url, "top", f"Here's a TenthCommerce review of the {name}: what's actually in this configuration, and what it means for you.")]
    for fact in facts[:count]:
        beats.append(beat("spec", url, "specs", f"{fact['label']}: {fact['value']}. {USE_CASE[fact['label']]}", fact=fact))
    pair = extras.get("pairings", [])[:1]
    if pair:
        role, reason = role_of(pair[0]["title"])
        beats.append(beat("pair", url, "pairs", f"If it's on your list, the store pairs it with {role}, the {short_name(pair[0]['title'], 50)}. {reason}"))
    if kind == "video":   # Shorts have returned already
        identity = f" Use part number {source['mpn']} when you compare listings." if source.get("mpn") else ""
        beats.append(beat("close", url, "top", "Bottom line: check each of these against how you'll actually use it, and don't pay for specs you won't need." + identity))
    title = f"{name} Review: The Specs That Matter" if kind == "video" else f"{name}: Quick Review"
    summary = (f"A spec-by-spec review of the {name}, straight from its live TenthCommerce listing." if kind == "video"
               else f"The {name} in under a minute: {len(facts[:count])} specs to check on its TenthCommerce listing.")
    details = ("Specs covered\n" + "\n".join(f"• {f['label']}: {f['value']}" for f in facts[:count]),)
    return title, summary, beats, details, [name, "review", "laptop review"]


def compare_cut(source, kind, extras):
    rival = extras["rival"]
    a, b = short_name(source["title"]), short_name(rival["title"], 50)
    label = rival.get("label") or "alternative"
    framing = {"spend less": "the option that costs less", "step up": "the step-up option"}.get(label, "an alternative")
    shared = [(fa, next(fb for fb in rival["facts"] if fb["label"] == fa["label"]))
              for fa in source["facts"] if any(fb["label"] == fa["label"] for fb in rival["facts"])]
    if kind == "short":
        return short_compare(source, rival, shared)
    shared = shared[:4]
    beats = [beat("top", source["url"], "top", f"The {a} or the {b}? On TenthCommerce, the store lists the {b} as {framing}. Here's how the two line up."),
             beat("compares", source["url"], "compares", f"You'll find it under How it compares on the {a} listing.")]
    for index, (fa, fb) in enumerate(shared):
        same = one_line(fa["value"]).casefold() == one_line(fb["value"]).casefold()
        line = (f"{fa['label']}: both list {fa['value']}." if same else
                f"{fa['label']}: the {a} lists {fa['value']}, while the {b} lists {fb['value']}. {USE_CASE[fa['label']]}")
        where = (source["url"], "specs") if index % 2 == 0 else (rival["url"], "specs")
        beats.append(beat("versus", *where, line, a=fa, b=fb))
    differences = [fa["label"].lower() for fa, fb in shared if one_line(fa["value"]).casefold() != one_line(fb["value"]).casefold()]
    verdict = ((f"So the real difference is the {differences[0]}." if len(differences) == 1 else
                f"So the real differences are the {differences[0]} and the {differences[1]}.") if differences else
               "On these specs they match closely, so price and availability decide it.")
    beats.append(beat("verdict", rival["url"], "top", verdict + (" If that difference matters to your work, it's worth paying for; if not, keep the money." if differences else "")))
    title = f"{a} vs {b}: Which One Should You Buy?" if kind == "video" else f"{a} vs {b}"
    summary = f"{a} compared with {b}, spec by spec, using both live TenthCommerce listings."
    details = ("Head to head\n" + "\n".join(f"• {fa['label']}: {fa['value']} vs {fb['value']}" for fa, fb in shared),
               f"Compared with: {rival['title']}\n{rival['url']}")
    return title, summary, beats, details, [a, b, "comparison", "vs"]


def pairings_cut(source, kind, extras):
    if kind == "short":
        return short_pairing(source, extras["pairings"][0])
    name, url = short_name(source["title"]), source["url"]
    pairs = extras["pairings"][:4]
    roles = [role_of(p["title"]) for p in pairs]
    listed = ", ".join(role for role, _ in roles[:-1]) + (f" and {roles[-1][0]}" if len(roles) > 1 else roles[0][0])
    beats = [beat("top", url, "top", f"Just got the {name}? Here's what TenthCommerce pairs it with, and what each one adds."),
             beat("pairs", url, "pairs", f"Under Goes well with, the listing picks {listed}.")]
    for pair, (role, reason) in zip(pairs, roles):
        beats.append(beat("pairing", pair["url"], "top", f"First up, {role}: the {short_name(pair['title'], 50)}. {reason}" if pair is pairs[0]
                          else f"Then {role}: the {short_name(pair['title'], 50)}. {reason}", item=pair["url"]))
    beats.append(beat("close", url, "top", f"Start with what you'll use every day. The {name} works on its own, and these turn it into a full setup."))
    title = f"What to Pair With the {name}" if kind == "video" else f"{name}: {len(pairs)} Things to Pair It With"
    summary = f"The accessories TenthCommerce pairs with the {name}, and what each one adds to your setup."
    details = ("Paired on the listing\n" + "\n".join(f"• {p['title']}\n  {p['url']}" for p in pairs),)
    return title, summary, beats, details, [name, "accessories", "desk setup", "what to buy with"]


def decoder_cut(source, kind, extras):
    name, url = short_name(source["title"]), source["url"]
    terms = decodable(source["facts"])[extras.get("first_term", 0):][: 3 if kind == "video" else 1]
    names = [t["term"] for t in terms]
    joined = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    opening = "" if kind == "short" else "Spec Decoder, on TenthCommerce. "
    beats = [beat("top", url, "top", f"{opening}What {'does' if len(names) == 1 else 'do'} {joined} on the {name} actually mean for you?")]
    for term in terms:
        beats.append(beat("decode", url, "specs", f"The listing shows {term['value']}. {term['explain'] if kind == 'video' else last_sentences(term['explain'], 2)}", fact=term))
    beats.append(beat("close", url, "top", "Now you can read the spec sheet, not just the headline." if kind == "video"
                      else "Check that line on your listing."))
    lead = terms[0]["term"].removeprefix("the ")
    title = (f"Spec Decoder: What the {name} Specs Really Mean" if kind == "video"
             else f"{lead[0].upper() + lead[1:]}, Explained in a Minute")
    summary = f"Plain-language explanations of the specs on the {name}, read from its live TenthCommerce listing."
    details = ("Decoded\n" + "\n".join(f"• {t['label']}: {t['value']}" for t in terms),)
    return title, summary, beats, details, [name, "specs explained", "tech explained", "spec decoder"]


CUTS = {"review": review_cut, "compare": compare_cut, "pairings": pairings_cut, "decoder": decoder_cut}


def themed_cut(theme, source, kind, extras):
    title, summary, beats, details, tags = CUTS[theme](source, kind, extras)
    beats = number(beats)
    return {**editorial_cut("tenthcommerce", title, summary, source["url"], "View the Exact TenthCommerce Listing",
                            "Find it at TenthCommerce dot com.", beats,
                            [*tags, "TenthCommerce", theme], details=(*details, DISCLAIMER)),
            "url": source["url"], "theme": theme}


DISCLAIMER = "Specifications are read from the live listing on the day this was made. Check the listing for current price, stock and details."


def review_plan(source):
    """Single-product review (kept for callers that pass one source)."""
    if product_url(source["url"]) != source["url"] or len({fact["label"] for fact in source["facts"]}) < 3:
        raise ValueError("Review requires one exact listing and three distinct observed specifications")
    plan = {"brand": "tenthcommerce", "source": source,
            "video": themed_cut("review", source, "video", {}), "short": themed_cut("review", source, "short", {})}
    plan.update(walks={kind: walk_of(plan[kind]) for kind in ("video", "short")},
                sources={"video": source, "short": source}, themes={"video": "review", "short": "review"})
    return plan



def storefront_links(page):
    page.goto(SITE, wait_until="domcontentloaded", timeout=22_000)
    if urlsplit(page.url).netloc != "tenthcommerce.com":
        raise ValueError("TenthCommerce homepage redirected away from the expected store")
    return list(dict.fromkeys(
        url for href in page.locator("main a[href]").evaluate_all("links => links.map(link => link.href)")
        if (url := product_url(href))
    ))


DEVICE_DEPARTMENTS = ("/d/laptops-tablets/", "/d/desktops/")


DEPARTMENT_PAGES = 5   # 48 products a page; the largest device department had 149 products on 1 Jan 2027


def department_links(page, path):
    """One department's product links, from every page of it. Only the first page was read until the evening Short of 31 Dec 2026
    found nothing: 48 of 149 laptops, most of them posted already. A page that fails once is read again; one that stays closed
    is reported, because without it only a few products are left to choose from (evening Short of 30 Dec 2026)."""
    found, address = [], path
    for number in range(1, DEPARTMENT_PAGES + 1):
        links, more = department_page(page, address)
        found.extend(links)
        address = f"{path}?page={number + 1}"
        if address not in more:
            break
    return list(dict.fromkeys(found))


def department_page(page, path):
    """(product links, every link) of one page of a department, or nothing when it stays closed."""
    for attempt in range(2):
        try:
            page.goto(SITE + path, wait_until="domcontentloaded", timeout=22_000)
            if urlsplit(page.url).netloc != "tenthcommerce.com":
                raise ValueError("the page redirected away from the store")
            page.locator("main a[href*='/p/']").first.wait_for(state="attached", timeout=12_000)
            hrefs = page.locator("main a[href]").evaluate_all("links => links.map(link => link.href)")
            return [url for href in hrefs if (url := product_url(href))], {href.removeprefix(SITE) for href in hrefs}
        except Exception as error:
            problem = f"{type(error).__name__}: {one_line(str(error))[:200]}"
            if not attempt:
                time.sleep(5)
    print(f"::warning::TenthCommerce department {path} could not be read twice. {problem}")
    return [], set()


def device_links(page):
    """Computers first (they carry the specs every theme needs): the device departments, then the homepage."""
    pools = []
    for path in DEVICE_DEPARTMENTS:
        pools.append(department_links(page, path))
    pools.append(storefront_links(page))
    print("V3_SHELF tenthcommerce " + json.dumps(dict(zip((*DEVICE_DEPARTMENTS, "homepage"), map(len, pools)))))
    merged = []
    for row in zip(*[pool + [None] * (max(map(len, pools)) - len(pool)) for pool in pools]):
        merged.extend(url for url in row if url)
    return list(dict.fromkeys(merged))


def light_detail(page, url):
    """Load a linked listing (often an accessory) and read its exact title."""
    page.goto(url, wait_until="domcontentloaded", timeout=22_000)
    if product_url(page.url) != url:
        raise ValueError("A linked listing redirected away")
    title = one_line(page.locator("main h1").first.inner_text(timeout=15_000))
    if not title:
        raise ValueError("A linked listing has no product title")
    return title


def fits(theme, kind, source, page, cache):
    """Return the extras a theme needs from this product, or None if the product can't carry it."""
    extras = {}
    if theme == "compare":
        order = sorted(source["compares"], key=lambda item: item["label"] != ("step up" if kind == "video" else "spend less"))
        for item in order[:3]:
            try:
                if cache.get(item["url"], True) is None:
                    continue
                rival = cache.get(item["url"]) or product_detail_at(page, item["url"])
            except Exception:
                cache[item["url"]] = None
                continue
            cache[item["url"]] = rival
            if len({f["label"] for f in source["facts"]} & {f["label"] for f in rival["facts"]}) >= 2:
                return {"rival": {**rival, "label": item["label"]}}
        return None
    if theme in ("pairings", "review"):
        wanted = (4 if kind == "video" else 2) if theme == "pairings" else 1
        pairs = []
        for item in source["pairings"][:wanted + 2]:
            try:
                pairs.append({**item, "title": light_detail(page, item["url"])})
            except ValueError:
                continue
            if len(pairs) == wanted:
                break
        if theme == "pairings" and len(pairs) < 2:
            return None
        extras["pairings"] = pairs
        return extras
    if theme == "decoder":
        return extras if len(decodable(source["facts"])) >= (2 if kind == "video" else 1) else None
    return extras


def worth_reading(order, cache, good=24, bad=40):
    """The listings to look at for one theme: up to ``good`` that can be used. Listings without enough published
    specifications no longer use up those places, up to ``bad`` of them, so later products still get their turn."""
    usable = 0
    failed = sum(cache.get(url, True) is None for url in order)
    for url in order:
        if cache.get(url, True) is None:
            continue
        if usable == good or failed >= bad:
            return
        yield url
        if cache.get(url, True) is None:   # reading it just failed
            failed += 1
        else:
            usable += 1


def unposted_cut(theme, source, kind, extras, posted):
    """The item for this product, or None when its title is on the channel already. A Spec Decoder Short is named after
    the spec it explains ("Core Ultra processor, Explained in a Minute"), so different products can share a title:
    it then explains the listing's next spec instead."""
    from scripts.v3.history import normal_title
    from scripts.v3.quality import title_faults

    options = [extras]
    if theme == "decoder" and kind == "short":
        options = [{**extras, "first_term": n} for n in range(len(decodable(source["facts"])))]
    for option in options:
        cut = themed_cut(theme, source, kind, option)
        title = cut["title"] + " #shorts" if kind == "short" else cut["title"]   # as scripts.v3.brand names it
        if normal_title(title) not in posted and not title_faults(cut["title"]):
            return cut
    return None


def product_detail_at(page, url):
    page.goto(url, wait_until="domcontentloaded", timeout=22_000)
    return product_detail(page, url)


def walk_of(cut):
    stops = []
    for item in cut["beats"]:
        words = len(item["narration"].split())
        stops.append({"id": item["action"], "url": item["evidence"]["url"], "focus": item["evidence"]["focus"],
                      "hold": round(min(24.0, words / WORDS_PER_SECOND + 0.8), 2)})
    return stops


def select_commerce(day, *, slots=("short-morning", "video"), product_url_override=None, used_urls=(), used_titles=(), headless=True,
                    demand=None, kinds=("video", "short")):
    """Plan today's themed TenthCommerce items: Review, Compare, Pairings or Spec Decoder.

    Each slot gets its theme from theme_for(); each item uses a different product where possible. Every
    claim comes from the live listings: the product's own specifications, the store's "How it compares"
    rivals and its "Goes well with" pairings. With ``demand`` (demand.py) a requested item must answer a real search; a kind
    with none is listed in plan["unsearched"] and is not published.
    """
    from playwright.sync_api import TimeoutError as BrowserTimeout, sync_playwright

    from scripts.v3.history import normal_title
    from scripts.v3.quality import title_faults

    posted = {normal_title(title) for title in used_titles}
    day = date.fromisoformat(day) if isinstance(day, str) else day
    explicit = product_url(product_url_override) if product_url_override else None
    if product_url_override and not explicit:
        raise ValueError("Expected an exact /p/ product listing on TenthCommerce")
    seen = {product_url(url) for url in used_urls} | set(used_urls)
    plan = {"brand": "tenthcommerce", "walks": {}, "themes": {}}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=headless, executable_path=os.environ.get("CHROME"))
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 720}, locale="en-US")
            links = [explicit] if explicit else device_links(page)
            if not links:
                raise ValueError("No product links on the TenthCommerce storefront")
            cache, taken = {}, set()
            for slot in slots:
                kind = "video" if slot == "video" else "short"
                offset = (day.toordinal() * 3 + SLOTS[slot]) % len(links)
                order = [url for url in links[offset:] + links[:offset] if not already_posted(url, seen)]
                unposted = len(order)
                order = [url for url in order if url not in taken] + [url for url in order if url in taken]
                chosen, last_error, spare = None, None, None
                gated = demand is not None and kind in kinds
                for theme in dict.fromkeys((theme_for(day, slot), "review", *(("compare", "decoder", "pairings") if gated else ()))):
                    for url in worth_reading(order, cache):
                        try:
                            source = cache.get(url) or product_detail_at(page, url)
                            cache[url] = source
                            extras = fits(theme, kind, source, page, cache)
                            cut = unposted_cut(theme, source, kind, extras, posted) if extras is not None else None
                        except (BrowserTimeout, ValueError) as error:
                            cache.setdefault(url, None)
                            last_error = error
                            continue
                        if cut is not None and gated:
                            search = demand(cut["title"], f"{source['title']} {' '.join(cut['tags'])}")
                            if not search:
                                spare = spare or (theme, source, cut)
                                continue
                            cut["tags"] = [search, *cut["tags"]]
                        if cut is not None:
                            chosen = (theme, source, cut)
                            break
                    if chosen:
                        break
                if not chosen and spare:
                    chosen = spare
                    plan.setdefault("unsearched", []).append(kind)
                if not chosen:
                    raise ValueError(f"No sufficiently documented TenthCommerce product: {last_error or 'none fit'} "
                                     f"({len(links)} listed, {unposted} unposted, {sum(v is None for v in cache.values())} unusable)")
                theme, source, cut = chosen
                taken.add(source["url"])
                plan[kind] = cut
                plan["walks"][kind] = walk_of(cut)
                plan["themes"][kind] = theme
                if kind == "video" or "source" not in plan:
                    plan["source"] = source
                plan.setdefault("sources", {})[kind] = source
        finally:
            browser.close()
    plan["qa"] = {"exact_storefront_listing": True, "review_method": "Published specifications and store-listed comparisons and pairings",
                  "live_capture_required": True, "themes": plan["themes"]}
    return plan


def capture_commerce(plan, output, *, kind="video", headless=True):
    """Record a real browser walk through every listing the narration refers to, one stop per beat."""
    from playwright.sync_api import sync_playwright

    from .demos import video_properties

    stops = plan["walks"][kind]
    source = plan["sources"][kind]
    if any(not product_url(stop["url"]) for stop in stops):
        raise ValueError("Cannot capture an unverified product URL")
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    frames, stills = {}, []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=headless, executable_path=os.environ.get("CHROME"))
        try:
            viewport = dict(zip(("width", "height"), SIZES[kind]))
            context = browser.new_context(viewport=viewport, record_video_dir=output, record_video_size=viewport, locale="en-US")
            try:
                page = context.new_page()
                started = time.monotonic()
                checked = set()
                for index, stop in enumerate(stops):
                    if product_url(page.url) != stop["url"]:
                        page.goto(stop["url"], wait_until="domcontentloaded", timeout=22_000)
                        try:
                            page.wait_for_load_state("load", timeout=12_000)
                        except Exception:
                            pass
                        if product_url(page.url) != stop["url"]:
                            raise ValueError("A listing redirected during capture")
                    main = page.locator("main").first
                    if stop["url"] == source["url"] and stop["url"] not in checked:
                        current = product_detail(page, stop["url"])
                        if (current["title"], current["facts"]) != (source["title"], source["facts"]):
                            raise ValueError("Visible product facts changed after planning")
                    elif stop["url"] not in checked:
                        main.locator("h1").first.wait_for(state="visible", timeout=15_000)
                    checked.add(stop["url"])
                    if stop["focus"] == "top":
                        page.evaluate("window.scrollTo({top: 0, behavior: 'instant'})")
                    else:
                        heading = main.get_by_role("heading", name=FOCUS[stop["focus"]]).first
                        if stop["focus"] in ("compares", "pairs") and not heading.is_visible():
                            summary = main.locator("details:not([open]) > summary").first
                            if summary.count():
                                summary.scroll_into_view_if_needed()
                                page.wait_for_timeout(400)
                                summary.click(timeout=8_000)
                                page.wait_for_timeout(600)
                            open_read_more(main)
                        heading.wait_for(state="visible", timeout=15_000)
                        heading.evaluate("element => window.scrollBy({top: element.getBoundingClientRect().top - 95, behavior: 'instant'})")
                        box = heading.bounding_box()
                        if not box or box["y"] < -2 or box["y"] + box["height"] > viewport["height"]:
                            raise ValueError(f"The {stop['focus']} section did not come into view")
                    page.wait_for_timeout(500)
                    start = time.monotonic() - started
                    if index == 0 or stop["focus"] != "top" and len(stills) < 2:
                        shot = output / f"stop-{index:02}.png"
                        page.screenshot(path=shot, animations="disabled")
                        stills.append(str(shot))
                    steps = max(1, int(stop["hold"] / 0.5))
                    # A gentle scroll keeps the footage alive without leaving the section being narrated.
                    drift = {"top": 0, "compares": 0, "pairs": 40, "specs": 110}[stop["focus"]] / steps
                    for _ in range(steps):
                        if drift:
                            page.mouse.wheel(0, drift)
                        page.wait_for_timeout(500)
                    frames[stop["id"]] = {"start": start, "end": time.monotonic() - started}
                video = page.video
            finally:
                context.close()
            recording = output / "product-walkthrough.webm"
            video.save_as(recording)
            video.delete()
            duration = video_properties(recording, SIZES[kind])
        finally:
            browser.close()
    for interval in frames.values():
        interval["end"] = min(interval["end"], duration)
    return {"verified": True, "source_url": source["url"], "footage": str(recording), "stills": stills,
            "facts": source["facts"], "dimensions": list(SIZES[kind]), "frames": frames, "theme": plan["themes"][kind]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("day", type=date.fromisoformat)
    parser.add_argument("--product-url")
    parser.add_argument("--slots", default="short-morning,video")
    parser.add_argument("--output", type=Path)
    arguments = parser.parse_args()
    try:
        plan = select_commerce(arguments.day, slots=tuple(arguments.slots.split(",")), product_url_override=arguments.product_url)
        if arguments.output:
            plan["capture"] = {kind: capture_commerce(plan, arguments.output / kind, kind=kind) for kind in plan["walks"]}
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from error
    print(json.dumps(plan, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
