"""Short-lived social versions of a confirmed YouTube upload on the same runner."""
import hashlib
import json
import os
import secrets
import subprocess
from contextlib import contextmanager
from pathlib import Path

from .http import request, require

REPO = "ramatladi/daily-brand-videos"


def encode(clip, compact=False):
    """Keep the full edit and orientation. Never trim a bulletin to fit a service."""
    width, height = ((720, 1280) if compact else (1080, 1920))
    if clip.kind == "video":
        width, height = height, width
    limit = 38_000_000 if compact else 490_000_000
    rate = min(2600 if compact else 6500, int(0.93 * limit * 8 / (1000 * clip.seconds)) - 128)
    require(rate >= 600, "media-budget-too-small")
    target = Path(clip.path).with_name(f"social-{clip.digest}-{width}.mp4")
    require(not target.is_symlink(), "unsafe-output")
    if not target.is_file():
        tmp = target.with_suffix(".partial.mp4")
        require(not tmp.is_symlink(), "unsafe-output")
        clean = {"PATH": os.environ["PATH"]}
        try:
            subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(clip.path),
                            "-map", "0:v:0", "-map", "0:a:0", "-map_metadata", "-1",
                            "-vf", f"scale={width}:{height}:flags=lanczos,setsar=1,fps=30",
                            "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "veryfast",
                            "-b:v", f"{rate}k", "-maxrate", f"{rate}k", "-bufsize", f"{rate*2}k",
                            "-g", "60", "-flags", "+cgop", "-c:a", "aac", "-b:a", "128k",
                            "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(tmp)],
                           check=True, timeout=600, env=clean, stderr=subprocess.DEVNULL)
            media = json.loads(subprocess.check_output(
                ["ffprobe", "-v", "error", "-show_entries", "stream=width,height,codec_name:format=duration",
                 "-of", "json", str(tmp)], timeout=30, env=clean, stderr=subprocess.DEVNULL))
            video, audio = media["streams"]
            require(video["codec_name"] == "h264" and audio["codec_name"] == "aac"
                    and (video["width"], video["height"]) == (width, height)
                    and abs(float(media["format"]["duration"]) - clip.seconds) < 0.25
                    and 0 < tmp.stat().st_size <= limit, "invalid-delivery-video")
            tmp.replace(target)
        finally:
            tmp.unlink(missing_ok=True)
    require(0 < target.stat().st_size <= limit, "delivery-file-too-large")
    return target


@contextmanager
def fetchable(path, clip):
    """Give Meta a fetch URL on today's existing public staging release, never a token."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    token = os.environ["GH_TOKEN"]
    require(token and os.getenv("GITHUB_REPOSITORY") == REPO and
            os.getenv("GITHUB_REF") == "refs/heads/main", "untrusted-staging-run")
    tag = "staging-" + datetime.now(ZoneInfo("Africa/Johannesburg")).date().isoformat()
    base = f"https://api.github.com/repos/{REPO}/releases"
    release = request("GET", base + "/tags/" + tag, token=token)
    require(release["tag_name"] == tag and release["draft"] is False and release["prerelease"] is True
            and type(release["id"]) is int, "unexpected-staging-release")
    name = f"transfer-{clip.youtube}-{secrets.token_hex(10)}.mp4"
    url = f"https://uploads.github.com/repos/{REPO}/releases/{release['id']}/assets?name={name}"
    result = request("POST", url, token=token, headers={"Content-Type": "video/mp4"}, raw=path, ok=(201,))
    require(type(result.get("id")) is int and result["id"] > 0 and result.get("name") == name,
            "unknown-staging-asset")
    try:
        link = f"https://github.com/{REPO}/releases/download/{tag}/{name}"
        require(result.get("browser_download_url") == link and result.get("state") == "uploaded"
                and result["size"] == path.stat().st_size, "staging-transfer-incomplete")
        if result.get("digest"):
            with path.open("rb") as src:
                require(result["digest"] == "sha256:" + hashlib.file_digest(src, "sha256").hexdigest(),
                        "staging-transfer-mismatch")
        yield link
    finally:
        # Delete only the derivative created here. Never mask a successful post with a cleanup error.
        try:
            request("DELETE", f"{base}/assets/{result['id']}", token=token, ok=(204,))
        except Exception:
            print(f"::warning::Check temporary GitHub release asset {result['id']} for cleanup")
