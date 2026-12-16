"""One owner-selected video Pin per manual run. Never publish from a schedule."""
import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlencode

from .common import caption, identifier, setting
from .deliver import Clip, SA, error_code, inspect_media, log, read_clips, utc
from .http import Failure, request, require
from .ledger import Ledger
from .media import REPO
from .networks import Pinterest
from .routes import NUMERIC, PINTEREST_ACCOUNT, registered_pinterest, registry, unique

WORKFLOW = f"https://github.com/{REPO}/actions/workflows/syndication-pinterest.yml"


def resolve_boards():
    """Discover IDs in memory only. Exclude collaborators and fail on ambiguous results."""
    token = setting("PINTEREST_TOKEN")
    account = request("GET", Pinterest.api + "/user_account", token=token)
    require(account.get("username") == PINTEREST_ACCOUNT, "wrong-pinterest-account")
    expected = {b["name"]: k for k, b in registered_pinterest().items()}
    found, cursors = {}, set()
    params = {"privacy": "PUBLIC", "page_size": 50}
    for _ in range(20):
        data = request("GET", Pinterest.api + "/boards?" + urlencode(params), token=token)
        require(isinstance(data.get("items"), list), "invalid-board-response")
        for board in data["items"]:
            if (board.get("privacy") != "PUBLIC" or
                    (board.get("owner") or {}).get("username") != PINTEREST_ACCOUNT):
                continue
            key = expected.get(board.get("name"))
            if key:
                uid = identifier(board["id"], NUMERIC)
                require(key not in found and uid not in found.values(), "ambiguous-board")
                found[key] = uid
        cursor = data.get("bookmark")
        if cursor is None or cursor == "":
            return found
        require(isinstance(cursor, str) and len(cursor) <= 4096 and cursor not in cursors, "bad-board-cursor")
        cursors.add(cursor)
        params["bookmark"] = cursor
    raise Failure("board-list-incomplete")


def stem(key):
    require(key in registry(), "unknown-source")
    return "v3-" + (key.lower() if len(key) == 2 else "brand-" + key)


def selection(key, day, clip):
    """Public content fingerprint. Authority comes only from the owner's manual run."""
    require(4 <= clip.seconds <= 300 and clip.kind in ("video", "short"), "unsupported-pin")
    require(clip.thumb and not clip.thumb.is_symlink() and clip.thumb.is_file()
            and 0 < clip.thumb.stat().st_size <= 2_000_000, "pin-cover-unavailable")
    require(re.fullmatch(r"[A-Za-z0-9_-]{11}", clip.youtube), "invalid-youtube-id")
    cover = hashlib.sha256(clip.thumb.read_bytes()).hexdigest()
    prefix = f"{day.isoformat()}.{key}.{clip.kind}.{clip.youtube}"
    binding = [prefix, registered_pinterest()[key], clip.slot, clip.digest, cover, clip.title, caption(clip, 490)]
    body = json.dumps(binding, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return prefix + "." + hashlib.sha256(body.encode()).hexdigest()


def parse_selection(value, today):
    match = re.fullmatch(r"(\d{4}-\d\d-\d\d)\.([A-Za-z0-9]{1,32})\.(video|short)\.([A-Za-z0-9_-]{11})\.[0-9a-f]{64}",
                         value, re.ASCII)
    require(match, "choose-one-review-code")
    raw, key, kind, video = match.groups()
    day = date.fromisoformat(raw)
    require(key in registry() and (today - day).days in (0, 1), "unknown-or-expired-selection")
    return day, key, kind, video


def review(key, folder):
    """Only newly inserted public YouTube uploads get a review entry."""
    clips = read_clips(key, folder)
    if not clips:
        return
    day = date.fromisoformat(json.loads((folder / "result.json").read_text())["date"])
    board = registered_pinterest()[key]
    for clip in clips:
        try:
            code = selection(key, day, clip)
        except Failure:
            log(f"{key} {clip.kind} unavailable for Pinterest review")
            continue
        url = f"https://github.com/{REPO}/releases/download/staging-{day}/{stem(key)}-{clip.kind}-thumb.jpg"
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            print(f"\n### Review one {clip.kind} for {board['name']}\n", file=out)
            print(f"[Watch video](https://www.youtube.com/watch?v={clip.youtube}) · [Cover]({url}) · "
                  f"[Destination board]({board['url']})\n", file=out)
            print("    " + "\n    ".join(caption(clip, 490).splitlines()), file=out)
            print(f"\nReview code\n\n    {code}\n\n[Open the owner workflow]({WORKFLOW})\n", file=out)
            print("Publication requires a separate selection for each video. "
                  "The code expires after the next South African calendar day or when staged files change.\n", file=out)


def recover(code, folder, today):
    day, key, kind, video = parse_selection(code, today)
    base = stem(key)
    names = {base + ".json": "result.json", base + "-" + kind + ".mp4": kind + ".mp4",
             base + "-" + kind + "-thumb.jpg": kind + "-thumb.jpg"}
    command = ["gh", "release", "download", f"staging-{day}", "--repo", REPO, "--dir", str(folder)]
    for name in names:
        command.extend(["--pattern", name])
    subprocess.run(command, check=True, timeout=600, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   env={"GH_TOKEN": os.environ["GH_TOKEN"], "HOME": os.environ["HOME"], "PATH": os.environ["PATH"]})
    for name, dest in names.items():
        asset = folder / name
        require(not asset.is_symlink() and asset.is_file(), "missing-staged-media")
        asset.rename(folder / dest)
    result = json.loads((folder / "result.json").read_text(), object_pairs_hook=unique)
    require(result.get("edition" if len(key) == 2 else "brand") == key and not result.get("skipped")
            and result["date"] == day.isoformat(), "wrong-staged-render")
    meta = result[kind]
    path, thumb, slot, seconds, digest = inspect_media(key, folder, kind, meta, day)
    clip = Clip(path, thumb, kind, slot, seconds, video, meta["title"], meta["description"], digest)
    require(selection(key, day, clip) == code, "review-changed-media")
    return key, day, clip


def publish_one(key, day, clip, board_id):
    client = Pinterest(board_id)
    client.check()
    require(client.board_name == registered_pinterest()[key]["name"], "wrong-pinterest-board")
    # The ledger contains only our internal source key, never the Pinterest board ID or Pin response.
    store = Ledger(key, day.strftime("%Y-%m"))
    row = store.reserve(clip, {"pinterest": key}).get("pinterest")
    require(row, "already-reserved-or-sent")
    try:
        response = client.upload(clip)
        status = client.verify(response)
        require(status.get("state") == "verified", "verify-in-pinterest")
    except Exception:
        row.update(state="review", checked=utc())
        store.save()
        raise Failure("check-pinterest-before-any-retry") from None
    row.update(state="verified", checked=utc())
    store.save()
    log(f"{key} {clip.kind} submitted and checked on the selected board.")


def owner_run():
    require(os.getenv("GITHUB_REPOSITORY") == REPO and os.getenv("GITHUB_REF") == "refs/heads/main"
            and os.getenv("GITHUB_EVENT_NAME") == "workflow_dispatch"
            and os.getenv("GITHUB_ACTOR") == os.getenv("GITHUB_TRIGGERING_ACTOR") == REPO.split("/")[0]
            and os.getenv("GITHUB_RUN_ATTEMPT") == "1", "owner-manual-run-required")
    action = os.environ["PIN_ACTION"]
    code = os.getenv("PIN_SELECTION", "")
    if action == "Check boards":
        require(not code, "unexpected-selection")
        found = resolve_boards()
        log(f"Matched {len(found)} of {len(registry())} expected public boards. No content sent.")
        require(found.keys() == registry().keys(), "board-check-incomplete")
        return
    require(action == "Publish one Pin" and os.getenv("PIN_ACCESS") == "standard"
            and os.getenv("PIN_CONFIRMED") == "true", "individual-confirmation-and-standard-access-required")
    today = datetime.now(SA).date()
    _, key, _, _ = parse_selection(code, today)
    found = resolve_boards()
    require(key in found, "selected-board-missing")
    with tempfile.TemporaryDirectory() as directory:
        key, day, clip = recover(code, Path(directory), today)
        publish_one(key, day, clip, found[key])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--review", type=Path)
    args = parser.parse_args()
    try:
        if args.review:
            review(os.environ["SOURCE_KEY"], args.review)
        else:
            owner_run()
        return 0
    except Exception as exc:
        log(f"Pinterest stopped ({error_code(exc)})", True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
