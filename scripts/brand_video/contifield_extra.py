"""Record public Contifield conversions with independently verified downloads."""

import csv
import io
import json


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


EXTRA_CAPTURES = {
    "jsonl-to-csv": jsonl_to_csv,
    "json-flatten": json_flatten,
    "csv-delimiter-converter": csv_delimiter_converter,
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
    }
