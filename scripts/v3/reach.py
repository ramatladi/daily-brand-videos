"""Read public view counts for known channels. Never request private analytics or publish."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from scripts.v3.report import SECONDS, kind_of, when


# Public comparison channels only. This list is never used for upload routing.
PUBLIC_HANDLES = (
    "EverythingYouWantGlobal", "AmericanHipHopAndRandB", "MirageTropicalRecords",
    "BestUnitedStatesCartoons", "BestEarthlyMemes", "MrWiseWords", "BeautifulLadiesOnly",
    "OnlyNerdsHQ", "VeritasRecruitmentAgency", "FriendlyCollege", "AcneMedicineJohannesburg",
    "DermatologistJoburgMidrand", "DermatologyJoburgBedfordview", "DermatologyCapeTown",
    "DermatologyDurbanUmhlanga", "SkincareJoburgRosebank", "SkincareDurbanWestville",
)


def registry(config):
    return config["editions"] | config["brands"] | {name: "@" + name for name in PUBLIC_HANDLES}


def client():
    form = {"client_id": os.environ["YT_CLIENT_ID"], "client_secret": os.environ["YT_CLIENT_SECRET"],
            "refresh_token": os.environ["YT_REFRESH_TOKEN"], "grant_type": "refresh_token"}
    with urlopen("https://oauth2.googleapis.com/token", urlencode(form).encode(), timeout=20) as response:
        token = json.load(response)["access_token"]

    def get(resource, **query):
        if resource not in ("channels", "playlistItems", "videos"):
            raise ValueError("Unknown public resource")
        request = Request("https://www.googleapis.com/youtube/v3/" + resource + "?" + urlencode(query),
                          headers={"Authorization": "Bearer " + token})
        with urlopen(request, timeout=20) as response:
            return json.load(response)
    return get


def collect(get, channel, channel_id, now):
    if channel_id.startswith("@"):
        listing = get("channels", part="snippet,contentDetails", forHandle=channel_id)["items"]
        if len(listing) != 1 or listing[0]["snippet"].get("customUrl", "").casefold() != channel_id.casefold():
            raise ValueError("Handle unavailable")
        channel_id = listing[0]["id"]
    else:
        listing = get("channels", part="contentDetails", id=channel_id)["items"]
    if len(listing) != 1 or listing[0]["id"] != channel_id:
        raise ValueError("Channel mismatch")
    uploads = listing[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    token, seen = "", set()
    for _ in range(6):
        page = get("playlistItems", part="contentDetails", playlistId=uploads, maxResults=50, pageToken=token)
        ids = [x["contentDetails"]["videoId"] for x in page["items"]]
        if not ids:
            break
        items = get("videos", part="snippet,contentDetails,status,statistics", id=",".join(ids))["items"]
        for v in items:
            if v["id"] in seen or v.get("status", {}).get("privacyStatus") != "public":
                continue
            info = v["snippet"]
            if info["channelId"] != channel_id or v["id"] not in ids:
                raise ValueError("Unexpected upload")
            seen.add(v["id"])
            hours = (now - when(info["publishedAt"])).total_seconds() / 3600
            if not 0 <= hours <= 696:
                continue
            parts = SECONDS.fullmatch(v["contentDetails"].get("duration", ""))
            seconds = sum(int(n or 0)*u for n, u in zip(parts.groups(), (3600, 60, 1))) if parts else None
            count = v.get("statistics", {}).get("viewCount")
            # Omit titles, descriptions, account metadata and login information from artifacts.
            yield dict(channel=channel, id=v["id"], title="", published=info["publishedAt"], read_at=now.isoformat(),
                       source="public", kind=kind_of(info.get("tags"), info["title"], info.get("description", ""), seconds),
                       views=int(count) if count is not None else None)
        token = page.get("nextPageToken")
        if not token:
            break
        if all(x["contentDetails"].get("videoPublishedAt") and
               (now - when(x["contentDetails"]["videoPublishedAt"])).days >= 31 for x in page["items"]):
            break


def run(get, channels, now, folder):
    rows, failed, counts = [], [], {}
    for name, channel_id in channels.items():
        try:
            batch = list(collect(get, name, channel_id, now))
            counts[name] = len(batch)
            rows.extend(batch)
        except Exception as error:
            failed.append(name)
            print(f"::warning::{name} unavailable ({type(error).__name__})")
    folder.mkdir(exist_ok=True)
    with (folder / "counts.jsonl").open("w") as out:
        for row in rows:
            print(json.dumps(row), file=out)
    (folder / "coverage.json").write_text(json.dumps(dict(as_of=now.isoformat(), attempted=len(channels),
                                                          failed=failed, counts=counts, public_uploads=len(rows))))
    print(f"Channels checked: {len(counts)}. With recent uploads: {sum(n > 0 for n in counts.values())}")
    print(f"Read {len(rows)} public uploads. Unavailable channels: {len(failed)}")
    return len(failed)


def compare(history, folder, now):
    from scripts.v3.report import gather, table
    records = {}
    for path in [history / "counts.jsonl", folder / "counts.jsonl"]:
        if not path.is_file():
            continue
        for line in path.read_text().splitlines():
            item = json.loads(line)
            if (now - when(item["published"])).days < 35:
                records[item["channel"], item["id"], item["read_at"]] = item
    (folder / "counts.jsonl").write_text("".join(json.dumps(item) + "\n" for item in records.values()))
    (folder / "comparison.json").write_text(json.dumps(table(gather(records.values()), now), indent=2))


if __name__ == "__main__":
    config = json.loads(Path("scripts/channels.json").read_text())
    channels = registry(config)
    now = datetime.now(timezone.utc)
    failures = run(client(), channels, now, Path("reach"))
    compare(Path("previous"), Path("reach"), now)
    raise SystemExit(int(bool(failures)))
