# daily-brand-videos
Temporary video files for direct YouTube publishing, including Friendly College.

## Brand videos answer a real search (Sello, 25 Dec 2026)

The six brand channels publish **up to** 2 Shorts and 1 video a day, and only when the title answers something people
really type into YouTube. [`scripts/brand_video/demand.py`](scripts/brand_video/demand.py) asks YouTube's search box about every
candidate (tool demos, guides, journal articles, products and the weekly store tour), takes the newest one that qualifies and names
article Shorts after that search. **When nothing qualifies the slot stays empty with a "Nothing uploaded: no real search" notice. That is correct:
do not fill it, re-run it or treat it as a missing upload.** If the search box cannot be read, the run fails instead of publishing
unchecked. Check a title by hand: `python -m scripts.brand_video.demand "Gregorian to Ethiopian in Three Steps"`.

## Publishing to the daily network

The three v3 workflows render the 21 Global Newsflix editions and six brands registered in
[scripts/channels.json](scripts/channels.json). [Syndication](scripts/syndication/README.md) runs
on the same GitHub-hosted runner after a new public YouTube insert. There are 14 optional destinations per
source. No account is enabled by default. The daily and single-edition news workflows use local translation
and look for additional stories in the same edition if fewer than two English stories qualify. The
publishing times and retirement policy are unchanged.

View the [source and destination inventory](https://github.com/ramatladi/daily-brand-videos/actions/workflows/syndication-check.yml),
[delivery checks](https://github.com/ramatladi/daily-brand-videos/actions/workflows/syndication-reconcile.yml)
and [seven-day network report](https://github.com/ramatladi/videosyndication/actions/workflows/network-report.yml).
