# bar-coach

Coaching tool for Beyond All Reason 8v8 matches.

An unofficial community tool, not affiliated with the Beyond All Reason project or with Gex.

## What it does

bar-coach fetches your own 8v8 matches from the [Gex](https://gex.honu.pw) API, computes
performance metrics deterministically at 5, 8, 12 and 16 minutes, and benchmarks them
against the players who played your map position across your history and against
same-role players in the same match. On top of that it:

- tests which metrics actually separate stronger players from weaker ones on each
  position, and leads with those;
- finds recurring weaknesses and strengths over your last 40 matches per position;
- grades your build line against position playbooks that you write yourself and
  renders them, with their numbers, as one local HTML page;
- compares your opening build order with the top quartile on a position.

Everything runs locally from a SQLite database built from the fetched data. See
[docs/architecture.md](docs/architecture.md) for the data flow and
[docs/cli.md](docs/cli.md) for every command. Metrics and statistics are in
[docs/metrics.md](docs/metrics.md), the database in
[docs/data-model.md](docs/data-model.md), the playbook format in
[docs/playbooks.md](docs/playbooks.md).

## Quickstart

Python 3.12 or newer. Get the code:

```
git clone https://github.com/mbiszczanik/bar-coach.git
cd bar-coach
```

Before the first `resolve-user` or `sync`, read
[docs/gex-api.md](docs/gex-api.md): the Gex API policy asks for contact info in the
User-Agent, which you give in `BARCOACH_CONTACT`.

Windows PowerShell (if `Activate.ps1` is blocked, run
`Set-ExecutionPolicy -Scope Process Bypass` first; it applies to this window only):

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e .[dev]
$env:BARCOACH_CONTACT = "discord: <your name>"   # or an e-mail address
python -m barcoach resolve-user <your BAR name>
$env:BARCOACH_USER_ID = "<id printed above>"
python -m barcoach sync
python -m barcoach compute
python -m barcoach analyze latest
```

POSIX bash:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
export BARCOACH_CONTACT='discord: <your name>'   # or an e-mail address
python -m barcoach resolve-user <your BAR name>
export BARCOACH_USER_ID=<id printed above>
python -m barcoach sync
python -m barcoach compute
python -m barcoach analyze latest
```

`sync` stops after a fixed request budget; run it again later to continue. Run
`python -m barcoach explore` once enough matches are computed so that `analyze` can tag
its findings and `trends` can run. Tests: `python -m pytest -q`.

Playbooks are optional and personal: this repository ships none. To grade your build
line, write one for a position you play (see [docs/playbooks.md](docs/playbooks.md)).
Without playbooks `analyze` skips that part and `render` exits 6.

For use while playing, the user widget in [widgets/](widgets/) shows your timed
reminders and build order in the game and warns when energy storage is full (see
[docs/widget.md](docs/widget.md)). Before a game, or where a lobby disables user
widgets, `python -m barcoach render` writes every playbook to `build/playbooks.html`.

Install the personal-data scan as a pre-commit hook:

```powershell
Copy-Item tools/pre-commit .git/hooks/pre-commit
```

```bash
cp tools/pre-commit .git/hooks/pre-commit
```

## Agent skills

`skills/` holds five skills for coding agents: `sync` (fetch, compute, explore,
render after a play session), `analyze` (coaching on one match), `trends` (recurring
patterns, updates your player model), `buildorder` (your opening against the top
quartile) and `reference` (on request, the same commands on a set of strong players in
a separate data root). They run the CLI and explain its output; they never estimate a
number the CLI does not print. `reference` may also read your database to pick the
strongest players you have met. Link them into your agent's skills folder with
`python tools/install_skills.py --harness <name>`; [AGENTS.md](AGENTS.md) lists the
supported harness names, the setup and the rules an agent follows in this repository.

## Local data

These live only on your machine and are ignored by git. Never commit them:

- `data/`: `data/raw/` holds the fetched Gex JSON, which carries other players' names
  and user ids; `data/barcoach.db` is derived from it (`import-raw` rebuilds it).
- `state/`, except the tracked example `state/player-model.example.md`. `trends`
  creates your ignored `state/player-model.md` on first use. Your notes belong in
  that local file; the example remains unchanged. No index flags are needed.
- `playbooks/`: your own position playbooks (`playbooks/<map>/<spot>.md`). Every
  player writes their own; only `playbooks/.gitkeep` is tracked.
- `build/`: the rendered playbook page, which also lists other players.

`tools/check_no_personal_data.py` scans files for personal data (`--staged` for the
staged files, `--all` for every tracked file); the pre-commit hook runs it. Compressed fixtures are decompressed and scanned;
unreadable, unsupported binary or invalid UTF-8 content fails the check. The scanner
also rejects private local state paths. To make it
catch your own identity, copy `.personal-patterns.example` to `.personal-patterns`
(ignored) and list your nickname, user id and e-mail addresses, one per line.
Without a list that holds at least one pattern the scan exits 2. To run it without the
private list (coverage is then limited to e-mail addresses and local paths), pass
`--no-patterns` or set `CHECK_PRIVACY_NO_PATTERNS=1`, as CI does; the variable also works
with `mise run check` and the pre-commit hook. A new clone or git worktree has no copy of
the ignored list: copy `.personal-patterns` into its root, so that the hook and
`mise run check` keep the full coverage.

## Gex API terms

The tool talks only to https://gex.honu.pw, under a fixed request budget, a minimum
interval between requests and a User-Agent that carries your contact info, as the Gex
author's policy asks. Fetch only your own matches. Details:
[docs/gex-api.md](docs/gex-api.md).

## Status

Early (0.x) version: commands, metrics and file formats may still change.

Fixtures: tests use fully invented matches generated without replay input (see [tests/fixtures/README.md](tests/fixtures/README.md)).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) and the [code of conduct](CODE_OF_CONDUCT.md). Report security
problems privately as described in [SECURITY.md](SECURITY.md).

## License

MIT (see [LICENSE](LICENSE)), for the code only. Match data fetched from Gex belongs to
Gex and the players and is not covered.
