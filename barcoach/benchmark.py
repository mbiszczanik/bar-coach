"""Compare one player's metrics against peers in the same match.

Cohort "role": the other players with the same role in this match (4-5 people
in an 8v8). Cohort "all": the other 15. Cohort "spot": every team that played
the same position (Gex start-spot label) on the same map in the user's history, the user's own
rows excluded -- tens to hundreds of teams. Every row carries n, the peers'
median and pct -- the share of usable peers the user beats in the metric's direction,
ties counting half (0..1, 0.5 = typical); rank is 1 + peers strictly better
per DIRECTION. No tables: this is recomputed on demand from the metric table.
"""

from __future__ import annotations

import bisect
import statistics
from dataclasses import dataclass, field

from barcoach.metrics import CHECKPOINTS_S, METRIC_NAMES
from barcoach.store import Store

MIN_METAL_PRODUCED = 500.0   # below this produced in the window ending at this checkpoint, a team is AFK/dead-ish and excluded
FINDINGS_MIN_N = 3
COHORTS = ("role", "all", "spot")
# survivorship bias: only teams that reached the milestone (or never died) have a value,
# so the cohort of teams with a value is not comparable to the ones without one.
# commander_*_s: None = never died = best; after a self-destruct "later is better" is
# wrong, so direction 0.
FINDINGS_EXCLUDED = frozenset({"first_t2_s", "commander_died_s", "commander_selfd_s"})

# +1 higher is better, -1 lower is better, 0 context only (no verdict).
DIRECTION: dict[str, int] = {
    "metal_produced": 1, "energy_produced": 1, "metal_spent": 1,
    "metal_excess_pct": -1, "energy_excess_pct": -1, "metal_income_rate": 1, "mex_count": 1,
    "army_value": 1, "eco_value": 1, "defense_value": 0, "total_value": 1,
    "build_power": 1, "build_power_used_pct": 1, "metal_current": 0, "metal_banked_avg": -1, "apm": 1,
    "units_produced": 1, "first_t2_s": -1,
    "damage_dealt": 1, "damage_received": -1, "metal_lost": -1, "units_lost": -1,
    "metal_killed": 1, "units_killed": 1, "trade_ratio": 1, "commander_died_s": 0,
    "commander_selfd_s": 0,
    "military_share": 0, "damage_per_metal": 1, "damage_per_military_metal": 1, "metal_lost_share": -1,
    "idle_army_share": -1,
    "metal_sent": 0, "metal_received": 0, "energy_sent": 0, "energy_received": 0, "units_received": 0,
}


def percentile(x: float, sorted_peers: list[float], direction: int) -> float:
    """Share of peers the user beats in the metric's direction; ties count half.

    Preconditions: `sorted_peers` is non-empty and sorted ascending.
    `direction` 0 (context-only metrics, shown in the table only) is treated
    as +1, like `_rank`.
    """
    lo, hi = bisect.bisect_left(sorted_peers, x), bisect.bisect_right(sorted_peers, x)
    beaten = lo if direction >= 0 else len(sorted_peers) - hi
    return (beaten + 0.5 * (hi - lo)) / len(sorted_peers)


def pct_distance(pct: float) -> float:
    """Distance from the middle (0.5), rounded to 9 places so equal distances
    on either side compare equal in floats."""
    return round(abs(pct - 0.5), 9)


def pct100(p: float) -> int:
    """`p` (0..1) as a whole percentage, rounded half-up (not banker's
    rounding); clamped to 1..99 when 0 < p < 1 so a near-extreme value never
    displays as the literal 0 or 100 that means truly last/first."""
    n = int(round(p * 100, 9) + 0.5)
    return max(1, min(99, n)) if 0 < p < 1 else n


def _peer_summary(x: float | None, peers: list[float | None], direction: int) -> tuple[int, float | None, float | None]:
    """(n, median, pct) of x against the non-None peers; pct None when x is None or there are no peers."""
    vals = sorted(v for v in peers if v is not None)
    median = statistics.median(vals) if vals else None
    pct = None if x is None or not vals else percentile(x, vals, direction)
    return len(vals), median, pct


@dataclass(frozen=True)
class BenchRow:
    checkpoint_s: int
    name: str
    my_value: float | None
    n: int
    median: float | None      # median of the usable peers' values; None when n == 0
    pct: float | None         # share of usable peers the user beats per DIRECTION (ties half), 0..1; None when undefined
    direction: int
    rank: int | None          # 1 = highest (lowest when direction == -1) among the user + usable peers; None if the user's value is None
    degenerate: bool = False  # the user has a row here and it's below the per-window MIN_METAL_PRODUCED floor


@dataclass
class MatchBenchmark:
    game_id: str
    my_team: int
    my_role: str | None
    cohort: str
    won: bool | None
    peers: list[str]                  # "team" for in-match cohorts, "gameid8:team" for spot
    spot: str | None = None           # the user's normalised position label, if known
    rows: list[BenchRow] = field(default_factory=list)

    @property
    def peer_count(self) -> int:
        return len(self.peers)

    def row(self, checkpoint_s: int, name: str) -> BenchRow:
        for r in self.rows:
            if r.checkpoint_s == checkpoint_s and r.name == name:
                return r
        raise KeyError((checkpoint_s, name))


@dataclass(frozen=True)
class Finding:
    name: str
    checkpoint_s: int
    my_value: float
    median: float
    n: int
    pct: float
    direction: int
    rank: int
    consistent: bool


def is_degenerate(cur: dict[str, float | None] | None, prev: dict[str, float | None] | None) -> bool:
    """True when the metal produced in the window ending at `cur` is below the
    floor -- i.e. the team is AFK or already dead, not merely slow.

    `metal_produced` is cumulative, so a team that died long ago keeps
    reporting its frozen lifetime total at every later checkpoint. Comparing
    the window (this checkpoint's total minus the previous checkpoint's) to
    the floor, instead of the cumulative total itself, catches that: a dead
    team's window is ~0 even though its cumulative total is well above
    MIN_METAL_PRODUCED. `prev` is None at the first checkpoint (or when the
    team has no row there), in which case the whole cumulative total is the
    window.
    """
    if cur is None:
        return True
    mp = cur.get("metal_produced")
    if mp is None:
        return True
    prev_mp = prev.get("metal_produced") if prev is not None else None
    window = mp - (prev_mp if prev_mp is not None else 0)
    return window < MIN_METAL_PRODUCED


def _peer_sort_key(key: str) -> tuple[str, int]:
    game, _, team = key.rpartition(":")
    return (game, int(team))


def _rank(my_value: float | None, peer_vals: list[float | None], direction: int) -> int | None:
    """1 + the number of usable peers strictly better than `my_value` per
    `direction` (0 treated as "larger is better", matching DIRECTION's use
    for context-only metrics in the table). None peers don't count either
    way. None when `my_value` itself is None."""
    if my_value is None:
        return None
    better = 0
    for v in peer_vals:
        if v is None:
            continue
        if direction == -1:
            better += v < my_value
        else:
            better += v > my_value
    return 1 + better


def benchmark_match(
    store: Store, game_id: str, user_id: int, cohort: str = "role", version: int | None = None
) -> MatchBenchmark:
    """Benchmark `user_id`'s team in `game_id` against a cohort.

    cohort="role": the other teams sharing the user's role (ECO/FLEX/FRONT) at the
    role checkpoint. cohort="all": every other team in the match. cohort=
    "spot": every team (mine excluded) that played the user's normalised position
    label on this match's map, across every match in the database. A team
    (mine or a peer's) is excluded from a checkpoint's cohort computation
    when it's degenerate there -- see `is_degenerate`: below-floor metal
    production in the window ending at that checkpoint, which catches a team
    that died earlier in the match even though its cumulative total looks
    fine. When the user is degenerate at a checkpoint, the user's rows there still report
    n and the median over the user's usable peers but pct and rank are None.

    Raises LookupError if `game_id` has no computed metrics, if `user_id`
    didn't play in `game_id`, if cohort="role" and the user's role is unknown
    (unobservable role -- use cohort="all" instead), if cohort="spot" and the user's
    position label is unknown (run import-raw, or use cohort="role"), or if
    cohort="spot" and no other team has ever played that position on this
    map, or if `version` is given and the match was computed at another version.
    Raises ValueError for an unrecognised `cohort`.
    """
    if cohort not in COHORTS:
        raise ValueError(f"cohort must be one of {COHORTS}, got {cohort!r}")
    wide = store.match_metrics_wide(game_id)
    if not wide:
        raise LookupError(f"{game_id}: no metrics -- run compute first")
    if version is not None and store.metrics_version(game_id) != version:
        raise LookupError(
            f"{game_id}: computed at metrics v{store.metrics_version(game_id)}, current is v{version} -- run compute"
        )
    my_team = store.my_team(game_id, user_id)
    if my_team is None:
        raise LookupError(f"user {user_id} not in match {game_id}")
    roles = {r["team_id"]: r["role"] for r in store.roles(game_id)}
    my_role = roles.get(my_team)
    me_row = next((p for p in store.players(game_id) if p["team_id"] == my_team), None)
    won = None if me_row is None or me_row["won"] is None else bool(me_row["won"])
    my_spot = me_row["spot"] if me_row is not None else None

    peer_wide: dict[str, dict[int, dict[str, float | None]]]
    if cohort == "role":
        if my_role is None:
            raise LookupError(
                f"user {user_id} has no role in {game_id} (8:00 share unobservable) "
                "-- benchmark against all players instead: --cohort all"
            )
        peer_wide = {str(t): cps for t, cps in wide.items() if t != my_team and roles.get(t) == my_role}
    elif cohort == "all":
        peer_wide = {str(t): cps for t, cps in wide.items() if t != my_team}
    else:
        if my_spot is None:
            raise LookupError(
                f"user {user_id} has no position label in {game_id} -- run import-raw, or use --cohort role or all"
            )
        m = store.match(game_id)
        found = store.spot_metrics_wide(m["map"], my_spot, exclude_user=user_id, version=version)
        if not found:
            raise LookupError(
                f"no other {my_spot!r} players on {m['map']!r} in the database -- run import-raw and compute"
            )
        peer_wide = {f"{g[:8]}:{t}": cps for (g, t), cps in found.items()}
        if len(peer_wide) != len(found):
            raise RuntimeError(
                f"{m['map']!r}/{my_spot!r}: 8-char game-id prefix collision in spot cohort"
            )

    bench = MatchBenchmark(
        game_id=game_id, my_team=my_team, my_role=my_role, cohort=cohort, won=won,
        peers=sorted(peer_wide, key=_peer_sort_key), spot=my_spot,
    )
    mine_by_cp = wide.get(my_team, {})
    for i, cp in enumerate(CHECKPOINTS_S):
        prev_cp = CHECKPOINTS_S[i - 1] if i else None
        mine = mine_by_cp.get(cp)
        prev_mine = mine_by_cp.get(prev_cp) if prev_cp is not None else None
        # An all-None row (compute's marker for "checkpoint never reached", e.g. the
        # match ended before it) is unobservable, not degenerate -- only a row that
        # actually has a metal_produced figure can fail the AFK/dead floor.
        me_degenerate = (
            mine is not None and mine.get("metal_produced") is not None and is_degenerate(mine, prev_mine)
        )
        usable = [
            k for k, cps in peer_wide.items()
            if not is_degenerate(cps.get(cp), cps.get(prev_cp) if prev_cp is not None else None)
        ]
        for name in METRIC_NAMES:
            my_value = None if mine is None else mine.get(name)
            peer_vals = [peer_wide[k][cp].get(name) for k in usable]
            direction = DIRECTION[name]
            if me_degenerate:
                n, median, pct = _peer_summary(None, peer_vals, direction)
                rank = None
            else:
                n, median, pct = _peer_summary(my_value, peer_vals, direction)
                rank = _rank(my_value, peer_vals, direction)
            bench.rows.append(BenchRow(cp, name, my_value, n, median, pct, direction, rank, degenerate=me_degenerate))
    return bench


def top_findings(bench: MatchBenchmark, k: int = 8) -> list[Finding]:
    """Strongest deviations, one per metric; n >= FINDINGS_MIN_N.

    Per metric the row furthest from the middle (|pct - 0.5|) wins; ties go to
    the larger cohort, then the earlier checkpoint. A metric whose best row is
    exactly at the middle (pct 0.5) is not a finding. Output: |pct - 0.5|
    descending, then n descending, then name."""
    candidates: dict[str, list[BenchRow]] = {}
    for r in bench.rows:
        if r.name in FINDINGS_EXCLUDED or r.pct is None or r.n < FINDINGS_MIN_N or r.direction == 0:
            continue
        candidates.setdefault(r.name, []).append(r)
    out: list[Finding] = []
    for name, rows in candidates.items():
        best = min(rows, key=lambda r: (-pct_distance(r.pct), -r.n, r.checkpoint_s))
        if best.pct == 0.5:
            continue
        better = best.pct > 0.5
        consistent = sum(1 for r in rows if r.pct != 0.5 and (r.pct > 0.5) == better) >= 2
        out.append(Finding(
            name=name, checkpoint_s=best.checkpoint_s, my_value=best.my_value, median=best.median, n=best.n,
            pct=best.pct, direction=best.direction, rank=best.rank, consistent=consistent,
        ))
    out.sort(key=lambda f: (-pct_distance(f.pct), -f.n, f.name))
    return out[:k]
