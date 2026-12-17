# Daily video syndication

The publisher uses the 27 source IDs in [channels.json](../channels.json). Each source can have one
destination on each of 14 services. A missing destination is skipped. A YouTube channel ID cannot be
used as a substitute for another service's account ID.

## How a delivery works

1. The normal v3 brand, daily edition or single edition workflow checks the media and publishes on YouTube.
   The same workflow hands off only new public inserts with the expected channel, unique slot tag, video ID
   and media digest. Previews, duplicate skips, previous uploads and replacement runs stay out.
2. On the same Linux runner, the dispatcher matches the run, attempt, date, source, slot, filename and
   SHA-256. It probes the original H.264/AAC file for orientation, 4K dimensions and duration limits.
   The eight social integrations use full-length 1080p or compact 720p MP4s. The YouTube master stays in 4K.
   Instagram and Threads fetch a temporary public copy from the existing GitHub staging release. The
   dispatcher removes that copy after the transfer and warns if cleanup fails. An interrupted job may
   leave a transfer file behind. Other new integrations send video bytes directly to the service.
3. Each configured destination is checked separately. The dispatcher reserves the source slot on
   the [receipts branch](https://github.com/ramatladi/daily-brand-videos/tree/syndication-receipts)
   before any submission. A conflicting writer cannot overwrite a newer receipt file.
4. The publisher sends files over HTTPS to each authorised destination and records acknowledgement IDs.
   Read requests retry transient failures. A write with an uncertain outcome is held for review.
   Delivery checks run twice daily at 12:43 and 21:43 South African time and can be run manually.
   The report in [videosyndication](https://github.com/ramatladi/videosyndication/actions/workflows/network-report.yml)
   runs 30 minutes later. Scheduled GitHub jobs may start late.

## Operating without a paid service

Use standard hosted Linux runners on this public repository, direct organic publishing and local
speech and translation models. The v3 news workflows do not receive metered language model keys.
No route requires Metricool. No X client, TikTok uploader or ad purchase is enabled.
Keep any destination requiring a subscription, paid quota or new hosting disabled. The dispatcher cannot
inspect account billing or confer eligibility. Check the provider's free allowance and API access first.
An entry in this inventory is a capability, not an approved account. Do not place unrelated brands on
the same profile. Leave the map empty until the owner authorises an exact destination.

## Free account constraints

The scheduled jobs run in GitHub Actions. A browser is needed for account setup and provider
approvals, and may be needed again to renew a revoked or expired credential. A passing test
does not grant a provider permission to post.

- **Tumblr** shares [20 videos and 60 minutes per day](https://help.tumblr.com/knowledge-base/posting-video/)
  across this publisher. Each publication date selects up to ten configured blogs for Shorts
  and ten for full videos. The order advances daily, offsetting the formats to cover up to
  20 different sources. With ten or fewer blogs all are considered. Selected blogs can have
  more than one eligible clip. A separate [rolling limit](tumblr_limits.py) counts attempts
  in the last 24 hours, rounding each duration up to the next second. It reserves capacity
  before posting using the content SHA of `receipts/tumblr-window.json` on the receipts branch.
  It stores the slot, time, duration and a busy flag. One conditional write reserves capacity
  and excludes other uploads while Tumblr processes the video. A verified publication releases
  that slot without refunding capacity. Jobs wait briefly for a busy slot, then hold the clip.
  A later delivery check can confirm an accepted post. An uncertain write stays reserved until
  it ages out of the 24-hour window.
  This safeguard covers the GitHub publisher only. Other Tumblr activity can reduce the
  allowance. A held or unselected video stays on YouTube and is never backfilled automatically.
- **Vimeo** allows [one free channel](https://help.vimeo.com/hc/en-us/articles/12426200314513-About-channels).
  Mapping multiple Vimeo channels holds all new Vimeo submissions. After private staging,
  channel assignment and publication, the publisher checks that the video can be viewed publicly
  on Vimeo and [cannot be embedded elsewhere](https://help.vimeo.com/hc/en-us/articles/52596367531665-How-to-change-my-video-s-embed-settings).
  Temporary private uploads can still need storage. Leave the route off until free API access
  and storage availability are confirmed.
- **Dailymotion** lists API key management and multi-profile switching under
  [Edge only](https://faq.dailymotion.com/hc/en-us/articles/115009022528-Using-your-Dailymotion-Studio).
  Leave the route empty without confirmed no-cost access. Standard creator registration is insufficient.
- **Snapchat** requires a [distinct email per new Public Profile](https://businesshelp.snapchat.com/s/article/public-profiles-business?language=en_US).
  Only map a verified matching profile with approved Spotlight access. Never redirect unrelated brands.

## Registered Rumble channels

[Registered destinations](rumble-registered.json) pairs YouTube IDs with the numeric IDs shown
in Rumble's channel list. The inventory links to the corresponding public pages. A registered
channel is separate from a configured upload route. The dispatcher never loads this file as
an upload instruction. The inventory flags a mismatch with the configured route as **check ID**.
A mismatched Rumble route also fails preflight.

After Rumble approves API access, confirm the partner licence and channel ID first. Merge the
selected entries into the existing `SYNDICATION_ROUTES` variable without replacing other destinations.
Start with one channel and verify an upload before enabling more.

## Pinterest boards

See [Ecstacy Spirit Lifestyle Publisher](../../ecstacy-spirit-lifestyle-publisher/)
and its [privacy policy](../../ecstacy-spirit-lifestyle-publisher/PRIVACY.md).
The shared dispatcher skips Pinterest before making a reservation, even in live mode.
The shared reconciliation job cannot append Pinterest API results to public receipts.

The [board directory](pinterest-boards.json) lists the 21 GlobalNewsflix editions and six brands
under [Ecstacy Spirit Lifestyle](https://za.pinterest.com/ecstacyspiritlifestyle/). On 16 December 2026
we checked the name and public setting of each board in Pinterest. Inventory links remain visible
while API access is pending. A board URL does not activate delivery.

[Pinterest's developer guidelines](https://policy.pinterest.com/en/developer-guidelines) require
an individual choice for each scheduled Pin. Only the owner can start the
[manual Pinterest workflow](https://github.com/ramatladi/daily-brand-videos/actions/workflows/syndication-pinterest.yml)
on main. The regular publishing jobs receive no Pinterest credential.

1. After app approval, authorise the publisher's own account and store the OAuth access token
   in the repository Actions secret `SYNDICATION_PINTEREST_TOKEN`. Use the minimum scopes
   `user_accounts:read`, `boards:read`, `pins:write` and `pins:read`. Keep board IDs out of
   `SYNDICATION_ROUTES`. The editor resolves them afresh during each run.
2. Run **Check boards** with the review code blank. It reads the account and board list, filters
   out collaborators and private boards, and checks the 27 names. This operation cannot create Pins.
3. Wait for [Standard access](https://developers.pinterest.com/docs/key-concepts/access-tiers/)
   before setting the repository variable `PINTEREST_ACCESS` to `standard`. Trial Pins are visible
   only to the creator. Leave this variable unset to disable publishing.
4. In a new v3 YouTube job summary, review the exact video, cover, caption and destination.
   Select **Publish one Pin**, paste only its public review code, then tick the confirmation and run.
   A code binds the source, video ID, title, caption, board, cover and video file. It confers no permissions.
   The workflow verifies the file against the staging release, then checks board ownership and visibility.
   Files must still be available and unchanged. A code expires after the next South African calendar day.
5. Check Pinterest after an uncertain result. A reservation prevents a duplicate and a failed write
   cannot be retried automatically. The monthly ledger stores the internal channel key as the target
   and excludes Pinterest-assigned identifiers and URLs. Revoking access and removing the secret
   stops the connection. Removing the access variable disables new posts.

## Checking managed profiles

The [managed profile check](https://github.com/ramatladi/daily-brand-videos/actions/workflows/syndication-accounts.yml)
lets the repository owner review a single provider across all 27 sources in one run. It is manual
and runs only on main. First confirm the approved publisher identity and free access in the provider's
account settings. Never use a personal profile as a catch-all destination. The account check cannot
verify the billing plan or email address across these providers.

- **Dailymotion** reads the profiles accessible to the Studio key with only `account.read` requested.
- **PeerTube** uses the selected server's access token to read the account's video channels.
- **Tumblr** checks the public blogs in the user's posting directory. Confirm blog administration
  separately. Publishing requires explicit administrator status and public visibility.

Use the repository secrets listed below only for a credential intended for the whole network.
The check loads only the selected provider's settings. It does not use refresh tokens.
Dailymotion and PeerTube titles must exactly match the publisher's [channel titles](pinterest-boards.json).
Proposed Tumblr names use the brand key or `globalnewsflix` followed by the lower-case edition code,
with `world` for WW and `uk` for GB. A different name needs a separate review.

The summary contains only source keys and status. A name match is a candidate for manual confirmation.
A duplicate, missing or conflicting entry requires review in the provider's dashboard. The check cannot
create accounts, change settings, save destinations or post videos. The regular inventory reports the
12 additional services separately from Rumble and Pinterest.

See the [application and data handling overview](../../ecstacy-spirit-lifestyle-publisher/NETWORKS.md)
for the services covered.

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
| Instagram | Professional account ID | `SYNDICATION_INSTAGRAM_TOKEN` for the linked Facebook Page. The Page must return that exact professional profile and the app needs content publishing access. |
| Threads | Threads user ID | `SYNDICATION_THREADS_TOKEN` with profile read and content publishing access. The dispatcher waits for video processing before publishing. |
| LinkedIn | Member or organisation URN | `SYNDICATION_LINKEDIN_TOKEN` with video and posting access. Member preflight uses OpenID user info. Organisation preflight requires an approved admin role. A read permission is needed to confirm the post. |
| Pinterest | Owner-selected public board resolved in memory | `SYNDICATION_PINTEREST_TOKEN` with account, board and Pin read access and Pin write access. The signed upload must be for the service's media bucket. Minimum four seconds. |
| Bluesky | Exact `did:plc:` identifier | `SYNDICATION_BLUESKY_APP_PASSWORD` for an email-confirmed account. Omit direct message access. Accept the full source edit up to 300 seconds within the [video limit](https://bsky.app/profile/bsky.app/post/3mtwf7gxkwc2r). |
| Mastodon | Local numeric account ID | `SYNDICATION_MASTODON_TOKEN` and `SYNDICATION_MASTODON_ORIGIN` on the same trusted HTTPS server. Check its posting rules and size limits first. |
| Tumblr | Public blog name without domain | `SYNDICATION_TUMBLR_TOKEN` with blog read and write access. Only administered blogs are selected. |
| Snapchat | Public Profile UUID | `SYNDICATION_SNAPCHAT_TOKEN` with approved publishing access and `SYNDICATION_SNAPCHAT_CONFIRMED_ID` for that profile. Only Spotlight is supported. Minimum five seconds. |

Compact encodes for Mastodon and Bluesky are capped at 38 MB. Provider-specific limits
still apply. An edit is never cut to fit a limit. Rotate expiring credentials at the provider and store
them in the corresponding environment. The profiles above are tested with simulated API responses.
Verify a real post and link on each authorised service before expanding.

## Measuring visits from videos

When an authorised Tumblr, Bluesky or Vimeo destination receives a new video, the
[link builder](attribution.py) points to the matching edition or brand. For the six brands
it prefers a recognised public product, journal, game or tool path in the copy and otherwise
uses the brand home page. It never adds viewer information or forwards a query from the copy.
The World edition keeps its own `global=1` selection.

| Field | Value |
| --- | --- |
| `utm_source` | `tumblr`, `bluesky` or `vimeo` |
| `utm_medium` | `social` for organic traffic |
| `utm_campaign` | Brand key or `globalnewsflix-` with a lower-case edition code |
| `utm_content` | `short-` or `video-` followed by the public YouTube video ID |

These [campaign parameters](https://support.google.com/analytics/answer/11242870) identify
visits only where the landing site retains them and analytics is permitted. No advertising
pixel, ad account or spend is enabled by publishing. Before bidding, check the final URL
after redirects, verify a completed action once in the destination analytics property,
and confirm that the correct ad account counts it once. Keep paid campaign links separate
from these organic links. A post receipt establishes delivery only.

## Rechecking missed editions

The **Recheck missed edition uploads** workflow responds only to a change to
[edition-recheck.json](edition-recheck.json) on main. The request expires on the next South African
calendar day. It is restricted to the specified editions and the public repository. The workflow
checks ownership and recent history before rendering and again before uploading. An existing tagged
upload for that date blocks both formats. A complete 4K pair with separate leads is required. The
standard publisher also checks for duplicate titles. The recheck never replaces or retires videos,
adds a recurring schedule, stages media or sends it to secondary platforms.

For a read-only status check, replace the editions list with a `verify` object keyed by edition.
Each entry must contain the exact `short` and `video` IDs returned by the publisher. The job checks
the signed-in owner, video IDs, date tags, formats, privacy, processing and regional restrictions.
This mode cannot render, publish or change visibility. An ambiguous request is rejected.

## Reading and recovering deliveries

Monthly receipt files are public in `receipts/YYYY-MM/<source>.json` on the receipts branch.
Only public content identifiers, hashes, states, timestamps and validated links belong there.
The worker refuses a repeat within a monthly file for the same platform and slot, YouTube ID or media digest.
The upstream history check continues to handle earlier titles. No automatic backfill runs.

| State | Interpretation |
| --- | --- |
| held-quota | The shared Tumblr allowance held this clip before upload. |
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
three-slot day across 27 sources and 14 destinations. It has read-only repository access and receives
no destination credentials. These tests do not establish provider account eligibility or public delivery.
