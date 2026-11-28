"""Which metrics track skill on a map position -- mirror pairs (spec 4a).

On a symmetric map every position exists once per team, so a match gives one
*mirror pair* per position: two players, same match, map, patch and pace.
For every (checkpoint, metric) a pair is concordant when the stronger player
(higher OpenSkill) has the better value in the metric's declared direction.
Verdicts come from an exact sign test with Benjamini-Hochberg correction per
(map, spot); winning is reported alongside, never used for the verdict.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, fields
from typing import NamedTuple

from barcoach.benchmark import DIRECTION, FINDINGS_EXCLUDED, Finding, is_degenerate, pct_distance
from barcoach.metrics import CHECKPOINTS_S, METRIC_NAMES
from barcoach.stats import bh_qvalues, sign_test_p, wilson
from barcoach.store import SchemaError, Store

MIN_PAIRS = 30               # fewer usable pairs than this -> "insufficient"
Q_MAX = 0.10                 # Benjamini-Hochberg false discovery rate
LEAD_PCT_MARGIN = 0.34       # a tracks_skill finding leads in analyze only from |pct - 0.5| >= this (pct <= 0.16 or >= 0.84, ~|z| >= 1)
UNCERTAINTY_QUANTILE = 0.90  # players above this skill_uncertainty quantile are weak anchors
EXPLORED_METRICS: tuple[str, ...] = tuple(n for n in METRIC_NAMES if n not in FINDINGS_EXCLUDED)

Key = tuple[str, int]
Wide = dict[Key, dict[int, dict[str, float | None]]]


class TeamInfo(NamedTuple):
    game_id: str
    team_id: int
    ally_team_id: int
    skill: float | None
    uncertainty: float | None
    won: bool | None


@dataclass(frozen=True)
class Signal:
    map_name: str
    spot: str
    checkpoint_s: int
    metric: str
    n_pairs: int                   # usable pairs after every drop (ties included in the drops)
    concordance: float | None      # share of pairs where the stronger player is better; None when n_pairs == 0
    ci_lo: float | None
    ci_hi: float | None
    p: float | None
    q: float | None                # None when the cell was not tested (n_pairs < min_pairs)
    win_n: int
    win_concordance: float | None  # share of pairs whose better-in-metric side won
    win_p: float | None
    direction: int
    verdict: str


@dataclass
class GroupResult:
    map_name: str
    spot: str
    mirror_pairs: int
    signals: list[Signal] = field(default_factory=list)


def mirror_pairs(teams: list[TeamInfo]) -> list[tuple[TeamInfo, TeamInfo]]:
    """One pair per match with exactly two teams on the position, on opposite ally teams."""
    by_game: dict[str, list[TeamInfo]] = {}
    for t in teams:
        by_game.setdefault(t.game_id, []).append(t)
    pairs: list[tuple[TeamInfo, TeamInfo]] = []
    for gid in sorted(by_game):
        g = sorted(by_game[gid], key=lambda t: t.team_id)
        if len(g) == 2 and g[0].ally_team_id != g[1].ally_team_id:
            pairs.append((g[0], g[1]))
    return pairs


def _anchored(t: TeamInfo, unc_cut: float | None) -> bool:
    return unc_cut is not None and t.skill is not None and t.uncertainty is not None and t.uncertainty <= unc_cut


def _count(pairs, wide: Wide, cp: int, prev_cp: int | None, metric: str, unc_cut: float | None) -> tuple[int, int, int, int]:
    """(concordant, n, better-side wins, win_n) over the usable pairs."""
    sign = DIRECTION[metric] or 1
    conc = n = win_hits = win_n = 0
    for a, b in pairs:
        if not (_anchored(a, unc_cut) and _anchored(b, unc_cut)) or a.skill == b.skill:
            continue
        ca, cb = wide.get((a.game_id, a.team_id), {}), wide.get((b.game_id, b.team_id), {})
        prev_a = ca.get(prev_cp) if prev_cp is not None else None
        prev_b = cb.get(prev_cp) if prev_cp is not None else None
        if is_degenerate(ca.get(cp), prev_a) or is_degenerate(cb.get(cp), prev_b):
            continue
        va, vb = ca[cp].get(metric), cb[cp].get(metric)
        if va is None or vb is None or va == vb:
            continue
        strong, weak, vs, vw = (a, b, va, vb) if a.skill > b.skill else (b, a, vb, va)
        n += 1
        stronger_better = (vs - vw) * sign > 0
        conc += stronger_better
        better = strong if stronger_better else weak
        if better.won is not None:
            win_n += 1
            win_hits += bool(better.won)
    return conc, n, win_hits, win_n


def _verdict(n: int, direction: int, concordance: float | None, q: float | None, min_pairs: int) -> str:
    if n < min_pairs:
        return "insufficient"
    if direction == 0:
        return "neutral"
    if q < Q_MAX and concordance > 0.5:
        return "tracks_skill"
    if q < Q_MAX and concordance < 0.5:
        return "contradicts"
    return "no_signal"


def group_signals(
    map_name: str, spot: str, teams: list[TeamInfo], wide: Wide, *, unc_cut: float | None, min_pairs: int = MIN_PAIRS
) -> list[Signal]:
    """One Signal per (checkpoint, explored metric) for one (map, spot)."""
    unknown = {n for cps in wide.values() for vals in cps.values() for n in vals} - set(METRIC_NAMES)
    if unknown:
        raise SchemaError(f"{map_name}/{spot}: unknown metric names in the store: {sorted(unknown)}")
    pairs = mirror_pairs(teams)
    counts = []
    for i, cp in enumerate(CHECKPOINTS_S):
        prev = CHECKPOINTS_S[i - 1] if i else None
        for metric in EXPLORED_METRICS:
            counts.append((cp, metric, *_count(pairs, wide, cp, prev, metric, unc_cut)))
    tested = [j for j, c in enumerate(counts) if c[3] >= min_pairs]
    qs = dict(zip(tested, bh_qvalues([sign_test_p(counts[j][2], counts[j][3]) for j in tested])))
    out: list[Signal] = []
    for j, (cp, metric, conc, n, win_hits, win_n) in enumerate(counts):
        concordance = conc / n if n else None
        lo, hi = wilson(conc, n) if n else (None, None)
        out.append(Signal(
            map_name=map_name, spot=spot, checkpoint_s=cp, metric=metric, n_pairs=n,
            concordance=concordance, ci_lo=lo, ci_hi=hi, p=sign_test_p(conc, n) if n else None, q=qs.get(j),
            win_n=win_n, win_concordance=win_hits / win_n if win_n else None,
            win_p=sign_test_p(win_hits, win_n) if win_n else None,
            direction=DIRECTION[metric], verdict=_verdict(n, DIRECTION[metric], concordance, qs.get(j), min_pairs),
        ))
    return out


def run_explore(
    store: Store, *, version: int, computed_at: str, map_name: str | None = None, spot: str | None = None,
    min_pairs: int = MIN_PAIRS,
) -> list[GroupResult]:
    """Compute and store the signals of every (map, spot) at `version`, or of
    the ones matching `map_name` / `spot` (spot already normalised)."""
    groups = [
        g for g in store.position_groups(version)
        if (map_name is None or g[0] == map_name) and (spot is None or g[1] == spot)
    ]
    unc_cut = store.uncertainty_cut(UNCERTAINTY_QUANTILE)
    results: list[GroupResult] = []
    for m, s in groups:
        teams = [
            TeamInfo(r["game_id"], r["team_id"], r["ally_team_id"], r["skill"], r["skill_uncertainty"],
                     None if r["won"] is None else bool(r["won"]))
            for r in store.position_teams(m, s, version=version)
        ]
        wide = store.spot_metrics_wide(m, s, exclude_user=None, version=version)
        results.append(GroupResult(m, s, len(mirror_pairs(teams)),
                                   group_signals(m, s, teams, wide, unc_cut=unc_cut, min_pairs=min_pairs)))
    # `groups` is empty only when nothing at all matches (no position groups at
    # this version, or a --map/--spot filter that hits nothing); the CLI is
    # expected to exit(6) before reaching run_explore in that case, but if it
    # doesn't, an empty unfiltered run leaves metric_signal as is rather than
    # wiping it.
    if groups:
        # A full explore (no map/spot filter) replaces the WHOLE metric_signal
        # table -- spec §4 -- so a group that no longer has matches at this
        # version doesn't keep stale rows forever. A --map/--spot run only
        # replaces the groups it recomputed.
        store.replace_metric_signals(None if map_name is None and spot is None else groups,
                                     [x for g in results for x in g.signals],
                                     version=version, computed_at=computed_at)
    return results


def _mmss(seconds: int) -> str:
    return f"{seconds // 60}:{seconds % 60:02d}"


def render_signals(results: list[GroupResult], *, min_pairs: int = MIN_PAIRS) -> str:
    """Per group: tracks_skill / contradicts cells (and neutral ones with q < Q_MAX), sorted by q."""
    lines: list[str] = []
    for g in results:
        lines.append("")   # every group is blank-line separated; the final lstrip("\n") keeps the top clean
        head = f"{g.map_name} / {g.spot} -- {g.mirror_pairs} mirror pairs"
        if g.mirror_pairs < min_pairs:
            lines.append(f"{head} (below {min_pairs}: no verdicts)")
            continue
        lines.append(head)
        shown = sorted(
            (s for s in g.signals
             if s.verdict in ("tracks_skill", "contradicts") or (s.verdict == "neutral" and s.q is not None and s.q < Q_MAX)),
            key=lambda s: (s.q, s.metric, s.checkpoint_s),
        )
        lines.append(f"  {'metric':26s} {'at':>5s} {'pairs':>5s}  {'skill%':>6s} {'95% CI':>9s}  {'q':>6s}  {'win%':>4s}  verdict")
        for s in shown:
            win = f"{s.win_concordance:.0%}" if s.win_concordance is not None else "-"
            lines.append(
                f"  {s.metric:26s} {_mmss(s.checkpoint_s):>5s} {s.n_pairs:5d}  {s.concordance:6.0%} "
                f"{s.ci_lo:4.0%}-{s.ci_hi:<4.0%}  {s.q:6.3f}  {win:>4s}  {s.verdict}"
            )
        # Only the cells NOT already printed above -- a neutral cell with q < Q_MAX
        # is shown in the table, so it must not also be counted as "not shown".
        shown_ids = {id(s) for s in shown}
        c = Counter(s.verdict for s in g.signals if id(s) not in shown_ids)
        lines.append(f"  not shown: {c['no_signal']} no signal, {c['insufficient']} insufficient, "
                     f"{c['neutral']} neutral with q >= {Q_MAX}")
    return "\n".join(lines).lstrip("\n")


def signal_from_row(r) -> Signal:
    """A Signal from a `metric_signal` row (sqlite3.Row or mapping)."""
    return Signal(**{f.name: r[f.name] for f in fields(Signal)})


def signals_current(store: Store, *, version: int) -> bool:
    """True when explore's stored verdicts can be used: written at `version`
    and under the current DIRECTION of every metric they name. A direction
    change flips what "better" means, so the old verdicts are stale even
    though the metrics themselves are not."""
    if store.metric_signal_versions() != {version}:
        return False
    # a metric DIRECTION no longer knows is schema drift, reported by the reader (trends: SchemaError), not staleness
    return all(DIRECTION.get(metric, direction) == direction for metric, direction in store.metric_signal_directions())


def rank_findings(findings: list[Finding], signals: dict[tuple[int, str], Signal], k: int = 8) -> list[Finding]:
    """Leading findings first -- tracks_skill with |pct - 0.5| >= LEAD_PCT_MARGIN;
    a smaller validated deviation means the user is in line with peers and ranks
    with the rest. The incoming order is kept inside each group.

    By design (spec 4a section 6): a leading finding can push a non-leading
    one out of the top `k` even if the latter is further from the middle --
    callers must pass in every candidate worth considering (not just the
    strongest `k`), or a leading finding outside that narrower set would
    never get the chance to be promoted."""
    def leads(f: Finding) -> int:
        s = signals.get((f.checkpoint_s, f.name))
        return 0 if s is not None and s.verdict == "tracks_skill" and pct_distance(f.pct) >= LEAD_PCT_MARGIN else 1
    return sorted(findings, key=leads)[:k]


def signal_tag(s: Signal | None) -> str:
    if s is None:
        return "[untested]"
    if s.verdict == "tracks_skill":
        return f"[skill {s.concordance:.0%}]"
    return "[" + s.verdict.replace("_", " ") + "]"
