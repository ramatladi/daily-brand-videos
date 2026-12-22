"""Record public Contifield conversions with independently verified downloads."""

import csv
import io
import json
import re


JSONL_RECORDS = (
    {"item": "Mug", "qty": 2, "note": None},
    {"item": "Book", "qty": 1, "note": ""},
    {"item": "Pen", "qty": 4, "label": "red, blue"},
)
JSON_SAMPLE = {"kind/name": "mug", "stock": [2, None], "empty": []}
CSV_SOURCE = 'Item,Note,Count\nMug,"red, blue; matte",2\nBook,"first line\nsecond line",1\n'


def _canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _workspace(page, proof, slug, title):
    from playwright.sync_api import expect

    heading = page.get_by_role("heading", level=1, name=title, exact=True)
    expect(heading).to_be_visible()
    with proof.frame("tool", heading):
        pass
    form = page.locator(f'form[data-file-tool="{slug}"]')
    expect(form.get_by_role("button", name="Run tool", exact=True)).to_be_enabled(timeout=15000)
    return form


def _download_result(page, proof, form, name, filename):
    from playwright.sync_api import expect

    from .demos import DemoError, product_download

    result = form.get_by_role("region", name="Result", exact=True)
    output = result.get_by_label("Output", exact=True)
    link = result.get_by_role("link", name="Download output", exact=True)
    with proof.frame(name, dwell=1200):
        form.get_by_role("button", name="Run tool", exact=True).click()
        expect(result).to_be_visible(timeout=18000)
        expect(link).to_have_attribute("download", filename)
        shown = output.input_value()
        downloaded = product_download(page, link, proof.folder / f"{name}-{filename}").read_text(encoding="utf-8-sig")
        if not shown or downloaded != shown.removeprefix("\ufeff"):
            raise DemoError("The saved conversion does not match the displayed Contifield output")
        output.scroll_into_view_if_needed()
    return downloaded


def jsonl_to_csv(page, proof, _day):
    from .demos import DemoError

    slug = "jsonl-to-csv"
    form = _workspace(page, proof, slug, "JSONL to CSV converter")
    source = form.get_by_label("Input text", exact=True)
    with proof.frame("input", source):
        source.fill("\n".join(_canonical_json(row) for row in JSONL_RECORDS))
        form.get_by_label("Cell values", exact=True).select_option("typed")
    downloaded = _download_result(page, proof, form, "result", f"contifield-{slug}.csv")
    columns, *rows = csv.reader(io.StringIO(downloaded))
    expected_columns = set().union(*(row.keys() for row in JSONL_RECORDS))
    if len(columns) != len(expected_columns) or set(columns) != expected_columns or any(
        len(row) != len(columns) for row in rows
    ):
        raise DemoError("The CSV column union or the number of cells did not match the JSONL input")
    restored = [{key: json.loads(value) for key, value in zip(columns, row) if value} for row in rows]
    if _canonical_json(restored) != _canonical_json(JSONL_RECORDS):
        raise DemoError("The typed CSV did not preserve the original values and missing cells")
    return {"format": "CSV", "records": len(rows), "columns": columns, "typed_records_match": True}


def json_flatten(page, proof, _day):
    from .demos import DemoError

    slug = "json-flatten"
    form = _workspace(page, proof, slug, "JSON flatten and unflatten")
    source = form.get_by_label("Input text", exact=True)
    operation = form.get_by_label("Operation", exact=True)
    with proof.frame("input", source):
        source.fill(_canonical_json(JSON_SAMPLE))
        operation.select_option("flatten")
    path_document = _download_result(page, proof, form, "result", f"contifield-{slug}.json")
    document = json.loads(path_document)
    paths = {node["pointer"]: {k: v for k, v in node.items() if k != "pointer"} for node in document["nodes"]}
    expected = {
        "": {"type": "object"},
        "/kind~1name": {"type": "value", "value": "mug"},
        "/stock": {"type": "array"},
        "/stock/0": {"type": "value", "value": 2},
        "/stock/1": {"type": "value", "value": None},
        "/empty": {"type": "array"},
    }
    if (document.get("format") != "contifield-json-pointer-v1" or len(document["nodes"]) != len(expected)
            or _canonical_json(paths) != _canonical_json(expected)):
        raise DemoError("The path document did not preserve the expected keys and node types")
    with proof.frame("roundtrip", source):
        operation.select_option("restore")
        source.fill(path_document)
    restored = _download_result(page, proof, form, "verification", f"contifield-{slug}.json")
    if _canonical_json(json.loads(restored)) != _canonical_json(JSON_SAMPLE):
        raise DemoError("Restoring the downloaded path document changed the sample JSON")
    return {"format": document["format"], "escaped_pointer": "/kind~1name", "nodes": len(paths), "roundtrip_match": True}


def csv_delimiter_converter(page, proof, _day):
    from .demos import DemoError

    slug = "csv-delimiter-converter"
    form = _workspace(page, proof, slug, "CSV delimiter converter")
    source = form.get_by_label("Input text", exact=True)
    with proof.frame("input", source):
        source.fill(CSV_SOURCE)
        form.get_by_label("Current delimiter", exact=True).select_option("comma")
        form.get_by_label("New delimiter", exact=True).select_option("semicolon")
    downloaded = _download_result(page, proof, form, "result", f"contifield-{slug}.csv")
    source_rows = list(csv.reader(io.StringIO(CSV_SOURCE), delimiter=","))
    result_rows = list(csv.reader(io.StringIO(downloaded), delimiter=";"))
    if result_rows != source_rows or ";" not in downloaded.splitlines()[0]:
        raise DemoError("The new CSV delimiter changed the original cell values or record boundaries")
    return {"from": "comma", "to": "semicolon", "records": len(result_rows) - 1,
            "quoted_cells_match": True, "multiline_cell_match": True}


SRT_SOURCE = (
    "1\n00:00:01,250 --> 00:00:03,800\nWelcome to the market tour.\n\n"
    "2\n00:00:04,100 --> 00:00:06,600\nThe fruit stalls open first.\n\n"
    "3\n00:00:07,000 --> 00:00:09,450\nTry the coffee by the bridge.\n"
)


def _srt_cues(text, *, vtt=False):
    sep = r"\." if vtt else ","
    stamp = re.compile(rf"(\d\d):(\d\d):(\d\d){sep}(\d{{3}}) --> (\d\d):(\d\d):(\d\d){sep}(\d{{3}})")
    cues = []
    for block in [b for b in text.replace("\r", "").strip().split("\n\n") if b.strip()]:
        lines = block.split("\n")
        for i, line in enumerate(lines):
            m = stamp.search(line)
            if m:
                g = list(map(int, m.groups()))
                start = ((g[0] * 60 + g[1]) * 60 + g[2]) * 1000 + g[3]
                end = ((g[4] * 60 + g[5]) * 60 + g[6]) * 1000 + g[7]
                cues.append((start, end, "\n".join(lines[i + 1:]).strip()))
                break
    return cues


def srt_to_vtt(page, proof, _day):
    from .demos import DemoError

    slug = "srt-to-vtt"
    form = _workspace(page, proof, slug, "SRT and WebVTT converter")
    source = form.get_by_label("Input text", exact=True)
    with proof.frame("input", source):
        source.fill(SRT_SOURCE)
        form.get_by_label("Output format", exact=True).select_option("vtt")
    downloaded = _download_result(page, proof, form, "result", f"contifield-{slug}.vtt")
    if not downloaded.lstrip("\ufeff").startswith("WEBVTT"):
        raise DemoError("The WebVTT output does not start with the WEBVTT header")
    if _srt_cues(downloaded, vtt=True) != _srt_cues(SRT_SOURCE) or len(_srt_cues(SRT_SOURCE)) != 3:
        raise DemoError("The WebVTT cues did not keep the original times and text")
    return {"from": "SRT", "to": "WebVTT", "cues": 3, "times_match": True, "text_match": True}


def subtitle_time_shift(page, proof, _day):
    from .demos import DemoError

    slug = "subtitle-time-shift"
    offset = 2.5
    form = _workspace(page, proof, slug, "Subtitle time shift")
    source = form.get_by_label("Input text", exact=True)
    with proof.frame("input", source):
        source.fill(SRT_SOURCE)
        form.get_by_label("Offset in seconds", exact=True).fill(str(offset))
        form.get_by_label("Timing multiplier", exact=True).fill("1")
    downloaded = _download_result(page, proof, form, "result", f"contifield-{slug}.srt")
    expected = [(a + 2500, b + 2500, t) for a, b, t in _srt_cues(SRT_SOURCE)]
    if _srt_cues(downloaded) != expected:
        raise DemoError("The shifted subtitles are not exactly 2.5 seconds later with the same text")
    return {"format": "SRT", "offset_seconds": offset, "cues": len(expected), "shift_match": True}


SEMICOLON_SOURCE = 'Produkt;Preis;Notiz\nTasse;"4,50";"rot, blau"\nBuch;"12,90";neu\n'
TSV_SOURCE = 'City,Opening hours,Stalls\nDurban,"Mon, Wed, Fri",14\nLyon,"Tue, Sat",22\n'


def _change_delimiter(page, proof, text, before, after, separators):
    from .demos import DemoError

    slug = "csv-delimiter-converter"
    form = _workspace(page, proof, slug, "CSV delimiter converter")
    source = form.get_by_label("Input text", exact=True)
    with proof.frame("input", source):
        source.fill(text)
        form.get_by_label("Current delimiter", exact=True).select_option(before)
        form.get_by_label("New delimiter", exact=True).select_option(after)
    downloaded = _download_result(page, proof, form, "result", re.compile(rf"^contifield-{slug}\.(?:csv|tsv)$"))
    old, new = separators
    expected = list(csv.reader(io.StringIO(text), delimiter=old))
    if list(csv.reader(io.StringIO(downloaded), delimiter=new)) != expected or new not in downloaded.splitlines()[0]:
        raise DemoError(f"Changing {before} to {after} altered the cells or the rows")
    return {"from": before, "to": after, "records": len(expected) - 1, "cells_match": True}


def semicolon_to_comma(page, proof, _day):
    return _change_delimiter(page, proof, SEMICOLON_SOURCE, "semicolon", "comma", (";", ","))


def csv_to_tsv(page, proof, _day):
    return _change_delimiter(page, proof, TSV_SOURCE, "comma", "tab", (",", "\t"))


def vtt_to_srt(page, proof, _day):
    from .demos import DemoError

    slug = "srt-to-vtt"
    source_text = "WEBVTT\n\n" + re.sub(r"(\d\d),(\d{3})", r"\1.\2", SRT_SOURCE)
    form = _workspace(page, proof, slug, "SRT and WebVTT converter")
    source = form.get_by_label("Input text", exact=True)
    with proof.frame("input", source):
        source.fill(source_text)
        form.get_by_label("Output format", exact=True).select_option("srt")
    downloaded = _download_result(page, proof, form, "result", f"contifield-{slug}.srt")
    if "WEBVTT" in downloaded or _srt_cues(downloaded) != _srt_cues(SRT_SOURCE):
        raise DemoError("The SRT cues did not keep the original times and text")
    return {"from": "WebVTT", "to": "SRT", "cues": 3, "times_match": True, "text_match": True}


def subtitle_earlier(page, proof, _day):
    from .demos import DemoError

    slug = "subtitle-time-shift"
    form = _workspace(page, proof, slug, "Subtitle time shift")
    source = form.get_by_label("Input text", exact=True)
    with proof.frame("input", source):
        source.fill(SRT_SOURCE)
        form.get_by_label("Offset in seconds", exact=True).fill("-1")
        form.get_by_label("Timing multiplier", exact=True).fill("1")
    downloaded = _download_result(page, proof, form, "result", f"contifield-{slug}.srt")
    if _srt_cues(downloaded) != [(a - 1000, b - 1000, t) for a, b, t in _srt_cues(SRT_SOURCE)]:
        raise DemoError("The shifted subtitles are not exactly one second earlier with the same text")
    return {"format": "SRT", "offset_seconds": -1, "cues": 3, "shift_match": True}


EXTRA_CAPTURES = {
    "jsonl-to-csv": jsonl_to_csv,
    "json-flatten": json_flatten,
    "csv-delimiter-converter": csv_delimiter_converter,
    "srt-to-vtt": srt_to_vtt,
    "subtitle-time-shift": subtitle_time_shift,
    "vtt-to-srt": vtt_to_srt,
    "subtitle-earlier": subtitle_earlier,
    "semicolon-to-comma": semicolon_to_comma,
    "csv-to-tsv": csv_to_tsv,
}


def extra_catalog(cut):
    """Build the editorial entries using the existing catalog’s cut builder."""
    return {
        "jsonl-to-csv": (
            "JSONL to CSV converter", "https://contifield.com/tools/jsonl-to-csv", (
                cut("How to convert JSONL to CSV and keep cell types | Contifield",
                    "Turn sample JSON Lines records into a table and see how typed cells distinguish null, empty strings and missing values.",
                    ["JSONL to CSV", "JSON Lines converter", "typed CSV cells", "Contifield"],
                    ("tool", "If your export has one JSON object per line, this Contifield tool can turn it into a CSV table. We will use three sample stock records."),
                    ("input", "Paste the records and choose JSON-encoded cell values. One note is null, one is an empty string, and the last record has no note. The last record also adds a label."),
                    ("result", "Run the converter. The table includes a label column even though only the last row supplies that field. The note cells keep null, an empty string, and a missing field distinct."),
                    ("result", "Use Download output for the CSV. Choose an import method that can read JSON-encoded cells when you need to keep those distinctions.")),
                cut("JSONL to CSV with typed cells | Contifield",
                    "Use real Contifield output to see how JSON Lines columns and typed CSV cells are handled.",
                    ["JSONL to CSV", "typed CSV", "Contifield"],
                    ("input", "Turn JSON Lines into a table with Contifield. Paste one JSON object per line, and choose JSON-encoded cells to preserve the value types."),
                    ("result", "Run the converter and download the CSV. New keys in later records still become columns in the result.")),
            )),
        "json-flatten": (
            "JSON flatten and unflatten", "https://contifield.com/tools/json-flatten", (
                cut("Flatten nested JSON and restore it from paths | Contifield",
                    "Flatten a sample JSON object into paths, then confirm you can restore the arrays, values, and keys.",
                    ["flatten JSON", "unflatten JSON", "JSON Pointer", "Contifield"],
                    ("tool", "Flatten your JSON without losing the way it fits together. Here’s how Contifield turns a nested document into paths you can restore."),
                    ("input", "Paste your JSON and select Flatten JSON. The sample includes an array, an empty array, and a key with a slash in its name."),
                    ("result", "Run the tool to make a path document. The slash inside a key is written as tilde one, so it stays part of that key. Download the path document if you will need it again."),
                    ("roundtrip", "Choose Restore Contifield path document and paste the saved output back into the workspace."),
                    ("verification", "Run the tool again. The result restores the original slash in the key, the array values, and the empty array.")),
                cut("Flatten JSON and restore the original | Contifield",
                    "See Contifield flatten then restore JSON without losing the arrays or escaped keys.",
                    ["flatten JSON", "restore JSON", "Contifield"],
                    ("result", "Contifield turns nested JSON into paths. Save this file and you can put the original structure back together."),
                    ("verification", "Select Restore and run the saved path document through the workspace. The result brings back the original keys and arrays.")),
            )),
        "csv-delimiter-converter": (
            "CSV delimiter converter", "https://contifield.com/tools/csv-delimiter-converter", (
                cut("Convert comma CSV to semicolon CSV | Contifield",
                    "Change CSV separators while preserving commas, semicolons and line breaks inside cells.",
                    ["CSV delimiter converter", "comma to semicolon CSV", "CSV quoted fields", "Contifield"],
                    ("tool", "Change the separator and keep the cells. Here’s how Contifield converts comma-delimited CSV for a spreadsheet that expects semicolons."),
                    ("input", "Paste the source CSV. Set the current delimiter to comma and the new delimiter to semicolon. The sample includes a note with both punctuation marks and another with a line break."),
                    ("result", "Run the converter. Semicolons now separate the columns. The punctuation inside the first note and the line break inside the second note still belong to their original cells."),
                    ("result", "Download the output and choose semicolon as the separator when you import the file.")),
                cut("Change a CSV delimiter and preserve quoted cells | Contifield",
                    "See a real comma to semicolon CSV conversion with a note that contains both separators.",
                    ["CSV delimiter", "comma to semicolon CSV", "Contifield"],
                    ("input", "Need semicolon CSV? On Contifield, choose comma as the current delimiter and semicolon as the new one."),
                    ("result", "Run the tool and download the result. The commas and line breaks inside quoted cells stay in those cells.")),
            )),
        "srt-to-vtt": (
            "SRT and WebVTT converter", "https://contifield.com/tools/srt-to-vtt", (
                cut("How to convert SRT subtitles to WebVTT for web video | Contifield",
                    "Convert a SubRip subtitle file to WebVTT and check that every cue keeps its timing and text.",
                    ["SRT to VTT", "convert SRT to WebVTT", "subtitle converter", "Contifield"],
                    ("tool", "Web video players often expect WebVTT subtitles, but many editors export SRT. Here is how Contifield converts one to the other."),
                    ("input", "Paste the SRT file. This sample has three cues from a short market tour. Choose WebVTT as the output format."),
                    ("result", "Run the converter. The output starts with the WEBVTT header, and each timestamp now uses a period before the milliseconds instead of a comma."),
                    ("result", "The cue times and text are unchanged. Download the file and add it to your video player as a subtitle track.")),
                cut("SRT to WebVTT in one step | Contifield",
                    "See a real SRT to WebVTT subtitle conversion with every cue kept.",
                    ["SRT to VTT", "WebVTT subtitles", "Contifield"],
                    ("input", "Got SRT subtitles but your web player wants WebVTT? Paste them into Contifield and choose WebVTT."),
                    ("result", "Run it and download. The header is added and the timestamps are rewritten, with the cue times unchanged.")),
            )),
        "vtt-to-srt": (
            "SRT and WebVTT converter", "https://contifield.com/tools/srt-to-vtt", (
                cut("How to convert WebVTT subtitles back to SRT | Contifield",
                    "Turn a WebVTT caption file into SRT for a video editor and check that every cue keeps its timing and text.",
                    ["VTT to SRT", "convert WebVTT to SRT", "subtitle converter", "Contifield"],
                    ("tool", "Downloaded web captions, but your video editor only opens SRT? Here is how Contifield turns WebVTT back into SRT."),
                    ("input", "Paste the WebVTT file, including its header line. This sample has three cues. Choose SRT as the output format."),
                    ("result", "Run the converter. The header is gone, each cue has a number, and the timestamps use a comma before the milliseconds, the way SRT expects."),
                    ("result", "The times and the words are the same as before. Download the file and import it into your editor.")),
                cut("WebVTT to SRT for your video editor | Contifield",
                    "A real WebVTT to SRT conversion with numbered cues and unchanged timing.",
                    ["VTT to SRT", "SRT subtitles", "Contifield"],
                    ("input", "Editor won't open your web captions? Paste the WebVTT text into Contifield and choose SRT."),
                    ("result", "Run it and download. The cues are numbered and the timestamps rewritten, with the timing unchanged.")),
            )),
        "subtitle-earlier": (
            "Subtitle time shift", "https://contifield.com/tools/subtitle-time-shift", (
                cut("Subtitles appear too late? Move them earlier | Contifield",
                    "Use a negative offset to bring every subtitle forward by one second, then check the new times.",
                    ["subtitles too late", "move subtitles earlier", "negative subtitle offset", "Contifield"],
                    ("tool", "When every subtitle arrives after the speaker, the whole file needs to move earlier. Here is how to do that on Contifield."),
                    ("input", "Paste the subtitles and enter minus one as the offset in seconds. The minus sign is what moves lines earlier. Leave the timing multiplier at one."),
                    ("result", "Run the tool. Every start and end time is now exactly one second earlier, and the wording has not changed."),
                    ("result", "Your first subtitle has to start later than the amount you take off. Download the file and play it against your video.")),
                cut("Bring late subtitles forward by a second | Contifield",
                    "A real negative subtitle offset, with every cue exactly one second earlier.",
                    ["subtitles too late", "subtitle offset", "Contifield"],
                    ("input", "Subtitles arriving late? Paste them into Contifield and set the offset to minus one."),
                    ("result", "Run the tool and every line moves one second earlier. Download the file and test it with your video.")),
            )),
        "semicolon-to-comma": (
            "CSV delimiter converter", "https://contifield.com/tools/csv-delimiter-converter", (
                cut("Open a European semicolon CSV as normal columns | Contifield",
                    "Convert a semicolon CSV with decimal commas to a comma CSV without breaking the prices.",
                    ["semicolon CSV to comma", "European CSV", "decimal comma CSV", "Contifield"],
                    ("tool", "Some European exports separate columns with semicolons, because the comma is already used in prices. Here is how Contifield converts one safely."),
                    ("input", "Paste the export. This sample has prices such as four comma fifty. Set the current delimiter to semicolon and the new delimiter to comma."),
                    ("result", "Run the converter. Commas now separate the columns, and every price that contains a comma sits inside quotation marks, so it stays in one cell."),
                    ("result", "The prices still use a decimal comma. Only the column separator changed, so check your spreadsheet's number format after you import the file.")),
                cut("Semicolon CSV to comma without splitting prices | Contifield",
                    "A real semicolon to comma conversion where decimal commas stay in their cells.",
                    ["semicolon CSV", "decimal comma", "Contifield"],
                    ("input", "A CSV full of semicolons? In Contifield, set semicolon as the current delimiter and comma as the new one."),
                    ("result", "Run it. The columns now split on commas, and prices with a decimal comma are quoted, so they stay whole.")),
            )),
        "csv-to-tsv": (
            "CSV delimiter converter", "https://contifield.com/tools/csv-delimiter-converter", (
                cut("Convert CSV to tab-separated text for easy pasting | Contifield",
                    "Turn comma CSV into tab-separated text and keep the commas that belong inside your cells.",
                    ["CSV to TSV", "tab separated values", "convert CSV to TSV", "Contifield"],
                    ("tool", "Tab-separated text pastes neatly into most spreadsheets. Here is how to make it from a CSV with Contifield."),
                    ("input", "Paste the CSV. This sample lists market opening days, with commas inside the cells. Choose comma as the current delimiter and tab as the new one."),
                    ("result", "Run the converter. A tab now separates the columns, and the list of opening days stays together in its own cell."),
                    ("result", "Download the output, or copy it and paste it straight into a spreadsheet.")),
                cut("CSV to tabs in one step | Contifield",
                    "A real CSV to tab-separated conversion with commas kept inside the cells.",
                    ["CSV to TSV", "tab separated", "Contifield"],
                    ("input", "Need tabs instead of commas? Paste your CSV into Contifield and choose tab as the new delimiter."),
                    ("result", "Run it, then copy or download the result. Commas inside a cell stay in that cell.")),
            )),
        "subtitle-time-shift": (
            "Subtitle time shift", "https://contifield.com/tools/subtitle-time-shift", (
                cut("How to fix subtitles that are out of sync | Contifield",
                    "Shift every subtitle later by a fixed number of seconds and check the new times before you download.",
                    ["subtitles out of sync", "shift subtitle timing", "SRT time shift", "Contifield"],
                    ("tool", "If your subtitles appear too early, every line needs the same delay. Here is how Contifield shifts a whole subtitle file at once."),
                    ("input", "Paste the subtitles and set the offset to two point five seconds. Keep the timing multiplier at one, so the gaps between lines stay the same."),
                    ("result", "Run the tool. Every start and end time is now exactly two and a half seconds later, and the subtitle text is unchanged."),
                    ("result", "Use a negative offset instead when subtitles appear too late. Download the shifted file and test it against your video.")),
                cut("Subtitles too early? Shift them | Contifield",
                    "Delay every subtitle by the same amount with a real Contifield time shift.",
                    ["subtitle sync", "shift SRT", "Contifield"],
                    ("input", "Subtitles showing up too early? Paste them into Contifield and enter the delay in seconds."),
                    ("result", "Run it and every line moves by exactly that amount. Download the fixed file.")),
            )),
    }
