from __future__ import annotations

import pytest

from barcoach.events import MatchEvents, Sample
from barcoach.milestones import (
    BOMBERS,
    DEFENSE_TOWERS,
    MILESTONE_DEFS,
    MILESTONE_IDS,
    MilestoneRow,
    compute_match_milestones,
    team_milestones,
)
from tests.conftest import FULL_MATCH, GEO_MATCH, SHORT_MATCH


@pytest.fixture
def geo(fixture_raw):
    return MatchEvents.from_raw(fixture_raw, GEO_MATCH)


def ev_with(sent: list[float], t2_lab_frame: int | None = None) -> MatchEvents:
    samples = {1: [Sample(frame=450 * i, ts={"metalSent": v}, ex=None) for i, v in enumerate(sent)]}
    defs: dict[int, dict] = {}
    created: dict[int, list[dict]] = {}
    if t2_lab_frame is not None:
        defs[1] = {"definitionName": "t2lab", "isFactory": True, "unitGroup": "buildert2"}
        created[1] = [{"definitionID": 1, "frame": t2_lab_frame}]
    return MatchEvents(game_id="g", duration_frames=450 * len(sent), defs=defs, teams=[1], samples=samples,
                       created=created, killed=[], died_frame={}, ally_of={1: 0})


def test_catalogue_is_consistent():
    assert set(MILESTONE_DEFS) <= set(MILESTONE_IDS)
    assert len(MILESTONE_IDS) == len(set(MILESTONE_IDS))


def test_every_listed_def_exists_in_the_fixtures(fixture_raw):
    known = set()
    for gid in (SHORT_MATCH, FULL_MATCH, GEO_MATCH):
        known |= {d["definitionName"] for d in fixture_raw.read(gid, "events")["unitDefinitions"]}
    listed = set().union(*MILESTONE_DEFS.values())
    assert listed - known == set()


def test_geo_player_with_hand_off(geo):
    m = team_milestones(geo, 12)                   # Player01, Geo
    assert m == pytest.approx({
        "t1_geo": 150.0,
        "metal_donated": 270.0,
        "t2_con_received": 330.0,
        "t2_mex": 330.0,
        "adv_geo": 390.0,
        "t2_lab": 480.0,
        "commander_selfd": 510.0,
        "vent_advanced": 390.0,
        "t2_artillery": 630.0,
        "static_defense": 550.0,
    })


def test_self_teching_geo_has_no_hand_off(geo):
    m = team_milestones(geo, 5)                    # Player58, Geo, own T2 lab and builder
    assert "t2_con_received" not in m and "metal_donated" not in m
    assert m["t2_lab"] == pytest.approx(240.0)
    assert m["t1_geo"] == pytest.approx(120.0)
    assert m["fusion"] == pytest.approx(810.0, abs=0.05)
    assert m["adv_geo"] == pytest.approx(600.0, abs=0.05)
    assert m["t2_mex"] == pytest.approx(420.0, abs=0.05)
    assert m["commander_selfd"] == 270.0


def test_tech_player_is_not_a_receiver(geo):
    m = team_milestones(geo, 13)
    assert "t2_con_received" not in m and "t1_geo" not in m
    assert "metal_donated" not in m
    assert m["t2_lab"] == pytest.approx(210.0, abs=0.05)


def test_donation_needs_one_window_jump_not_a_cumulative_total():
    assert "metal_donated" not in team_milestones(ev_with([0, 150, 300, 450, 600]), 1)     # trickle
    assert team_milestones(ev_with([0, 10, 450, 460]), 1)["metal_donated"] == pytest.approx(900 / 30)


def test_donation_after_own_t2_lab_is_overflow_not_a_donation():
    # Same jump as above (frame 900 = 30 s), but the team already has its own
    # T2 lab by frame 450 (15 s) -- the jump is storage overflow, not a
    # deliberate opening donation, so it is gated out.
    assert "metal_donated" not in team_milestones(ev_with([0, 10, 450, 460], t2_lab_frame=450), 1)


def test_donation_before_own_t2_lab_still_counts():
    # Same jump, but the T2 lab comes later (frame 1800 = 60 s > 30 s) -- the
    # gate does not disqualify a jump that precedes it.
    m = team_milestones(ev_with([0, 10, 450, 460], t2_lab_frame=1800), 1)
    assert m["metal_donated"] == pytest.approx(900 / 30)


def test_geo_team_with_late_jump_after_own_t2_lab_has_no_donation(geo):
    # The invented team builds its lab at 600 s and overflows metal at 1110 s.
    m = team_milestones(geo, 4)
    assert m["t2_lab"] == pytest.approx(600.0, abs=0.05)
    assert "metal_donated" not in m


def test_compute_match_milestones_rows(geo):
    rows = compute_match_milestones(geo)
    assert all(isinstance(r, MilestoneRow) for r in rows)
    assert len({(r.team_id, r.milestone_id) for r in rows}) == len(rows)
    mine = {r.milestone_id: r.at_s for r in rows if r.team_id == 12}
    assert mine["t2_con_received"] == pytest.approx(330.0)
    order = [r.milestone_id for r in rows if r.team_id == 12]
    assert order == [i for i in MILESTONE_IDS if i in mine]    # catalogue order per team


# -- choices and plays (spec playbook-variants section 2) ---------------------

def ev_units(units: list[tuple[str, int]]) -> MatchEvents:
    """One team (1) that started `units` -- (definitionName, frame) pairs."""
    names = sorted({n for n, _ in units})
    defs = {i: {"definitionName": n, "isFactory": False, "unitGroup": ""} for i, n in enumerate(names)}
    ids = {n: i for i, n in enumerate(names)}
    created = {1: [{"definitionID": ids[n], "frame": f} for n, f in sorted(units, key=lambda u: u[1])]}
    return MatchEvents(game_id="g", duration_frames=36000, defs=defs, teams=[1], samples={},
                       created=created, killed=[], died_frame={}, ally_of={1: 0})


def test_play_catalogue_follows_commander_selfd():
    assert MILESTONE_IDS[MILESTONE_IDS.index("commander_selfd") + 1:] == (
        "vent_advanced", "vent_safe", "air_plant", "bomber_pack", "stealth_raid", "t2_artillery", "static_defense",
    )


def test_every_counted_def_exists_in_the_fixtures(fixture_raw):
    known = set()
    for gid in (SHORT_MATCH, FULL_MATCH, GEO_MATCH):
        known |= {d["definitionName"] for d in fixture_raw.read(gid, "events")["unitDefinitions"]}
    assert (BOMBERS | DEFENSE_TOWERS) - known == set()


def test_geo_vent_choice_and_plays_on_fixtures(geo, fixture_raw):
    m = team_milestones(geo, 12)                   # Player01, Geo: Advanced Geothermal, artillery, towers
    assert m["vent_advanced"] == pytest.approx(390.0)
    assert "vent_safe" not in m
    assert m["t2_artillery"] == pytest.approx(630.0)
    assert m["static_defense"] == pytest.approx(550.0)     # 5th of 10 towers
    bombers = team_milestones(geo, 11)
    assert bombers["air_plant"] == pytest.approx(60.0)
    assert bombers["bomber_pack"] == pytest.approx(750.0)  # 6th of 49 bombers
    safe = team_milestones(MatchEvents.from_raw(fixture_raw, FULL_MATCH), 14)
    assert safe["vent_safe"] == pytest.approx(600.0)
    assert safe["vent_advanced"] == pytest.approx(400.0)


def test_thresholds_need_the_nth_unit():
    five = ev_units([("armthund", 100 * i) for i in range(1, 6)] + [("armllt", 100 * i) for i in range(1, 5)])
    m = team_milestones(five, 1)
    assert "bomber_pack" not in m and "static_defense" not in m
    six = ev_units([("armthund", 100 * i) for i in range(1, 6)] + [("corhurc", 900)]
                   + [("armllt", 100 * i) for i in range(1, 5)] + [("armrl", 50)])
    m = team_milestones(six, 1)
    assert m["bomber_pack"] == pytest.approx(900 / 30)          # mixed bomber types count together
    assert m["static_defense"] == pytest.approx(400 / 30)       # 5th tower by start time


def test_stealth_raid_and_air_plant_take_the_first_unit():
    m = team_milestones(ev_units([("armgremlin", 600), ("corsktl", 300), ("armap", 900), ("corap", 1200)]), 1)
    assert m["stealth_raid"] == pytest.approx(300 / 30)
    assert m["air_plant"] == pytest.approx(900 / 30)


# -- independent of MILESTONE_DEFS and of the generated fixtures ---------------
# Written by hand from the BAR unit names, so a misspelling in the definitions
# cannot be mirrored by fixture evidence built from the same definitions.

EXPECTED_DEFS: dict[str, frozenset[str]] = {
    "t1_geo": frozenset({"armgeo", "corgeo", "armuwgeo", "coruwgeo"}),
    "adv_geo": frozenset({"armageo", "corageo", "armuwageo", "coruwageo", "armgmm", "corbhmth"}),
    "t2_mex": frozenset({"armmoho", "cormoho", "armuwmme", "coruwmme"}),
    "fusion": frozenset({"armfus", "corfus", "armckfus", "armafus", "corafus", "armuwfus", "coruwfus"}),
    "vent_advanced": frozenset({"armageo", "corageo", "armuwageo", "coruwageo"}),
    "vent_safe": frozenset({"armgmm", "corbhmth"}),
    "air_plant": frozenset({"armap", "corap"}),
    "stealth_raid": frozenset({"armgremlin", "corsktl"}),
    "t2_artillery": frozenset({"armmart", "armmerl", "cormart", "corvroc"}),
}


def test_definitions_equal_the_hand_written_unit_names():
    assert MILESTONE_DEFS == EXPECTED_DEFS


EXPECTED_BOMBERS = frozenset({"armthund", "corshad", "armpnix", "corhurc", "armliche"})

EXPECTED_DEFENSE_TOWERS = frozenset({
    "armllt", "armbeamer", "armhlt", "armclaw", "armguard", "armpb", "armamb", "armrl", "armcir", "armferret",
    "armflak", "armmercury",
    "corllt", "corhllt", "corhlt", "cormaw", "corpun", "cortoast", "corvipe", "corrl", "cormadsam", "corflak",
    "corerad", "corscreamer",
})


def test_bomber_and_tower_sets_equal_the_hand_written_unit_names():
    assert BOMBERS == EXPECTED_BOMBERS
    assert DEFENSE_TOWERS == EXPECTED_DEFENSE_TOWERS


def test_every_unit_name_is_shaped_like_a_bar_definition_name():
    import re

    names = set().union(*MILESTONE_DEFS.values(), BOMBERS, DEFENSE_TOWERS)
    bad = {n for n in names if not re.fullmatch(r"(arm|cor)[a-z0-9]{2,}", n)}
    assert bad == set()


@pytest.mark.parametrize("unit, milestone", [
    ("armgeo", "t1_geo"), ("coruwgeo", "t1_geo"),
    ("armageo", "adv_geo"), ("armgmm", "adv_geo"), ("corbhmth", "adv_geo"),
    ("armmoho", "t2_mex"), ("coruwmme", "t2_mex"),
    ("armfus", "fusion"), ("corafus", "fusion"),
    ("armageo", "vent_advanced"), ("armgmm", "vent_safe"),
    ("corap", "air_plant"), ("armgremlin", "stealth_raid"), ("corvroc", "t2_artillery"),
])
def test_a_hand_built_team_reaches_the_milestone_by_unit_name(unit, milestone):
    assert team_milestones(ev_units([(unit, 300)]), 1)[milestone] == pytest.approx(10.0)


def test_a_misspelled_or_foreign_unit_reaches_nothing():
    m = team_milestones(ev_units([("armgoe", 300), ("armlab", 300)]), 1)
    assert not {"t1_geo", "adv_geo", "t2_mex", "fusion"} & set(m)
