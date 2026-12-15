"""Atomic reservations on a dedicated branch. No video files or tokens are persisted here."""
import base64
import json
import os
import re
import time
from datetime import datetime, timezone

from .http import Failure, request, require
from .routes import registry

BRANCH = "syndication-receipts"


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Ledger:
    def __init__(self, key, month):
        require(key in registry() and re.fullmatch(r"\d{4}-\d\d", month), "invalid-ledger-path")
        self.key = key
        self.month = month
        require(os.getenv("GITHUB_REPOSITORY") == "ramatladi/daily-brand-videos", "wrong-repository")
        self.token = os.environ["GH_TOKEN"]
        require(self.token, "missing-receipt-token")
        self.url = ("https://api.github.com/repos/ramatladi/daily-brand-videos/contents/"
                    f"receipts/{month}/{key}.json")
        self.sha, self.rows = self.load()

    def load(self):
        try:
            record = request("GET", self.url + "?ref=" + BRANCH, token=self.token)
        except Failure as error:
            if str(error) == "http-404":
                return None, []
            raise
        payload = json.loads(base64.b64decode(record["content"]))
        require(payload["source"] == registry()[self.key] and payload["month"] == self.month
                and isinstance(payload["items"], list), "wrong-receipt-file")
        return record["sha"], payload["items"]

    def save(self):
        payload = {"source": registry()[self.key], "month": self.month, "items": self.rows}
        raw = json.dumps(payload, separators=(",", ":")).encode()
        require(len(raw) < 950000, "receipt-limit")
        data = {"branch": BRANCH, "message": f"Update {self.key} delivery receipts for {self.month}",
                "content": base64.b64encode(raw).decode()}
        if self.sha:
            data["sha"] = self.sha
        for attempt in range(4):
            try:
                result = request("PUT", self.url, token=self.token, data=data)
                self.sha = result["content"]["sha"]
                return
            except Failure as error:
                if str(error) not in ("http-409", "http-422") or attempt == 3:
                    raise
                # A different source may have updated the branch. Never overwrite this source's newer file.
                time.sleep(2 ** attempt)
                require(self.load()[0] == self.sha, "concurrent-receipt-update")

    def reserve(self, clip, targets):
        claimed = {}
        for name, target in targets.items():
            if any(row["platform"] == name and
                   (row["slot"] == clip.slot or row["youtube"] == clip.youtube or row["sha256"] == clip.digest)
                   for row in self.rows):
                continue
            row = {"platform": name, "target": target, "youtube": clip.youtube, "slot": clip.slot,
                   "sha256": clip.digest, "title_hash": clip.title_hash, "time": utc(),
                   "state": "watching" if name == "odysee" else "reserved"}
            self.rows.append(row)
            claimed[name] = row
        if claimed:
            self.save()   # mandatory durable barrier before any provider receives bytes
        return claimed
