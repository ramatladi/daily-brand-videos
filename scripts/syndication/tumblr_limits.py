"""One publisher account across parallel brand and edition jobs. No credentials in receipts."""
import base64
import json
import math
import os
import random
import re
import time

from .http import Failure, request, require
from .ledger import BRANCH
from .media import REPO

COUNT, SECONDS, WINDOW = 20, 3600, 86400
URL = f"https://api.github.com/repos/{REPO}/contents/receipts/tumblr-window.json"


def selected(key, kind, day, network):
    """Rotate up to ten Shorts and ten full videos among configured public blogs."""
    active = [source for source, row in network.items() if row.get("tumblr")]
    if key not in active or kind not in ("short", "video"):
        return False
    if len(active) <= COUNT // 2:
        return True
    # Offset the formats so up to 20 distinct sources get a turn on each publication day.
    start = day.toordinal() * (COUNT // 2)
    if kind == "video":
        start += len(active) // 2
    return (active.index(key) - start) % len(active) < COUNT // 2


def load_window(token, now):
    try:
        doc = request("GET", URL + "?ref=" + BRANCH, token=token)
    except Failure as exc:
        if str(exc) == "http-404":
            return None, []
        raise
    rows = json.loads(base64.b64decode(doc["content"]))
    require(doc.get("sha") and isinstance(rows, list) and len(rows) <= COUNT, "invalid-tumblr-window")
    recent = []
    for row in rows:
        require(isinstance(row, dict) and set(row) - {"busy"} == {"time", "seconds", "slot"}
                and ("busy" not in row or row["busy"] is True)
                and type(row["time"]) is int and row["time"] > 0
                and type(row["seconds"]) is int and 0 < row["seconds"] <= 300
                and isinstance(row["slot"], str) and re.fullmatch(r"[a-z0-9-]{1,96}", row["slot"]),
                "invalid-tumblr-reservation")
        if row["time"] > now - WINDOW:
            recent.append(row)
    require(sum(bool(r.get("busy")) for r in recent) <= 1, "invalid-tumblr-window")
    return doc["sha"], recent


def live_token():
    require(os.getenv("GITHUB_REPOSITORY") == REPO and os.getenv("GITHUB_REF") == "refs/heads/main"
            and os.getenv("GITHUB_EVENT_NAME") in ("workflow_dispatch", "schedule")
            and os.getenv("SYNDICATION_MODE") == "live", "untrusted-tumblr-job")
    token = os.environ["GH_TOKEN"]
    require(token, "missing-receipt-token")
    return token


def complete(slot):
    """Only a verified publication for the same slot can free the account for another upload."""
    token = live_token()
    sha, rows = load_window(token, int(time.time()))
    active = next((r for r in rows if r.get("busy") and r["slot"] == slot), None)
    if not active:
        return
    del active["busy"]
    data = {"branch": BRANCH, "sha": sha, "message": "Confirm Tumblr video publication",
            "content": base64.b64encode(json.dumps(rows).encode()).decode()}
    result = request("PUT", URL, token=token, data=data)
    require(result.get("content", {}).get("sha"), "tumblr-completion-unconfirmed")


def reserve(clip):
    """Claim both the account's single upload slot and daily capacity in one conditional write."""
    token = live_token()
    seconds = math.ceil(clip.seconds)
    require(token and 0 < seconds <= 300 and re.fullmatch(r"[a-z0-9-]{1,96}", clip.slot),
            "bad-tumblr-request")
    for attempt in range(7):
        now = int(time.time())
        sha, rows = load_window(token, now)
        if (len(rows) >= COUNT or seconds + sum(r["seconds"] for r in rows) > SECONDS
                or any(r["slot"] == clip.slot for r in rows)):
            return False
        if any(r.get("busy") for r in rows):
            if attempt == 6:
                return False
            time.sleep(random.uniform(12, 18))
            continue
        rows.append({"time": now, "seconds": seconds, "slot": clip.slot, "busy": True})
        data = {"branch": BRANCH, "message": "Reserve Tumblr upload capacity",
                "content": base64.b64encode(json.dumps(rows).encode()).decode()}
        if sha:
            data["sha"] = sha
        try:
            result = request("PUT", URL, token=token, data=data)
            require(result.get("content", {}).get("sha"), "tumblr-reservation-unconfirmed")
            return True
        except Failure as exc:
            # 409 means the file changed. 422 may mean another job just created the file.
            conflict = str(exc) == "http-409" or (sha is None and str(exc) == "http-422")
            if not conflict or attempt == 6:
                raise
            time.sleep(random.uniform(0.15, min(6, 2 ** attempt)))
