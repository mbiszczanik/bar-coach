# Command line

```
python -m barcoach <subcommand> [options]
```

`sync` and `resolve-user` also need `BARCOACH_CONTACT` (3 to 100 printable ASCII characters), your contact info for the Gex
User-Agent (for example `discord: yourname`); they exit 2 without it. Every subcommand
except `resolve-user` reads `BARCOACH_USER_ID` (an integer) and takes
`--root DIR`, the repo root that holds `data/`, `playbooks/`, `state/` and `build/`
(default: this checkout). `--help` on any subcommand lists its options. Exit codes are
listed in [architecture.md](architecture.md#exit-codes).

Only `resolve-user` and `sync` contact the network, and only https://gex.honu.pw. Read
[gex-api.md](gex-api.md) before running either.

## resolve-user

`resolve-user <name>`: search Gex for a BAR user name and print each matching user id,
with a previous name where there is one. Uses exactly one request. Exit 1 when nothing
matches.

## sync

`sync [--budget N] [--match ID]`: fetch your match list and the events of every new, processed 8v8
match into `data/raw` and the database. `--budget` caps the requests of this run,
1 to 300 (default 60). Running out of budget is a normal outcome: re-run later to
continue. Exit 3 when some event fetches failed.

- `--match ID`: fetch only this match (two requests, none when it is already on disk), also one you watched and did not
  play. `ID` is the full id from the address of the match page on Gex. Its players join
  the cohorts other matches are compared with; your `matches` and `trends` stay your own.

## compute

`compute [--force] [--game-id ID ...]`: compute metrics, roles and milestones for
synced matches whose metrics version is missing or old.

- `--force`: recompute every match with events, current or not.
- `--game-id ID`: only this match; repeatable. It also bypasses the
  `events_available` filter.

## import-raw

`import-raw`: rebuild the database from `data/raw` without any network access.
Idempotent; a bad payload is counted, reported and skipped (exit 5). Run `compute`
afterwards.

## matches

`matches [--limit N]`: list your matches, newest first (default 20).

## analyze

`analyze [MATCH] [--player NAME] [--cohort spot|role|all] [--json] [--rows]`: benchmark one match.

- `MATCH`: a game id, a unique id prefix, or `latest` (default).
- `--player NAME`: coach this player instead of you (exact name, case ignored). `MATCH`
  is then looked up among the stored matches someone played under that name, and "you" in
  the output means that player.
- `--cohort`: which cohort leads. `spot` is everyone on your position and map across
  the stored history (default when your position is known), `role` the players with
  your role in this match, `all` everyone else in the match. The other cohorts are
  still computed.
- `--json`: machine-readable output for the `analyze` skill.
- `--rows`: include every per-metric row in the JSON (large).

The output covers the checkpoint table, the strongest findings tagged with their
`explore` verdicts, and the position playbook graded milestone by milestone.

The JSON also has `constraints`: `{cohort: "spot", checkpoints: [...]}` with one entry
for 5:00, 8:00 and 12:00. Each has `checkpoint_s`, `binding` (one of `build_power`,
`metal_income`, `energy_waste`, `idle_army`, or null) and `candidates`, every candidate
with `fires` (null when it cannot be decided), `strength`, `reason` and `inputs`
(`metric`, `value`, `n`, `median`, `pct`, `usable`). A checkpoint without a binding
candidate explains why in `notes`. `playbook.levers` lists the playbook's `levers`.
The rules are in `docs/metrics.md`.

## losses

`losses [MATCH] [--until M:SS]`: what destroyed your structures and constructors in one
match, one row per loss in order of time, read from `data/raw`.

- `MATCH`: as in `analyze`.
- `--until M:SS`: leave out losses after this game time.

Columns: when the unit was lost, when you started it, its name, the type of the unit that
destroyed it, the distance between the two on the map and that type's weapon range, both in
game units. A range of 0 means the data gives none. `?` means the
event names no attacker, for example an explosion next to it. The list follows
`metal_lost` (`docs/metrics.md`): only units you started yourself, without the ones removed on
purpose, and without the commander. It names no player.

Exit 6 when the match is unknown or has no events in `data/raw`.

## explore

`explore [--map NAME] [--spot LABEL]`: for each map and position, test which metrics
track skill (mirror pairs) and store the verdicts in `metric_signal`.

- `--map`: only this map, exact name (for example `Supreme Isthmus v2.1`).
- `--spot`: only this position label, case-insensitive (for example `geo`).

Exit 6 when no match with a known position is computed at the current version.

## trends

`trends [--map NAME] [--spot LABEL] [--last N] [--json]`: recurring weaknesses and
strengths per position where you have at least 10 matches.

- `--last N`: window of your last N matches per position (default 40).
- `--map`, `--spot`: filter as in `explore`.
- `--json`: machine-readable output for the `trends` skill.

Only a full run (no `--map`, no `--spot`, default `--last`) rewrites the block between
`<!-- trends:begin -->` and `<!-- trends:end -->` in `state/player-model.md`; the rest
of the file is left alone. Exit 6 when `explore` verdicts are missing or stale, exit 7
when the player model cannot be written.

## render

`render [--out FILE]`: write every playbook with its numbers as one local HTML page
(default `build/playbooks.html`): a tab per position, a General tab with the players to
watch, and a tab per variant with its tempo chart. The page contains other players'
names; keep it local.

Exit 6 when nothing is computed at the current version or there are no playbooks,
exit 7 when a playbook is malformed or not UTF-8.

## widget

`widget [--map M] [--out FILE]`, or `widget --install FILE --to LIVE [--accept-changes]`: generate the in-game checklist widget config from the
playbooks' `map`, `spots`, `reminders` and `build` keys (default `build/barcoach_checklist.lua`;
format: `docs/playbooks.md`, use: `docs/widget.md`). `--map` takes the in-game map name or
the folder slug and exports that map only. `--out` replaces the whole file through a
temporary file and a rename. It needs no user id and no database and makes no request.

`widget --install FILE --to LIVE` is the only command that writes into the BAR data folder. It
puts a generated config in place of the live one, whose name must be `barcoach_checklist.lua`:

- It prints every difference between the two and saves the live config as the next unused
  `.bakN` beside it. Then it renames the live config to another `.bakN` and a complete `.new`
  copy to the live name. It never overwrites or deletes a file.
- When a list, spot, reminder or build step of the live config is missing or different in FILE,
  it changes nothing and lists them; `--accept-changes` installs anyway.
- It reads both files as plain Lua data (tables, strings, numbers, `true` and `false`) without
  running them, and changes nothing when one holds anything else or is too large or too deeply
  nested for Lua to load. It also refuses a FILE with a field the widget cannot use, such as a
  reminder without a time, whatever the options.
- It changes nothing when a `.new` file exists, or when LIVE is missing while a `.bakN` exists:
  an earlier run failed or was interrupted. When a step fails, it tries to rename the old config
  back and leaves the files it made, `.new` included. A file another program saved at LIVE
  meanwhile stays there. The message says which config is at LIVE and
  names the files: look at `.new`, then delete it before the next run.
- An empty lock file in the system's temporary folder keeps two installations apart. It stays
  there; it blocks only while an installation runs.
- Ctrl+C has no effect during the swap itself, which takes milliseconds.

Exit 2 when the options do not fit together, exit 7 when the config was not installed, or when
another program saved the live config during the installation.

Exit 6 when no playbook has `reminders`, `build` or `spots`, exit 7 when a playbook is
malformed or has `spots` without a matching `map`; no file is written then.

## buildorder

`buildorder SPOT [--map NAME] [--until M[:SS]] [--need MILESTONE] [--faction F]
[--opening veh|bots] [--last N] [--json | --lua]`: your opening on one position against the top skill quartile
there, read from the replays in `data/raw`.

- `SPOT`: position label, case-insensitive.
- `--map`: exact map name; default the only map where you have enough matches on the
  position.
- `--until`: horizon in minutes or m:ss, after 0:00 and at most 20:00 (default 8:00).
- `--need MILESTONE`: keep only top-quartile teams that reached this milestone.
- `--faction arm|cor|leg`: default the faction you played most on the position.
- `--opening veh|bots`: keep only teams whose first started factory is a Vehicle Plant
  (`armvp`, `corvp`, `legvp`) or a Bot Lab (`armlab`, `corlab`, `leglab`), in the reference
  and in your matches. The opening comes from the team's `unitsCreated` over the whole match,
  past `--until`. A team that started neither is left out and counted in the skipped line
  (`no_factory` in the JSON). The filter shows in the text, `--json` and `--lua` header. Use it
  to draft one clean `--lua` build per opening (the `veh` and `bots` variants, `docs/widget.md`).
- `--last N`: your last N matches on the position (default 40).
- `--json`: machine-readable output for the `buildorder` skill.
- `--lua`: a draft `build` block for the checklist widget config (`docs/widget.md`): the
  top quartile's consensus steps, neighbouring steps of one unit merged. Not with `--json`.

A match that ended before the horizon leaves an item's share once it ended before the
item's usual start (the median start among the teams that built it). The report states
how many matches of each group ended early (`ended_early` in the JSON). When no match of a
group lasted until an item's usual start, that group has no share for it (`null` in the JSON,
`-` in the text) and the item is not flagged as a deviation.

Exit 6 when there is too little data (fewer than 10 of your matches or 20
top-quartile teams after every filter, `--opening` included) or no single map qualifies; pass `--map`. A
blank `SPOT` exits 2.

## Versioning and releases

`python -m barcoach --version` prints the installed version (`barcoach X.Y.Z`). The
version follows Semantic Versioning and lives in two places that a test keeps equal:
`pyproject.toml` and `barcoach/__init__.py`. The changelog is `CHANGELOG.md`.

To release, in a dedicated worktree and pull request ([releasing.md](releasing.md)):

1. `python tools/release.py suggest` prints what is unreleased and the version it calls for.
2. `python tools/release.py bump [X.Y.Z]` writes both version values and dates the
   `Unreleased` section in `CHANGELOG.md`.
3. Commit as `Release X.Y.Z` and merge the pull request.
4. Tag that merge commit `vX.Y.Z` on `main` and push the tag. The `release` workflow
   creates the GitHub release from the changelog section; it refuses a tag that is not
   the commit that set the version.
