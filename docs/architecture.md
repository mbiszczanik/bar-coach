# Architecture

bar-coach is a small Python package (`barcoach/`, standard library plus `httpx`) with
one command-line entry point, `python -m barcoach`. Everything it knows comes from the
Gex API; everything it says comes from numbers it computes itself.

## Data flow

```
Gex API --sync--> data/raw/<game_id>/*.json.gz --sync / import-raw--> data/barcoach.db
                                                   |
                                     compute (metrics, roles, milestones)
                                                   |
                              explore (which metrics track skill, stored verdicts)
                                                   |
                 analyze (one match)   trends (recurring patterns)   render (HTML)
                                   buildorder (reads data/raw directly)
```

1. `sync` fetches the player's match list and the event payload of every new,
   processed 8v8 match, and writes each payload to `data/raw` before touching SQLite.
2. `data/raw` is the source of truth. `import-raw` rebuilds the database from it
   offline; deleting `data/barcoach.db` loses nothing.
3. `compute` turns events into checkpoint metrics, roles and milestones in SQLite.
4. `explore` tests, per map position, which metrics separate stronger players from
   weaker ones and stores the verdicts.
5. `analyze`, `trends`, `render` and `buildorder` read the database (and, for
   `buildorder`, the raw events) and print or write their results. None of them
   contacts the network.

## Modules

| Module | Role |
|---|---|
| `config.py` | `Config`: user id from `BARCOACH_USER_ID`, data paths derived from the repo root, Gex base URL, User-Agent, request interval and budget. |
| `gex.py` | HTTP client. All politeness lives here: User-Agent, minimum interval, backoff on 429 and 5xx, hard request budget. |
| `sync.py` | Two passes: metadata for every match, then events for in-scope matches not yet on disk. |
| `raw.py` | `RawStore`: gzip JSON per match, atomic writes, deterministic bytes so an unchanged payload is never rewritten. |
| `store.py` | `Store`: SQLite schema, upserts and every query. The database is a rebuildable cache. |
| `importraw.py` | Rebuild the database from `data/raw`, idempotent. |
| `events.py` | `MatchEvents`: a typed, indexed view of one match's event payload; fails loudly on shape drift. |
| `metrics.py` | Checkpoint metrics per team, pure functions over `MatchEvents`. |
| `roles.py` | ECO, FLEX and FRONT roles from military share tertiles within one match. |
| `milestones.py` | When each team first reached each build-line step. |
| `compute.py` | Runs metrics, roles and milestones per match; owns `METRICS_VERSION`. |
| `benchmark.py` | Percentile of one player against a cohort; metric directions; findings. |
| `stats.py` | Exact sign test, Wilson interval, Mann-Whitney, Benjamini-Hochberg. |
| `explore.py` | Mirror-pair analysis per position and the signal verdicts. |
| `trends.py` | Recurring weaknesses and strengths per position; writes the player model block. |
| `playbook.py` | Playbook parser and milestone evaluation, variant selection. |
| `report.py` | Text and JSON output of `analyze`. |
| `render.py` | One local HTML page with every playbook and its numbers. |
| `buildorder.py` | Opening build order against the top quartile, from raw events. |
| `cli.py` | Argument parsing, subcommands and exit codes. |

## Design rules

- Deterministic: the same `data/raw` and code version give the same numbers.
- Null, never zero: a metric that cannot be observed, or a ratio with a zero
  denominator, is stored as NULL so it never looks like a real value.
- The raw cache is never refetched: an event file on disk is final.
- Skills (`skills/`) only run the CLI and explain its output; they never estimate a
  number the CLI does not print. See `AGENTS.md`.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | OK |
| 1 | `resolve-user` found nothing |
| 2 | Configuration error (for example `BARCOACH_USER_ID` unset, or `BARCOACH_CONTACT` unset for `sync` and `resolve-user`) |
| 3 | `sync` finished but some event fetches failed |
| 4 | API or network error |
| 5 | Payload shape changed, metric computation failed, or `import-raw` had failures |
| 6 | Match not found or not analysable; nothing to explore, trend or render (nothing computed, or no playbooks); too little build-order data |
| 7 | Player model not written (malformed markers or write error), `render` or `widget` found a malformed or non-UTF-8 playbook, or `widget --install` did not install the config |
| 130 | Interrupted; progress so far is saved |
