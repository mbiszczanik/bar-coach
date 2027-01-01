# tests/test_metrics.py
from __future__ import annotations

import pytest

from barcoach.events import MatchEvents, Sample
from barcoach.metrics import (
    CHECKPOINTS_S,
    FPS,
    METRIC_NAMES,
    STALE_SAMPLE_S,
    STAT_METRICS,
    MetricRow,
    compute_match_metrics,
    team_checkpoint,
)
from tests.conftest import FULL_MATCH, SHORT_MATCH


def _rows_by(rows: list[MetricRow]) -> dict[tuple[int, int, str], float | None]:
    return {(r.team_id, r.checkpoint_s, r.name): r.value for r in rows}


def test_every_team_checkpoint_metric_has_exactly_one_row(fixture_raw):
    ev = MatchEvents.from_raw(fixture_raw, FULL_MATCH)
    rows = compute_match_metrics(ev)
    assert len(rows) == len(ev.teams) * len(CHECKPOINTS_S) * len(METRIC_NAMES)
    assert len({(r.team_id, r.checkpoint_s, r.name) for r in rows}) == len(rows)


def test_engine_counters_match_raw_sample(fixture_raw):
    """Independent check: values at 8:00 equal the raw teamStats/extraStats row at frame 14400."""
    ev = MatchEvents.from_raw(fixture_raw, FULL_MATCH)
    raw_events = fixture_raw.read(FULL_MATCH, "events")
    team = [t for t in ev.teams if ev.sample_at(t, 14400)][3]
    ts = next(e for e in raw_events["teamStats"] if e["teamID"] == team and e["frame"] == 14400)
    ex = next(e for e in raw_events["extraStats"] if e["teamID"] == team and e["frame"] == 14400)
    m = team_checkpoint(ev, team, 480, 300)
    assert m["metal_produced"] == ts["metalProduced"]
    assert m["energy_produced"] == ts["energyProduced"]
    assert m["damage_dealt"] == ts["damageDealt"]
    assert m["damage_received"] == ts["damageReceived"]
    assert m["units_produced"] == ts["unitsProduced"]
    assert m["army_value"] == ex["armyValue"]
    assert m["eco_value"] == ex["ecoValue"]
    assert m["defense_value"] == ex["defenseValue"]
    assert m["total_value"] == ex["totalValue"]
    assert m["build_power"] == ex["buildPowerAvailable"]
    assert m["metal_current"] == ex["metalCurrent"]


def test_military_share_matches_independent_computation(fixture_raw):
    ev = MatchEvents.from_raw(fixture_raw, FULL_MATCH)
    raw_events = fixture_raw.read(FULL_MATCH, "events")
    defs = {d["definitionID"]: d for d in raw_events["unitDefinitions"]}
    team = [t for t in ev.teams if ev.sample_at(t, 14400)][5]
    tot = mil = 0.0
    for e in raw_events["unitsCreated"]:
        if e["teamID"] != team or e["frame"] > 14400:
            continue
        d = defs[e["definitionID"]]
        if d["isCommander"]:
            continue
        tot += d["metalCost"]
        if d["weaponCount"] > 0:
            mil += d["metalCost"]
    m = team_checkpoint(ev, team, 480, 300)
    assert m["military_share"] == pytest.approx(mil / tot)


def test_checkpoints_beyond_short_match_are_all_null(fixture_raw):
    ev = MatchEvents.from_raw(fixture_raw, SHORT_MATCH)   # 10800 frames: only 5:00 (9000) is observable
    by = _rows_by(compute_match_metrics(ev))
    for team in ev.teams:
        for name in METRIC_NAMES:
            for cp in (480, 720, 960):
                assert by[(team, cp, name)] is None, (team, cp, name)
        assert by[(team, 300, "metal_produced")] is not None


def test_dead_team_is_null_from_its_death_on_invented_data(fixture_raw):
    ev = MatchEvents.from_raw(fixture_raw, FULL_MATCH)
    dead = [t for t, f in ev.died_frame.items() if f < 9000]
    assert dead, "fixture must contain a team that died before 5:00"
    by = _rows_by(compute_match_metrics(ev))
    for team in dead:
        for cp in CHECKPOINTS_S:
            assert all(by[(team, cp, name)] is None for name in METRIC_NAMES)
    alive = [t for t in ev.teams if t not in dead]
    assert all(by[(t, 960, "metal_produced")] is not None for t in alive)


def _alive_at(ev, frame):
    return [t for t in ev.teams if ev.sample_at(t, frame) is not None]


def test_apm_is_null_at_first_checkpoint_income_rate_is_not(fixture_raw):
    ev = MatchEvents.from_raw(fixture_raw, FULL_MATCH)
    by = _rows_by(compute_match_metrics(ev))
    for team in _alive_at(ev, 14400):
        assert by[(team, 300, "apm")] is None
        assert by[(team, 300, "metal_income_rate")] is not None     # 60-s window exists at 5:00
        assert by[(team, 480, "apm")] is not None


def test_income_rate_is_delta_over_last_60_s(fixture_raw):
    ev = MatchEvents.from_raw(fixture_raw, FULL_MATCH)
    team = [t for t in ev.teams if ev.sample_at(t, 14400)][0]
    a = ev.sample_at(team, 480 * FPS - 60 * FPS).ts["metalProduced"]
    b = ev.sample_at(team, 480 * FPS).ts["metalProduced"]
    m = team_checkpoint(ev, team, 480, 300)
    assert m["metal_income_rate"] == pytest.approx((b - a) / 60)


def test_cumulative_metrics_never_decrease(fixture_raw):
    ev = MatchEvents.from_raw(fixture_raw, FULL_MATCH)
    by = _rows_by(compute_match_metrics(ev))
    for team in ev.teams:
        for name in ("metal_produced", "energy_produced", "damage_dealt", "metal_lost", "metal_killed"):
            vals = [by[(team, cp, name)] for cp in CHECKPOINTS_S]
            vals = [v for v in vals if v is not None]
            assert vals == sorted(vals), (team, name, vals)


def test_excess_never_exceeds_production(fixture_raw):
    ev = MatchEvents.from_raw(fixture_raw, FULL_MATCH)
    by = _rows_by(compute_match_metrics(ev))
    for team in ev.teams:
        for cp in CHECKPOINTS_S:
            for name in ("metal_excess_pct", "energy_excess_pct"):
                v = by[(team, cp, name)]
                assert v is None or 0.0 <= v <= 1.0


def _tiny(defs, created, killed, ts, ex, died=(), duration=100_000, players=()):
    match = {"id": "g", "durationFrameCount": duration, "players": list(players)}
    events = {
        "gameID": "g", "unitDefinitions": defs, "unitsCreated": created, "unitsKilled": killed,
        "teamStats": ts, "extraStats": ex, "teamDiedEvents": list(died),
    }
    return MatchEvents.from_payloads(match, events)


def _ts(team, frame, **kw):
    base = dict(teamID=team, frame=frame, metalProduced=0, metalExcess=0,
                energyProduced=0, energyExcess=0, damageDealt=0, damageReceived=0, unitsProduced=0,
                metalSent=0, metalReceived=0, energySent=0, energyReceived=0, unitsReceived=0)
    base.update(kw)
    return base


def _ex(team, frame, **kw):
    base = dict(teamID=team, frame=frame, totalValue=0, armyValue=0, ecoValue=0, defenseValue=0,
                buildPowerAvailable=0, buildPowerUsed=0, metalCurrent=0, actions=0)
    base.update(kw)
    return base


def _killed(team, unit, definition, frame, **kw):
    base = dict(teamID=team, unitID=unit, definitionID=definition, frame=frame,
                attackerTeam=None, weaponDefinitionID=5, attackerID=1)
    base.update(kw)
    return base


def test_ratios_are_null_when_denominator_is_zero():
    ev = _tiny(defs=[], created=[], killed=[], ts=[_ts(1, 0), _ts(1, 9000)], ex=[_ex(1, 0), _ex(1, 9000)])
    m = team_checkpoint(ev, 1, 300, None)
    for name in ("metal_excess_pct", "energy_excess_pct", "build_power_used_pct", "trade_ratio",
                 "military_share", "damage_per_metal", "damage_per_military_metal", "metal_lost_share"):
        assert m[name] is None, name
    assert m["metal_produced"] == 0          # a real zero stays a zero


def test_metrics_after_team_death_are_null():
    ev = _tiny(defs=[], created=[], killed=[], ts=[_ts(1, 0), _ts(1, 9000), _ts(1, 14400)],
               ex=[], died=[{"teamID": 1, "frame": 12000}])
    assert team_checkpoint(ev, 1, 300, None)["metal_produced"] == 0
    assert all(v is None for v in team_checkpoint(ev, 1, 480, 300).values())


def test_extra_stats_metrics_null_when_sample_lacks_them():
    ev = _tiny(defs=[], created=[], killed=[], ts=[_ts(1, 0), _ts(1, 9000)], ex=[_ex(1, 0)])
    m = team_checkpoint(ev, 1, 300, None)
    assert m["army_value"] is None and m["build_power"] is None and m["metal_current"] is None
    assert m["metal_produced"] == 0


def test_composition_counts_started_units_and_kills_by_team():
    defs = [
        {"definitionID": 1, "definitionName": "armpw", "metalCost": 100, "weaponCount": 1, "isCommander": False, "isMetalExtractor": False, "unitGroup": "weapon"},
        {"definitionID": 2, "definitionName": "armmex", "metalCost": 50, "weaponCount": 0, "isCommander": False, "isMetalExtractor": True, "unitGroup": "metal"},
        {"definitionID": 3, "definitionName": "armalab", "metalCost": 2600, "weaponCount": 0, "isCommander": False, "isMetalExtractor": False, "unitGroup": "buildert2"},
        {"definitionID": 9, "definitionName": "armcom", "metalCost": 2500, "weaponCount": 1, "isCommander": True, "isMetalExtractor": False, "unitGroup": ""},
    ]
    created = [
        {"teamID": 1, "unitID": 10, "definitionID": 9, "frame": 0, "completed": 0},      # commander: excluded
        {"teamID": 1, "unitID": 11, "definitionID": 1, "frame": 100, "completed": 200},   # tank, done
        {"teamID": 1, "unitID": 12, "definitionID": 1, "frame": 100, "completed": 0},     # tank, never finished; now counts (build start)
        {"teamID": 1, "unitID": 13, "definitionID": 2, "frame": 100, "completed": 150},   # mex, done
        {"teamID": 1, "unitID": 14, "definitionID": 2, "frame": 100, "completed": 160},   # mex, done, later killed
        {"teamID": 1, "unitID": 15, "definitionID": 3, "frame": 5000, "completed": 20000}, # T2 lab started at 5000, done after 8:00
        {"teamID": 1, "unitID": 16, "definitionID": 1, "frame": 9000, "completed": 0},    # tank started exactly at the checkpoint frame (boundary)
        {"teamID": 2, "unitID": 20, "definitionID": 1, "frame": 100, "completed": 200},   # enemy tank
    ]
    killed = [
        _killed(1, 14, 2, 300, attackerTeam=2),                       # the user's mex killed by enemy
        _killed(2, 20, 1, 400, attackerTeam=1),                       # the user killed enemy tank
        _killed(2, 21, 1, 400, attackerTeam=None, attackerID=None),   # unattributed
        _killed(1, 11, 1, 9000, attackerTeam=1),                      # self-kill at the checkpoint frame (boundary): a loss, not a kill
        _killed(3, 30, 1, 500, attackerTeam=1),                       # ally's unit, not a kill
        _killed(1, 99, 1, 600, attackerTeam=2),                       # inherited unit, never built by team 1, ignored
        _killed(1, 10, 9, 8000, attackerTeam=2),                      # commander death, not a loss (not self-destruct: real weaponDefinitionID/attackerID)
    ]
    players = [
        {"teamID": 1, "allyTeamID": 0},
        {"teamID": 3, "allyTeamID": 0},   # team 3 is an ally of team 1
        {"teamID": 2, "allyTeamID": 1},
    ]
    ev = _tiny(defs, created, killed,
               ts=[_ts(1, 0), _ts(1, 9000, damageDealt=500), _ts(1, 14400, damageDealt=500)],
               ex=[_ex(1, 0), _ex(1, 9000), _ex(1, 14400)], players=players)
    m = team_checkpoint(ev, 1, 300, None)
    # started_cost at cp 300 (frame 9000): tank11(100) + tank12(100) + mex13(50) +
    # mex14(50) + T2 lab15(2600, started at frame 5000 <= 9000) + tank16(100, started
    # exactly at frame 9000, boundary inclusive) = 3000.
    assert m["metal_spent"] == 3000
    assert m["mex_count"] == 1                         # 2 built − 1 lost, unaffected by the new units
    assert m["military_share"] == pytest.approx(300 / 3000)   # (100 + 100 + 100) tank / 3000
    # metal_lost: mex14 (50, enemy-killed) + tank11 (100, self-killed at the checkpoint
    # frame, still self-built so still a loss). The inherited unit (99) and the
    # commander (10) are excluded.
    assert m["metal_lost"] == 150 and m["units_lost"] == 2
    # metal_killed: only unit 20; team 3's death (unit 30) is an ally, not a kill.
    assert m["metal_killed"] == 100 and m["units_killed"] == 1
    assert m["trade_ratio"] == pytest.approx(100 / 150)
    assert m["damage_per_military_metal"] == pytest.approx(500 / 300)
    assert m["metal_lost_share"] == pytest.approx(150 / 3000)
    assert m["first_t2_s"] == pytest.approx(5000 / FPS)   # counted from build start
    assert m["commander_died_s"] == pytest.approx(8000 / FPS)
    assert team_checkpoint(ev, 1, 480, 300)["first_t2_s"] == pytest.approx(5000 / FPS)


def test_deliberate_removals_are_not_losses():
    defs = [
        {"definitionID": 1, "definitionName": "armpw", "metalCost": 100, "weaponCount": 1, "isCommander": False, "isMetalExtractor": False, "unitGroup": "weapon"},
        {"definitionID": 2, "definitionName": "armmex", "metalCost": 50, "weaponCount": 0, "isCommander": False, "isMetalExtractor": True, "unitGroup": "metal"},
    ]
    created = [{"teamID": 1, "unitID": u, "definitionID": 1, "frame": 100, "completed": 0} for u in range(10, 20)]
    created += [{"teamID": 1, "unitID": u, "definitionID": 2, "frame": 100, "completed": 0} for u in (20, 21)]
    killed = [_killed(1, unit, 1, 300, attackerID=None, weaponDefinitionID=cause)
              for unit, cause in ((10, -10), (11, -12), (12, -16), (13, -20), (14, -21), (17, -22), (19, -19))]
    killed += [
        _killed(1, 20, 2, 300, attackerTeam=1, weaponDefinitionID=-12),   # mex reclaimed for an upgrade
        _killed(1, 15, 1, 400, attackerTeam=2),                           # enemy kill
        _killed(1, 18, 1, 400, attackerTeam=2, weaponDefinitionID=-12),   # reclaimed by an enemy: a loss
        _killed(1, 16, 1, 400, attackerID=None),                          # chained death explosion: still a loss
    ]
    ev = _tiny(defs, created, killed, ts=[_ts(1, 0), _ts(1, 9000)], ex=[],
               players=[{"teamID": 1, "allyTeamID": 0}, {"teamID": 2, "allyTeamID": 1}])
    m = team_checkpoint(ev, 1, 300, None)
    assert m["metal_lost"] == 300 and m["units_lost"] == 3
    assert m["mex_count"] == 1


def test_cosmetics_are_not_spending_losses_or_kills():
    unit = {"weaponCount": 1, "isCommander": False, "isMetalExtractor": False, "unitGroup": "weapon"}
    defs = [{"definitionID": 1, "definitionName": "armpw", "metalCost": 100, **unit},
            {"definitionID": 5, "definitionName": "cor_hat_viking", "metalCost": 1000, **unit}]
    created = [{"teamID": t, "unitID": 10 * t + d, "definitionID": d, "frame": 100, "completed": 0}
               for t in (1, 2) for d in (1, 5)]
    killed = [_killed(1, 15, 5, 300, attackerTeam=2), _killed(2, 25, 5, 300, attackerTeam=1)]
    ev = _tiny(defs, created, killed, ts=[_ts(1, 0), _ts(1, 9000)], ex=[],
               players=[{"teamID": 1, "allyTeamID": 0}, {"teamID": 2, "allyTeamID": 1}])
    m = team_checkpoint(ev, 1, 300, None)
    assert m["metal_spent"] == 100 and m["military_share"] == 1
    assert m["metal_lost"] == 0 and m["units_lost"] == 0
    assert m["metal_killed"] == 0 and m["units_killed"] == 0


def test_commander_alive_gives_null_commander_died_s():
    defs = [{"definitionID": 9, "definitionName": "armcom", "metalCost": 2500, "weaponCount": 1, "isCommander": True, "isMetalExtractor": False, "unitGroup": ""}]
    created = [{"teamID": 1, "unitID": 10, "definitionID": 9, "frame": 0, "completed": 0}]
    ev = _tiny(defs, created, [], ts=[_ts(1, 0), _ts(1, 9000)], ex=[])
    assert team_checkpoint(ev, 1, 300, None)["commander_died_s"] is None


def test_composition_ignores_completed_field():
    defs = [{"definitionID": 1, "definitionName": "armpw", "metalCost": 100, "weaponCount": 1, "isCommander": False, "isMetalExtractor": False, "unitGroup": "weapon"}]
    created = [
        {"teamID": 1, "unitID": 1, "definitionID": 1, "frame": 100, "completed": 0},
        {"teamID": 1, "unitID": 2, "definitionID": 1, "frame": 100, "completed": 0},
    ]
    ev = _tiny(defs, created, [], ts=[_ts(1, 0), _ts(1, 9000)], ex=[])
    m = team_checkpoint(ev, 1, 300, None)
    assert m["military_share"] is not None
    assert m["metal_spent"] == 200


def test_first_t2_is_null_before_it_happens():
    defs = [{"definitionID": 3, "definitionName": "armalab", "metalCost": 2600, "weaponCount": 0, "isCommander": False, "isMetalExtractor": False, "unitGroup": "buildert2"}]
    created = [{"teamID": 1, "unitID": 1, "definitionID": 3, "frame": 12000, "completed": 0}]
    ev = _tiny(defs, created, [], ts=[_ts(1, 0), _ts(1, 9000), _ts(1, 14400)], ex=[])
    assert team_checkpoint(ev, 1, 300, None)["first_t2_s"] is None
    assert team_checkpoint(ev, 1, 480, 300)["first_t2_s"] == pytest.approx(400.0)


def test_unknown_definition_fails_loudly():
    from barcoach.store import SchemaError

    created = [{"teamID": 1, "unitID": 1, "definitionID": 999, "frame": 10, "completed": 20}]
    ev = _tiny([], created, [], ts=[_ts(1, 0), _ts(1, 9000)], ex=[])
    with pytest.raises(SchemaError, match="999"):
        team_checkpoint(ev, 1, 300, None)


def test_missing_teamstats_key_fails_loudly():
    row = _ts(1, 9000)
    del row["metalSent"]
    ev = _tiny([], [], [], ts=[_ts(1, 0), row], ex=[])
    with pytest.raises(KeyError, match="metalSent"):
        team_checkpoint(ev, 1, 300, None)


def test_golden_full_match(fixture_raw):
    """Every metric for every team/checkpoint of the full fixture, pinned.
    Regenerate with the command in the Phase 2 plan, Task 5, or plan 3b-1
    Task 3, Step 7, after an intended change."""
    import json
    from tests.conftest import FIXTURES

    golden = json.loads((FIXTURES / "golden" / f"{FULL_MATCH}.json").read_text())
    expected = {(t, c, n): v for t, c, n, v in golden}
    ev = MatchEvents.from_raw(fixture_raw, FULL_MATCH)
    actual = _rows_by(compute_match_metrics(ev))
    assert actual.keys() == expected.keys()
    assert {n for _, _, n in actual} == set(METRIC_NAMES)
    diffs = [
        (k, expected[k], actual[k])
        for k in expected
        if not (expected[k] is None and actual[k] is None)
        and (expected[k] is None or actual[k] is None or actual[k] != expected[k])
    ]
    assert diffs == [], f"{len(diffs)} metric values changed; first: {diffs[:5]}"


def test_v2_sharing_and_selfd_metrics_on_geo_match(fixture_raw):
    from tests.conftest import GEO_MATCH

    ev = MatchEvents.from_raw(fixture_raw, GEO_MATCH)
    rows = _rows_by(compute_match_metrics(ev))
    assert len({n for _, _, n in rows}) == len(METRIC_NAMES)
    # teamStats at frame 14400 for team 12 (Player01)
    assert rows[(12, 480, "metal_sent")] == pytest.approx(500.0)
    assert rows[(12, 480, "metal_received")] == 300
    assert rows[(12, 480, "energy_sent")] == pytest.approx(600.0)
    assert rows[(12, 480, "energy_received")] == pytest.approx(900.0)
    assert rows[(12, 480, "units_received")] == 1
    # commander self-destructed at frame 15300 = 510.0 s: after 8:00, before 12:00
    assert rows[(12, 480, "commander_selfd_s")] is None
    assert rows[(12, 720, "commander_selfd_s")] == 510.0
    assert rows[(12, 720, "commander_died_s")] == 510.0
    assert rows[(5, 300, "commander_selfd_s")] == 270.0    # Player58, the other Geo


def test_commander_killed_by_a_weapon_is_not_a_self_destruct(fixture_raw):
    from tests.conftest import GEO_MATCH

    match = fixture_raw.read(GEO_MATCH, "match")
    events = fixture_raw.read(GEO_MATCH, "events")
    rec = next(e for e in events["unitsKilled"] if e["frame"] == 15300 and e["teamID"] == 12)
    rec["weaponDefinitionID"] = 5
    rec["attackerID"] = 1
    rec["attackerTeam"] = 0
    ev = MatchEvents.from_payloads(match, events)
    rows = _rows_by(compute_match_metrics(ev))
    assert rows[(12, 720, "commander_died_s")] == 510.0
    assert rows[(12, 720, "commander_selfd_s")] is None


def test_v4_idle_army_banked_metal_income_on_geo_match(fixture_raw):
    """Pinned to the hand-calculated, invented sample pattern."""
    from tests.conftest import GEO_MATCH

    ev = MatchEvents.from_raw(fixture_raw, GEO_MATCH)
    rows = _rows_by(compute_match_metrics(ev))
    # Damage rises by 200 every other 15-second sample; army is constant.
    assert rows[(12, 300, "idle_army_share")] == 0.5
    assert rows[(12, 300, "metal_banked_avg")] == 112
    assert rows[(12, 300, "metal_income_rate")] == 32
    assert rows[(12, 480, "idle_army_share")] == 0.5
    assert rows[(12, 480, "metal_banked_avg")] == 112
    assert rows[(12, 480, "metal_income_rate")] == 32
    assert rows[(5, 480, "idle_army_share")] == 0.5
    assert rows[(5, 480, "metal_banked_avg")] == 105
    assert rows[(5, 480, "metal_income_rate")] == 25
    assert rows[(12, 720, "idle_army_share")] == 0.5
    assert rows[(0, 720, "idle_army_share")] == 0.5


def test_v4_window_metrics_need_extra_stats():
    from barcoach.events import Sample

    samples = {1: [
        Sample(frame=450 * i, ts={"metalProduced": 100.0 * i, "damageDealt": 0.0}, ex=None) for i in range(21)
    ]}
    ev = MatchEvents(game_id="g", duration_frames=450 * 21, defs={}, teams=[1], samples=samples,
                     created={}, killed=[], died_frame={}, ally_of={1: 0})
    from barcoach.metrics import _banked_avg, _idle_army_share, _window_samples

    window = _window_samples(ev, 1, 300, None)
    assert [s.frame for _, s in window] == [450 * i for i in range(21)]
    assert window[0][0] is None                                        # the team's first sample has no predecessor
    assert _idle_army_share(window) is None and _banked_avg(window) is None


def test_v4_idle_army_window_logic_on_synthetic_samples():
    """Pin _window_samples/_idle_army_share/_banked_avg directly on hand-built
    samples: the IDLE_DAMAGE_MIN boundary (`<`, not `<=`), the carry-over of a
    checkpoint window's last sample as the next window's first predecessor,
    a zero-army window (no army is not an idle army), and the banked-metal
    mean. Expected numbers are computed here from the literals below, never
    from the functions under test."""
    from barcoach.events import MatchEvents, Sample
    from barcoach.metrics import _banked_avg, _idle_army_share, _window_samples

    def _s(frame, damage, army, metal):
        return Sample(frame=frame, ts={"damageDealt": damage}, ex={"armyValue": army, "metalCurrent": metal})

    # Team 1: window 1 (cp 300, no prev) exercises the active/idle boundary;
    # window 2 (cp 480, prev 300) starts right after it, so its first sample's
    # predecessor should be s2 -- the last sample of window 1.
    s0 = _s(0, damage=0, army=100, metal=200)        # first sample ever: no predecessor
    s1 = _s(4500, damage=100, army=300, metal=400)    # rise 100 since s0: == IDLE_DAMAGE_MIN (100) -> active
    s2 = _s(9000, damage=199, army=200, metal=300)    # rise 99 since s1: < IDLE_DAMAGE_MIN -> idle; last of window 1
    s3 = _s(13500, damage=299, army=150, metal=500)   # rise 100 since s2 (carried over the checkpoint) -> active
    s4 = _s(14400, damage=349, army=250, metal=100)   # rise 50 since s3 -> idle

    # Team 2: zero army value in every sample of its only window.
    t2a = _s(0, damage=0, army=0, metal=50)
    t2b = _s(9000, damage=1000, army=0, metal=150)

    ev = MatchEvents(
        game_id="g", duration_frames=14400, defs={}, teams=[1, 2],
        samples={1: [s0, s1, s2, s3, s4], 2: [t2a, t2b]},
        created={}, killed=[], died_frame={}, ally_of={1: 0, 2: 0},
    )

    window1 = _window_samples(ev, 1, 300, None)
    assert window1 == [(None, s0), (s0, s1), (s1, s2)]
    # s0's predecessor is None (skipped); s1 active (rise 100, not < 100): only s2's
    # army (200) is idle, out of s1 (300) + s2 (200) = 500 total.
    assert _idle_army_share(window1) == pytest.approx(200 / 500)
    assert _banked_avg(window1) == pytest.approx((200 + 400 + 300) / 3)   # s0, s1, s2 metalCurrent

    window2 = _window_samples(ev, 1, 480, 300)
    assert window2 == [(s2, s3), (s3, s4)]
    assert window2[0][0] is s2       # carried over from window 1, not None
    # s3 active (rise 100 from s2, not < 100); only s4's army (250) is idle,
    # out of s3 (150) + s4 (250) = 400 total.
    assert _idle_army_share(window2) == pytest.approx(250 / 400)
    assert _banked_avg(window2) == pytest.approx((500 + 100) / 2)   # s3, s4 metalCurrent

    window_zero_army = _window_samples(ev, 2, 300, None)
    assert _idle_army_share(window_zero_army) is None   # total army is 0: no army, not an idle army


def test_truncated_sample_stream_nulls_stat_metrics_but_keeps_ledger_metrics(fixture_raw):
    """Samples stop at 4:00: the 8:00 checkpoint must not report the 4:00 counters."""
    ev = MatchEvents.from_raw(fixture_raw, FULL_MATCH)
    team = [t for t in ev.teams if ev.sample_at(t, 14400)][0]
    assert team_checkpoint(ev, team, 480, 300)["metal_produced"] is not None
    ev.samples[team] = [s for s in ev.samples[team] if s.frame <= 240 * FPS]
    m = team_checkpoint(ev, team, 480, 300)
    for name in STAT_METRICS:
        assert m[name] is None, name
    assert m["metal_spent"] is not None   # ledger metric, read from events


def test_a_sample_within_the_limit_is_still_used(fixture_raw):
    ev = MatchEvents.from_raw(fixture_raw, FULL_MATCH)
    team = [t for t in ev.teams if ev.sample_at(t, 14400)][0]
    ev.samples[team] = [s for s in ev.samples[team] if s.frame <= 480 * FPS - STALE_SAMPLE_S * FPS]
    assert team_checkpoint(ev, team, 480, 300)["metal_produced"] is not None


def _with_newest_sample_age(ev, team, age_frames):
    """Keep samples before the 8:00 checkpoint and re-time the newest one so it is
    `age_frames` before it (fixture samples are 15 s apart, too coarse for the limit)."""
    kept = [s for s in ev.samples[team] if s.frame < 480 * FPS - 2 * STALE_SAMPLE_S * FPS]
    kept[-1] = Sample(frame=480 * FPS - age_frames, ts=kept[-1].ts, ex=kept[-1].ex)
    ev.samples[team] = kept


def test_a_sample_just_beyond_the_limit_nulls_stat_metrics(fixture_raw):
    ev = MatchEvents.from_raw(fixture_raw, FULL_MATCH)
    team = [t for t in ev.teams if ev.sample_at(t, 14400)][0]
    _with_newest_sample_age(ev, team, STALE_SAMPLE_S * FPS + 1)
    assert 480 * FPS - ev.sample_at(team, 480 * FPS).frame == STALE_SAMPLE_S * FPS + 1
    m = team_checkpoint(ev, team, 480, 300)
    assert all(m[name] is None for name in STAT_METRICS)
    assert m["metal_spent"] is not None


def test_a_sample_exactly_at_the_limit_is_used(fixture_raw):
    ev = MatchEvents.from_raw(fixture_raw, FULL_MATCH)
    team = [t for t in ev.teams if ev.sample_at(t, 14400)][0]
    _with_newest_sample_age(ev, team, STALE_SAMPLE_S * FPS)
    assert team_checkpoint(ev, team, 480, 300)["metal_produced"] is not None
