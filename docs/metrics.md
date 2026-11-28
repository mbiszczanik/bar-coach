# Metrics and statistics

## Checkpoints

Every metric is computed per team at four checkpoints of game time: 5:00, 8:00, 12:00
and 16:00 (`CHECKPOINTS_S = 300, 480, 720, 960`). A value is NULL when the team has no
statistics sample at that checkpoint, the metrics read from statistics samples are NULL
when the newest sample is more than 45 s older than the checkpoint (`STALE_SAMPLE_S`, three
sample intervals; a stopped stream), and every ratio is NULL when its denominator is
zero. Composition sums count units by build start, not completion, so `metal_spent` is
metal committed to builds started by the checkpoint. Commanders never count as army,
losses or kills.

## Metric definitions

| Group | Metric | Definition |
|---|---|---|
| Economy | `metal_produced`, `energy_produced` | cumulative production |
| | `metal_spent` | cost of non-commander units whose build started by the checkpoint |
| | `metal_excess_pct`, `energy_excess_pct` | resource wasted to full storage, as a share of production |
| | `metal_income_rate` | metal produced per second over the last 60 s |
| | `mex_count` | metal extractors built minus extractors lost |
| Tempo | `army_value`, `eco_value`, `defense_value`, `total_value` | value snapshots from the extra statistics |
| | `build_power`, `build_power_used_pct` | build power available and the share in use |
| | `metal_current` | metal in storage at the checkpoint (context only) |
| | `metal_banked_avg` | mean metal in storage over the window since the previous checkpoint |
| | `apm` | actions per minute in that window (NULL at 5:00) |
| | `units_produced` | cumulative |
| | `first_t2_s` | build start of the first unit in the T2 builder group (T2 lab or T2 constructor) |
| Combat | `damage_dealt`, `damage_received` | cumulative |
| | `metal_lost`, `units_lost` | own-built units lost |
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
