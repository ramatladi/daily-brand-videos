"""Rehearse Contifield how-to guides exactly as their videos are made, without a voice and without publishing.

    python -m scripts.brand_video.guide_rehearsal [--site http://localhost:8787] [--out folder] <slug> ...
Every guide goes through the real picker (all its rules except the search check) and both recordings. A wrong answer on
screen, a cue nobody says or a missing script fails the run. Look at each contact sheet before publishing the guide.
"""

import argparse
import subprocess
import sys
import urllib.request
from datetime import date
from pathlib import Path

from . import guides
from .journals import fetch_public

ORIGIN = "https://contifield.com"


def local_reader(site):
    return lambda address, media=False: urllib.request.urlopen(address.replace(ORIGIN, site), timeout=60).read()


def serve_from(site):
    """Let the recording browser see a local copy of the site under its public address."""
    import playwright.sync_api as api

    fresh = api.Browser.new_context

    def new_context(browser, **options):
        context = fresh(browser, **options)

        def answer(route):
            if route.request.url.startswith(ORIGIN):
                route.fulfill(response=route.fetch(url=route.request.url.replace(ORIGIN, site)))
            else:
                route.abort()

        context.route("**/*", answer)
        return context

    api.Browser.new_context = new_context


def sheet(recording, scenes, output, wide):
    """Three moments of every scene, near its end included, where the answer must be readable."""
    moments = [scene["start"] + (scene["end"] - scene["start"]) * part for scene in scenes for part in (0.3, 0.65, 0.96)]
    pick = "+".join(f"between(t,{at:.2f},{at + 0.039:.3f})" for at in moments)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(recording), "-vf",
                    f"fps=25,select='{pick}',setpts=N/25/TB,scale={620 if wide else 360}:-1,tile={'3x5' if wide else '6x1'}", "-frames:v", "1", "-fps_mode", "vfr", str(output)], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slugs", nargs="+")
    parser.add_argument("--site", default="")
    parser.add_argument("--out", type=Path, default=Path("rehearsal"))
    args = parser.parse_args()
    reader = local_reader(args.site.rstrip("/")) if args.site else fetch_public
    if args.site:
        serve_from(args.site.rstrip("/"))
    args.out.mkdir(parents=True, exist_ok=True)
    failed = 0
    for slug in args.slugs:
        url = f"{ORIGIN}/guides/{slug}"
        only = lambda address, media=False: reader(address) if address == url else (
            f'<a href="{url}">x</a>'.encode() if address == ORIGIN + "/guides" else b"<p>x</p>")
        try:
            plan = guides.select_guide("contifield", date.max, reader=only, demand=lambda title, text: title.lower())   # the search check runs in the workflow
            for kind in ("short", "video"):
                recording, scenes, _ = guides.capture_guide(plan, args.out / f"{slug}-{kind}", kind=kind)
                sheet(recording, scenes, args.out / f"{slug}-{kind}.png", kind == "video")
                words = sum(len(beat["narration"].split()) for beat in plan[kind]["beats"])
                print(f"REHEARSED {slug} {kind}: {plan[kind]['title']} ({words} words)", flush=True)
        except Exception as error:
            failed += 1
            print(f"FAILED {slug}: {type(error).__name__}: {str(error)[:700]}", flush=True)
    sys.exit(bool(failed))


if __name__ == "__main__":
    main()
