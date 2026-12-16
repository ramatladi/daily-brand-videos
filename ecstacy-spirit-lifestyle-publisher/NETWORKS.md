# Ecstacy Spirit Lifestyle Publisher

## Application and privacy notice for managed video channels

Ecstacy Spirit Lifestyle in South Africa uses this internal application to distribute videos for its
[27 source channels](../scripts/channels.json). The publisher works with its own accounts. It has no
public sign-up form and does not offer to post on behalf of visitors. An integration in the code can
remain inactive while the operator obtains an account, permission or access approval.

The publisher supports Facebook, Instagram, Threads, LinkedIn, Dailymotion, Vimeo, Tumblr, Bluesky,
Snapchat, Mastodon and PeerTube. For Odysee it checks a public feed after the operator enrols an
eligible channel in YouTube sync. The [Pinterest privacy policy](PRIVACY.md) covers Pinterest separately.

## Information used

- **Access and ownership.** The operator grants access through each provider and keeps credentials in
  GitHub Actions secrets. The application reads account and channel details, permissions and technical
  limits to find the intended destination and check whether an upload is possible. A separate manual
  directory check for Dailymotion, PeerTube and Tumblr reports source keys and match status.
- **Publication.** The operator supplies the media, title, description, source link and any cover.
  The application sends the selected material to the authorised provider. Viewers can see and share
  public posts. The publisher does not need a visitor's contacts, private messages or password.
- **Delivery.** The application reads media status and identifiers to check the destination and
  avoid duplicate uploads. A delivery record can include the source, platform, destination identifier,
  video identifiers, publication slot, timestamps, hashes, outcome and a public link.

## Storage and retention

GitHub hosts the source, runs the jobs and stores delivery records. Working files on hosted runners
are temporary. Staged videos can be publicly accessible on GitHub. For Instagram and Threads the
application removes transfer copies after use when possible. An interrupted transfer can leave a copy
for manual removal. Public channel links, delivery records and repository history can persist after
an account is disconnected. GitHub and the receiving services operate their own storage and retention
policies and may process information outside South Africa.

## Control and contact

The operator can disable a destination, revoke its authorisation at the provider and remove its
credentials from GitHub. Disconnecting a channel leaves previously published posts in place until
they are removed on the service. To request access, correction or removal, contact
[Ecstacy Spirit Lifestyle](https://za.pinterest.com/ecstacyspiritlifestyle/) by private message with
the relevant public link. Keep passwords, tokens and identity documents out of messages and public issues.

[Technical description](../scripts/syndication/README.md) · [GitHub Privacy Statement](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement)
