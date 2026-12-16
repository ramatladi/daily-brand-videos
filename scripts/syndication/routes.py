"""Source registry and non-secret destination mappings for the daily network."""
import json
import os
import re
from pathlib import Path

REGISTRY = Path(__file__).resolve().parents[1] / "channels.json"
DESTINATIONS = ("facebook", "vimeo", "dailymotion", "peertube", "rumble", "odysee",
                "instagram", "threads", "linkedin", "pinterest", "bluesky",
                "mastodon", "tumblr", "snapchat")
PINTEREST_ACCOUNT = "ecstacyspiritlifestyle"
NETWORKS = tuple(p for p in DESTINATIONS if p not in {"pinterest", "rumble"})
NUMERIC = r"[1-9][0-9]{0,23}"
PATTERNS = {name: NUMERIC for name in DESTINATIONS}
PATTERNS.update(dailymotion=r"[a-zA-Z0-9]{2,32}", odysee=r"@[a-zA-Z0-9_.-]{1,100}:[0-9a-f]{1,40}")

PATTERNS.update(
    linkedin=r"urn:li:(?:person:[A-Za-z0-9_-]{2,64}|organization:[1-9][0-9]{0,22})",
    bluesky=r"did:plc:[a-z2-7]{24}",
    tumblr=r"[a-z0-9][a-z0-9-]{0,30}[a-z0-9]",
    snapchat=r"[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}",
)

# Never cut a clip to fit. An unsupported length is skipped before taking a reservation.
DURATION_LIMITS = {"instagram": (3, 300), "threads": (3, 300), "linkedin": (3, 300),
                   "pinterest": (4, 300), "snapchat": (5, 300), "bluesky": (1, 180)}


def unique(pairs):
    data = dict(pairs)
    if len(pairs) != len(data):
        raise ValueError("Duplicate key in channel configuration")
    return data


def registry():
    data = json.loads(REGISTRY.read_text(), object_pairs_hook=unique)
    sources = {**data["editions"], **data["brands"]}
    if (len(data["editions"]) != 21 or len(data["brands"]) != 6 or len(sources) != 27
            or len(set(sources.values())) != 27
            or any(not re.fullmatch(r"UC[\w-]{22}", v, re.ASCII) for v in sources.values())):
        raise ValueError("Expected 21 editions and six brands with unique YouTube channel IDs")
    return sources


def routes(raw=None):
    """One mapping per verified source. Never infer destination IDs from handles."""
    sources = registry()
    values = json.loads((os.getenv("SYNDICATION_ROUTES") if raw is None else raw) or "{}",
                        object_pairs_hook=unique)
    if not isinstance(values, dict) or values.keys() - sources.keys():
        raise ValueError("Unexpected source in SYNDICATION_ROUTES")
    seen = set()
    result = {}
    for key, yt in sources.items():
        row = values.get(key, {"youtube": yt})
        if (not isinstance(row, dict) or row.get("youtube") != yt
                or row.keys() - {"youtube", *DESTINATIONS}):
            raise ValueError(f"Invalid source binding or platform for {key}")
        result[key] = {}
        for platform in DESTINATIONS:
            ident = row.get(platform)
            if ident is not None:
                if not isinstance(ident, str) or not re.fullmatch(PATTERNS[platform], ident):
                    raise ValueError(f"Invalid {platform} destination for {key}")
                marker = (platform, ident.casefold())
                if marker in seen:
                    raise ValueError(f"Duplicate {platform} destination for {key}")
                seen.add(marker)
            result[key][platform] = ident
    return result


def template():
    return {key: {"youtube": yt, **dict.fromkeys(DESTINATIONS)} for key, yt in registry().items()}


def registered_rumble():
    """Account records only. These do not grant or enable uploads."""
    source = Path(__file__).with_name("rumble-registered.json").read_text(encoding="utf-8")
    rows = routes(source)
    records = json.loads(source, object_pairs_hook=unique)
    if any(set(item) != {"youtube", "rumble"} or not rows[key]["rumble"]
           for key, item in records.items()):
        raise ValueError("Expected a YouTube and Rumble ID for each registered channel")
    return {key: rows[key]["rumble"] for key in records}


def registered_pinterest():
    """Public board pages are a directory, never authorisation to upload."""
    path = Path(__file__).with_name("pinterest-boards.json")
    rows = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
    sources = registry()
    if not isinstance(rows, dict) or rows.keys() != sources.keys():
        raise ValueError("Expected exactly one Pinterest board for each source")
    seen = set()
    for key, entry in rows.items():
        if (not isinstance(entry, dict) or set(entry) != {"youtube", "name", "url"}
                or entry["youtube"] != sources[key] or not isinstance(entry["name"], str)
                or not re.fullmatch(r"[A-Za-z0-9]+(?: [A-Za-z0-9]+)*", entry["name"])):
            raise ValueError(f"Invalid Pinterest source or board for {key}")
        slug = entry["name"].lower().replace(" ", "-")
        if slug in seen or entry["url"] != f"https://za.pinterest.com/{PINTEREST_ACCOUNT}/{slug}/":
            raise ValueError(f"Unexpected or repeated Pinterest URL for {key}")
        seen.add(slug)
    return rows


def inventory():
    rows = routes()
    registered = registered_rumble()
    boards = registered_pinterest()
    lines = ["## Video syndication coverage", "",
             "Board links identify public destinations. Only mapped IDs count toward configured routes.", "",
             "| Source | " + " | ".join(DESTINATIONS) + " |",
             "|" + " --- |" * (len(DESTINATIONS) + 1)]
    for key, row in rows.items():
        cells = ["mapped" if row[name] else "missing" for name in DESTINATIONS]
        if key in registered:
            target = registered[key]
            status = "mapped" if row["rumble"] == target else ("check ID" if row["rumble"] else "registered")
            cells[DESTINATIONS.index("rumble")] = f"[{status}](https://rumble.com/c/c-{target})"
        pin_label = "mapped" if row["pinterest"] else "board created"
        cells[DESTINATIONS.index("pinterest")] = f"[{pin_label}]({boards[key]['url']})"
        lines.append(f"| {key} | " + " | ".join(cells) + " |")
    total = sum(bool(v) for row in rows.values() for v in row.values())
    lines.extend(["", f"{total} of {len(rows) * len(DESTINATIONS)} destination IDs configured."])
    lines.append(f"Rumble channels registered: {len(registered)} of {len(rows)}. Delivery is verified separately.")
    pins = sum(bool(row["pinterest"]) for row in rows.values())
    lines.append(f"Public Pinterest boards registered: {len(boards)} of {len(rows)}. "
                 f"Numeric board IDs configured: {pins}.")
    counts = {p: sum(bool(row[p]) for row in rows.values()) for p in NETWORKS}
    lines.extend(["", "### Additional services", "",
                  f"{sum(counts.values())} of {len(rows) * len(counts)} destination IDs mapped "
                  "outside Rumble and Pinterest. Mapping does not verify posting access.", "",
                  "| Service | Mapped | Unmapped |", "| --- | ---: | ---: |"])
    for name, count in counts.items():
        lines.append(f"| {name} | {count} | {len(rows) - count} |")
    print("\n".join(lines))
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as out:
            print("\n".join(lines), file=out)


if __name__ == "__main__":
    inventory()
