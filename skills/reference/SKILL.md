---
name: reference
description: Study a reference set of strong players in a separate data root -- fetch their matches, compute, then run explore, trends, analyze and buildorder on them and draft playbooks from the top quartile's builds. Use when you ask what the best players do, want to check a rule or threshold against them, or want build orders from stronger lobbies than your own.
---

# reference -- What strong players do

Talk in the language the user writes in. Unit and metric names stay in English.
Below, "the user" is the player being coached and "reference players" are the
other players whose matches are studied.

Everything here lives in its own data root, `data/reference` (ignored by git),
so the user's own matches, player model and playbooks are never touched. Every
command below takes `--root data/reference`.

## Preconditions

- The user asked for this in the session and named how many reference players
  and how many `sync` runs. One `sync` run per player is the default; each run
  is its own approval. Without both numbers, ask once and stop.
- Each `resolve-user` lookup is a Gex request of its own, outside the `sync`
  budget, and sends the name to Gex. Run one only when the user approved that
  number of lookups in the session; naming a player is not that approval.
- `data/reference` holds one study. If it already has matches of another set
  of players, use a new root (`data/reference-<label>`) in every command
  instead: `buildorder` and `explore` read every match in the root, not only
  the players in `ids.txt`.
- `BARCOACH_CONTACT` is set to the user's own contact info (the `sync` skill).
- The user's matches are synced and computed when the players come from them
  (step 1, second way).

## Flow

1. Choose the players, one of two ways, and say which one you used:

   - The user names them: take the id from the user's database when the
     player is in it (no request). Otherwise, with the approval above, run
     `python -m barcoach resolve-user <name>` and keep the id. It takes no
     `--root` and writes nothing.
   - The user asks for the strongest players they have met: read the user's
     database read-only (`data/barcoach.db`, tables `player` and `match`) and
     take the players with the highest skill value in their latest 8v8 match
     (`gamemode = 3`) who appear in at least 3 of the user's matches, never the
     user. This needs no request.

   Write the ids, one per line, to `data/reference/ids.txt`. Report how many
   players were picked and their skill range. Never print a name or an id.

2. Fetch, once per player and never more runs than the user named. Set
   `BARCOACH_USER_ID` to that player's id for this one command only:

   ```
   python -m barcoach sync --root data/reference --budget <N>
   ```

   All players share the one root: a match two of them played is fetched once.
   A run takes the newest matches first and stops at the budget, so about
   `N - 1` matches gain events; "request budget exhausted" is the normal end.
   Exit 3, 4 or 5: stop, and report the exit code and the kind of failure
   (network, API shape, failed event fetches and how many) in your own words.
   Do not show the error text: it can carry the player's id in a request
   path. Do not rerun a player to fetch more.

3. Compute and explore, with `BARCOACH_USER_ID` set to any id from the list:

   ```
   python -m barcoach compute --root data/reference
   python -m barcoach explore --root data/reference
   ```

   `compute` handles every team of every fetched match, not one player's.
   Expect minutes per thousand matches.

4. Per player, with `BARCOACH_USER_ID` set to that player:

   ```
   python -m barcoach trends --root data/reference --json
   python -m barcoach analyze <game id> --root data/reference --json
   python -m barcoach buildorder <spot> --map "<map>" --root data/reference --json
   ```

   `trends` lists the positions where the player has at least 10 matches and
   writes `data/reference/state/player-model.md`, not the user's player model.
   Run `analyze` on the player's latest matches (30 is enough for the shares
   below) and `buildorder` on each position `trends` listed. `buildorder`
   exit 6 means too little data on that position; skip it.

5. Reference builds, per position found in step 4, for each faction and
   opening the user cares about. Set `BARCOACH_USER_ID` to a reference player
   whom step 4 listed on that position (the command needs 10 of that player's
   matches there):

   ```
   python -m barcoach buildorder <spot> --map "<map>" --faction arm|cor|leg \
       [--opening veh|bots] --root data/reference --lua
   ```

   The output is a Lua fragment. Its steps are the consensus of the top skill
   quartile among every team on that position in the root, so of the sampled
   lobbies, not of the picked players alone and not one player's build; the
   player the command ran as is left out of it. Exit 6: too little data for
   that filter; skip it.

6. Draft playbooks under `data/reference/playbooks/<map-slug>/<spot-slug>.md`
   (`docs/playbooks.md`). Rewrite each Lua step of step 5 as a YAML entry
   (`unit`, `count`, `by`) under the `build` key: `build.veh.<faction>` and
   `build.bots.<faction>` when an opening was given, else `build.<faction>`,
   never both in one file. Add `map` and at least one `milestones` entry (the
   parser requires one; mark them `optional: true`). Drop a step whose unit
   does not start with its faction key (a cosmetic unit can slip in); the
   parser rejects it. Then:

   ```
   python -m barcoach render --root data/reference
   python -m barcoach widget --root data/reference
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
     plays, and where the user's own opening differs (run the `buildorder`
     skill on the user's data for that).
   - How many players, matches, maps and which period the sample covers,
     counted from the root's database, and that it is one set of lobbies, not
     a ranking of the whole game.

   End with the paths of the rendered page and the widget config.

8. Copy a draft into the user's own `playbooks/` only when the user asks for
   that position, and let them review it first: it has no start positions and
   no reminders.

## Do not

- Fetch anything from gex.honu.pw yourself, loop `sync`, or pass `--budget`
  above 300.
- Leave `BARCOACH_USER_ID` set to a reference player after a command; the
  user's own id comes back for everything outside `data/reference`.
- Name a reference player or print an id in a reply, a note, a commit or a
  search. The rendered page lists players; it stays local.
- Give "build like this player" advice: only the top quartile's consensus.
- Write into the user's `state/player-model.md` or `playbooks/` from here,
  except step 8.
- Commit anything under `data/`.
