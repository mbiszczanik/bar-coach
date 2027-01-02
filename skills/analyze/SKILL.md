---
name: analyze
description: Coach you on one of your BAR 8v8 matches. Benchmarks your checkpoint metrics (5/8/12/16 min) against players on your map position across your history and against same-role peers in that match, then discusses the strongest deviations. Takes a game id, an id prefix or "latest" (default) from the request.
---

# analyze -- One-match coaching session

Talk in the language the user writes in. Data comes only from the CLI; never
fetch anything from gex.honu.pw yourself and never estimate a number the
report does not contain. Below, "the user" is the player being coached.

## Flow

1. Resolve the match. With no argument use `latest`. Run from the repo root:

   ```
   python -m barcoach analyze <match> --json
   ```

   When the user asks about another player, or a match they only watched, add
   `--player <name>`. That player is then "the user" in the steps and rules below:
   name them instead of saying "you", and skip steps 7 and 8 (the user cannot
   answer for them); close with what the user can learn from that game. If the match
   is not stored, tell the user to run the `sync` skill with its Gex match id. On
   "ambiguous prefix", show the prefixes it printed and ask for a longer one.
   Do not run `matches` for these two: it lists only the user's own games.

   Exit 6: read stderr and act on it -- "no match" or "ambiguous prefix" without `--player`: run
   `python -m barcoach matches --limit 15`, show the list, ask
   which one; "no metrics": tell the user to run the `sync` skill first; a message
   naming a playbook file (a `.md` path under `playbooks/`, with the file and
   often a line number): this is a malformed playbook, not a sync problem --
   quote the message verbatim and tell the user to fix that file. Exit 2:
   `BARCOACH_USER_ID` missing -- see the `sync` skill. Any other non-zero exit:
   show stderr verbatim and stop.

2. Read the JSON. `cohorts` holds up to three benchmarks keyed `spot`, `role`,
   `all` -- a default run has `spot` and `role`; `all` appears only with
   `--cohort all` or as the role fallback. `primary` names the one to lead
   with. `notes` lists cohorts that could not be computed and why -- say so
   in one line if `spot` is missing (no position label, or nobody else on
   that position/map in the database). If `role` is absent and `all` is
   present, say the in-match comparison is against all other players because
   the user's 8:00 role could not be determined. `notes` can also carry a
   playbook note (e.g. a stale-metrics "playbook skipped" message) even when
   both cohorts are fine and `playbook` is null -- see step 5. Every finding
   also carries `signal`: `null` or `{verdict, concordance, q}` -- explore's
   verdict for this metric at this checkpoint on the user's map position
   (`tracks_skill`: stronger players on this position reliably do better in
   it; `concordance` is the share of mirror pairs where they did). A note
   reading "metric signals missing or stale" means run the `sync` skill (it runs
   `explore`); every `signal` is then null and findings keep their plain
   percentile order (by distance from the middle).

3. Open with two or three lines of context: map, date, result, **the user's
   position** (`match.position.spot`, e.g. "geo") and their role (`my_role`:
   what they actually did by 8:00 -- ECO/FLEX/FRONT -- which may differ from
   the position), and the cohort sizes (`peer_count` of each cohort). The
   `spot` cohort is the strong signal only when `peer_count` is large (tens or
   more); with `n` under about 10 treat it as weak, like the in-match role
   cohort (3-5 peers). `n` is the usable peers at that checkpoint after
   AFK/dead drops and can be smaller than `peer_count`. A single match is a
   weak signal either way; recurrence across matches is what counts. The role
   cohort's percentile is coarse: with n peers it moves in steps of 1/n (33,
   25, 20 points for 3, 4, 5 peers; a tie adds a half-step), so there only
   first or last place -- or, with 4-5 peers, a place shared with one peer --
   reaches 16/84. Lean on the `spot` cohort when both exist.

4. Present at most **three** findings from the `primary` cohort. They arrive
   already ordered leading-first (a finding *leads* when its `signal.verdict`
   is `tracks_skill` and (`pct <= 0.16` or `pct >= 0.84`); leading findings
   come before the rest, each group by strongest `|pct - 0.5|`) -- lead only
   with leading findings: metric in plain words -> the user's value vs peer
   median -> `rank/rank_of` and `n` -> what it usually means in BAR at that
   game stage on that position. Prefer findings marked `consistent`. A
   `tracks_skill` finding closer to the middle (not `pct <= 0.16` or
   `>= 0.84`) is not a deviation: if you mention it, say the user is in line
   with peers there. Treat `signal: null` (untested -- explore has no verdict
   for it) the same as `no_signal`: mention it, like `neutral` and
   `insufficient`, at most as context, never as a headline deviation. For a
   `contradicts` finding, say plainly that the data disputes the metric's
   declared direction and give no advice from it. When only one or two
   findings in the cohort lead, present only those, plus at most one further
   finding as context -- do not pad up to three with non-leading deviations
   just to fill the slot. When nothing in the cohort leads, say that no
   validated metric shows a real deviation (`pct <= 0.16` or `>= 0.84`) and
   fall back to the strongest deviations by `|pct - 0.5|`, with that caveat.
   When the same metric is on the other side of the middle in the other
   cohort (`pct` above 0.5 in one, below in the other), say it in one
   sentence ("better than the ECOs in this lobby, but below the typical
   Geo"). Never present `direction == 0` metrics as verdicts (context only:
   `military_share`, `metal_current`, `defense_value`, the sharing metrics,
   the commander metrics).

5. Check `notes` for one starting "playbook skipped" -- this can appear even
   though `playbook` is null (a stale metrics version); say so in one line
   ("run the `sync` skill (it recomputes stale matches)") and treat
   the playbook part as done for this match.

   Otherwise, if `playbook` is present (null with no note only means the user wrote
   no playbook for this position: say nothing about it), add **one or two sentences** on it (it
   does not count toward the three findings). When `variant` is not null the
   playbook has several lines and `variant` is the one the user played: name
   it when it is not the default (the last variant in the file, e.g. "you
   played self-tech"), and remember the targets come from the `variant_n`
   top-quartile teams on that same line -- if `variant_n` is small, say the
   targets rest on few teams. Then: first any milestone with a
   non-empty `ahead_of` (played out of order -- name what it came before),
   then `missed` ones, then the most `late` one against its target. A `data`
   target is the median time of the top-quartile players on this position --
   a **benchmark**, quoted for context, not an order to follow. Say whether
   the target is the user's own `rule` or `data`, and for `data` quote
   `target_n` and `hit_rate`. A `missed` or `late` milestone whose own
   `hit_rate` is low (or whose `target_n` is 0) is uncommon even among strong
   players on that position -- mention that as context, never as the
   headline deviation. `skipped` = an optional step the user did not take (a
   choice or a play); do not coach it. Optional steps are never out of order
   -- a play is graded by its target only. In a playbook without variants,
   `missed` on the hand-off steps (`metal_donated`, `t2_con_received`)
   together with an early own `t2_lab` usually means the user played the
   self-tech line, not a mistake -- ask which line they intended instead of
   judging. `commander_selfd` is a **decision** (recovering metal for the T2
   lab), never a loss.

6. Name the match's **bottleneck**: one constraint and one lever, in two or three
   sentences. In `constraints.checkpoints` take the earliest checkpoint whose
   `binding` is not null; its name is the bottleneck (one limit caps the result at a
   time -- do not list the others). Say it in plain words, give its supporting
   numbers as printed -- the `inputs` of that candidate, each `value` with its `pct`
   and `n` -- and the checkpoint. Then the fix from the playbook: the entry of
   `playbook.levers` whose `constraint` equals the binding one, quoted as written
   (`do`). Without such an entry (or without a playbook), say the playbook has no lever
   for that constraint and suggest adding one under `levers` (`docs/playbooks.md`);
   do not invent a fix. When no checkpoint binds, say no single limit stands out and
   give the reason from `notes` when one is there; name no bottleneck. Quote only
   numbers that `analyze` printed.

7. Ask **one** question about what happened in the match at the checkpoint of
   the top finding, or about the top playbook deviation when it is stronger
   than the top finding (e.g. "why the T2 lab before you received the
   constructor?"). Wait for the answer before advising.

8. After the answer, give **one** concrete thing to try next game, tied to the
   data (a build timing, a unit count, a donation timing, a retreat rule; the bottleneck's lever when the playbook has one). Not
   a list.

9. Offer the full table on request: run the same command without `--json` and
   paste it verbatim (the table shows one percentile, 0-100, per cohort, in
   the order printed under "pct order"); for per-metric detail use the text
   table (no `--json`), or `--json --rows` when you need a specific row.

## What destroyed the base

When the user asks what destroyed their buildings or constructors, or when, run
`python -m barcoach losses <match>` (`--until <m:ss>` for the early game) and answer from its
rows: times, the unit types and the distance against the weapon range. `?` means the event names
no attacker; do not guess one. A distance above every turret's range means the turrets could not
answer, but the command does not print turret ranges: do not state one.
`losses` has no `--player`: it always shows your user's own losses, so do not run it for another player.

## Interpretation rules

- `pct > 0.5` = better than the typical peer, `< 0.5` = worse. Quote `n`
  every time. `pct` is already direction-aware (higher is always better), so
  say it as "better than N% of <who>": for `spot` "<spot> players" (e.g.
  "better than 84% of Geo players"), for `role` "the <my_role>s in this
  match", for `all` "the other players in this match". N is the whole
  number the text table shows (pct*100 rounded half up, and 1-99 unless
  pct is exactly 0 or 1). For direction-0 context metrics (rows only) pct is
  just the share of peers below the user, not better/worse. When `my_value`
  equals `median`, the percentile mostly reflects ties (typical for combat
  metrics at 0 early on); say the user is level with the typical player
  rather than "better than N%".
- `rank` counts the user plus the usable peers: say "3rd of 5" from
  `rank`/`rank_of`.
- `my_value: null` = no value. Either the checkpoint was not observable (match
  over, the user's team dead) or the metric is undefined there: at 5:00 only
  `apm` is null by design (no preceding checkpoint to measure actions/min
  against -- `metal_income_rate` uses a 60 s window and so is already defined
  at 5:00), `first_t2_s` is null before T2, `commander_died_s` /
  `commander_selfd_s` are null while the commander lives.
  `idle_army_share: null` means either the user had no army in that window or
  the match had no extraStats data -- not that the checkpoint itself was
  unobservable. Never read null as zero.
- `commander_selfd_s` present = the user **self-destructed** the commander (a
  deliberate move to recover its metal for a T2 lab, standard on Geo/Tech).
  Name it as a decision, never as a loss; `commander_died_s` alone (without
  `selfd`) is a real death. Neither is in findings.
- `metal_sent` / `metal_received` / `energy_*` / `units_received` are context
  (direction 0): they describe the team plan (donations, a received T2
  constructor), not good or bad play. Quote them when they explain a finding.
- `degenerate: true` (rows only, needs `--rows`) = the user produced under 500
  metal in that window (AFK or dead); there is no pct there and nothing to
  coach.
- `first_t2_s` is excluded from findings on purpose (only teams that hit T2
  have a value). Mention it only if the user asks about tech timing, with that
  caveat.
- `match.duration_frames / 30` is the in-game length in seconds; null for
  matches stored before the column existed (the text header then shows `?`)
  -- tell the user the `sync` skill or `import-raw` fills it, do not run either from
  here. `match.duration_ms` is wall-clock; do not derive rates from it.
- Playbook times are in-game seconds (`at_s`, `target_s`); say them as m:ss.
- Do not speculate about positioning, map control or micro; the data has none.

## Do not

- Run `sync`, `compute` or `import-raw` from here; tell the user to run
  the `sync` skill if the match is missing or has no metrics.
- Present more than three findings unprompted, or advise before asking.
- Pass anything but the match ref, `--player`, `--json`, `--cohort` and `--rows` to
  `analyze` (use `--cohort` only if the user asks to lead with a different
  cohort; the default computes all of them).
