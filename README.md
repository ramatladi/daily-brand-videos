# daily-brand-videos
Temporary video files for direct YouTube publishing, including Friendly College.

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
