# tests/test_events.py
from __future__ import annotations

import pytest

from barcoach.events import MatchEvents
from barcoach.store import SchemaError
from tests.conftest import FULL_MATCH, SHORT_MATCH


def test_from_raw_indexes_the_match(fixture_raw):
    ev = MatchEvents.from_raw(fixture_raw, SHORT_MATCH)
    assert ev.game_id == SHORT_MATCH
    assert len(ev.teams) == 16
    assert ev.duration_frames > 0
    assert all(d["definitionID"] in ev.defs for d in fixture_raw.read(SHORT_MATCH, "events")["unitDefinitions"])
    # samples are per team and ascending
    for team in ev.teams:
        frames = [s.frame for s in ev.samples[team]]
        assert frames == sorted(frames)
        assert frames[0] == 0


def test_sample_at_returns_latest_sample_not_after_frame(fixture_raw):
    ev = MatchEvents.from_raw(fixture_raw, FULL_MATCH)
    team = ev.teams[0]
    s = ev.sample_at(team, 14400)   # 8:00, an exact sample frame
    assert s is not None and s.frame == 14400
    s = ev.sample_at(team, 14400 + 100)  # between samples → still 14400
    assert s is not None and s.frame == 14400
    assert s.ts["teamID"] == team
    assert s.ex is not None and s.ex["teamID"] == team


def test_sample_at_is_none_beyond_match_duration(fixture_raw):
    ev = MatchEvents.from_raw(fixture_raw, SHORT_MATCH)
    assert ev.duration_frames < 21600  # the short match ends before 12:00
    assert ev.sample_at(ev.teams[0], 21600) is None


def test_sample_at_is_none_at_or_after_team_death(fixture_raw):
    ev = MatchEvents.from_raw(fixture_raw, FULL_MATCH)
    team = ev.teams[0]
    ev.died_frame[team] = 9000          # pretend the team died at 5:00
    assert ev.sample_at(team, 8999) is not None
    assert ev.sample_at(team, 9000) is None
    assert ev.sample_at(team, 14400) is None


def test_sample_without_extra_stats_has_ex_none():
    match = {"id": "g", "durationFrameCount": 1000}
    events = {
        "gameID": "g",
        "unitDefinitions": [],
        "unitsCreated": [],
        "unitsKilled": [],
        "teamStats": [{"teamID": 1, "frame": 0}, {"teamID": 1, "frame": 450}],
        "extraStats": [{"teamID": 1, "frame": 0}],   # no entry at 450
        "teamDiedEvents": [],
    }
    ev = MatchEvents.from_payloads(match, events)
    assert ev.sample_at(1, 0).ex is not None
    assert ev.sample_at(1, 450).ex is None


def test_missing_required_key_fails_loudly(fixture_raw, tmp_path):
    from barcoach.raw import RawStore

    raw = RawStore(tmp_path)
    raw.write("x", "match", fixture_raw.read(SHORT_MATCH, "match"))
    ev = dict(fixture_raw.read(SHORT_MATCH, "events"))
    del ev["extraStats"]
    raw.write("x", "events", ev)
    with pytest.raises(SchemaError, match="extraStats"):
        MatchEvents.from_raw(raw, "x")


def test_earliest_death_frame_wins():
    match = {"id": "g", "durationFrameCount": 1000}
    events = {
        "gameID": "g", "unitDefinitions": [], "unitsCreated": [], "unitsKilled": [],
        "teamStats": [{"teamID": 1, "frame": 0}], "extraStats": [],
        "teamDiedEvents": [{"teamID": 1, "frame": 900}, {"teamID": 1, "frame": 600}],
    }
    ev = MatchEvents.from_payloads(match, events)
    assert ev.died_frame == {1: 600}


def test_mismatched_game_id_fails_loudly(fixture_raw, tmp_path):
    from barcoach.raw import RawStore

    raw = RawStore(tmp_path)
    raw.write("y", "match", fixture_raw.read(SHORT_MATCH, "match"))
    ev = dict(fixture_raw.read(SHORT_MATCH, "events"))
    ev["gameID"] = "zzz"
    raw.write("y", "events", ev)
    with pytest.raises(SchemaError, match="gameID"):
        MatchEvents.from_raw(raw, "y")


def test_sample_at_exact_duration_is_observable():
    match = {"id": "g", "durationFrameCount": 1000}
    events = {
        "gameID": "g", "unitDefinitions": [], "unitsCreated": [], "unitsKilled": [],
        "teamStats": [{"teamID": 1, "frame": 1000}], "extraStats": [],
        "teamDiedEvents": [],
    }
    ev = MatchEvents.from_payloads(match, events)
    assert ev.sample_at(1, 1000) is not None


def test_null_duration_fails_loudly(fixture_raw, tmp_path):
    from barcoach.raw import RawStore

    raw = RawStore(tmp_path)
    m = dict(fixture_raw.read(SHORT_MATCH, "match"))
    m["durationFrameCount"] = None
    raw.write("z", "match", m)
    raw.write("z", "events", fixture_raw.read(SHORT_MATCH, "events"))
    with pytest.raises(SchemaError, match="durationFrameCount"):
        MatchEvents.from_raw(raw, "z")


def test_created_and_killed_are_sorted_by_frame():
    match = {"id": "g", "durationFrameCount": 1000}
    events = {
        "gameID": "g",
        "unitDefinitions": [],
        "unitsCreated": [
            {"teamID": 1, "frame": 300},
            {"teamID": 1, "frame": 100},
            {"teamID": 1, "frame": 200},
        ],
        "unitsKilled": [{"frame": 50}, {"frame": 10}],
        "teamStats": [{"teamID": 1, "frame": 0}],
        "extraStats": [],
        "teamDiedEvents": [],
    }
    ev = MatchEvents.from_payloads(match, events)
    assert [e["frame"] for e in ev.created[1]] == [100, 200, 300]
    assert [e["frame"] for e in ev.killed] == [10, 50]


def test_ally_of_maps_every_team_to_its_ally_team(fixture_raw):
    ev = MatchEvents.from_raw(fixture_raw, FULL_MATCH)
    assert len(set(ev.ally_of.values())) == 2
    assert all(team in ev.ally_of for team in ev.teams)


def test_no_sample_before_first_frame_and_unknown_team():
    match = {"id": "g", "durationFrameCount": 1000}
    events = {
        "gameID": "g", "unitDefinitions": [], "unitsCreated": [], "unitsKilled": [],
        "teamStats": [{"teamID": 1, "frame": 450}], "extraStats": [],
        "teamDiedEvents": [],
    }
    ev = MatchEvents.from_payloads(match, events)
    assert ev.sample_at(1, 0) is None
    assert ev.sample_at(2, 0) is None
    assert ev.sample_at(1, 450) is not None


@pytest.mark.parametrize("bad", [34479.5, "34479", True, None])
def test_duration_frame_count_must_be_an_int(fixture_raw, bad):
    match = dict(fixture_raw.read(FULL_MATCH, "match"))
    match["durationFrameCount"] = bad
    with pytest.raises(SchemaError, match="durationFrameCount"):
        MatchEvents.from_payloads(match, fixture_raw.read(FULL_MATCH, "events"))
