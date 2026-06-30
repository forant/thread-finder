# Thread Finder

A lightweight, personal tool that **surfaces public threads about topics you
follow** — so you can efficiently find discussions worth reading and questions
worth a genuinely helpful reply.

> **Read-only, discovery only.** This tool does not post, comment, vote, DM, or
> automate participation of any kind. It only *finds*, *scores*, and helps you
> *track* threads. Any reply you write is hand-written by you, in the normal way,
> outside this tool. It does no page-mapping and suggests no links — it just
> surfaces relevant conversations. See [COMPLIANCE.md](COMPLIANCE.md) for the full
> read-only / data-use posture.

The first configured topic profile follows indoor-cycling / training topics, but
nothing in the core is topic- or source-specific. It ships with **two sources**
(Reddit and Stack Exchange) whose results de-duplicate against each other; new
topic profiles are added as config, and new platforms (YouTube, Hacker News, …) as
a single source adapter. The review store and UI are generic across all of them.

## Setup

```bash
cd thread-finder
pip install -r requirements.txt        # PyYAML (core) + streamlit (UI only)
```

### Try it immediately (no account needed)

Add `--sample` to run the whole pipeline on built-in example threads — great for
seeing the digest and review UI without any setup:

```bash
python gi.py daily --project cycling --sample
streamlit run app.py
```

### Reddit credentials (for live scans)

Live Reddit scanning uses the official API via OAuth. Create a **script** app at
<https://www.reddit.com/prefs/apps> (you may need to register at
<https://www.reddit.com/wiki/api> first), then export:

```bash
export REDDIT_CLIENT_ID=...
export REDDIT_CLIENT_SECRET=...
export REDDIT_USER_AGENT="thread-finder/0.1 by u/yourname"
```

Read-only, no posting scope. Without credentials, Reddit returns 403 on its public
endpoints; use `--sample` or the Stack Exchange source (below) until your API
access is set up.

### Stack Exchange (works out of the box, no credentials)

Thread Finder also searches **Stack Exchange** Q&A sites (Bicycles SE, Physical
Fitness SE) via their open API — no key required for light use, so it works
immediately:

```bash
python gi.py scan stackexchange --project cycling   # or: daily --source stackexchange
```

Stack Exchange returns full metadata (post age, score, answer count), so its
threads score on the same footing as Reddit threads and **de-duplicate against
them** by stable id. Set `STACKEXCHANGE_KEY` for a higher quota; configure sites
and terms under `sources.stackexchange` in the project YAML. It's a genuine second
source (its own platform), enabled by default.

## Daily workflow

The fast path — scan + digest + summary in one command:

```bash
python gi.py daily --project cycling          # or add --sample
```

It runs the scan, refreshes the digest, prints the Streamlit launch command, and a
short summary (new / resurfaced / high-relevance / worth-replying counts + the
review DB path). Then review in the browser.

A typical day: **scan** in the morning → open the **Streamlit** queue → for each
`new` thread, open it, read it, and reply by hand if you have something useful to
add → mark it **reviewed / dismissed** and record quick **decision feedback** (was
it useful? did you reply?). Tomorrow's scan won't resurface anything you've handled
unless it changes materially. Over time, `status stats` and the digest's *Feedback
so far* section show which subreddits and topics are actually worth your time.

There's also a convenience entrypoint: `python gi.py daily --project cycling`.

## CLI

| Command | What it does |
| --- | --- |
| `daily --project <id>` | Scan + digest + summary in one go. Flags: `--source` (default reddit), `--limit`, `--time`, `--min-score`, `--sample`. |
| `scan <source> --project <id>` | Discover threads, score them, upsert into the review store (dedup + resurfacing). Flags: `--limit`, `--time`, `--sample`. |
| `digest --project <id>` | Render markdown + JSON digest from review state. Flag: `--min-score`. |
| `status list --project <id>` | Browse tracked threads. Flags: `--status`, `--source`, `--min-score`, `--search`, `--decision`, `--action`, `--sort`. |
| `status mark-reviewed <id>` / `dismiss <id>` / `reset <id>` | Review-state transitions. |
| `status note <id> "..."` | Set notes. |
| `status feedback <id> [--decision …] [--action …] [--comment-url …] [--reason-not-useful …]` | Record decision feedback. |
| `status stats --project <id>` | Show captured outcomes by subreddit / topic. |
| `projects` / `sources` | List configured topic profiles / registered adapters. |

`<id>` accepts a full id (`reddit:t3_abc123`) or any **unique partial** (`t3_abc123`).
Global flag `--db <path>` points at an alternate review-state database.

## Streamlit review UI

```bash
streamlit run app.py
```

Project selector · source selector · status filters · min-score slider · search ·
decision/action filters · sort. A collapsible **📊 Outcomes so far** panel shows
past outcomes by subreddit and topic. Each thread is a card with title,
subreddit/source, relevance score, topic, an **Open ↗** button, a suggested reply
angle, and notes — plus buttons **Mark reviewed · Mark acted · Dismiss · Save notes
· Reset** and a **🧭 Decision feedback** expander (decision · action taken · reply
URL · reason). It reads/writes the same SQLite store the CLI uses.

## Architecture

```
thread-finder/
  app.py                         # Streamlit review UI (generic; reads/writes the store)
  config/projects/<id>.yaml      # declarative topic profile (interests, sources, terms)
  src/
    core/                        # 100% project- and source-agnostic
      models.py                  #   Thread + Opportunity (+ stable identity, review overlay)
      project.py                 #   loads yaml + project python modules
      scoring.py                 #   topic-relevance scoring (analyze)
      store.py                   #   SQLite review state: dedup, resurfacing, status, feedback
      digest.py                  #   markdown + JSON rendering
    sources/                     # one adapter package per platform
      base.py                    #   Source interface + registry
      reddit/{client,scanner,parser}.py
      stackexchange/{client,scanner,parser}.py   # Bicycles/Fitness SE via the open API
    projects/<id>/               # project-specific TOPIC logic (never imported by core)
      intent_rules.py            #   keyword topic classifier + reply angles
      scoring_rules.py           #   signal weights, thresholds, noise keywords
    outputs/                     # generated digests + thread-finder.db (gitignored)
  tests/                         # scoring, intent, store, feedback, daily
```

**The contract.** A source adapter normalizes raw results into `Thread` objects
(each with a `stable_id` — the platform's native id, or a normalized URL fallback).
`core.scoring.analyze()` turns each `Thread` into a scored `Opportunity` using only
the loaded project's topic knowledge. `core.store.ReviewStore` persists threads and
the review lifecycle. Core knows *how* to combine signals and track state; it never
hard-codes what the topics are.

### Review state (SQLite)

One row per thread, keyed by `(project_id, stable_source_id)`. Tracks
`status, first_seen_at, last_seen_at, last_score, highest_score, last_num_comments,
detected_intent (topic), notes, decision, action_taken, comment_url,
reason_not_useful, resurfaced_reason` — plus a `payload` JSON snapshot of the last
analysis (reply angle, score breakdown) for rich rendering.

**Status lifecycle:** `new → seen → reviewed | acted | dismissed` (and `reset`
back to `new`). A digest marks the `new` items it surfaces as `seen`.

### Cross-run deduplication & resurfacing

Re-scanning never creates duplicates — a returning thread updates its existing row.
Threads you've reviewed / acted on / dismissed stay out of the digest and queue —
*unless* they change materially (score up, comments up, or topic change), which
**resurfaces** them with a `resurfaced_reason`. Thresholds are per-project
(`resurface:` in the YAML).

### Decision feedback (capture only — no learning yet)

After reviewing, record what happened so scoring can later be tuned with real data:
`decision` (`useful | not_useful | maybe`), `action_taken`
(`no_comment | replied | saved_for_later | ignored`), an optional reply URL, and a
reason. `status stats` and the digest aggregate this into outcomes by subreddit and
by topic. This is deliberately just structured capture — no automated learning.

### Scoring (topic relevance)

Signals (weights live in `src/projects/<id>/scoring_rules.py`):
specific on-topic question ➕➕ · on-topic / relevant to your interests ➕ · recent ➕ ·
not crowded ➕ · memes/gear-flex/chatter ➖➖ · already crowded ➖. The raw score maps
to a 1–5 relevance band, and each thread carries a `score_breakdown`. The
recommended action is simply `worth_replying`, `read_for_context`, or `skip`.

## Adding another topic profile

No core changes required:

1. `config/projects/<newid>.yaml` — interests, `sources.*` (communities + query
   terms), `resurface`.
2. `src/projects/<newid>/` with `intent_rules.py` (`INTENT_CATEGORIES`, `KEYWORDS`,
   `classify(thread)`, `comment_angle(intent, thread)`) and `scoring_rules.py`
   (`WEIGHTS`, `THRESHOLDS`, `NOISE_KEYWORDS`).
3. `python gi.py daily --project <newid>`.

## Adding another source (later)

Create `src/sources/<name>/` with a `Source` subclass that sets `name`/`source_type`,
implements `scan(project) -> list[Thread]`, and is decorated `@register("<name>")`;
import it from `src/sources/__init__.py`. Because scoring, the store, the digest, and
the UI only ever see normalized `Thread`/`Opportunity` objects, a new source needs
**zero** changes to core, the store, the UI, or existing projects.

## Tests

```bash
python -m unittest discover -s tests -p 'test_*.py'
```

Covers topic classification, scoring/relevance, store deduplication, status
persistence across runs, digest exclusion of dismissed/acted, resurfacing,
decision-feedback persistence/validation/filtering/aggregates, and the daily +
sample commands, plus the Stack Exchange source. 63 tests.

## Out of scope (intentionally)

No page-mapping or link suggestions · no additional sources yet · no dashboard
beyond the simple review UI · no automated learning (feedback is captured, not acted
on) · no automated participation of any kind.
