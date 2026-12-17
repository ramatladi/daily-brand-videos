"""Run on GitHub-hosted Linux after a new public YouTube insertion, or verify receipts without uploading."""
import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import tumblr_limits
from .http import Failure, require
from .ledger import Ledger, utc
from .providers import PROVIDERS, title_hash
from .routes import DESTINATIONS, DURATION_LIMITS, registered_pinterest, registered_rumble, registry, routes

SA = ZoneInfo("Africa/Johannesburg")


def error_code(exc):
    return str(exc) if isinstance(exc, Failure) and re.fullmatch("[a-z0-9-]{1,80}", str(exc)) else "validation-error"


def log(line, warning=False):
    print(("::warning::" if warning else "") + line)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as report:
            print("- " + line, file=report)


@dataclass(frozen=True)
class Clip:
    path: Path
    thumb: Path | None
    kind: str
    slot: str
    seconds: float
    youtube: str
    title: str
    description: str
    digest: str
    source: str = ""

    @property
    def title_hash(self):
        return title_hash(self.title)


def inspect_media(key, folder, kind, meta, day):
    require(kind in ("short", "video") and meta["file"] == kind + ".mp4", "bad-media-path")
    require(not meta.get("replaces"), "replacement-held")
    prefix = "gnf-v3-" if len(key) == 2 else "brand-v3-"
    slot = meta["tags"][-1]
    expected = prefix + key.lower() + "-" + day.strftime("%Y%m%d") + "-(morning|evening)-" + kind
    require(re.fullmatch(expected, slot), "wrong-publication-slot")
    require(isinstance(meta["title"], str) and 0 < len(meta["title"].strip()) <= 100
            and isinstance(meta["description"], str) and 0 < len(meta["description"].strip()) <= 5000,
            "bad-metadata")
    path = folder / (kind + ".mp4")
    thumb = folder / (kind + "-thumb.jpg")
    require(path.is_file() and not path.is_symlink() and not thumb.is_symlink(), "untrusted-file")
    info = json.loads(subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries",
         "stream=codec_type,codec_name,width,height:format=duration", "-of", "json", str(path)],
        timeout=30, stderr=subprocess.DEVNULL))
    video = [s for s in info["streams"] if s["codec_type"] == "video"]
    require(len(video) == 1 and video[0]["codec_name"] == "h264"
            and any(s.get("codec_name") == "aac" and s["codec_type"] == "audio" for s in info["streams"]),
            "invalid-video-or-audio")
    dims = (video[0]["width"], video[0]["height"])
    require(dims == ((2160, 3840) if kind == "short" else (3840, 2160)), "wrong-resolution")
    seconds = float(info["format"]["duration"])
    require(math.isfinite(seconds) and 0 < seconds <= (179 if kind == "short" else 300)
            and abs(seconds - meta["seconds"]) <= 0.25, "invalid-duration")
    with path.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    return path, thumb, slot, seconds, digest


def checked_clip(key, folder, kind, meta, receipt, day):
    path, thumb, slot, seconds, digest = inspect_media(key, folder, kind, meta, day)
    require(slot == receipt.get("slot"), "wrong-publication-slot")
    require(re.fullmatch(r"[A-Za-z0-9_-]{11}", receipt["video"]), "invalid-youtube-id")
    require(receipt["sha256"] == digest, "render-changed-after-publication")
    return Clip(path, thumb if thumb.is_file() else None, kind, slot, seconds, receipt["video"],
                meta["title"], meta["description"], digest, source=key)


def read_clips(key, folder):
    path = folder / "syndication.json"
    if not path.is_file():
        return []
    data = json.loads(path.read_text())
    result = json.loads((folder / "result.json").read_text())
    require(data["key"] == key and data["channel"] == registry()[key] and
            data["run"] == os.environ["GITHUB_RUN_ID"] and data["attempt"] == os.environ["GITHUB_RUN_ATTEMPT"],
            "wrong-source-or-run")
    require(result.get("edition", result.get("brand")) == key and not result.get("skipped"), "wrong-render")
    day = date.fromisoformat(result["date"])
    require((datetime.now(SA).date() - day).days in (0, 1), "stale-render")
    return [checked_clip(key, folder, k, result[k], receipt, day) for k, receipt in data["new"].items()]


def prepare(key, mapping):
    providers = {}
    for name, target in mapping.items():
        if not target:
            continue
        try:
            if name == "rumble":
                require(registered_rumble().get(key) == target, "wrong-registered-rumble-id")
            client = PROVIDERS[name](target)
            client.check()
            if name == "pinterest":
                require(client.board_name == registered_pinterest()[key]["name"], "wrong-pinterest-board")
            providers[name] = client
        except Exception as exc:
            log(f"{key} {name} held ({error_code(exc)})", True)
    return providers


def reconcile(store, clients, rows):
    changed = False
    failures = 0
    for row in rows:
        name = row["platform"]
        client = clients.get(name)
        state = row["state"]
        if not client or client.target != row["target"] or name in ("rumble", "pinterest"):
            continue
        if state not in ("accepted", "processed", "watching", "title-match"):
            continue
        try:
            status = client.verify(row)
            if name == "tumblr" and status.get("state") == "verified":
                tumblr_limits.complete(row["slot"])
            if status and any(row.get(k) != v for k, v in status.items()):
                row.update(status, checked=utc())
                changed = True
        except Exception as exc:
            failures += 1
            log(f"{store.key} {name} verification pending ({error_code(exc)})", True)
    if changed:
        store.save()
    return failures


def upload_clip(clip, store, clients):
    eligible = {}
    for name, provider in clients.items():
        # The network schedule cannot select a Pin for the owner, even in live mode.
        if name == "pinterest":
            log(f"{store.key} {clip.kind} pinterest held for individual selection")
            continue
        low, high = DURATION_LIMITS.get(name, (0, 300))
        if low <= clip.seconds <= high:
            eligible[name] = provider
        else:
            log(f"{store.key} {clip.kind} {name} skipped (duration)")
    clients = eligible
    claimed = store.reserve(clip, {name: p.target for name, p in clients.items()})
    errors = 0
    for name, client in clients.items():
        if name not in claimed:
            log(f"{store.key} {clip.kind} {name} already reserved or recorded")
            continue
        if name == "odysee":
            continue
        row = claimed[name]
        try:
            if name == "tumblr" and not tumblr_limits.reserve(clip):
                row.update(state="held-quota")
                log(f"{store.key} {clip.kind} tumblr held by account upload limit")
                continue
            ack = client.upload(clip)
            row.update(ack, state="accepted", submitted=utc())
        except Exception as exc:
            # A timeout may happen *after* a provider has created its post. Do not send the video again.
            row.update(state="review", error=error_code(exc))
            log(f"{store.key} {clip.kind} {name} requires review ({row['error']})", True)
            errors += 1
    if any(n != "odysee" for n in claimed):
        store.save()
    errors += reconcile(store, clients, claimed.values())
    for name, row in claimed.items():
        log(f"{store.key} {clip.kind} {name} {row['state']} " + row.get("url", ""))
    return errors


def verification_months(today):
    months = {today.strftime("%Y-%m"), (today - timedelta(days=7)).strftime("%Y-%m")}
    return sorted(months)


def run(key, folder=None, verify=False):
    require(os.environ.get("GITHUB_REPOSITORY") == "ramatladi/daily-brand-videos"
            and os.environ.get("GITHUB_REF") == "refs/heads/main"
            and os.environ.get("GITHUB_EVENT_NAME") in ("schedule", "workflow_dispatch"), "untrusted-run")
    network = routes()
    mapping = dict(network[key])
    if mapping["vimeo"] and sum(bool(r["vimeo"]) for r in network.values()) > 1 and not verify:
        mapping["vimeo"] = None
        log(f"{key} vimeo held because more than one free channel was mapped", True)
    # Only the manual editor gets access to the Pinterest credential.
    mapping["pinterest"] = None
    mode = os.getenv("SYNDICATION_MODE") or "check"
    require(mode in {"check", "live", "off"}, "unknown-mode")
    if mode == "off" or not any(mapping.values()):
        log(f"{key} syndication inactive, {sum(bool(t) for t in mapping.values())} of {len(DESTINATIONS)} IDs configured")
        return 0
    clips = [] if verify else read_clips(key, folder)
    if not clips and not verify:
        log(f"{key} no newly published media")
        return 0
    clients = prepare(key, mapping)
    failed = sum(bool(t) for t in mapping.values()) - len(clients)
    log(f"{key} mode {mode}, {len(clients)} of {len(DESTINATIONS)} routes prepared")
    if mode == "check" or not clients:
        return failed
    if verify:
        for month in verification_months(datetime.now(SA).date()):
            store = Ledger(key, month)
            recent = [row for row in store.rows if
                      datetime.fromisoformat(row["time"]) >= datetime.now(SA) - timedelta(days=7)]
            if recent:
                failed += reconcile(store, clients, recent)
                for name in clients:
                    values = [r["state"] for r in recent if r["platform"] == name]
                    if values:
                        log(f"{key} {name} " + ", ".join(f"{s} {values.count(s)}" for s in sorted(set(values))))
        return failed
    day = date.fromisoformat(json.loads((folder / "result.json").read_text())["date"])
    for clip in clips:
        selected = clients.copy()
        if "tumblr" in selected and not tumblr_limits.selected(key, clip.kind, day, network):
            del selected["tumblr"]
            log(f"{key} {clip.kind} tumblr outside today's rotation")
        if not selected:
            continue
        store = Ledger(key, day.strftime("%Y-%m"))
        try:
            failed += upload_clip(clip, store, selected)
        finally:
            for path in clip.path.parent.glob(f"social-{clip.digest}-*.mp4"):
                path.unlink(missing_ok=True)
    return failed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("key", choices=list(registry()))
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--verify", action="store_true")
    action.add_argument("--folder", type=Path)
    args = parser.parse_args()
    try:
        return 1 if run(args.key, args.folder, args.verify) else 0
    except Exception as exc:
        log(f"{args.key} delivery stopped ({error_code(exc)})", True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
