# Data model

Two stores live under `data/`, both ignored by git and both local to your machine.

## data/raw

`data/raw/<game_id>/<name>.json.gz`, one folder per match:

- `match.json.gz`: the match entry from the player's match list (map, game mode,
  start time, durations, players with their skill and start position).
- `events.json.gz`: the full event payload of a processed match (unit definitions,
  units created and killed, team statistics, extra statistics, commander positions).
- `events-unknown.json.gz`: a sentinel written when Gex answers 204 for the events of a
  match; that match is not retried. Delete the file to retry it.

Writes are atomic (temporary file, then rename) and compression is deterministic, so
re-running `sync` against unchanged data does not touch the files. These payloads carry
other players' names and user ids: never copy or publish them.

## data/barcoach.db (SQLite)

A cache derived from `data/raw`. `import-raw` rebuilds it offline; there are no
versioned schema migrations. New tables are created with `CREATE TABLE IF NOT EXISTS`
and columns added later are added with `ALTER TABLE` when an older file is opened.

| Table | Key | Content |
|---|---|---|
| `match` | `game_id` | map, game mode, start time, `duration_ms` (wall clock), `duration_frames` (game time), engine, game version, average skill, `events_available` |
| `player` | `game_id, team_id` | user id, name, skill and uncertainty, ally team, `won`, Gex start-spot label (`start_spot`) and its normalised form (`spot`) |
| `metric` | `game_id, team_id, checkpoint_s, name` | one metric value per team and checkpoint, long format; NULL when not observable |
| `role` | `game_id, team_id` | ECO, FLEX or FRONT and the military share at 8:00 |
| `milestone` | `game_id, team_id, milestone_id` | `at_s`, in-game seconds when the team first reached the step; absent when never reached |
| `match_metrics` | `game_id` | `version` of the code that computed the match, `computed_at` |
| `metric_signal` | `map_name, spot, checkpoint_s, metric` | `explore` results: pair count, concordance with its 95 % interval, p and q values, win concordance, metric direction, `verdict`, `metrics_version` |

Notes:

- A team is identified by `(game_id, team_id)`; in an 8v8 each player is one team.
- `spot` is the Gex start-spot label lower-cased with whitespace collapsed (for
  example `second front`). Labels are map specific. Playbook files use its slug
  (`second-front`).
- `events_available` is set when the cached events carry team statistics; only
  those matches are computed.
- Game time comes from frames at 30 per second. `duration_ms` includes the
  pre-game offset and is passed through only.

## Metrics version

`METRICS_VERSION` in `barcoach/compute.py` is the version of every metric, role and
milestone definition. The current value is 8:

| Version | Change |
|---|---|
| 3 | milestones |
| 4 | idle army share, banked metal, 60-second income rate |
| 5 | choice and play milestones |
| 6 | stale team samples are null |
| 7 | losses exclude deliberate removals (reclaimed, self-destructed, cancelled, decayed unfinished, removed by the game) |
| 8 | cosmetics, decorations and critters are not units: no metal spent, loss or kill |

Each computed match records its version in `match_metrics`. When a definition changes:

1. Bump `METRICS_VERSION`.
2. Run `python -m barcoach compute`. It recomputes every match with events whose
   version is missing or different; current matches are skipped. `--force`
   recomputes everything.
3. Run `python -m barcoach explore`. Stored verdicts count as stale when they were
   written at another version or under a metric direction that has since changed.
   `analyze` then notes it and tags every finding `[untested]`; `trends` refuses to run
   (exit 6) until `explore` has run. The `sync` skill runs `explore` for you.

`explore`, `trends`, `render`, `buildorder` and the playbook data targets read only
matches computed at the current version, and so does the `analyze` position cohort.
After a bump, run `compute` before them.
