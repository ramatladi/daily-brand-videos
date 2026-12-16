# Ecstacy Spirit Lifestyle Publisher

**An internal video publishing tool for [Ecstacy Spirit Lifestyle](https://za.pinterest.com/ecstacyspiritlifestyle/) in South Africa.**

[Privacy policy](PRIVACY.md) · [Channel and board directory](../scripts/syndication/pinterest-boards.json) · [Publisher source](../scripts/syndication/)

The publisher prepares original videos for 21 GlobalNewsflix editions and six individual brands. Each channel has its own public board on the same business account. Only the account owner uses the Pinterest integration. There is no public sign-up or third-party account management.

## How an editor selects a Pin

1. **Review one video.** In the YouTube job summary, the owner checks the specific video or Short, its title, description, cover and source link. A YouTube upload alone never authorises a Pin.
2. **Choose its destination.** Each review code identifies one video and its matching board. The publisher checks the signed-in account, board owner, exact board name and public visibility. If the destination is missing or ambiguous, the upload stops.
3. **Confirm one Pin.** The owner enters one review code in the [publisher workflow](https://github.com/ramatladi/daily-brand-videos/actions/workflows/syndication-pinterest.yml) and confirms the selection. Once enabled, the publisher sends the approved video and its metadata through Pinterest's API, then checks the result. Uncertain submissions require review before any further action.

## Access and availability

The integration is in development. Public API publishing is disabled pending Pinterest approval. Trial content is visible only to its creator. An owner-authorised connection will allow the tool to check the account, read its own boards, create video Pins and check the resulting Pins. The tool does not manage ads, access other users' accounts or automate engagement.

For questions about this application, contact [Ecstacy Spirit Lifestyle on Pinterest](https://za.pinterest.com/ecstacyspiritlifestyle/).
