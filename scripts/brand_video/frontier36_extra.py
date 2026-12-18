"""Record two Frontier36 workspaces (Text Toolkit and Data Studio) with results checked independently."""

import json
import re

WORD_SAMPLE = (
    "Packing for a weekend trip is easier with a short list. Start with the weather, then the plans.\n\n"
    "Lay everything out on the bed first. Anything you have not used on the last two trips can stay home.\n\n"
    "Roll soft clothes instead of folding them. They take less space and crease less."
)
CSV_SAMPLE = "city,country,visitors\nCape Town,South Africa,12\nNairobi,Kenya,9\nLagos,Nigeria,15\n"


def word_stats(text):
    words = [w for w in re.findall(r"[A-Za-z0-9'’-]+", text) if re.search(r"[A-Za-z0-9]", w)]
    sentences = [s for s in re.split(r"[.!?]+[\"”’)\]]*(?=\s|$)", text) if re.search(r"[A-Za-z0-9]", s)]
    paragraphs = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    return {"words": len(words), "characters": len(text), "sentences": len(sentences), "paragraphs": len(paragraphs)}


def _stat(page, name):
    cell = page.locator(".stat-grid > div").filter(has=page.locator("span", has_text=re.compile(rf"^{name}$")))
    return int(re.sub(r"[^0-9]", "", cell.locator("b").inner_text()) or "-1")


def word_counter(page, proof, _day):
    from playwright.sync_api import expect

    from .demos import DemoError

    editor = page.get_by_placeholder(re.compile(r"^Paste or type text to count"))
    expect(editor).to_be_visible(timeout=60000)
    with proof.frame("tool", editor):
        pass
    expected = word_stats(WORD_SAMPLE)
    with proof.frame("input", editor):
        editor.fill(WORD_SAMPLE)
    grid = page.locator(".stat-grid")
    with proof.frame("result", grid, dwell=1500):
        expect(grid).to_contain_text("WORDS")
        shown = {"words": _stat(page, "WORDS"), "characters": _stat(page, "CHARACTERS"),
                 "sentences": _stat(page, "SENTENCES"), "paragraphs": _stat(page, "PARAGRAPHS")}
    if shown != expected:
        raise DemoError(f"Text Toolkit counts {shown} differ from the independent count {expected}")
    return {"sample": "packing tips", **shown}


def csv_to_json(page, proof, _day):
    from playwright.sync_api import expect

    from .demos import DemoError, product_download

    editor = page.get_by_placeholder(re.compile(r"^Paste JSON such as"))
    expect(editor).to_be_visible(timeout=60000)
    with proof.frame("tool", editor):
        pass
    with proof.frame("input", editor):
        editor.fill(CSV_SAMPLE)
        expect(page.get_by_text("looks like CSV")).to_be_visible()
    expected = [{"city": "Cape Town", "country": "South Africa", "visitors": 12},
                {"city": "Nairobi", "country": "Kenya", "visitors": 9},
                {"city": "Lagos", "country": "Nigeria", "visitors": 15}]
    button = page.get_by_role("button", name="CSV → JSON", exact=True)
    result = page.locator("textarea[readonly]")
    with proof.frame("result", button, dwell=1500):
        button.click()
        expect(result).to_be_visible(timeout=10000)
        shown = json.loads(result.input_value())
        table = page.locator("table.data-table")
        expect(table).to_contain_text("Lagos")
        table.scroll_into_view_if_needed()
    if shown != expected:
        raise DemoError("Data Studio's JSON does not match the CSV rows")
    download = page.get_by_role("button", name="Download result", exact=True)
    with proof.frame("verification", download):
        saved = product_download(page, download, proof.folder / "frontier36-data.json").read_text(encoding="utf-8")
    if json.loads(saved) != expected:
        raise DemoError("The downloaded JSON does not match the converted rows")
    return {"rows": 3, "columns": 3, "numbers_typed": True, "download_match": True}


CAPTURES = {"word-counter": word_counter, "csv-to-json": csv_to_json}


def catalog(cut):
    return {
        "word-counter": (
            "Text Toolkit", "https://frontier36.com/word-counter", (
                cut("Word counter: count words, sentences and reading time | Frontier36",
                    "Paste any text into Frontier36 Text Toolkit and see words, characters, sentences, paragraphs and reading time at once.",
                    ["word counter", "character counter", "reading time calculator", "Frontier36"],
                    ("tool", "Need to hit a word limit, or know how long a script takes to read aloud? Here is the Text Toolkit on Frontier36."),
                    ("input", "Paste your text into the box. This sample is three short paragraphs of packing tips."),
                    ("result", "The counts update as you type: words, characters with and without spaces, sentences, paragraphs and lines, plus reading and speaking time."),
                    ("result", "Below the counts, the most used keywords show where you repeat yourself. Everything runs in your browser, so the text stays on your device.")),
                cut("Count words and reading time instantly | Frontier36",
                    "A real word count in Frontier36 Text Toolkit, with sentences, paragraphs and reading time.",
                    ["word counter", "Frontier36 Text Toolkit"],
                    ("input", "Paste your text into Frontier36 Text Toolkit."),
                    ("result", "Words, characters, sentences, paragraphs and reading time appear at once, and update as you edit.")),
            )),
        "csv-to-json": (
            "Data Studio", "https://frontier36.com/json-formatter", (
                cut("Convert CSV to JSON in your browser with Data Studio | Frontier36",
                    "Turn a spreadsheet's CSV into clean JSON with Frontier36 Data Studio, preview it as a table and download the result.",
                    ["CSV to JSON converter", "convert CSV to JSON", "JSON formatter", "Frontier36"],
                    ("tool", "Here is how to turn spreadsheet data into JSON with Frontier36 Data Studio."),
                    ("input", "Paste CSV with a header row. Data Studio recognises it as CSV straight away."),
                    ("result", "Choose CSV to JSON. Each row becomes an object named by the headers, numbers stay numbers, and a table preview lets you check the rows."),
                    ("verification", "Download the result as a JSON file. The data is processed on your device and never uploaded.")),
                cut("CSV to JSON in one click | Frontier36",
                    "Convert real CSV rows to JSON and download them with Frontier36 Data Studio.",
                    ["CSV to JSON", "Frontier36 Data Studio"],
                    ("input", "Paste CSV with a header row into Frontier36 Data Studio."),
                    ("result", "Choose CSV to JSON, check the table preview, then download the JSON file.")),
            )),
    }


PROMOTION = {
    "word-counter": (
        "Count Words with Frontier36",
        "Try the free word counter at Frontier36 dot com with your own text.",
        ("The demo counts a three-paragraph sample: words, characters, sentences and paragraphs, with reading and speaking time worked out from the word count.",
         "The keyword list shows the words you use most, which helps when you are trimming a draft to a limit."),
        ("Paste your text and read the counts.",), (),
    ),
    "csv-to-json": (
        "Convert Data with Frontier36",
        "Try Data Studio at Frontier36 dot com with your own CSV or JSON.",
        ("The demo converts three CSV rows into JSON objects named by the header row, keeping the visitor counts as numbers.",
         "Data Studio also formats, minifies and validates JSON, and turns JSON back into CSV."),
        ("Paste CSV, choose CSV to JSON, check the table and download the result.",), (),
    ),
}
