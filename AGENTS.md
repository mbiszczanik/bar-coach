# AGENTS.md

## Purpose

bar-coach coaches one Beyond All Reason player on their 8v8 matches. It fetches the
player's matches from the Gex API, computes checkpoint metrics deterministically and
benchmarks them against players on the same map position and in the same match. You run
it through the CLI and the five skills in `skills/`, and you never estimate a number the
CLI does not print.

## Setup

Python 3.12+. From the repo root:

```
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"   # macOS/Linux: .venv/bin/python
```

Activate the venv (`.venv/Scripts/activate` or `source .venv/bin/activate`) so that
`python` below and in the skills is the venv's interpreter; the skills write
`python -m barcoach ...` and assume that.

Set `BARCOACH_USER_ID` to the player's BAR user id; `python -m barcoach resolve-user
<name>` prints it (PowerShell: `$env:BARCOACH_USER_ID = "<id>"`, bash:
`export BARCOACH_USER_ID=<id>`). `sync` and `resolve-user` also need `BARCOACH_CONTACT`,
the player's own contact info for the Gex User-Agent (`discord: name` or an e-mail);
ask the player for it, never invent one. These two variables are the only configuration; every path derives from
`--root` (default: this checkout).

Run `python tools/install_skills.py` once to link `skills/` into `.claude/skills`,
`.github/skills` and `.agents/skills` (`--harness claude|copilot|codex|all`, default
`all`); it creates a directory junction on Windows and a symlink elsewhere, and refuses
(exit 1) where a real folder is already in the way.

Tests: `python -m pytest -q`. The checklist widget test needs `luajit` on PATH and is
skipped without it; the Linux CI job installs it.

## CLI

`python -m barcoach <subcommand>`; `--help` on each lists its options.

- `resolve-user <name>`: look up a BAR user id by name.
- `sync [--budget N]`: fetch the player's matches and events from Gex (fixed request budget per run).
- `compute [--force] [--game-id ID]`: compute metrics and roles for synced matches.
- `import-raw`: rebuild the database from `data/raw` (offline, idempotent).
- `matches [--limit N]`: list the player's matches, newest first.
- `analyze [<id|prefix|latest>] [--json] [--rows] [--cohort spot|role|all]`: benchmark one match against same-position and same-role peers.
- `explore [--map M] [--spot S]`: which metrics track skill on each map position; stores the verdicts.
- `trends [--json]`: recurring weaknesses and strengths per position; updates `state/player-model.md`.
- `render [--out FILE]`: every playbook with its numbers as one local HTML page (`build/playbooks.html`).
- `widget [--map M] [--out FILE]`: the checklist widget config, generated from the playbooks (`build/barcoach_checklist.lua`).
- `buildorder <spot> [--json]`: the player's opening against the top quartile on one position (reads `data/raw`).

## Data layout

- `data/` is ignored: `data/raw/` holds the fetched Gex JSON, which carries other
  players' names and user ids, and `data/barcoach.db` is derived from it and rebuilt by
  `import-raw`.
- `state/` is ignored except `state/player-model.example.md`, a tracked example.
  `trends` creates the ignored `state/player-model.md` and writes between the trends
  markers. Private notes and practice build orders belong only in that local file.
  Never stage it or use index flags to hide private changes in a tracked file.
- `build/` is ignored: the rendered playbook page.
- `widgets/` holds the in-game checklist widget and its example config. A player's own
  config lives in the BAR data folder (`LuaUI/Config/barcoach_checklist.lua`), never here.
- `.personal-patterns` is ignored: one literal per line (the player's name, id) that the
  personal-data scan must never find in a tracked file.
- The harness links made by `tools/install_skills.py` are ignored.
- `playbooks/` is ignored except `playbooks/.gitkeep`. Each player writes their own
  `playbooks/<map>/<spot>.md`: prose plus a YAML block of milestones per position,
  read by `analyze` and `render` (format: `docs/playbooks.md`). Without playbooks
  `analyze` skips the playbook part and `render` exits 6; that is normal.

## Skills

| Skill | When to use |
|---|---|
| `sync` | After a play session: fetch new matches and events, compute, explore, render. |
| `analyze` | Coaching on one match (default: the latest). |
| `trends` | After `sync` with new matches: recurring weaknesses and strengths per position; updates the player model. |
| `buildorder` | Questions about the opening or what to build first on a position; on request, writes a `## Practice build order` section into `state/player-model.md`. |
| `reference` | On request: study a set of strong players in the separate root `data/reference` (fetch, compute, explore, trends, analyze, buildorder) and draft playbooks from the top quartile's builds. |

The skills name no model or tool. An agent without skill support reads `skills/<name>/SKILL.md` and
follows it.

## Rules

- Send every Gex request only through `python -m barcoach sync` or `resolve-user`, and only
  when the user asks for it in the session, so each request stays within the CLI's budget.
  Web searches and public documentation outside Gex (game, engine, libraries) are allowed;
  never put a player name, user id, contact info or anything from `data/` or `state/` into
  a search or request.
- Never commit `data/`, `state/` (beyond the example), `playbooks/` or `build/`; notes in
  `state/player-model.md` and the user's playbooks are the user's own.
- Run `python tools/check_no_personal_data.py --staged` before every commit; it must
  exit 0. It exits 2 without a pattern list: in a new clone or worktree, copy the main checkout's ignored
  `.personal-patterns` into its root. If there is no list, ask the player; do not opt out on your own, because the
  scan then cannot find the player's name or id. When preparing to prune a merged worktree, the agent shall delete
  that worktree's `.personal-patterns` only if it can verify that the file is the unchanged copy made during worktree
  setup; the prune tool keeps a worktree that still holds it.
- Never copy `data/raw/` or `data/barcoach.db` outside this repository (a scratch folder counts as outside). When an
  analysis needs the database, copy it with the sqlite3 backup API into the worktree's ignored `data/` and delete the
  copy afterwards.
- A scratch analysis script prints aggregates only, never a player name or user id.
- Add no runtime dependency beyond the standard library and `httpx`.
- Work on a branch and integrate through a pull request. Change repository visibility only on the owner's
  explicit word.
- Everything committed is in English; talk to the user in the language they write in.
  Local edits to `state/player-model.md`, including its optional `## Practice build
  order` section, are the user's own, may be in the user's language, and are never
  committed. Never write that section into a playbook.

## Checks

`mise run check` runs the offline lane CI runs (personal-data scan, CLI start, pytest);
`mise run check:fast` runs the scan and the CLI start only. Both use the main
checkout's `.venv` when it exists, from a worktree too; otherwise `python` from PATH. Both need
no credentials and no network. The scan needs `.personal-patterns`; CI, which has none, sets
`CHECK_PRIVACY_NO_PATTERNS=1`.
