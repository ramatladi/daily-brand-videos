"""A channel's recent stories read from the repository's own staging releases, for previews that have no YouTube sign-in.

    python -m scripts.v3.staged KEY OUT.json      (needs `gh` and a read-only GH_TOKEN)
"""

import json
import os
import subprocess
import sys
from pathlib import Path

from scripts.v3.history import summarise


def gh(*args):
    return subprocess.run(["gh", "api", *args], check=True, capture_output=True, text=True).stdout


def main(key, out):
    name = f"v3-{key.lower()}.json" if key.isupper() else f"v3-brand-{key}.json"
    repo = os.environ.get("GITHUB_REPOSITORY", "ramatladi/daily-brand-videos")
    videos = []
    for release in json.loads(gh(f"repos/{repo}/releases?per_page=30")):
        for asset in release["assets"]:
            if release["tag_name"].startswith("staging-") and asset["name"] == name:
                result = json.loads(gh("-H", "Accept: application/octet-stream", f"repos/{repo}/releases/assets/{asset['id']}"))
                videos += [{"snippet": result[kind]} for kind in ("short", "video") if isinstance(result.get(kind), dict)]
    data = summarise(videos)
    Path(out).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"V3_STAGED {key}: {len(videos)} staged items, {len(data['urls'])} links, {len(data['titles'])} titles")


if __name__ == "__main__":
    main(*sys.argv[1:3])
