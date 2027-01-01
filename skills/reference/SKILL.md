---
name: reference
description: Study a reference set of strong players in a separate data root -- fetch their matches, compute, then run explore, trends, analyze and buildorder on them and draft playbooks from the top quartile's builds. Use when you ask what the best players do, want to check a rule or threshold against them, or want build orders from stronger lobbies than your own.
---

# reference -- What strong players do

Talk in the language the user writes in. Unit and metric names stay in English.
Below, "the user" is the player being coached and "reference players" are the
other players whose matches are studied.

Everything here lives in its own data root (ignored by git), so the user's own
matches, player model and playbooks are never touched.

## The study root

Choose the root once, before any write: `data/reference`, or
`data/reference-<label>` when `data/reference` already holds matches of another
set of players (`buildorder` and `explore` read every match in a root, not only
the players in its `ids.txt`). Below, `<root>` is that one folder in every
command and every file path: `<root>/ids.txt`, `<root>/out/`,
`<root>/playbooks/`, `<root>/build/`. Say which root you chose.

A root that already holds anything (an `ids.txt`, matches, output) belongs to
an earlier study, even one that stopped before fetching. Continue it only when
the user says it is the same set of players, keep its `ids.txt` as it is, and
do not fetch again for a player whose run was already used. Otherwise use a
new root.

## Preconditions

- The user asked for this in the session and named how many reference players
  and how many `sync` runs. One `sync` run per player is the default; each run
  is its own approval. Without both numbers, ask once and stop.
- A run uses the CLI's default request budget (60). Pass `--budget` only with
  the per-run number the user approved in the session, never above 300. Before
  the first run, state the number of runs and the budget per run you will use.
- Each `resolve-user` lookup is a Gex request of its own, outside the `sync`
  budget, and sends the name to Gex. Run one only when the user approved that
  number of lookups in the session; naming a player is not that approval.
- `BARCOACH_CONTACT` is set to the user's own contact info (the `sync` skill).
- The user's matches are synced and computed when the players come from them
  (step 1, second way).

## Keep identities out of what you show

A command line, its output and a file you open can all be visible to the user
and stored in the session record before you write your reply. So, for every
command of this skill:

- Never type a reference player's id or name into a command. Read the id from
  `<root>/ids.txt` by line number inside the command itself, for that one
  command only:

  ```
  # bash
  BARCOACH_USER_ID=$(sed -n '<n>p' <root>/ids.txt) python -m barcoach <subcommand> ... > <root>/out/<file> 2>&1
  # PowerShell
  $prev = $env:BARCOACH_USER_ID; try { $env:BARCOACH_USER_ID = @(Get-Content <root>/ids.txt)[<n> - 1]; python -m barcoach <subcommand> ... *> <root>/out/<file>; $code = $LASTEXITCODE } finally { $env:BARCOACH_USER_ID = $prev }; exit $code
  ```

  Both forms give the user's own id back afterwards, also when the command
  fails.

- Send standard output and standard error of every command to a file under
  `<root>/out/`. Go by the exit code. Do not open these files, the raw data or
  the database in view; read them with a script that prints aggregates only
  (counts, shares, medians, maps, positions, units), never a name or an id.
- If you cannot run commands this way here, stop before the first command that
  would take or print an identity and say why.

## Flow

1. Choose the players, one of two ways, and say which one you used:

   - The user names them: take the id from the user's database when the
     player is in it (no request). Otherwise, with the approval above, ask the
     user to save the names in `<root>/names.txt`, one per line, and look each
     one up by its line number, so that no name stands in the command:

     ```
     # bash
     python -m barcoach resolve-user -- "$(sed -n '<n>p' <root>/names.txt | tr -d '\r')" > <root>/out/<file> 2>&1
     # PowerShell
     python -m barcoach resolve-user -- @(Get-Content <root>/names.txt)[<n> - 1] *> <root>/out/<file>
     ```

     `resolve-user` takes no `--root`. Check first, with a command that prints
     only the count, that the file has the expected number of lines. If the
     user does not make the file or you cannot read a name this way, skip the
     lookup and say so; never type the name into a command instead. When the
     output holds one match, keep its id for the list with a command that
     prints nothing. When it holds several, give the user the path of the
     output file and ask which line is meant.
   - The user asks for the strongest players they have met: a script reads the
     user's database read-only (`data/barcoach.db`, tables `player` and
     `match`), takes the players with the highest skill value in their latest
     8v8 match (`gamemode = 3`) who appear in at least 3 of the user's
     matches, never the user. This needs no request.

   Write `<root>/ids.txt` once, when the whole selection is known: one id per
   line, no id twice, and never added to a list that is already there. Before
   fetching, check that it has as many lines as the user named players and
   that the runs you plan do not exceed the approved number. Report how many
   players were picked and their skill range. Never print a name or an id.

2. Fetch, once per player and never more runs than the user named, as that
   player (line `<n>` of `<root>/ids.txt`):

   ```
   python -m barcoach sync --root <root> [--budget <approved number>]
   ```

   All players share the one root: a match two of them played is fetched once.
   A run takes the newest matches first and stops at the budget, so about one
   match fewer than the budget gains events; "request budget exhausted" is the
   normal end. Exit 3, 4 or 5: stop, and report the exit code and the kind of
   failure (network, API shape, failed event fetches and how many) in your own
   words. Do not show the error text: it can carry the player's id in a
   request path. Do not rerun a player to fetch more.

3. Compute and explore, as any player of the list:

   ```
   python -m barcoach compute --root <root>
   python -m barcoach explore --root <root>
   ```

   `compute` handles every team of every fetched match, not one player's.
   Expect minutes per thousand matches.

4. Per player, as that player:

   ```
   python -m barcoach trends --root <root> --json
   python -m barcoach analyze <game id> --root <root> --json
   python -m barcoach buildorder <spot> --map "<map>" --root <root> --json
   ```

   `trends` lists the positions where the player has at least 10 matches and
   writes `<root>/state/player-model.md`, not the user's player model. Run
   `analyze` on the player's latest matches (30 is enough for the shares
   below) and `buildorder` on each position `trends` listed. `buildorder`
   exit 6 means too little data on that position; skip it.

5. Reference builds, per position found in step 4, for each faction and
   opening the user cares about, as a reference player whom step 4 listed on
   that position:

   ```
   python -m barcoach buildorder <spot> --map "<map>" --faction arm|cor|leg \
       [--opening veh|bots] --root <root> --lua
   ```

   The output is a Lua fragment. Its steps are the consensus of the top skill
   quartile among every team on that position in the root, so of the sampled
   lobbies, not of the picked players alone and not one player's build; the
   player the command ran as is left out of it. Exit 6 has two causes, told
   apart by the message (it carries counts, the map and the position, no
   identity):

   - "only N of your ... matches": the player the command ran as has fewer
     than 10 matches there with that faction and opening. Run it again as the
     next player step 4 listed on that position; skip the filter only when
     none of them has enough.
   - "only N top-quartile ... teams": too few reference teams are left for
     that filter. The player the command ran as is left out of them, so the
     count differs per player: run it again as each other player step 4 listed
     on that position, and skip the filter only when all of them exit 6.

6. Draft playbooks under `<root>/playbooks/<map-slug>/<spot-slug>.md`
   (`docs/playbooks.md`). Rewrite each Lua step of step 5 as a YAML entry
   (`unit`, `count`, `by`) under the `build` key: `build.veh.<faction>` and
   `build.bots.<faction>` when an opening was given, else `build.<faction>`,
   never both in one file. Add `map` and at least one `milestones` entry (the
   parser requires one; mark them `optional: true`). Drop a step whose unit
   does not start with its faction key (a cosmetic unit can slip in); the
   parser rejects it. Then:

   ```
   python -m barcoach render --root <root>
   python -m barcoach widget --root <root>
   ```

   Exit 7 names the file and line of a malformed draft; fix the draft. Report
   the path of a page or config only when its command exited 0.

7. Report, in aggregates only:

   - `trends`: which metric and checkpoint is a `strength` or a `weakness`
     on the largest share of the players' positions.
   - `analyze`: how often each constraint binds per checkpoint, and the win
     rate of the matches where it does. A constraint that binds often for
     these players and comes with an above-average win rate is not a weakness
     signal at that checkpoint; say so.
   - `buildorder`: what the consensus opening is on the positions the user
     plays, and where the user's own opening differs. For that, run
     `buildorder` on the user's data with the same map, position, faction,
     opening and `--until` as in step 5. Its reference group is the top
     quartile of the user's own lobbies, not of this study, so label every
     difference it prints "against your own lobbies" and never present it as a
     difference from the study's build.
   - The sample behind each of the three: how many players, matches, maps and
     which period, counted only from the matches that went into it. For the
     root as a whole, count the matches that have computed metrics (table
     `match_metrics`); `sync` also stores the bare list of every match of a
     player, in any mode and without events, so give that total only as a
     separate, labelled number. Say that the sample is one set of lobbies, not
     a ranking of the whole game.

   End with the paths of the rendered page and the widget config.

8. Copy a draft into the user's own `playbooks/` only when the user asks for
   that position, and let them review it first: it has no start positions and
   no reminders. Copy the file only when the user has no playbook for that
   position yet. When one exists, never replace it (git does not track it, so
   it could not be restored): show which `build` entries would change and put
   in only the ones the user approves, leaving the rest of their file as it
   is.

## Do not

- Fetch anything from gex.honu.pw yourself, loop `sync`, or pass `--budget`
  above 300 or above what the user approved.
- Leave `BARCOACH_USER_ID` set to a reference player after a command; the
  user's own id comes back for everything outside `<root>`.
- Name a reference player or print an id in a command, a reply, a note, a
  commit or a search. The rendered page lists players; it stays local.
- Give "build like this player" advice: only the top quartile's consensus.
- Write into the user's `state/player-model.md` or `playbooks/` from here,
  except step 8.
- Commit anything under `data/`.
