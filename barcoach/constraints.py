"""Name the one limit that held a match back (theory of constraints).

Four candidates are read from the spot cohort's percentiles at the 5:00, 8:00
and 12:00 checkpoints (`metal_income` only at 8:00 and 12:00); each candidate either fires or not, and at most one
fired candidate is `binding` per checkpoint. Everything is deterministic: the
same benchmark gives the same result. The rules are documented in
docs/metrics.md ("Constraints"); change them there too.

A percentile here is a BenchRow's `pct`: the share of usable peers the player
beats in the metric's direction (higher is always better, so a LOW pct on
`metal_banked_avg`, `energy_excess_pct` or `idle_army_share` means a HIGH amount
of it). The thresholds are not tuned against win rates.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from barcoach.benchmark import MatchBenchmark

CONSTRAINT_CHECKPOINTS_S = (300, 480, 720)
CANDIDATES = ("build_power", "metal_income", "energy_waste", "idle_army")   # also the tie-break order
CONSTRAINT_MIN_N = 10   # fewer usable spot peers than this at a checkpoint -> the input is unusable

# "Busy" / "waiting" build power: pct of build_power_used_pct (higher pct = more of it in use).
BUILD_POWER_BUSY_MIN_PCT = 0.60
BUILD_POWER_IDLE_MAX_PCT = 0.40
# "Metal piles up": pct of metal_banked_avg (direction -1, so low pct = a lot). Not metal_excess_pct:
# the engine shares overflow with allies first, so excess is only what no ally could take.
METAL_PILES_MAX_PCT = 0.40
# "Low bank": pct of metal_banked_avg (direction -1, so high pct = a small bank).
METAL_BANK_LOW_MIN_PCT = 0.60
# "Low income": pct of metal_income_rate (higher pct = more income).
METAL_INCOME_LOW_MAX_PCT = 0.40
# metal_income is not read at 5:00: there it fired about as often for the strongest tenth of
# players as for the weakest quarter (6.1% against 7.1% of 4642 player rows), so it carried no signal.
METAL_INCOME_CHECKPOINTS_S = (480, 720)
# "Energy overflows": pct of energy_excess_pct (direction -1, so low pct = a lot wasted).
ENERGY_WASTE_MAX_PCT = 0.25
# "Army stands still": pct of idle_army_share (direction -1, so low pct = a lot idle).
IDLE_ARMY_MAX_PCT = 0.25


@dataclass(frozen=True)
class Input:
    metric: str
    value: float | None
    n: int
    median: float | None
    pct: float | None        # None when the input is unusable (see `reason` of the candidate)
    usable: bool


@dataclass(frozen=True)
class Candidate:
    name: str
    fires: bool | None       # None = could not be decided (an input is missing)
    strength: float | None   # percentile points inside the thresholds (0..1) when it fires, else None
    inputs: tuple[Input, ...]
    reason: str | None       # why `fires` is None


@dataclass(frozen=True)
class CheckpointConstraint:
    checkpoint_s: int
    binding: str | None
    candidates: tuple[Candidate, ...]


@dataclass
class ConstraintReport:
    checkpoints: list[CheckpointConstraint] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _mmss(s: int) -> str:
    return f"{s // 60}:{s % 60:02d}"


def _input(bench: MatchBenchmark, cp: int, metric: str) -> tuple[Input, str | None]:
    r = bench.row(cp, metric)
    if r.my_value is None or r.pct is None:
        return Input(metric, r.my_value, r.n, r.median, None, False), f"{metric} has no value"
    if r.n < CONSTRAINT_MIN_N:
        return Input(metric, r.my_value, r.n, r.median, None, False), (
            f"spot cohort too small for {metric} (n={r.n}, need {CONSTRAINT_MIN_N})"
        )
    return Input(metric, r.my_value, r.n, r.median, r.pct, True), None


def _high(pct: float, threshold: float) -> float:
    return pct - threshold


def _low(pct: float, threshold: float) -> float:
    return threshold - pct


def _candidate(bench: MatchBenchmark, cp: int, name: str) -> Candidate:
    """Margins are how far inside a threshold the percentile sits; a candidate
    fires when every required margin is >= 0, and
    its strength is the smallest of them."""
    if name == "build_power":
        metrics = ("build_power_used_pct", "metal_banked_avg")
    elif name == "metal_income":
        metrics = ("build_power_used_pct", "metal_banked_avg", "metal_income_rate")
    elif name == "energy_waste":
        metrics = ("energy_excess_pct",)
    else:
        metrics = ("idle_army_share",)
    got = {m: _input(bench, cp, m) for m in metrics}
    inputs = tuple(got[m][0] for m in metrics)
    pct = {m: got[m][0].pct for m in metrics}

    def missing(*required: str) -> str | None:
        for m in required:
            if got[m][1]:
                return got[m][1]
        return None

    if name == "build_power":
        reason = missing("build_power_used_pct", "metal_banked_avg")
        if reason:
            return Candidate(name, None, None, inputs, reason)
        margins = [
            _high(pct["build_power_used_pct"], BUILD_POWER_BUSY_MIN_PCT),
            _low(pct["metal_banked_avg"], METAL_PILES_MAX_PCT),
        ]
    elif name == "metal_income":
        if cp not in METAL_INCOME_CHECKPOINTS_S:
            return Candidate(name, False, None, inputs, None)
        reason = missing("build_power_used_pct", "metal_banked_avg", "metal_income_rate")
        if reason:
            return Candidate(name, None, None, inputs, reason)
        margins = [
            _low(pct["build_power_used_pct"], BUILD_POWER_IDLE_MAX_PCT),
            _high(pct["metal_banked_avg"], METAL_BANK_LOW_MIN_PCT),
            _low(pct["metal_income_rate"], METAL_INCOME_LOW_MAX_PCT),
        ]
    elif name == "energy_waste":
        reason = missing("energy_excess_pct")
        if reason:
            return Candidate(name, None, None, inputs, reason)
        margins = [_low(pct["energy_excess_pct"], ENERGY_WASTE_MAX_PCT)]
    else:
        reason = missing("idle_army_share")
        if reason:
            return Candidate(name, None, None, inputs, reason)
        margins = [_low(pct["idle_army_share"], IDLE_ARMY_MAX_PCT)]
    strength = round(min(margins), 9)
    return Candidate(name, strength >= 0, strength if strength >= 0 else None, inputs, None)


def find_constraints(spot: MatchBenchmark | None) -> ConstraintReport:
    """Constraints of one match from its spot-cohort benchmark (None: no spot cohort).

    A checkpoint where any candidate cannot be decided has no binding candidate
    and a note with the reason. Otherwise the binding one is the fired candidate
    with the greatest strength, ties going to the order of CANDIDATES."""
    report = ConstraintReport()
    if spot is None:
        report.notes.append("constraints skipped: no spot cohort (same-position peers) for this match")
        return report
    for cp in CONSTRAINT_CHECKPOINTS_S:
        cands = tuple(_candidate(spot, cp, n) for n in CANDIDATES)
        undecided = [c for c in cands if c.fires is None]
        binding = None
        # A checkpoint with no data at all for any input (nothing computed, e.g. a match
        # that never reached it) keeps its reasons in the candidates and adds no note.
        has_data = any(i.value is not None or i.n for c in cands for i in c.inputs)
        if undecided:
            if has_data:
                report.notes.append(
                    f"no binding constraint at {_mmss(cp)}: {undecided[0].name} undecided -- {undecided[0].reason}")
        else:
            fired = [c for c in cands if c.fires]
            if fired:
                binding = max(fired, key=lambda c: (c.strength, -CANDIDATES.index(c.name))).name
        report.checkpoints.append(CheckpointConstraint(cp, binding, cands))
    return report
