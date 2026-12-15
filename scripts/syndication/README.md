# Daily video syndication

The publisher uses the 27 source IDs in [channels.json](../channels.json). Each source can have one
destination on each of six services. A missing destination is skipped. A YouTube channel ID cannot be
used as a substitute for another service's account ID.

## How a delivery works

1. The normal v3 brand, daily edition or single edition workflow checks the media and publishes on YouTube.
   The same workflow hands off only new public inserts with the expected channel, unique slot tag, video ID
   and media digest. Previews, duplicate skips, previous uploads and replacement runs stay out.
2. On the same Linux runner, the dispatcher matches the run, attempt, date, source, slot, filename and
   SHA-256. It probes the original H.264/AAC file for orientation, 4K dimensions and duration limits.
   No desktop, additional media host or new public copy of a render is required.
3. Each configured destination is checked separately. The dispatcher reserves the source slot on
   the [receipts branch](https://github.com/ramatladi/daily-brand-videos/tree/syndication-receipts)
   before any submission. A conflicting writer cannot overwrite a newer receipt file.
4. The publisher sends files over HTTPS to each authorised destination and records acknowledgement IDs.
   Read requests retry transient failures. A write with an uncertain outcome is held for review.
   Delivery checks run twice daily at 12:43 and 21:43 South African time and can be run manually.
   The report in [videosyndication](https://github.com/ramatladi/videosyndication/actions/workflows/network-report.yml)
   runs 30 minutes later. Scheduled GitHub jobs may start late.

## Registered Rumble channels

[Registered destinations](rumble-registered.json) pairs YouTube IDs with the numeric IDs shown
in Rumble's channel list. The inventory links to the corresponding public pages. A registered
channel is separate from a configured upload route. The dispatcher never loads this file as
an upload instruction. The inventory flags a mismatch with the configured route as **check ID**.

After Rumble approves API access, confirm the partner licence and channel ID first. Merge the
selected entries into the existing `SYNDICATION_ROUTES` variable without replacing other destinations.
Start with one channel and verify an upload before enabling more.

## Account setup

Use the existing GitHub environments named `youtube-edition-<code>` and `youtube-brand-<key>`.
Keep access tokens and client secrets in [Actions secrets](https://github.com/ramatladi/daily-brand-videos/settings/secrets/actions).
Use an environment secret for each channel-specific credential. A shared service credential belongs at
repository level only if it is authorised to manage all selected channels. Never put tokens in a route,
source code, job input, pull request or receipt.

1. Copy [routes.example.json](routes.example.json) into the repository Actions variable
   `SYNDICATION_ROUTES`. Fill only confirmed public destination IDs as strings. Keep each source's
   `youtube` value. Unused destinations may be null and unconfigured rows may be omitted.
   The loader refuses duplicate IDs within a service, unknown sources and swapped source bindings.
2. Set `SYNDICATION_MODE` to `check` or leave it unset. Run **Syndication reconciliation** on main.
   Use the inventory and per-channel checks to identify any missing credential or mismatched account.
   Rumble requires explicit partner confirmation. Odysee requires native sync enrolment.
3. To activate one source, map only that source and set `SYNDICATION_MODE` to `live`.
   Check a new public upload on the intended channel, its credits and destination receipt, then expand the map.
   To stop all submissions set `SYNDICATION_MODE` to `off`. Remove an individual ID to stop that route.
   This has no effect on the original YouTube publishing schedule or existing posts.

| Service | Route value | Secrets and delivery requirements |
| --- | --- | --- |
| Facebook | Page ID | `SYNDICATION_FACEBOOK_TOKEN` for that Page. Verify the Page token with /me. Use [Reels](https://developers.facebook.com/docs/video-api/guides/reels-publishing/) for 3–90 second Shorts and [Page videos](https://developers.facebook.com/docs/graph-api/reference/page/videos/) for longer or landscape edits. |
| Vimeo | Channel ID | `SYNDICATION_VIMEO_TOKEN` with private, upload, edit and channel interaction access. The token owner must own the channel. [Upload](https://help.vimeo.com/hc/en-us/articles/12427702539665-How-to-upload-videos-from-a-server) privately using tus, [assign the channel](https://developer.vimeo.com/api/reference/channels#add_video_to_channel) and then set public visibility. Multiple channels require an appropriate paid plan. |
| Dailymotion | Profile ID | `SYNDICATION_DM_CLIENT_ID` and `SYNDICATION_DM_CLIENT_SECRET` from a private key authorised for the profiles. Uses [v2](https://developers.dailymotion.com/docs/upload-videos) with account.read, video.manage and video.read. Confirm the profile appears in /me. |
| PeerTube | Numeric channel ID | `SYNDICATION_PEERTUBE_ORIGIN` with the trusted HTTPS server origin and either `SYNDICATION_PEERTUBE_TOKEN` or `SYNDICATION_PEERTUBE_REFRESH`. The server must support [file upload](https://docs.joinpeertube.org/api-rest-reference/api/video.html), the account must own the channel, and server quotas must accommodate the network. Rotate expiring or single-use tokens at the provider. |
| Rumble | Numeric channel ID | Provisional partner adapter. Confirm the [upload contract](https://player.rumble.com/developers/Rumble-Upload-API.html) with Rumble first. Set `SYNDICATION_RUMBLE_TOKEN`, the matching environment-specific `SYNDICATION_RUMBLE_CONFIRMED_ID`, and `SYNDICATION_RUMBLE_LICENSE` only after the rights holder chooses the authorised code. There is no licence default. The preflight checks configuration only. A partner response is recorded as accepted. |
| Odysee | Exact channel handle including claim suffix, such as `@example:3` | Link each eligible channel through [native YouTube sync](https://help.odysee.tv/category-syncprogram/category-walkthrough/existingaccounts/). Review [eligibility](https://help.odysee.tv/category-syncprogram/limits/) per channel. The integration watches the public RSS feed. It never uploads a second copy and cannot enrol a channel. A title match without a source video link remains unverified. |

## Reading and recovering deliveries

Monthly receipt files are public in `receipts/YYYY-MM/<source>.json` on the receipts branch.
Only public content identifiers, hashes, states, timestamps and validated links belong there.
The worker refuses a repeat within a monthly file for the same platform and slot, YouTube ID or media digest.
The upstream history check continues to handle earlier titles. No automatic backfill runs.

| State | Interpretation |
| --- | --- |
| reserved | A submission was reserved. A runner interruption could have occurred during transfer. |
| review | The write did not return a trustworthy success response. Check the provider before considering any retry. |
| accepted | The service returned a video ID. Public visibility has yet to be verified. |
| watching or title-match | Waiting for evidence of the original YouTube ID on the expected Odysee feed. |
| processed | Facebook processed the file but did not confirm completion of publishing. |
| verified | A follow-up read confirmed the expected channel and delivery criteria. |

On a timeout, first compare the service's catalogue against the public YouTube ID, title, timestamp
and configured channel. Reconcile an existing submission by recording its confirmed remote ID on the
receipts branch under review. Do not delete the reservation to force a retry. The scheduled verifier
checks the last seven days and does not upload files. A failed cross-post appears in the job warnings
and summary while the existing YouTube workflow can complete. An earlier YouTube replacement or retirement
does not remove copies on other services.

## Quality checks

The [checks workflow](https://github.com/ramatladi/daily-brand-videos/actions/workflows/syndication-check.yml)
runs the source suite, real 4K test clips, simulated service responses, route validation and a simulated
three-slot day across 27 sources and six destinations. It has read-only repository access and receives
no destination credentials. These tests do not establish provider account eligibility or public delivery.
