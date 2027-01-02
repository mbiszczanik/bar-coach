# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Checklist reminders take an optional `faction` (`arm`, `cor` or `leg`): the widget shows such a reminder only to a player of that faction (`docs/playbooks.md`, `docs/widget.md`).
- The checklist widget switches between alternative build orders of one position with a click on the build order panel's header, which now stays on screen for the whole game and shows how many there are. A playbook names the one it is an alternative to with `alternative_to` (`docs/playbooks.md`, `docs/widget.md`).
- A `reference` skill: study a set of strong players in the separate data root `data/reference`, with the same commands as for your own matches, and draft playbooks from the top quartile's builds. It writes nothing into your own data.
- `losses` command: what destroyed your structures and constructors in one match, when, and from what distance against that unit's weapon range (`docs/cli.md`).

- `sync --match ID` fetches one match by its Gex id, also one you only watched, and `analyze --player NAME` coaches any player of a stored match (`docs/cli.md`).

### Changed

- The build order panel shows 8 steps at once instead of 4, so a queue of units no longer hides the next buildings. A config that sets `showBuild` keeps its own number.
- The project rule against fetching matches you did not play is gone; the request budget and rate limits stay (`docs/gex-api.md`).
- New `widget --install FILE --to LIVE` puts a generated checklist config in the BAR data folder: it keeps backups, prints every difference, overwrites nothing and stops when an entry of yours would be lost (`docs/cli.md`). The `buildorder` skill may run it when the player allows it.

### Fixed

- Switching the checklist to another list no longer shows a reminder a second time when both lists hold it.
- Checklist widget: one skipped build step no longer blocks the panel. Once it is 30 s late and a later step is done, the panel moves on, and steps already done no longer take the place of the next ones (`docs/widget.md`).
- `buildorder` no longer counts worn cosmetics (hats, necklaces), seasonal decorations and critters as build steps. A hat of another faction could enter the `--lua` fragment, and a playbook made from it was rejected by `render` and `widget`.
- `metal_lost`, `units_lost`, `metal_lost_share` and `trade_ratio` no longer count units the player removed on purpose (reclaimed, self-destructed, cancelled in the factory), unfinished builds that decayed, or units the game removed after a player left; a unit an enemy reclaimed still counts.
- `metal_spent` and the ratios built on it no longer count worn cosmetics, some of which carry a metal cost of 1000. Cosmetics, decorations and critters are no longer losses or kills either.
- The metrics version is now 8: run `compute` (or `compute --force`), then `explore`.

## [0.3.0] - 2026-12-27

### Changed

- The `build_power` constraint no longer reads `metal_excess_pct`: the engine shares overflow with allies before it counts excess, so in team games wasted metal is only what no ally could take. Metal piling up is now read from `metal_banked_avg` alone (`docs/metrics.md`).

## [0.2.2] - 2026-12-27

### Added

- `widget` command: generates the checklist widget config (spots, reminders, build order steps) from the playbooks' new `map`, `spots`, `reminders` and `build` keys, so the playbook is the only place the plan is written (`docs/widget.md`, `docs/playbooks.md`).
- `analyze --json` names the match's bottleneck: `constraints` lists the candidates `build_power`, `metal_income`, `energy_waste` and `idle_army` per checkpoint with their inputs and at most one `binding`; playbooks take optional `levers` with the fix per constraint (`docs/metrics.md`, `docs/playbooks.md`).
- Checklist widget: a `build` order per list and faction shows as a panel that ticks steps as you start units, with the time ahead or behind and one beep per late step; `buildorder <spot> --lua` drafts it (`docs/widget.md`).
- Checklist widget: a list's `build` can hold a `veh` and a `bots` variant; the first factory you start picks one (`docs/widget.md`).
- `buildorder --opening veh|bots` keeps only teams whose first factory is a Vehicle Plant or a Bot Lab, in the reference and in your matches, so a `--lua` draft carries one clean opening.

### Changed

- Checklist widget: after a list switch, a step already reached shows when you reached it, not when you switched.

### Fixed

- Checklist widget: a long unit name in the build order panel is shortened with `..` instead of running into the time column; the count stays.

### Removed

- The in-game card template and its test: the checklist widget shows the reminders and build order in the game, and `render` (`build/playbooks.html`) covers use before a game or where a lobby disables user widgets.

## [0.2.1] - 2026-12-20

The same changes were first prepared as 0.2.0. That tag name could not be used on GitHub, which keeps a tag name reserved once an immutable release has used it, so 0.2.0 was never published.

### Added

- Contributing guide, security policy, code of conduct, issue and pull request templates.
- `templates/cheat-card.html`: in-game cheat cards, one per position with at most three timed checks, filled from a JSON block, for a second screen or A6 print.
- `tools/release.py` and `mise run release:suggest`/`release:bump`: suggest the next SemVer version from `CHANGELOG.md` and write it; pushing a `vX.Y.Z` tag publishes a GitHub release and reports the result as a notice and a summary on the workflow run page (`CONTRIBUTING.md`).
- `widgets/barcoach_checklist.lua`: a display-only BAR user widget that shows your timed reminders from a config file and warns when energy storage is full (`docs/widget.md`).
- Checklist widget: `spots` in the config picks the reminder list from the map and your start position; `/luaui barcoach where` prints the line to add.

### Changed

- Checklist widget: a mistyped list name, typed or in `spots`, keeps the reminders already running instead of clearing them.
- Skills and CLI messages name skills by name ("the sync skill") instead of a slash command, so agents that do not invoke skills with `/` read them the same way.

## [0.1.0] - 2026-11-28

First release.

### Added

- Command-line tool (`python -m barcoach`) to sync your BAR 8v8 matches from the Gex API, compute per-match metrics and benchmark them.
- Checkpoint metrics (version 6) at 5, 8, 12 and 16 minutes, compared with your history on the same map position and with same-role peers.
- Playbooks per map position, rendered to a tabbed HTML page with players to watch.
- Build-order comparison against the top quartile on a position, with `--json` output.
- Agent skills (`analyze`, `buildorder`, `sync`, `trends`) and an installer for them.
- Personal-data scan (`tools/check_no_personal_data.py`) with a pre-commit hook and a CI check.
