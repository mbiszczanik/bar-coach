from __future__ import annotations

import pytest

from barcoach.benchmark import benchmark_match
from barcoach.constraints import (
    CANDIDATES,
    CONSTRAINT_CHECKPOINTS_S,
    CONSTRAINT_MIN_N,
    find_constraints,
)
from barcoach.metrics import METRIC_NAMES
from barcoach.store import Store
from tests.test_benchmark import _seed

HI, LO = 100.0, -100.0   # raw values far above / below every peer (peers sit at 0..11)
NEUTRAL = {
    "build_power_used_pct": 5.5, "metal_banked_avg": 5.5, "metal_excess_pct": 5.5,
    "metal_income_rate": 5.5, "energy_excess_pct": 5.5, "idle_army_share": 5.5,
}


def _wide(values: dict[str, float | None], cps=CONSTRAINT_CHECKPOINTS_S) -> dict:
    base = {nm: None for nm in METRIC_NAMES}
    return {1: {cp: dict(base, metal_produced=1000.0 * (i + 1), **values) for i, cp in enumerate(cps)}}


def _bench(tmp_path, mine: dict[str, float | None], peers: int = 12):
    """The user's spot-cohort benchmark against `peers` one-team matches whose every metric is i (0..peers-1)."""
    store = Store(tmp_path / "t.db")
    _seed(store, _wide(dict(NEUTRAL, **mine)), {1: "FRONT"}, {1: .5}, [(1, 101, "me")], game_id="me", spots={1: "Geo"})
    for i in range(peers):
        vals = {nm: float(i) for nm in NEUTRAL}
        _seed(store, _wide(vals), {1: "FRONT"}, {1: .5}, [(1, 200 + i, f"p{i}")], game_id=f"g{i}", spots={1: "Geo"})
    b = benchmark_match(store, "me", 101, cohort="spot")
    store.close()
    return b


def _binding(report):
    return {c.checkpoint_s: c.binding for c in report.checkpoints}


def test_build_power_fires_when_busy_with_metal_piling_up(tmp_path):
    r = find_constraints(_bench(tmp_path, {"build_power_used_pct": HI, "metal_banked_avg": HI}))
    assert _binding(r) == {300: "build_power", 480: "build_power", 720: "build_power"}
    assert r.notes == []


def test_build_power_ignores_wasted_metal(tmp_path):
    # In team games excess is only the overflow no ally could take, so it says nothing about build power.
    r = find_constraints(_bench(tmp_path, {"build_power_used_pct": HI, "metal_excess_pct": HI}))
    assert set(_binding(r).values()) == {None} and r.notes == []
    c = r.checkpoints[0].candidates[CANDIDATES.index("build_power")]
    assert c.fires is False and "metal_excess_pct" not in {i.metric for i in c.inputs}


def test_metal_income_fires_when_build_power_waits_for_metal(tmp_path):
    r = find_constraints(_bench(tmp_path, {"build_power_used_pct": LO, "metal_banked_avg": LO, "metal_income_rate": LO}))
    assert _binding(r) == {300: None, 480: "metal_income", 720: "metal_income"}
    early, c = (cp.candidates[CANDIDATES.index("metal_income")] for cp in r.checkpoints[:2])
    assert early.fires is False and early.strength is None and early.reason is None
    assert c.fires and c.strength > 0 and {i.metric for i in c.inputs} == {
        "build_power_used_pct", "metal_banked_avg", "metal_income_rate"}


def test_metal_income_is_not_read_at_five_minutes_so_its_missing_input_blocks_nothing_there(tmp_path):
    r = find_constraints(_bench(tmp_path, {"energy_excess_pct": HI, "metal_income_rate": None}))
    assert _binding(r) == {300: "energy_waste", 480: None, 720: None}
    assert len(r.notes) == 2 and "8:00" in r.notes[0] and "metal_income_rate has no value" in r.notes[0]


def test_energy_waste_fires_when_energy_overflows(tmp_path):
    r = find_constraints(_bench(tmp_path, {"energy_excess_pct": HI}))
    assert set(_binding(r).values()) == {"energy_waste"}


def test_idle_army_fires_when_army_stands_still(tmp_path):
    r = find_constraints(_bench(tmp_path, {"idle_army_share": HI}))
    assert set(_binding(r).values()) == {"idle_army"}


def test_no_candidate_binds_for_a_typical_match(tmp_path):
    r = find_constraints(_bench(tmp_path, {}))
    assert all(v is None for v in _binding(r).values()) and r.notes == []
    assert all(c.fires is False for cp in r.checkpoints for c in cp.candidates)


def test_a_missing_input_leaves_a_checkpoint_without_binding_and_says_why(tmp_path):
    r = find_constraints(_bench(tmp_path, {"energy_excess_pct": HI, "idle_army_share": None}))
    assert set(_binding(r).values()) == {None}
    assert len(r.notes) == 3 and "idle_army_share has no value" in r.notes[0] and "5:00" in r.notes[0]


def test_a_small_spot_cohort_leaves_no_binding(tmp_path):
    r = find_constraints(_bench(tmp_path, {"energy_excess_pct": HI}, peers=CONSTRAINT_MIN_N - 1))
    assert set(_binding(r).values()) == {None}
    assert "too small" in r.notes[0]


def test_no_spot_cohort(tmp_path):
    r = find_constraints(None)
    assert r.checkpoints == [] and "no spot cohort" in r.notes[0]


def test_the_strongest_fired_candidate_binds_and_ties_go_to_the_candidate_order(tmp_path):
    both = {"energy_excess_pct": HI, "idle_army_share": HI}
    assert set(_binding(find_constraints(_bench(tmp_path, both))).values()) == {"energy_waste"}   # equal strength
    wasteful = {"energy_excess_pct": 8.5, "idle_army_share": HI}   # energy fires barely, idle army fully
    r = find_constraints(_bench(tmp_path, wasteful))
    assert set(_binding(r).values()) == {"idle_army"}
    assert r.checkpoints[0].candidates[CANDIDATES.index("energy_waste")].fires is True


def test_deterministic(tmp_path):
    b = _bench(tmp_path, {"build_power_used_pct": HI, "metal_banked_avg": HI, "idle_army_share": HI})
    assert find_constraints(b) == find_constraints(b)
