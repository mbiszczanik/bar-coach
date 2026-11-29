---
name: trends
description: Your recurring weaknesses and strengths per map position, over your last 40 matches there, against a typical player on that position. Updates state/player-model.md. Run after the sync skill when there are new matches.
---

# trends -- What keeps recurring

Talk in the language the user writes in, and write the notes in
`state/player-model.md` in that language too (the user reads them while
playing); metric names stay as they are. The generated section stays in
English. Below, "the user" is the player being coached.

## Preconditions

`BARCOACH_USER_ID` must be set. The metric signals must be current: the `sync`
skill runs `compute` and `explore`, which is enough.

## Flow

1. Copy `state/player-model.md` to `state/player-model.md.bak` (skip this if
   the file does not exist yet). Then run from the repo root, with no other
   arguments -- never `--map`, `--spot` or `--last`, which skip writing the
   player model. If the user asks about one position, run the same command
   and discuss only that position from the results.

   ```
   python -m barcoach trends --json
   ```

   - Exit 2: `BARCOACH_USER_ID` missing or invalid -- see the `sync` skill.
   - Exit 6: show stderr and act on which message it is. "run explore" (or
     the sync skill): the metric signals are stale or missing -- tell the user to
     run the `sync` skill (or `explore`) and stop. "no position with at least 10 of
     your matches": the user has no position with enough matches yet -- say
     so and stop. Different causes; read the message, don't assume.
   - Exit 7: the player model was not written -- malformed markers (stderr
     ends "fix the trends markers by hand"), a non-UTF-8 file, or the write
     itself failed (e.g. locked). Show stderr verbatim, ask the user to fix
     it, stop.
   - Any other non-zero exit: show stderr verbatim and stop.

2. The JSON has `player_model` (the path written -- this run always writes
   it, so `null` here means something is off, say so) and `positions`, each
   with `map_name`, `spot`, `total_matches`, `window`, `first_start`,
   `last_start`, `signals_computed_at` and `cells`. A cell is one
   (checkpoint, metric) explore validated on that position: `direction` (+1
   higher is better, -1 lower is better), `pct` = the probability that one of
   the user's matches beats one usable player there, ties counting half (=
   the user's average percentile among them), 0-1, higher is better -- the
   verdict is about this; `worse` / `better` / `ties` = the user's matches
   worse than / better than / equal to the median player there (in the
   metric's direction), description only (many `ties` is normal on skewed
   metrics like early kills or damage -- the median player is at 0 and so is
   the user, not missing data); `n = worse + better + ties`; `q`, `verdict`
   (`weakness`, `strength`, `no_pattern`, `insufficient`) and `concordance`
   (context only -- how strongly the metric separates better players; a
   weakness on a higher-concordance metric matters more).

3. Compare with the copy made in step 1, `state/player-model.md.bak` (if
   there is none, or it has no trends block, this is the first run). Never
   run git for this. For each weakness listed there, look it up in the new
   `cells` by (metric, checkpoint) -- the file shows the checkpoint as `m:ss`
   (`8:00`), `cells` as `checkpoint_s` (`480`): still there and still
   `weakness` -- it continues; still there but now `no_pattern`,
   `insufficient` or `strength` -- "no longer shows as a weakness (now
   no_pattern / insufficient / strength)"; gone from `cells` entirely -- "no
   longer validated by explore". Say "fixed" or "improved" only when the cell
   is now a `strength` -- never otherwise, in the dialogue or in Notes. Note
   strengths the same way: appeared, or disappeared / dropped to
   `no_pattern`.

4. Per position, starting with the one with the highest `total_matches`,
   present at most **three** weaknesses, ordered by `q` then by how far
   `pct` is from 0.5. Say each in the metric's own terms, never as
   bare "worse" / "lower" / "higher": for a `direction: 1` metric --
   "in <metric, plain words> better than a typical <spot> player in only
   <pct>% of comparisons" (`pct` = the number the text/markdown shows:
   `pct*100` rounded half up, 1-99 unless `pct` is exactly 0 or 1); for a
   `direction: -1` metric (lower is better -- `idle_army_share`,
   `metal_excess_pct`, `energy_excess_pct`, `metal_banked_avg`,
   `damage_received`, `metal_lost`, `units_lost`, `metal_lost_share`), name
   the real thing instead of "worse" -- "more idle army than a typical
   <spot> player: better than them in only <pct>% of comparisons." Then give
   all three counts against the median <spot> player: "worse than / better
   than / equal to the median <spot> player in <worse> / <better> / <ties>
   of <n> matches" (direction-aware as above). Never quote `worse` alone: a
   weakness can have fewer `worse` than `better` matches (for example, kills at
   8:00: 2 / 9 / 30). When `ties` is more than half of `n`, add that most of the
   user's matches sit exactly at the median (often 0 this early in the game)
   -- the weakness is how rarely they get past it, not a bad value in every
   match. Then say what it usually means in BAR at that game stage on that
   position. Mention strengths briefly, one line: "better than a typical
   <spot> player in <pct>% of comparisons", direction-aware. `no_pattern`
   means no evidence either way -- never call it "fine". Skip
   `insufficient`. A position with no cells has no validated metrics: say so
   in one line. Metrics about the same thing at neighbouring checkpoints
   (e.g. `damage_dealt` 8:00 and 12:00) are one story, not two weaknesses.

5. Append one dated entry about this session: if `state/player-model.md` has
   a `## Notes` heading, append under it; if not, add one at the end of the
   file, after `<!-- trends:end -->`, and put the entry there. If today's
   date already has a heading in `## Notes`, add bullets to it instead of a
   second heading. Never touch the marker lines or anything between them --
   `trends` owns that block. Entry: `### YYYY-MM-DD`, then 2-5 bullets --
   what is new, what is gone (per step 3's wording), and the one weakness the
   user is working on: what they said in this conversation, or, if they said
   nothing, the focus of the latest Notes entry if it is still a weakness.

6. The generated section's footer carries a timestamp, so every run changes
   the file; that is expected. `state/player-model.md` holds the user's own
   notes, may be in the user's language, and is never committed; everything
   committed is English. `state/player-model.md.bak` is the previous version
   until the next run.

## Do not

- run git;
- run `sync`, `compute`, `import-raw` or `explore` from here;
- pass `--map`, `--spot` or `--last` to `trends`;
- give advice from a metric that is not a `weakness`;
- invent causes the data cannot show (spatial play, specific unit choices).
