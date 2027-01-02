# Metrics and statistics

## Checkpoints

Every metric is computed per team at four checkpoints of game time: 5:00, 8:00, 12:00
and 16:00 (`CHECKPOINTS_S = 300, 480, 720, 960`). A value is NULL when the team has no
statistics sample at that checkpoint, the metrics read from statistics samples are NULL
when the newest sample is more than 45 s older than the checkpoint (`STALE_SAMPLE_S`, three
sample intervals; a stopped stream), and every ratio is NULL when its denominator is
zero. Composition sums count units by build start, not completion, so `metal_spent` is
metal committed to builds started by the checkpoint. Commanders never count as army,
losses or kills, and neither do units no player builds (worn cosmetics, seasonal decorations,
critters), which are not in `metal_spent` either.

## Metric definitions

| Group | Metric | Definition |
|---|---|---|
| Economy | `metal_produced`, `energy_produced` | cumulative production |
| | `metal_spent` | cost of non-commander units whose build started by the checkpoint |
| | `metal_excess_pct`, `energy_excess_pct` | resource wasted to full storage, as a share of production; counted after the engine shared the overflow with allies, so in team games it is only what no ally could take |
| | `metal_income_rate` | metal produced per second over the last 60 s |
| | `mex_count` | metal extractors built minus extractors gone, for any reason (a reclaimed one counts as gone) |
| Tempo | `army_value`, `eco_value`, `defense_value`, `total_value` | value snapshots from the extra statistics |
| | `build_power`, `build_power_used_pct` | build power available and the share in use |
| | `metal_current` | metal in storage at the checkpoint (context only) |
| | `metal_banked_avg` | mean metal in storage over the window since the previous checkpoint |
| | `apm` | actions per minute in that window (NULL at 5:00) |
| | `units_produced` | cumulative |
| | `first_t2_s` | build start of the first unit in the T2 builder group (T2 lab or T2 constructor) |
| Combat | `damage_dealt`, `damage_received` | cumulative |
| | `metal_lost`, `units_lost` | own-built units lost; units reclaimed, self-destructed, cancelled in the factory, abandoned unfinished until they decayed, turned into a feature or removed by a game script (such as the units of a player who left) do not count, unless an enemy did it (an enemy can reclaim a unit) |
| | `metal_killed`, `units_killed` | enemy non-commander units killed |
| | `trade_ratio` | metal killed / metal lost |
| | `commander_died_s`, `commander_selfd_s` | commander death, and the subset that was a self-destruct |
| Efficiency | `military_share` | military metal / metal spent; sets the role |
| | `damage_per_metal`, `damage_per_military_metal` | damage dealt per metal spent |
| | `metal_lost_share` | metal lost / metal spent |
| | `idle_army_share` | share of army value held in 15-s samples where the team dealt under 100 damage |
| Sharing | `metal_sent`, `metal_received`, `energy_sent`, `energy_received`, `units_received` | cumulative |

Each metric has a direction (`DIRECTION` in `barcoach/benchmark.py`): +1 higher is
better, -1 lower is better, 0 context only. Sharing, `defense_value`, `metal_current`,
`military_share` and the commander times are context only. `first_t2_s` and the
commander times are never findings: only teams that reached them have a value.

## Roles

At 8:00 the teams of one match are split into tertiles of `military_share`: bottom
third ECO, middle FLEX, top third FRONT. Teams with an unknown share get no role.

## Percentile benchmark (analyze)

`analyze` compares the player's value with a cohort and reports `pct`, the share of
usable peers the player beats in the metric's direction, ties counting half (0.5 is
typical), plus the rank, n and the peers' median. Cohorts:

- `spot`: every other team that played the same position on the same map across the
  stored history (the default when the position is known);
- `role`: the other players with the same role in this match;
- `all`: the other fifteen players in the match.

A team that produced under 500 metal in the window ending at a checkpoint is dropped
from that checkpoint as AFK or dead. A finding needs at least 3 peers.

## Constraints (analyze)

`analyze` names at most one limit per checkpoint (5:00, 8:00, 12:00), after the theory
of constraints: one limit caps the result at a time. It reads only the `spot` cohort and
only `pct`, the share of usable peers the player beats in the metric's direction (higher
is always better). So a low `pct` on `metal_banked_avg`, `energy_excess_pct` or
`idle_army_share` means a lot of it. The thresholds are named
constants in `barcoach/constraints.py`; they are a first choice, not tuned against win
rates.

| Candidate | Fires when (all of) | Inputs |
|---|---|---|
| `build_power` | build power is busy: `build_power_used_pct` pct >= 0.60 (`BUILD_POWER_BUSY_MIN_PCT`); and metal piles up: `metal_banked_avg` pct <= 0.40 (`METAL_PILES_MAX_PCT`) | `build_power_used_pct`, `metal_banked_avg` |
| `metal_income` | build power waits: `build_power_used_pct` pct <= 0.40 (`BUILD_POWER_IDLE_MAX_PCT`); the bank is small: `metal_banked_avg` pct >= 0.60 (`METAL_BANK_LOW_MIN_PCT`); and income is low: `metal_income_rate` pct <= 0.40 (`METAL_INCOME_LOW_MAX_PCT`) | `build_power_used_pct`, `metal_banked_avg`, `metal_income_rate` |
| `energy_waste` | `energy_excess_pct` pct <= 0.25 (`ENERGY_WASTE_MAX_PCT`) | `energy_excess_pct` |
| `idle_army` | `idle_army_share` pct <= 0.25 (`IDLE_ARMY_MAX_PCT`) | `idle_army_share` |

The `build_power` metric (units of build power) is not an input; the candidate is about how busy it is. Every input is listed in
the JSON with its value, peer median, `n` and `pct`.

Rules:

- An input is usable when the player has a value, the benchmark has a `pct` for it and
  at least 10 usable spot peers have a value (`CONSTRAINT_MIN_N`).
- A candidate is undecided when a required input is unusable (for `build_power`, the
  busy input and both piling-up inputs must not all be unusable). A checkpoint with an
  undecided candidate has no `binding` candidate, and `notes` gives the first reason
  (the reasons of all candidates stay in `constraints`). When no input has any data
  at a checkpoint, `notes` stays silent and `constraints` carries the reasons.
- Each fired candidate has a strength: the smallest margin, in percentile points, by
  which its inputs sit inside their thresholds (the larger margin of an "or" pair).
  The `binding` candidate is the fired one with the greatest strength; equal strengths
  go to the order `build_power`, `metal_income`, `energy_waste`, `idle_army`.
- Without a `spot` cohort there are no checkpoints and a note says so.

## Signal verdicts (explore)

On a symmetric map every position exists once per team, so each match gives one
*mirror pair* per position: two players with the same match, map, patch and pace. For
each checkpoint and metric a pair is concordant when the player with the higher
OpenSkill has the better value. A pair is dropped when the values tie or one is
missing, when the skills are equal, when either side is AFK by the 500-metal rule, or
when either player's skill uncertainty is above the 90th percentile.

An exact two-sided sign test gives p; Benjamini-Hochberg correction per (map, position)
at a 10 % false discovery rate gives q. Verdicts:

| Verdict | Rule |
|---|---|
| `insufficient` | fewer than 30 usable pairs |
| `neutral` | context-only metric (direction 0) |
| `tracks_skill` | q < 0.10 and concordance above 50 % |
| `contradicts` | q < 0.10 and concordance below 50 % |
| `no_signal` | anything else |

Whether the better side won is stored next to the verdict but never decides it.
`analyze` tags each finding with its verdict and leads with `tracks_skill` findings
where the player beat at most 16 % or at least 84 % of peers.

## Trends (Mann-Whitney)

`trends` takes every position where the player has at least 10 matches at the current
version, and every checkpoint and metric that `explore` marked `tracks_skill` there.
It compares the player's last 40 matches on the position with every other player's
matches there: `pct` is the share of pairwise comparisons the player wins, ties
counting half. A Mann-Whitney test (normal approximation) with Benjamini-Hochberg
correction per position, at the same 10 % rate, gives:

| Verdict | Rule |
|---|---|
| `insufficient` | under 10 usable matches of the player or under 20 usable peers |
| `weakness` | q < 0.10 and pct below 50 % |
| `strength` | q < 0.10 and pct above 50 % |
| `no_pattern` | anything else |

Next to it, the count of matches worse than, better than and equal to the median
player is descriptive only. The median, not the mean, because many metrics are skewed.
