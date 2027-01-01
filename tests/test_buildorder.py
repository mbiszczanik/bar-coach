"""buildorder: opening build order against the top quartile (spec 2031-09-27-buildorder-design).
Synthetic raw payloads only -- the expected numbers are worked out by hand in the comments."""

from __future__ import annotations

import pytest

from barcoach.buildorder import (BuildOrder, ItemRow, Summary, UnitCounts, build_sequence, render_lua, summarize,
                                 team_faction, team_opening, to_json, render_text)
from barcoach.events import MatchEvents

DEFS = {   # definition name -> (display name, isCommander)
    "armcom": ("Armada Commander", True),
    "corcom": ("Cortex Commander", True),
    "xxxcom": ("Odd Commander", True),
    "armmex": ("Metal Extractor", False),
    "armwin": ("Wind Turbine", False),
    "armlab": ("Bot Lab", False),
    "armvp": ("Vehicle Plant", False),
    "cormex": ("Metal Extractor", False),
    "cor_hat_viking": ("Viking Helmet", False),
    "arm_necklace_xmas_santabag": ("Cosmetic", False),
    "xmasball1_1": ("Xmas ball", False),
    "critter_gull": ("Seagull", False),
}
DEF_ID = {name: i for i, name in enumerate(DEFS, 1)}
NAMES = {d: n for d, (n, _) in DEFS.items()}


def events_payload(gid, teams):
    """Minimal Gex events payload. teams: {team_id: (commander definition or None, [(second, definition), ...])}.
    The commander is created at frame 0, before the team's builds."""
    created = []
    for t, (com, builds) in teams.items():
        if com is not None:
            created.append({"teamID": t, "frame": 0, "definitionID": DEF_ID[com]})
        created += [{"teamID": t, "frame": round(s * 30), "definitionID": DEF_ID[d]} for s, d in builds]
    return {
        "gameID": gid,
        "unitDefinitions": [{"definitionID": DEF_ID[d], "definitionName": d, "name": n, "isCommander": c}
                            for d, (n, c) in DEFS.items()],
        "unitsCreated": created,
        "unitsKilled": [],
        "teamStats": [{"teamID": t, "frame": 0} for t in teams],
        "extraStats": [],
        "teamDiedEvents": [],
    }


def ev_of(teams):
    return MatchEvents.from_payloads({"id": "g", "durationFrameCount": 36000, "players": []}, events_payload("g", teams))


def test_team_faction_from_the_commander():
    ev = ev_of({1: ("armcom", []), 2: ("corcom", []), 3: (None, [(5.0, "armmex")]), 4: ("xxxcom", [])})
    assert [team_faction(ev, t) for t in (1, 2, 3, 4, 5)] == ["arm", "cor", None, None, None]


def test_build_sequence_skips_the_commander_and_stops_before_until():
    ev = ev_of({1: ("armcom", [(4.0, "armmex"), (59.9, "armwin"), (60.0, "armlab"), (61.0, "armwin")])})
    assert build_sequence(ev, 1, 60) == [(4.0, "armmex"), (59.9, "armwin")]
    assert build_sequence(ev, 2, 60) == []


def test_build_sequence_leaves_out_cosmetics_decorations_and_critters():
    ev = ev_of({1: ("armcom", [(0.5, "cor_hat_viking"), (1.0, "arm_necklace_xmas_santabag"), (4.0, "armmex"),
                               (5.0, "xmasball1_1"), (6.0, "critter_gull"), (20.0, "armvp")])})
    assert build_sequence(ev, 1, 60) == [(4.0, "armmex"), (20.0, "armvp")]
    assert team_faction(ev, 1) == "arm"
    assert team_opening(ev, 1) == "veh"


def test_summarize_consensus_deviations_only_me_and_counts():
    ref = [
        [(10.0, "armmex"), (20.0, "armmex"), (70.0, "armwin"), (100.0, "armlab")],
        [(12.0, "armmex"), (30.0, "armmex"), (80.0, "armwin")],
        [(14.0, "armmex"), (60.0, "armwin")],
        [(16.0, "armmex"), (40.0, "armmex"), (90.0, "armwin"), (95.0, "armwin")],
    ]
    mine = [
        [(11.0, "armmex"), (130.0, "armwin"), (140.0, "armlab")],
        [(15.0, "armmex"), (120.0, "armwin"), (150.0, "armlab")],
    ]
    s = summarize(ref, mine, until_s=180, names=NAMES)
    mex1 = ItemRow("Metal Extractor", "armmex", 1, 1.0, 13.0, 1.0, 13.0, False)
    mex2 = ItemRow("Metal Extractor", "armmex", 2, 0.75, 30.0, 0.0, None, True)      # share gap 0.75
    win1 = ItemRow("Wind Turbine", "armwin", 1, 1.0, 75.0, 1.0, 125.0, True)         # both build it, 50 s later
    lab1 = ItemRow("Bot Lab", "armlab", 1, 0.25, 100.0, 1.0, 145.0, True)            # user-only (theirs 25 %)
    assert s == Summary(
        consensus=[mex1, mex2, win1],          # ref share >= 0.5, by ref median; armwin #2 (25 %) is out
        only_me=[lab1],
        # share gap 0.75 for lab1 and mex2; lab1's median gap 45 s beats mex2's missing one (0); then win1
        deviations=[lab1, mex2, win1],
        counts=[
            # started before 1:00 / 2:00 / 3:00, median over the group; a team with none counts 0
            UnitCounts("Metal Extractor", "armmex", [2.0, 2.0, 2.0], [1.0, 1.0, 1.0]),
            UnitCounts("Wind Turbine", "armwin", [0.0, 1.0, 1.0], [0.0, 0.0, 1.0]),
        ],
    )


def test_consensus_share_threshold_is_inclusive():
    ref = [[(10.0, "armmex"), (20.0, "armwin")], [(12.0, "armmex")], [], [(30.0, "armlab")]]
    s = summarize(ref, [[(10.0, "armmex")]], until_s=60, names={})
    assert [(r.definition, r.k, r.ref_share) for r in s.consensus] == [("armmex", 1, 0.5)]
    assert s.consensus[0].name == "armmex"        # no display name known -> the definition name


def _deviation(ref_has, n_ref, my_has, n_mine, ref_t=10.0, my_t=10.0):
    ref = [[(ref_t, "armmex")]] * ref_has + [[]] * (n_ref - ref_has)
    mine = [[(my_t, "armmex")]] * my_has + [[]] * (n_mine - my_has)
    (row,) = summarize(ref, mine, until_s=600, names={}).consensus
    return row.deviation


@pytest.mark.parametrize("ref_has, n_ref, my_has, n_mine, ref_t, my_t, expected", [
    (4, 4, 3, 4, 10.0, 10.0, True),     # share gap exactly 0.25
    (4, 4, 4, 5, 10.0, 10.0, False),    # share gap 0.2
    (7, 10, 9, 20, 10.0, 10.0, True),   # 0.7 - 0.45 is 0.24999999999999994 in float: still 0.25
    (4, 4, 4, 4, 10.0, 40.0, True),     # both build it, 30 s later
    (4, 4, 4, 4, 10.0, 39.9, False),    # 29.9 s later
    (3, 5, 2, 5, 10.0, 100.0, False),   # share gap 0.2 and the user's share 0.4 < 0.5: the time rule does not apply
])
def test_deviation_thresholds(ref_has, n_ref, my_has, n_mine, ref_t, my_t, expected):
    assert _deviation(ref_has, n_ref, my_has, n_mine, ref_t, my_t) is expected


def test_only_me_small_gap_is_not_a_deviation():
    """A user-only row is a deviation only through the share-gap rule (the time
    rule can never apply: ref share is always below CONSENSUS_SHARE there)."""
    ref = [[(10.0, "armmex")]] * 9 + [[]] * 11    # ref share 9 / 20 = 0.45
    mine = [[(10.0, "armmex")], []]               # the user's share 1 / 2 = 0.5
    s = summarize(ref, mine, until_s=60, names={})
    assert [r.definition for r in s.only_me] == ["armmex"]
    row = s.only_me[0]
    assert (row.ref_share, row.my_share, row.deviation) == (0.45, 0.5, False)
    assert s.deviations == []


def test_summarize_disambiguates_duplicate_display_names():
    """Two definitions that share a display name ("Butler") are each labelled
    with their definition name; a name with no clash stays plain."""
    names = {"armfark": "Butler", "armhack": "Butler", "armmex": "Metal Extractor"}
    ref = [[(10.0, "armfark"), (11.0, "armmex")], [(12.0, "armhack"), (13.0, "armmex")]]
    mine = [[(14.0, "armfark")]]
    s = summarize(ref, mine, until_s=60, names=names)
    labels = {r.definition: r.name for r in s.consensus + s.only_me}
    assert labels == {"armfark": "Butler (armfark)", "armhack": "Butler (armhack)", "armmex": "Metal Extractor"}
    count_labels = {c.definition: c.name for c in s.counts}
    assert count_labels["armfark"] == "Butler (armfark)"
    assert count_labels["armmex"] == "Metal Extractor"


def test_row_truncates_the_name_not_the_number_suffix():
    from barcoach.buildorder import _row

    row = ItemRow("Advanced Geothermal Powerplant", "armgeo", 12, 1.0, 10.0, 1.0, 10.0, False)
    line = _row(row)
    assert line[:32] == "Advanced Geothermal Powerpla #12"
    assert line.startswith("Advanced Geothermal Powerpla #12 ")


TOP_ARM = [(10.0, "armmex"), (60.0, "armwin")]
MY_ARM = [(10.0, "armmex"), (100.0, "armwin")]


def seed(store, raw, base, gid, start, teams, *, map_name=None, frames=30 * 1200):
    """One match, everyone on Geo. teams: {team_id: (user_id, skill, commander, builds, [milestone ids])}.
    `raw=None` writes no raw files (a match without events)."""
    from barcoach.compute import METRICS_VERSION
    from barcoach.milestones import MilestoneRow

    m = dict(base, id=gid, startTime=start, durationFrameCount=frames, map=map_name or base["map"],
             players=[dict(base["players"][0], teamID=t, userID=u, skill=sk, allyTeamID=t % 2)
                      for t, (u, sk, *_) in teams.items()],
             teams=[{"teamID": t, "startSpot": f"P{t}", "startSpotLabel": "Geo"} for t in teams])
    store.upsert_match(m, events_available=raw is not None)
    store.upsert_players(m)
    store.replace_match_metrics(gid, [], roles={}, shares={}, version=METRICS_VERSION, computed_at="t",
                                milestones=[MilestoneRow(t, mid, 100.0) for t, (*_, ms) in teams.items() for mid in ms])
    if raw is not None:
        raw.write(gid, "match", m)
        raw.write(gid, "events", events_payload(gid, {t: (com, b) for t, (_, _, com, b, _) in teams.items()}))


def history(store, raw, base, *, n_top=4, n_mine=2):
    """Peer matches p00..: team 1 a top-skill (50) arm player with TOP_ARM, team 2 a weak one (1); p00 and
    p01's top teams reached t2_con_received. Three more top teams: p90 cor, p91 without events, p92 with an
    unknown commander. The user's matches m00.. (arm, MY_ARM) against a weak (5) opponent; m98 (no events) and m99
    (cor), the two newest."""
    from tests.conftest import MY_USER_ID

    for i in range(n_top):
        seed(store, raw, base, f"p{i:02d}", f"2031-08-{i + 1:02d}T18:00:00Z",
             {1: (700 + i, 50.0, "armcom", TOP_ARM, ["t2_con_received"] if i < 2 else []),
              2: (800 + i, 1.0, "armcom", [(5.0, "armlab")], [])})
    seed(store, raw, base, "p90", "2031-07-01T18:00:00Z", {1: (790, 50.0, "corcom", [(10.0, "cormex")], [])})
    seed(store, None, base, "p91", "2031-07-02T18:00:00Z", {1: (791, 50.0, "armcom", TOP_ARM, [])})
    seed(store, raw, base, "p92", "2031-07-03T18:00:00Z", {1: (792, 50.0, "xxxcom", TOP_ARM, [])})
    for i in range(n_mine):
        seed(store, raw, base, f"m{i:02d}", f"2031-09-{i + 1:02d}T18:00:00Z",
             {1: (MY_USER_ID, 30.0, "armcom", MY_ARM, []), 2: (900 + i, 5.0, "armcom", TOP_ARM, [])})
    seed(store, None, base, "m98", "2031-09-27T18:00:00Z", {1: (MY_USER_ID, 30.0, "armcom", MY_ARM, [])})
    seed(store, raw, base, "m99", "2031-09-28T18:00:00Z", {1: (MY_USER_ID, 30.0, "corcom", [(10.0, "cormex")], [])})


@pytest.fixture
def world(tmp_path, user_matches):
    from barcoach.raw import RawStore
    from barcoach.store import Store

    store = Store(tmp_path / "t.db")
    raw = RawStore(tmp_path / "raw")
    history(store, raw, user_matches[0])
    yield store, raw, user_matches[0]["map"]
    store.close()


def _run(world, **kw):
    from barcoach.buildorder import run_buildorder
    from barcoach.compute import METRICS_VERSION
    from tests.conftest import MY_USER_ID

    store, raw, map_name = world
    kw = {"min_reference": 1, "min_mine": 1, **kw}
    return run_buildorder(store, raw, MY_USER_ID, map_name, "geo", version=METRICS_VERSION, **kw)


def test_run_buildorder_groups_and_summary(world):
    bo = _run(world)
    # skills without the user: 50 x 7 (p00-p03, p90-p92), 1 x 4, 5 x 2 -> nearest-rank 0.75 of 13 = 50
    assert (bo.faction, bo.skill_cut, bo.until_s, bo.need, bo.last) == ("arm", 50.0, 480, None, 40)
    assert (bo.reference_n, bo.mine_n) == (4, 2)
    # p00-p03's team-1 users, one team each -> 4 distinct players, largest share 1/4
    assert (bo.reference_players, bo.top_player_share) == (4, 0.25)
    assert bo.skipped == {"reference": {"no_events": 1, "no_faction": 1, "other_faction": 1},
                          "me": {"no_events": 1, "no_faction": 0, "other_faction": 1}}
    assert bo.consensus == [ItemRow("Metal Extractor", "armmex", 1, 1.0, 10.0, 1.0, 10.0, False),
                            ItemRow("Wind Turbine", "armwin", 1, 1.0, 60.0, 1.0, 100.0, True)]
    assert bo.only_me == [] and [r.definition for r in bo.deviations] == ["armwin"]
    assert bo.counts[1] == UnitCounts("Wind Turbine", "armwin", [0.0] + [1.0] * 7, [0.0] + [1.0] * 7)


def test_run_buildorder_need_filters_after_the_cut(world):
    bo = _run(world, need="t2_con_received")
    assert (bo.need, bo.skill_cut, bo.reference_n) == ("t2_con_received", 50.0, 2)


def test_run_buildorder_faction_override_and_window(world):
    bo = _run(world, faction="cor")
    assert (bo.faction, bo.reference_n, bo.mine_n) == ("cor", 1, 1)
    assert bo.skipped["reference"] == {"no_events": 1, "no_faction": 1, "other_faction": 4}
    assert [r.definition for r in bo.consensus] == ["cormex"]
    assert _run(world, last=1).faction == "cor"          # the user's newest match only: m99, played as cor


def test_run_buildorder_minimums_and_empty_position(world):
    from barcoach.buildorder import NotEnoughData, run_buildorder
    from barcoach.compute import METRICS_VERSION
    from tests.conftest import MY_USER_ID

    with pytest.raises(NotEnoughData, match="only 4 top-quartile arm teams"):
        _run(world, min_reference=5)
    with pytest.raises(NotEnoughData, match="only 2 of your arm matches"):
        _run(world, min_mine=3)
    store, raw, map_name = world
    with pytest.raises(NotEnoughData, match="no player with a skill"):
        run_buildorder(store, raw, MY_USER_ID, map_name, "front", version=METRICS_VERSION)


def test_render_text_and_json(world):
    import json

    from barcoach.buildorder import render_text, to_json

    bo = _run(world)
    lines = render_text(bo).splitlines()
    assert lines[0] == f"Build order -- {world[2]} / geo, arm, until 8:00"
    assert lines[1] == ("reference: top quartile (skill >= 50.0): 4 teams, 4 players, largest one 25%"
                        " (skipped 1 other faction, 1 no faction, 1 no events)")
    assert lines[2] == "you: 2 of your matches here (window: your last 40; skipped 1 other faction, 0 no faction, 1 no events)"
    assert lines[3] == ("ended before 8:00: 0 top-quartile teams, 0 of your matches"
                        " (left out of an item's share once they ended before its usual start)")
    assert bo.ended_early == {"reference": 0, "me": 0}
    assert f"  2  {'Wind Turbine #1':32s} 100%   1:00 | 100%   1:40  !" in lines
    assert f"  1  {'Metal Extractor #1':32s} 100%   0:10 | 100%   0:10" in lines
    wind = next(l for l in lines if l.startswith("  Wind Turbine") and "/" in l)
    assert wind.split()[2:4] == ["0/0", "1/1"]
    assert "reached t2_con_received" in render_text(_run(world, need="t2_con_received")).splitlines()[1]

    doc = json.loads(to_json(bo))
    assert list(doc) == ["map_name", "spot", "faction", "until_s", "need", "skill_cut", "last", "reference_n",
                         "reference_players", "top_player_share", "mine_n", "skipped", "ended_early", "consensus",
                         "only_me", "deviations", "counts"]
    assert doc["deviations"][0] == {"name": "Wind Turbine", "definition": "armwin", "k": 1, "ref_share": 1.0,
                                    "ref_median_s": 60.0, "my_share": 1.0, "my_median_s": 100.0, "deviation": True}
    assert doc["counts"][0] == {"name": "Metal Extractor", "definition": "armmex", "ref": [1.0] * 8, "me": [1.0] * 8}


def test_render_text_under_a_minute_has_no_count_table(world):
    from barcoach.buildorder import render_text

    bo = _run(world, until_s=45)   # < 60 s: no full minute has passed, so no minute columns
    text = render_text(bo)
    assert "(no full minute)" in text
    assert "1:00" not in text


def test_run_buildorder_raises_when_i_have_no_matches_there(tmp_path, user_matches):
    from barcoach.buildorder import NotEnoughData, run_buildorder
    from barcoach.compute import METRICS_VERSION
    from barcoach.raw import RawStore
    from barcoach.store import Store

    store = Store(tmp_path / "t.db")
    raw = RawStore(tmp_path / "raw")
    base = user_matches[0]
    seed(store, raw, base, "r00", "2031-08-01T18:00:00Z", {1: (700, 50.0, "armcom", TOP_ARM, [])})
    from tests.conftest import MY_USER_ID
    with pytest.raises(NotEnoughData, match="no matches of yours on geo"):
        run_buildorder(store, raw, MY_USER_ID, base["map"], "geo", version=METRICS_VERSION,
                       min_reference=1, min_mine=1)
    store.close()


def test_run_buildorder_raises_schema_error_on_a_broken_raw_file(world):
    from barcoach.store import SchemaError

    store, raw, map_name = world
    payload = raw.read("m00", "events")
    payload["unitDefinitions"] = [
        dict(d, name=None) if d["definitionName"] == "armmex" else d for d in payload["unitDefinitions"]
    ]
    raw.write("m00", "events", payload)
    with pytest.raises(SchemaError):
        _run(world)


def test_run_buildorder_excludes_my_own_high_skill_team_from_reference(tmp_path, user_matches):
    """The user's own team is excluded from the reference cohort by user id, however
    high its skill -- this must hold even though the user is also the excluded
    player. Skill 99 would otherwise dominate both the quantile and the cut."""
    from barcoach.buildorder import run_buildorder
    from barcoach.compute import METRICS_VERSION
    from barcoach.raw import RawStore
    from barcoach.store import Store
    from tests.conftest import MY_USER_ID

    store = Store(tmp_path / "t.db")
    raw = RawStore(tmp_path / "raw")
    base = user_matches[0]
    for i, sk in enumerate((10.0, 20.0, 30.0, 40.0)):
        seed(store, raw, base, f"r{i:02d}", f"2031-08-{i + 1:02d}T18:00:00Z",
             {1: (700 + i, sk, "armcom", TOP_ARM, [])})
    seed(store, raw, base, "m00", "2031-09-01T18:00:00Z", {1: (MY_USER_ID, 99.0, "armcom", MY_ARM, [])})
    bo = run_buildorder(store, raw, MY_USER_ID, base["map"], "geo", version=METRICS_VERSION,
                        min_reference=1, min_mine=1)
    # skills without the user: 10, 20, 30, 40 -> nearest-rank 0.75 of 4 = 30; top = {30, 40}
    assert bo.skill_cut == 30.0
    assert bo.reference_n == 2
    store.close()


def test_run_buildorder_need_filters_the_reference_not_the_cut(world, user_matches):
    """A team below the skill cut that reached the milestone must not enter
    the reference through `--need`, and the cut itself must not move."""
    base = user_matches[0]
    store, raw, map_name = world
    for i in range(6):   # below the 50.0 cut, but they reach it
        seed(store, raw, base, f"q{i:02d}", f"2031-07-{10 + i}T18:00:00Z",
             {1: (750 + i, 20.0, "armcom", TOP_ARM, ["t2_con_received"])})
    # filtering before the cut would rank only p00, p01 (50) and six 20s: nearest-rank 0.75 of 8 = 20,
    # letting all eight in
    bo_open = _run(world)
    bo_need = _run(world, need="t2_con_received")
    assert bo_open.skill_cut == bo_need.skill_cut == 50.0
    assert bo_need.reference_n == 2   # p00, p01 only -- the q teams stay out despite reaching it


def test_run_buildorder_faction_tie_defaults_to_arm(tmp_path, user_matches):
    from barcoach.buildorder import run_buildorder
    from barcoach.compute import METRICS_VERSION
    from barcoach.raw import RawStore
    from barcoach.store import Store
    from tests.conftest import MY_USER_ID

    store = Store(tmp_path / "t.db")
    raw = RawStore(tmp_path / "raw")
    base = user_matches[0]
    seed(store, raw, base, "r00", "2031-08-01T18:00:00Z", {1: (700, 50.0, "armcom", TOP_ARM, [])})
    seed(store, raw, base, "m00", "2031-09-01T18:00:00Z", {1: (MY_USER_ID, 30.0, "armcom", MY_ARM, [])})
    seed(store, raw, base, "m01", "2031-09-02T18:00:00Z",
         {1: (MY_USER_ID, 30.0, "corcom", [(10.0, "cormex")], [])})
    bo = run_buildorder(store, raw, MY_USER_ID, base["map"], "geo", version=METRICS_VERSION,
                        min_reference=1, min_mine=1)
    assert bo.faction == "arm"   # one arm, one cor match: tie -> alphabetically first
    store.close()



def test_summarize_leaves_a_team_that_ended_before_the_items_usual_start_out_of_the_share():
    """Unequal match durations: two of four teams built the wind turbine near 5:00;
    the other two matches ended at 3:00 and could not have."""
    built = [(300.0, "armwin")]
    ref = [built, built, [], []]
    mine = [[(10.0, "armmex")]] * 3
    cut = summarize(ref, mine, until_s=480, names=NAMES, ref_end_s=[900.0, 900.0, 180.0, 180.0], mine_end_s=[900.0] * 3)
    plain = summarize(ref, mine, until_s=480, names=NAMES)
    assert [r.definition for r in plain.consensus] == ["armwin"]      # 2 of 4 hits the 50 % line either way
    (row,) = cut.consensus
    assert row.ref_share == 1.0                                         # the two early-ended teams are censored
    still = summarize(ref, mine, until_s=480, names=NAMES, ref_end_s=[900.0] * 4, mine_end_s=[900.0] * 3)
    assert still.consensus[0].ref_share == 0.5                          # same teams, matches that lasted: counted


def test_summarize_keeps_a_team_that_ended_after_the_median_start_in_the_denominator():
    built = [(100.0, "armwin")]
    s = summarize([built, built, []], [[(10.0, "armmex")]], until_s=480, names=NAMES,
                  ref_end_s=[900.0, 900.0, 200.0], mine_end_s=[900.0])
    assert s.consensus[0].ref_share == pytest.approx(2 / 3)


def test_summarize_reports_no_share_for_a_group_where_no_match_lasted_to_the_items_start():
    """Every one of my matches ended at 2:00, before the 5:00 start of the reference's wind turbine:
    the denominator is empty, so there is no share (not 0 %) and no failure."""
    built = [(300.0, "armwin")]
    s = summarize([built] * 3, [[(10.0, "armmex")]] * 2, until_s=480, names=NAMES,
                  ref_end_s=[900.0] * 3, mine_end_s=[120.0] * 2)
    (row,) = s.consensus
    assert (row.ref_share, row.my_share, row.deviation) == (1.0, None, False)
    lasted = summarize([built] * 3, [[(10.0, "armmex")]] * 2, until_s=480, names=NAMES,
                       ref_end_s=[900.0] * 3, mine_end_s=[900.0] * 2)
    assert lasted.consensus[0].my_share == 0.0 and lasted.consensus[0].deviation


def test_run_buildorder_counts_the_matches_that_ended_before_the_horizon(world):
    from tests.conftest import MY_USER_ID

    store, raw, _ = world
    assert _run(world).ended_early == {"reference": 0, "me": 0}
    # same position: a top-quartile match and one of mine that ended at 3:00, before the 8:00 horizon
    base = _first_match()
    seed(store, raw, base, "p50", "2031-08-20T18:00:00Z", {1: (750, 50.0, "armcom", [(5.0, "armlab")], [])}, frames=30 * 180)
    seed(store, raw, base, "m50", "2031-09-20T18:00:00Z",
         {1: (MY_USER_ID, 30.0, "armcom", [(10.0, "armmex")], [])}, frames=30 * 180)
    assert _run(world).ended_early == {"reference": 1, "me": 1}


def _first_match():
    import json
    from pathlib import Path

    return json.loads((Path(__file__).parent / "fixtures" / "user_matches.json").read_text())[0]


def test_render_lua_merges_neighbouring_rows_of_one_definition():
    rows = [ItemRow("Metal Extractor", "armmex", 1, 1.0, 10.0, 1.0, 10.0, False),
            ItemRow("Metal Extractor", "armmex", 2, 1.0, 35.0, 1.0, 40.0, False),
            ItemRow("Wind Turbine", "armwin", 1, 1.0, 60.0, 1.0, 100.0, True),
            ItemRow("Metal Extractor", "armmex", 3, 0.9, 95.0, 0.5, 120.0, True)]
    bo = BuildOrder("Example Map v1.0", "geo", "arm", 480, None, 30.0, 10, 20, 12, 0.1, 10,
                    {}, {}, rows, [], [], [])
    out = render_lua(bo, today="2026-12-19")
    assert out.splitlines()[0] == "-- buildorder geo on Example Map v1.0, arm, 20 reference games, 2026-12-19"
    assert "-- paste into lists.geo.build" in out
    assert "\narm = {\n" in out and out.rstrip().endswith("},")
    i_mex2 = out.index('\t{ unit = "armmex", count = 2, by = "0:35" },')
    i_win = out.index('\t{ unit = "armwin", count = 1, by = "1:00" },')
    i_mex3 = out.index('\t{ unit = "armmex", count = 3, by = "1:35" },')
    assert i_mex2 < i_win < i_mex3
    assert 'count = 1, by = "0:10"' not in out   # merged into the count-2 step


def test_render_lua_keeps_replay_text_out_of_the_code():
    # Map and unit names come from Gex; a newline or quote must not turn into Lua code.
    rows = [ItemRow("X", 'armmex" }, os.exit(1), {"', 1, 1.0, 10.0, 1.0, 10.0, False),
            ItemRow("Wind Turbine", "armwin", 1, 1.0, 60.0, 1.0, 100.0, True)]
    bo = BuildOrder("Evil\nos.exit(1)\r--", "geo", "arm", 480, None, 30.0, 10, 20, 12, 0.1, 10,
                    {}, {}, rows, [], [], [])
    out = render_lua(bo, today="2026-12-19")
    assert all(line.startswith(("--", "arm = {", "\t{ unit = ", "},")) for line in out.splitlines())
    assert "os.exit" not in out.split("\n", 1)[1]
    assert '{ unit = "armwin", count = 1, by = "1:00" },' in out


def test_render_lua_keeps_the_highest_count_of_a_run():
    # Each k has its own sample, so a higher k can have the earlier median.
    rows = [ItemRow("Metal Extractor", "armmex", 2, 1.0, 62.5, 1.0, 70.0, False),
            ItemRow("Metal Extractor", "armmex", 1, 1.0, 100.0, 1.0, 100.0, False)]
    bo = BuildOrder("Example Map v1.0", "geo", "arm", 480, None, 30.0, 10, 20, 12, 0.1, 10,
                    {}, {}, rows, [], [], [])
    out = render_lua(bo, today="2026-12-19")
    assert '\t{ unit = "armmex", count = 2, by = "1:03" },' in out and "count = 1" not in out


# --- --opening: the first factory the team started ---

VEH = TOP_ARM + [(20.0, "armvp")]
BOTS = TOP_ARM + [(20.0, "armlab")]
BOTH_BOTS_FIRST = TOP_ARM + [(20.0, "armlab"), (30.0, "armvp")]
BOTH_VEH_FIRST = TOP_ARM + [(20.0, "armvp"), (30.0, "armlab")]
LATE_VEH = TOP_ARM + [(900.0, "armvp")]   # after the default horizon: still a vehicle opening


@pytest.fixture
def openings(tmp_path, user_matches):
    """Top teams p00 veh, p01 bots, p02 bots then veh, p03 veh then bots, p04 no factory, p05 veh after 15:00;
    the user's matches m00 veh, m01 bots, m02 no factory."""
    from barcoach.raw import RawStore
    from barcoach.store import Store
    from tests.conftest import MY_USER_ID

    store = Store(tmp_path / "t.db")
    raw = RawStore(tmp_path / "raw")
    base = user_matches[0]
    for i, b in enumerate([VEH, BOTS, BOTH_BOTS_FIRST, BOTH_VEH_FIRST, TOP_ARM, LATE_VEH]):
        seed(store, raw, base, f"p{i:02d}", f"2031-08-{i + 1:02d}T18:00:00Z",
             {1: (700 + i, 50.0, "armcom", b, []), 2: (800 + i, 1.0, "armcom", [], [])})
    for i, b in enumerate([MY_ARM + [(20.0, "armvp")], MY_ARM + [(20.0, "armlab")], MY_ARM]):
        seed(store, raw, base, f"m{i:02d}", f"2031-09-{i + 1:02d}T18:00:00Z",
             {1: (MY_USER_ID, 30.0, "armcom", b, []), 2: (900 + i, 5.0, "armcom", [], [])})
    yield store, raw, base["map"]
    store.close()


def test_team_opening_is_the_first_factory_over_the_whole_match():
    ev = ev_of({1: ("armcom", BOTH_BOTS_FIRST), 2: ("armcom", BOTH_VEH_FIRST), 3: ("armcom", TOP_ARM),
                4: ("armcom", LATE_VEH)})
    assert [team_opening(ev, t) for t in (1, 2, 3, 4)] == ["bots", "veh", None, "veh"]


def test_opening_veh_keeps_teams_whose_first_factory_is_a_vehicle_plant(openings):
    bo = _run(openings, opening="veh")
    # p00, p03 and p05 (the vehicle plant comes after the horizon); m00
    assert (bo.opening, bo.reference_n, bo.mine_n) == ("veh", 3, 1)
    assert bo.skipped["reference"] == {"no_events": 0, "no_faction": 0, "other_faction": 0,
                                       "no_factory": 1, "other_opening": 2}
    assert bo.skipped["me"]["no_factory"] == 1 and bo.skipped["me"]["other_opening"] == 1


def test_opening_bots_keeps_teams_whose_first_factory_is_a_bot_lab(openings):
    bo = _run(openings, opening="bots")
    assert (bo.opening, bo.reference_n, bo.mine_n) == ("bots", 2, 1)   # p01, p02; m01
    assert bo.skipped["reference"]["other_opening"] == 3


def test_opening_leaves_a_team_without_a_factory_out_and_counts_it(openings):
    bo = _run(openings, opening="veh")
    assert "1 no Bot Lab or Vehicle Plant" in render_text(bo)


def test_opening_too_few_teams_name_the_count_that_fell_short(openings):
    from barcoach.buildorder import NotEnoughData

    with pytest.raises(NotEnoughData, match=r"only 2 top-quartile arm bots-opening teams .* need 3"):
        _run(openings, opening="bots", min_reference=3)
    with pytest.raises(NotEnoughData, match=r"only 1 of your arm veh-opening matches .* need 2"):
        _run(openings, opening="veh", min_mine=2)


def test_opening_is_named_in_text_json_and_lua(openings):
    import json

    bo = _run(openings, opening="veh")
    assert "arm, opening veh, until" in render_text(bo)
    assert json.loads(to_json(bo))["opening"] == "veh"
    assert "-- buildorder geo on " in render_lua(bo, today="2031-10-01")
    assert ", arm, opening veh, 3 reference games" in render_lua(bo, today="2031-10-01")


def test_without_opening_the_output_is_unchanged(openings):
    import json

    bo = _run(openings)
    assert bo.opening is None and bo.reference_n == 6 and bo.mine_n == 3
    assert "opening" not in json.loads(to_json(bo))
    assert "opening" not in render_text(bo) and "opening" not in render_lua(bo, today="2031-10-01")
    assert set(bo.skipped["reference"]) == {"no_events", "no_faction", "other_faction"}


def test_an_unknown_unit_after_the_horizon_breaks_only_an_opening_run(openings):
    from barcoach.store import SchemaError

    raw = openings[1]
    ev = events_payload("p04", {1: ("armcom", TOP_ARM), 2: ("armcom", [])})
    ev["unitsCreated"].append({"teamID": 1, "frame": 30 * 900, "definitionID": 999})
    raw.write("p04", "events", ev)
    assert _run(openings).reference_n == 6
    with pytest.raises(SchemaError, match="unknown definitionID 999"):
        _run(openings, opening="veh")
