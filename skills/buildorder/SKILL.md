---
name: buildorder
description: Your opening build order on one map position against the top quartile of players there, read from the replays in data/raw -- what they start earlier or more often, and what only you build. Use when you ask about your build order, your opening or what to build first on a position.
---

# buildorder -- Your opening against the best on your position

Talk in the language the user writes in. Unit names stay in English, as the
game shows them. Below, "the user" is the player being coached.

## Preconditions

`BARCOACH_USER_ID` must be set and the user's matches computed (the `sync` skill).

## Flow

1. Position: the one the user names (geo, tech, front, second front, pond,
   ...). If they name none, ask which -- one question. Run from the repo
   root:

   ```
   python -m barcoach buildorder <spot> --json
   ```

   Add `--need t2_con_received` on Geo when the user asks about the line
   where tech sends them a T2 constructor; `--until <m:ss>` for a shorter or longer opening (default 8:00,
   at most 20:00); `--faction cor|arm|leg` for a faction other than the one
   they play most there; `--opening veh|bots` to keep only teams whose first
   factory is a Vehicle Plant or a Bot Lab (when the top quartile splits between
   the two, compare one opening at a time). It takes about 20 s: it reads the replays.

   - Exit 2: `BARCOACH_USER_ID` missing or invalid, or a bad argument --
     show stderr verbatim and stop.
   - Exit 6: show stderr and act on which message it is. "no map with at
     least 10 of your matches": too few matches on that position -- say so,
     stop. "several maps": ask which of the listed maps and rerun with
     `--map "<exact name>"`. "no matches of yours ...": too few or no matches
     of the user's there -- say so, stop. "no player with a skill ...": no
     reference on that position -- say so, stop. "only N top-quartile ..." or
     "only N of your ...": too little data for this filter -- say so and
     suggest dropping `--need` or `--opening`, or another `--faction`; stop. Any other
     exit-6 message: show it and stop.
   - Any other non-zero exit: show stderr verbatim and stop.

2. Who the user is compared with, in one sentence: `reference_n` games of the
   top quartile (skill >= `skill_cut`; counted per game, not per player),
   how many distinct players that is (`reference_players`) and the largest
   one's share (`top_player_share`) -- when it is above 0.15, say that one
   player makes up that share of the reference, so their habits weigh
   heavily -- `faction`, and `need` if set; against `mine_n` of the user's
   last `last` games there.

3. The differences: the first 3-5 entries of `deviations` (already ranked:
   largest share gap first, then largest time gap). For each, in plain words,
   give both shares (shares x100, rounded) and both start times (m:ss):
   - the user's share much lower: "they start <name> #<k> in <ref_share>% of
     games at <ref_median>; you do in <my_share>% (at <my_median>)".
   - both start it, at different times: "<name> #<k>: they at <ref>, you at
     <yours> (<n> s later/earlier)".
   - `ref_share` below 50 % (only the user): something the user builds that
     most of them don't by then.
   Merge neighbouring rows of one unit (e.g. Lazarus #2-#4, winds #5-#9) into
   one point. Use `counts` when a count by a minute says it better ("by 2:00
   they have 4 winds and 2 Lazarus; you have 6 and 1").

4. Say what it usually means in BAR at that stage on that position (e.g.
   winds before the factory queue delay the army; too few construction
   turrets slow the T2 transition), and give one concrete thing to practise
   next game as a checklist line with a minute.

5. Never claim a cause: the data shows what the top quartile does
   differently, not that it wins. It does not show who built a unit
   (commander, constructor or factory), and a unit a teammate gives the user
   (a T2 constructor) is not in their list.
   - `unitsCreated` fires when construction starts, so a started-then-
     cancelled building still counts.
   - `--need` means the milestone was reached at any time in the match, even
     after `--until`.
   - The reference spans the whole history (older balance patches), while
     the user's side is their recent games.
   - When neighbouring items' medians jump, or the order in the first minute
     looks odd, there are usually two common openings (e.g. on Geo: mex, mex,
     4 winds vs mex, mex, mex, then winds). The median then sits in the gap
     between them, so compare `counts` by minute rather than the exact order
     of single items.

6. The user may ask you to add a `## Practice build order` section to
   the local, ignored `state/player-model.md`, under its own heading, outside the `<!-- trends:begin -->` /
   `<!-- trends:end -->` markers; never in a tracked playbook. Add or update it only when they ask. Format: a timeline
   table, a checklist of counts by minute from `counts`, and "Where you
   deviate" bullets from `deviations`; put the position, the date and the
   command line used in its heading or first sentence. This section is the
   user's own: it may be in the user's language and is never committed;
   everything committed is English.

7. The user may ask for the build order in the in-game checklist panel. Put the
   steps into the `build` key of the position's playbook
   (`playbooks/<map-slug>/<spot-slug>.md`, format in `docs/playbooks.md`: faction
   blocks, or `veh`/`bots` openings), never into the widget config. Draft them from
   `buildorder <spot> --json` (same options as above; one `--opening veh` and one
   `--opening bots` run give the two openings) and let the user edit them to their
   own plan. Then run `python -m barcoach widget` and tell them to copy
   `build/barcoach_checklist.lua` to `LuaUI/Config/barcoach_checklist.lua` themselves.
   Copy it for them only when they have said you may; that permission covers this one
   file, its backups and its `.new` copy, nothing else in their BAR data folder. Then:
   - if `barcoach_checklist.lua.new` exists, or the live file is missing while a `.bakN`
     exists, another copy is running or was interrupted: change nothing, tell them which
     files are there and let them decide;
   - save the live file to the next unused `barcoach_checklist.lua.bakN` first; with no
     live file and no backup there is nothing to keep, so skip the steps about them;
   - prepare the new file under `build/`, at a name no other run uses, from that backup: on any
     difference, nested tables included, the backup's value stays unless they asked for
     that change;
   - list every difference between the two, stop if one was not asked for, and check
     that the new file loads as Lua; take its hash before these checks;
   - copy it next to the live file as `barcoach_checklist.lua.new`, created so that it
     fails if that name exists, and check that `.new` has that hash;
   - never overwrite the live file: rename it to the next unused `.bakN`, check that this
     renamed file equals the first backup, then rename `.new` to the live name. Every
     create and rename here must fail when its target exists;
   - last, compare the renamed file with the first backup once more: if it changed, an
     editor saved into it during the swap, so show them the change, which the game does not
     load yet.
   If a step fails, stop. Undo only what this run did: rename back the exact file it
   renamed, if the live name is free, and delete `.new` only if this run created it.
   Delete no backup, and say what happened and which files are there.
