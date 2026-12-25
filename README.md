# daily-brand-videos
Temporary video files for direct YouTube publishing, including Friendly College.

## Brand videos answer a real search (Sello, 25 Dec 2026)

The six brand channels publish **up to** 2 Shorts and 1 video a day, and only when the title answers something people
really type into YouTube. [`scripts/brand_video/demand.py`](scripts/brand_video/demand.py) asks YouTube's search box about every
candidate (tool demos, guides, journal articles, products and the weekly store tour), takes the newest one that qualifies and names
article Shorts after that search. **When nothing qualifies the slot stays empty with a "Nothing uploaded: no real search" notice. That is correct:
do not fill it, re-run it or treat it as a missing upload.** If the search box cannot be read, the run fails instead of publishing
unchecked. Check a title by hand: `python -m scripts.brand_video.demand "Gregorian to Ethiopian in Three Steps"`.

## Editorial check (YouTube audit, 25 Dec 2026)

[`scripts/v3/quality.py`](scripts/v3/quality.py) reads every story before it is rendered and again just before upload. A title that is cut off,
garbled, out of date, or carries a figure its story never mentions is **held**, never repaired by guessing; so is a script that is not about
its title. Each hold is a `V3_HOLD {...}` line in the log and an entry in `result.json`. A held item is a warning, not a failed run.

- **Translations.** Text from the small local model is always held. A non-English story is told only from an approved English script (the
  `english_script` input) or from a translator whose work a second reading has checked (`translate.llm_translation`; needs its keys).
- **Openings.** The first frame is the story and the first word is its headline: no silent logo card and no greeting. The logo stays as a corner mark.
- **News Shorts** cover several stories, each in up to 35 seconds and ending on what happens next; the video tells other stories. Nothing is told in both, and nothing is translated: an edition short of English stories of its own takes English ones about its country from the other editions, then world news.
- **Check by hand:** `python -m scripts.v3.quality "A title"`. **Results by age:** [`scripts/v3/report.py`](scripts/v3/report.py).
- **Previews:** pushing to `editorial-safeguards` renders every channel without any sign-in and puts the review files on the `editorial-previews` branch.
- **Undo:** revert the merge commit. No upload, schedule, secret or setting depends on it.

## Publishing to the daily network

The three v3 workflows render the 21 Global Newsflix editions and six brands registered in
[scripts/channels.json](scripts/channels.json). [Syndication](scripts/syndication/README.md) runs
on the same GitHub-hosted runner after a new public YouTube insert. There are 14 optional destinations per
source. No account is enabled by default. The publishing times and retirement policy are unchanged.

View the [source and destination inventory](https://github.com/ramatladi/daily-brand-videos/actions/workflows/syndication-check.yml),
[delivery checks](https://github.com/ramatladi/daily-brand-videos/actions/workflows/syndication-reconcile.yml)
and [seven-day network report](https://github.com/ramatladi/videosyndication/actions/workflows/network-report.yml).
