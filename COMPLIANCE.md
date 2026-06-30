# Compliance & data-use posture

Thread Finder is a personal, **read-only** tool for discovering public threads on
topics of interest. This document states exactly how it behaves on any platform it
reads from, and is intended to make that behavior easy to verify in the source.

## Read-only — no write actions

The tool performs **no** posting, commenting, replying, voting, messaging,
subscribing, moderation, or any other write action. It cannot act on a platform.
There is no code path that writes to Reddit (or any source) — the Reddit client
issues only authenticated `GET` requests to search/listing endpoints
(`src/sources/reddit/client.py`).

Any reply a human chooses to make is written by hand, manually, in the normal
platform interface — separate from and outside this tool.

## How it accesses data

- **Authenticated, official API.** When credentials are provided, the Reddit
  adapter uses app-only OAuth (`client_credentials`) against `oauth.reddit.com`
  with a descriptive, identifying `User-Agent` (`REDDIT_USER_AGENT`). No posting
  scope is requested.
- **Polite rate limiting.** Requests are spaced (default 1.5s apart;
  `request_delay` in config) and respect API rate limits.
- **Low volume, on demand.** It is run manually by a single user across a small,
  fixed set of communities and query terms — on the order of dozens of read
  requests per run, not a continuous or large-scale crawl.
- **No circumvention.** It does not attempt to bypass access controls, rotate
  identities, or evade rate limits. If an endpoint returns an auth error, it stops.

## Data handling

- Only **public** post metadata and self-text returned by search are read. The
  tool does not read private messages, comments, or any non-public data.
- It stores thread metadata and a short text snippet in a **local** SQLite
  database (`src/outputs/`, gitignored) solely to deduplicate results and track
  which threads have already been reviewed.
- Stored data stays on the user's machine. It is **not** published, shared, sold,
  or redistributed.
- It collects **no** personal data, is **not** used to train any machine-learning
  model, and is **not** part of any commercial data product.
- The operator will honor removed/deleted content and comply with each platform's
  developer terms, data API terms, and content policy.

## Scope, in one line

Find and rank relevant public threads to read and reply to by hand — nothing more.
