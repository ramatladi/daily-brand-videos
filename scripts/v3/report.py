"""Results at 24 hours, 72 hours, 7 days and 28 days after each upload, compared only with uploads of the same age and kind.

    python -m scripts.v3.report snapshot KEY FILE.jsonl     add one reading of the channel's uploads (read-only calls)
    python -m scripts.v3.report metricool EXPORT.json KEY FILE.jsonl     add a reading from a Metricool export
    python -m scripts.v3.report table FILE.jsonl            print the comparison as JSON

A number nobody could read is None and is counted as missing. It is never turned into 0, and medians never include it.
Views at 24 and 72 hours can only come from readings taken at those ages: YouTube Analytics reports whole days, some days late.
Not offered per video by the YouTube Analytics API, so always missing here unless a Studio export is added: a Short's "stayed to watch"
and thumbnail click-through rate. Conversions need a figure from the site's own analytics.
"""

import argparse
import json
import os
import re
import statistics
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

WINDOWS = {"24h": (24, 3), "72h": (72, 6), "7d": (168, 12), "28d": (672, 24)}   # hours after publishing, and the tolerance
SCOPE = "https://www.googleapis.com/auth/yt-analytics.readonly"
SHORT = ("views", "engaged_views", "stayed_to_watch", "percent_viewed", "subs_per_1000")
VIDEO = ("views", "ctr", "retention_30s", "watch_minutes", "average_seconds", "subs_per_1000")
SECONDS = re.compile(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?")


def when(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def kind_of(tags, title, description, seconds):
    """short or video from this repository's own marks; "unknown" rather than a guess for a clip that could be either."""
    marks = " ".join(tags or [])
    if re.search(r"-short\b", marks) or "#shorts" in title.lower() or "In this Short" in description:
        return "short"
    if re.search(r"-video\b", marks) or "In this bulletin" in description or (seconds or 0) > 180:
        return "video"
    return "unknown"


def per_thousand(subscribers, engaged):
    return round(1000 * subscribers / engaged, 2) if subscribers is not None and engaged else None


def retention_at(curve, seconds, at=30):
    """Share still watching at `at` seconds from [(elapsed share, watch ratio)]; None for shorter videos or no curve."""
    if not curve or not seconds or seconds <= at:
        return None
    return round(min(curve, key=lambda point: abs(point[0] - at / seconds))[1], 3)


def reading(row, window, metric=None):
    """The reading taken nearest to the window's age, or None when none was taken in time."""
    age, tolerance = WINDOWS[window]
    near = [(abs((when(r["read_at"]) - when(row["published"])).total_seconds() / 3600 - age), r) for r in row["readings"]]
    near = [item for item in near if item[0] <= tolerance and (metric is None or item[1].get(metric) is not None)]
    return min(near, key=lambda item: item[0])[1] if near else None


def gather(lines):
    rows = {}
    for line in lines:
        item = json.loads(line) if isinstance(line, str) else line
        if item.get("privacy", "public") != "public":
            continue
        row = rows.setdefault((item["channel"], item["id"]), {k: item[k] for k in ("channel", "id", "title", "kind", "published")} | {"readings": []})
        if row["kind"] == "unknown" and item["kind"] in ("short", "video"):
            row["kind"] = item["kind"]
        row["readings"].append(item)
    return list(rows.values())


def table(rows, now):
    """{channel: {kind: {window: {metric: {median, n, zero, missing}}}}}; an upload too young for a window is "waiting"."""
    out = {}
    for row in rows:
        for window, (age, tolerance) in WINDOWS.items():
            cell = out.setdefault(row["channel"], {}).setdefault(row["kind"], {}).setdefault(window, {"waiting": 0, "values": {}})
            found = reading(row, window)
            if found is None and (now - when(row["published"])).total_seconds() / 3600 < age + tolerance:
                cell["waiting"] += 1
                continue
            metrics = {"short": SHORT, "video": VIDEO}.get(row["kind"], ("views",))
            for metric in metrics:
                # A public count must not hide a nearby private analytics reading.
                found = reading(row, window, metric)
                cell["values"].setdefault(metric, []).append(found.get(metric) if found else None)
    for kinds in out.values():
        for windows in kinds.values():
            for window, cell in windows.items():
                windows[window] = {"waiting": cell["waiting"]} | {metric: {
                    "median": statistics.median(known) if (known := [v for v in values if v is not None]) else None,
                    "n": len(known), "zero": sum(v == 0 for v in known), "missing": len(values) - len(known)}
                    for metric, values in cell["values"].items()}
    return out


def metricool(export, channel, now):
    """A Metricool getAnalyticsDataByMetrics export with YTVP02, 05, 06, 07, 08 and 17 (its times are South African)."""
    columns = export["headers"][0]["columns"]
    number = lambda text: None if text in (None, "") else float(text)
    for values in export["rows"]:
        row = dict(zip(columns, values))
        published = datetime.strptime(row["YTVP02"], "%Y%m%d%H%M%S").replace(tzinfo=timezone(timedelta(hours=2)))
        seconds, link = number(row.get("YTVP08")), row["YTVP05"]
        url = urlsplit(link)
        video_id = parse_qs(url.query).get("v", [url.path.rstrip("/").split("/")[-1]])[0]
        yield {"channel": channel, "id": video_id, "title": row["YTVP17"], "published": published.isoformat(),
               "kind": "short" if "#shorts" in row["YTVP17"].lower() or "/shorts/" in link else "unknown", "read_at": now.isoformat(),
               "source": "metricool", "views": number(row.get("YTVP06")), "watch_minutes": number(row.get("YTVP07")), "average_seconds": seconds}


def analytics(service, video_id, published, seconds, now):
    """YouTube Analytics for one upload: {} when the sign-in may not read it."""
    common = {"ids": "channel==MINE", "startDate": published[:10], "endDate": now.date().isoformat(), "filters": f"video=={video_id}"}
    names = "engagedViews,averageViewPercentage,estimatedMinutesWatched,averageViewDuration,subscribersGained,subscribersLost"
    rows = service.reports().query(metrics=names, **common).execute(num_retries=2).get("rows") or []
    if not rows:
        return {}   # not processed yet: missing, not zero
    engaged, percent, minutes, average, gained, lost = rows[0]
    curve = service.reports().query(metrics="audienceWatchRatio", dimensions="elapsedVideoTimeRatio", **common).execute(num_retries=2).get("rows") or []
    return {"engaged_views": engaged, "percent_viewed": percent, "watch_minutes": minutes, "average_seconds": average,
            "subs_per_1000": per_thousand(gained - lost, engaged), "retention_30s": retention_at(curve, seconds)}


def snapshot(channel, now):
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
    from google.auth.exceptions import RefreshError
    from google.oauth2.credentials import Credentials

    from scripts.edition_video.publish import load_api
    from scripts.v3.history import recent_uploads

    api, service = load_api(), None
    try:
        service = build("youtubeAnalytics", "v2", cache_discovery=False, credentials=Credentials(
            None, refresh_token=os.environ["YT_REFRESH_TOKEN"], client_id=os.environ["YT_CLIENT_ID"],
            client_secret=os.environ["YT_CLIENT_SECRET"], token_uri="https://oauth2.googleapis.com/token", scopes=[SCOPE]))
        service.reports().query(ids="channel==MINE", startDate="2026-12-01", endDate="2026-12-02", metrics="views").execute()
    except (HttpError, RefreshError):
        print(f"::warning::{channel}: this sign-in has no {SCOPE}; only public counts are read, the rest stays missing")
        service = None
    ids = [video["id"] for video in recent_uploads(api)]
    for start in range(0, len(ids), 50):
        for video in api.videos().list(part="snippet,contentDetails,statistics,status", id=",".join(ids[start:start + 50])).execute(num_retries=3)["items"]:
            if video.get("status", {}).get("privacyStatus") != "public":
                continue
            info, parts = video["snippet"], SECONDS.fullmatch(video["contentDetails"].get("duration", ""))
            seconds = sum(int(n or 0) * unit for n, unit in zip(parts.groups(), (3600, 60, 1))) if parts else None
            if (now - when(info["publishedAt"])).days > 30:
                continue
            views = video.get("statistics", {}).get("viewCount")
            extra = {}
            if service:
                try:
                    extra = analytics(service, video["id"], info["publishedAt"], seconds, now)
                except (HttpError, RefreshError):
                    print(f"::warning::{channel}: analytics incomplete, preserving public counts")
            yield {"channel": channel, "id": video["id"], "title": info["title"], "published": info["publishedAt"], "read_at": now.isoformat(),
                   "kind": kind_of(info.get("tags"), info["title"], info.get("description", ""), seconds), "source": "youtube",
                   "views": None if views is None else int(views)} | extra


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=("snapshot", "metricool", "table"))
    parser.add_argument("paths", nargs="+")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    if args.action == "table":
        print(json.dumps(table(gather(Path(args.paths[0]).read_text().splitlines()), now), indent=1))
        return
    rows = snapshot(args.paths[0], now) if args.action == "snapshot" else metricool(json.loads(Path(args.paths[0]).read_text()), args.paths[1], now)
    with Path(args.paths[-1]).open("a", encoding="utf-8") as out:
        count = sum(bool(out.write(json.dumps(row, ensure_ascii=False) + "\n")) for row in rows)
    print(f"V3_REPORT {count} readings added")


if __name__ == "__main__":
    main()
