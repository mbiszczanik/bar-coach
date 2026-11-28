from __future__ import annotations

import sqlite3

import pytest

from barcoach.metrics import MetricRow
from barcoach.store import SchemaError, Store
from tests.conftest import NON_8V8, PROCESSED_8V8, UNPROCESSED_8V8


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "t.db")
    yield s
    s.close()


def test_schema_is_created_and_idempotent(tmp_path):
    Store(tmp_path / "t.db").close()
    s = Store(tmp_path / "t.db")  # reopening must not fail on CREATE
    assert s.count_matches() == 0


def test_upsert_match_stores_metadata(store, user_matches):
    m = user_matches[0]
    store.upsert_match(m, events_available=False)
    row = store.match(PROCESSED_8V8)
    assert row["map"] == m["map"]
    assert row["gamemode"] == 3
    assert row["duration_ms"] == m["durationMs"]
    assert row["engine"] == m["engine"]
    assert row["game_version"] == m["gameVersion"]
    assert row["start_time"] == m["startTime"]
    assert row["events_available"] == 0


def test_upsert_match_is_idempotent_and_updates(store, user_matches):
    m = user_matches[0]
    store.upsert_match(m, events_available=False)
    store.upsert_match(m, events_available=True)
    assert store.count_matches() == 1
    assert store.match(PROCESSED_8V8)["events_available"] == 1


def test_avg_os_null_stays_null(store, user_matches):
    m = dict(user_matches[0])
    m["averageOS"] = None
    store.upsert_match(m, events_available=False)
    assert store.match(PROCESSED_8V8)["avg_os"] is None


def test_missing_required_key_fails_loudly(store, user_matches):
    m = dict(user_matches[0])
    del m["durationMs"]
    with pytest.raises(SchemaError, match="durationMs"):
        store.upsert_match(m, events_available=False)


def test_null_required_key_fails_loudly(store, user_matches):
    m = dict(user_matches[0])
    m["durationMs"] = None
    with pytest.raises(SchemaError, match="durationMs"):
        store.upsert_match(m, events_available=False)


def test_require_rejects_a_non_object_payload():
    from barcoach.store import _require

    with pytest.raises(SchemaError, match="not an object"):
        _require([], ("id",), "match")


def test_store_uses_wal(store):
    mode = store._db.execute("PRAGMA journal_mode").fetchone()[0]
    assert mode.lower() == "wal"


def test_mark_events_available(store, user_matches):
    store.upsert_match(user_matches[0], events_available=False)
    store.mark_events_available(PROCESSED_8V8)
    assert store.match(PROCESSED_8V8)["events_available"] == 1


def test_upsert_players_stores_all_sixteen(store, user_matches):
    m = user_matches[0]
    store.upsert_match(m, events_available=False)
    store.upsert_players(m)
    rows = store.players(PROCESSED_8V8)
    assert len(rows) == 16
    by_team = {r["team_id"]: r for r in rows}
    src = {p["teamID"]: p for p in m["players"]}
    for team_id, p in src.items():
        assert by_team[team_id]["user_id"] == p["userID"]
        assert by_team[team_id]["name"] == p["name"]
        assert by_team[team_id]["skill"] == p["skill"]
        assert by_team[team_id]["ally_team_id"] == p["allyTeamID"]


def test_won_resolved_from_ally_teams(store, user_matches):
    m = user_matches[0]
    store.upsert_match(m, events_available=False)
    store.upsert_players(m)
    won_by_ally = {a["allyTeamID"]: a["won"] for a in m["allyTeams"]}
    assert set(won_by_ally.values()) == {True, False}, "fixture must have a winner"
    for r in store.players(PROCESSED_8V8):
        assert r["won"] == (1 if won_by_ally[r["ally_team_id"]] else 0)


def test_won_is_null_when_ally_team_missing(store, user_matches):
    m = dict(user_matches[0])
    m["allyTeams"] = []
    store.upsert_match(m, events_available=False)
    store.upsert_players(m)
    assert all(r["won"] is None for r in store.players(PROCESSED_8V8))


def test_upsert_players_is_idempotent(store, user_matches):
    m = user_matches[0]
    store.upsert_match(m, events_available=False)
    m2 = dict(m)
    m2["allyTeams"] = []
    store.upsert_players(m2)
    store.upsert_players(m)
    rows = store.players(PROCESSED_8V8)
    assert len(rows) == 16
    assert all(r["won"] in (0, 1) for r in rows)


def test_player_missing_key_fails_loudly(store, user_matches):
    m = dict(user_matches[0])
    m["players"] = [dict(m["players"][0])]
    del m["players"][0]["allyTeamID"]
    store.upsert_match(m, events_available=False)
    with pytest.raises(SchemaError, match="allyTeamID"):
        store.upsert_players(m)


def test_failed_player_batch_is_rolled_back(tmp_path, user_matches):
    """A value that passes Python-level validation but that sqlite3 cannot
    bind (a dict) fails mid-batch, inside SQLite, after some rows have
    already been executed. If `upsert_players` didn't roll back on its own,
    those orphan rows would sit in an open transaction and get silently
    committed by the *next* unrelated write on the same connection, so we
    perform one right after the failure, on the same `store`, before ever
    closing it, to prove the batch was actually rolled back and not just
    left uncommitted.
    """
    path = tmp_path / "t.db"
    store = Store(path)
    m0 = dict(user_matches[0])
    m0["players"] = [dict(p) for p in m0["players"]]
    m0["players"][10]["name"] = {"unbindable": True}
    store.upsert_match(m0, events_available=False)
    with pytest.raises(sqlite3.Error):
        store.upsert_players(m0)

    # Unrelated successful write on the SAME connection: if the failed
    # batch above left orphan rows in an open transaction, this commit
    # would sweep them in too.
    store.upsert_match(user_matches[1], events_available=False)
    assert store.players(PROCESSED_8V8) == []

    store.close()
    reopened = Store(path)
    assert reopened.players(PROCESSED_8V8) == []
    assert reopened.count_matches() == 2
    reopened.close()


def test_players_before_match_raises(store, user_matches):
    m = user_matches[0]
    with pytest.raises(sqlite3.IntegrityError):
        store.upsert_players(m)


def test_player_null_key_fails_loudly(store, user_matches):
    m = dict(user_matches[0])
    m["players"] = [dict(p) for p in m["players"]]
    m["players"][3]["userID"] = None
    store.upsert_match(m, events_available=False)
    with pytest.raises(SchemaError, match="userID"):
        store.upsert_players(m)
    assert store.players(PROCESSED_8V8) == []


def _seed_match(store, user_matches):
    m = user_matches[0]
    store.upsert_match(m, events_available=True)
    store.upsert_players(m)
    return m["id"]


def test_replace_match_metrics_writes_rows_roles_and_version(store, user_matches):
    gid = _seed_match(store, user_matches)
    rows = [MetricRow(1, 300, "metal_produced", 10.0), MetricRow(1, 300, "trade_ratio", None), MetricRow(2, 300, "metal_produced", 20.0)]
    store.replace_match_metrics(gid, rows, roles={1: "ECO", 2: None}, shares={1: 0.1, 2: None}, version=1, computed_at="2031-09-19T00:00:00Z")
    got = store.metrics(gid)
    assert {(r["team_id"], r["checkpoint_s"], r["name"]): r["value"] for r in got} == {
        (1, 300, "metal_produced"): 10.0, (1, 300, "trade_ratio"): None, (2, 300, "metal_produced"): 20.0}
    roles = {r["team_id"]: (r["role"], r["military_share"]) for r in store.roles(gid)}
    assert roles == {1: ("ECO", 0.1), 2: (None, None)}
    assert store.metrics_version(gid) == 1


def test_replace_match_metrics_replaces_not_appends(store, user_matches):
    gid = _seed_match(store, user_matches)
    store.replace_match_metrics(gid, [MetricRow(1, 300, "a", 1.0), MetricRow(1, 300, "b", 2.0)], roles={1: "ECO"}, shares={1: 0.1}, version=1, computed_at="t")
    store.replace_match_metrics(gid, [MetricRow(1, 300, "a", 5.0)], roles={1: "FRONT"}, shares={1: 0.9}, version=2, computed_at="t2")
    assert [(r["name"], r["value"]) for r in store.metrics(gid)] == [("a", 5.0)]
    assert store.roles(gid)[0]["role"] == "FRONT"
    assert store.metrics_version(gid) == 2


def test_replace_match_metrics_is_atomic(store, user_matches):
    import sqlite3

    gid = _seed_match(store, user_matches)
    store.replace_match_metrics(gid, [MetricRow(1, 300, "a", 1.0)], roles={1: "ECO"}, shares={1: 0.1}, version=1, computed_at="t")
    bad = [MetricRow(1, 300, "a", 2.0), MetricRow(1, 300, "b", {"unbindable": True})]  # second row fails to bind
    with pytest.raises(sqlite3.Error):
        store.replace_match_metrics(gid, bad, roles={1: "ECO"}, shares={1: 0.1}, version=2, computed_at="t")
    assert [(r["name"], r["value"]) for r in store.metrics(gid)] == [("a", 1.0)]   # old rows intact
    assert store.metrics_version(gid) == 1


def test_games_needing_metrics(store, user_matches):
    gid = _seed_match(store, user_matches)
    other = dict(user_matches[1]); store.upsert_match(other, events_available=False); store.upsert_players(other)
    assert store.games_needing_metrics(version=1) == [gid]                 # only matches with events
    store.replace_match_metrics(gid, [], roles={}, shares={}, version=1, computed_at="t")
    assert store.games_needing_metrics(version=1) == []
    assert store.games_needing_metrics(version=2) == [gid]                 # stale version → recompute
    assert store.games_with_events() == [gid]


def test_metrics_filtered_by_team(store, user_matches):
    gid = _seed_match(store, user_matches)
    store.replace_match_metrics(gid, [MetricRow(1, 300, "a", 1.0), MetricRow(2, 300, "a", 2.0)], roles={}, shares={}, version=1, computed_at="t")
    assert [r["value"] for r in store.metrics(gid, team_id=2)] == [2.0]


def test_metrics_for_unknown_game_fail_fk(store):
    with pytest.raises(sqlite3.IntegrityError):
        store.replace_match_metrics("nope", [], roles={}, shares={}, version=1, computed_at="t")
    assert store.metrics_version("nope") is None


def test_my_matches_lists_newest_first_with_role_and_result(store, user_matches):
    # user 1017 (== cfg.user_id in conftest) plays in all three fixture
    # matches; newest->oldest by startTime is efd9cf45, 77aef35f, 23fd65c4.
    me = 1017
    for m in user_matches:
        store.upsert_match(m, events_available=(m["id"] == PROCESSED_8V8))
        store.upsert_players(m)
    teams = sorted({p["teamID"] for p in next(m for m in user_matches if m["id"] == PROCESSED_8V8)["players"]})
    store.replace_match_metrics(
        PROCESSED_8V8, [],
        roles={t: ("ECO" if t == 0 else "FRONT") for t in teams},
        shares={t: (0.1 if t == 0 else 0.9) for t in teams},
        version=1, computed_at="t",
    )
    rows = store.my_matches(me, limit=10)
    ids = [r["game_id"] for r in rows]
    assert ids == [UNPROCESSED_8V8, PROCESSED_8V8, NON_8V8]
    assert all(
        k in rows[0].keys()
        for k in ("game_id", "start_time", "map", "gamemode", "duration_ms", "events_available",
                   "team_id", "won", "role", "metrics_version")
    )
    by_id = {r["game_id"]: r for r in rows}
    processed = by_id[PROCESSED_8V8]
    assert processed["team_id"] == 0     # user 1017's teamID in this match
    assert processed["role"] == "ECO"
    assert processed["metrics_version"] == 1
    assert processed["won"] == 1         # allyTeam 0 (theirs) won this match
    for gid in (UNPROCESSED_8V8, NON_8V8):
        assert by_id[gid]["role"] is None
        assert by_id[gid]["metrics_version"] is None
    assert store.my_matches(999999999, limit=10) == []


def test_my_matches_respects_limit(store, user_matches):
    me = 1017
    for m in user_matches:
        store.upsert_match(m, events_available=False)
        store.upsert_players(m)
    assert len(store.my_matches(me, limit=1)) == 1
    assert len(store.my_matches(me, limit=2)) == 2


def test_my_team_returns_team_id_or_none(store, user_matches):
    m = user_matches[0]
    store.upsert_match(m, events_available=False)
    store.upsert_players(m)
    p = m["players"][4]
    assert store.my_team(m["id"], p["userID"]) == p["teamID"]
    assert store.my_team(m["id"], 999999999) is None


def test_match_metrics_wide_returns_nested_dict(store, user_matches):
    gid = _seed_match(store, user_matches)
    store.replace_match_metrics(
        gid,
        [MetricRow(1, 300, "a", 1.0), MetricRow(1, 480, "a", 2.0), MetricRow(2, 300, "a", None)],
        roles={1: "ECO", 2: "FRONT"}, shares={1: 0.1, 2: 0.9}, version=1, computed_at="t",
    )
    wide = store.match_metrics_wide(gid)
    assert wide == {1: {300: {"a": 1.0}, 480: {"a": 2.0}}, 2: {300: {"a": None}}}


def test_normalize_spot():
    from barcoach.store import normalize_spot

    assert normalize_spot(None) is None
    assert normalize_spot("   ") is None
    assert normalize_spot("Front") == "front"
    assert normalize_spot("  Second   Front ") == "second front"
    assert normalize_spot("Geo sea") == "geo sea"


def test_upsert_players_stores_normalised_spot(store, fixture_raw):
    from tests.conftest import FULL_MATCH, MY_USER_ID

    m = fixture_raw.read(FULL_MATCH, "match")
    store.upsert_match(m, events_available=True)
    store.upsert_players(m)
    rows = store.players(FULL_MATCH)
    assert len(rows) == 16
    assert all(r["spot"] is not None and r["start_spot"] is not None for r in rows)
    me = next(r for r in rows if r["user_id"] == MY_USER_ID)
    assert me["spot"] == "front" and me["start_spot"].startswith("P")
    assert {r["spot"] for r in rows} == {"front", "second front", "geo", "geo sea", "pond", "tech", "air", "beach sea"}


def test_spot_is_null_without_teams_and_normalised_with_them(store, user_matches):
    m = dict(user_matches[0])
    m.pop("teams", None)
    store.upsert_match(m, events_available=False)
    store.upsert_players(m)
    assert all(r["spot"] is None and r["start_spot"] is None for r in store.players(m["id"]))
    team = m["players"][0]["teamID"]
    m["teams"] = [{"teamID": team, "startSpot": "P3", "startSpotLabel": "  Second   Front "}]
    store.upsert_players(m)
    r = next(r for r in store.players(m["id"]) if r["team_id"] == team)
    assert r["spot"] == "second front" and r["start_spot"] == "P3"
    other = next(r for r in store.players(m["id"]) if r["team_id"] != team)
    assert other["spot"] is None
    label_team = other["team_id"]
    m["teams"].append({"teamID": label_team, "startSpot": "P7"})
    store.upsert_players(m)
    labeled = next(r for r in store.players(m["id"]) if r["team_id"] == label_team)
    assert labeled["spot"] is None and labeled["start_spot"] == "P7"


def test_store_adds_spot_columns_to_an_older_db(tmp_path):
    old = """
    CREATE TABLE match (
        game_id TEXT PRIMARY KEY, map TEXT NOT NULL, gamemode INTEGER NOT NULL,
        start_time TEXT NOT NULL, duration_ms INTEGER NOT NULL, engine TEXT NOT NULL,
        game_version TEXT NOT NULL, avg_os REAL, events_available INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE player (
        game_id TEXT NOT NULL REFERENCES match(game_id), team_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL, name TEXT NOT NULL, skill REAL, skill_uncertainty REAL,
        ally_team_id INTEGER NOT NULL, won INTEGER, PRIMARY KEY (game_id, team_id)
    );
    """
    path = tmp_path / "old.db"
    c = sqlite3.connect(path)
    c.executescript(old)
    c.close()
    for _ in range(2):   # migration is idempotent
        with Store(path) as s:
            cols = {r["name"] for r in s._db.execute("PRAGMA table_info(player)")}
            assert {"start_spot", "spot"} <= cols


def test_my_matches_includes_spot(store, fixture_raw):
    from tests.conftest import FULL_MATCH, MY_USER_ID

    m = fixture_raw.read(FULL_MATCH, "match")
    store.upsert_match(m, events_available=True)
    store.upsert_players(m)
    rows = store.my_matches(MY_USER_ID, limit=5)
    assert rows[0]["game_id"] == FULL_MATCH and rows[0]["spot"] == "front"


def test_replace_match_metrics_writes_and_replaces_milestones(store, user_matches):
    from barcoach.milestones import MilestoneRow

    gid = _seed_match(store, user_matches)
    kw = dict(roles={1: "ECO"}, shares={1: 0.1}, version=3, computed_at="t")
    store.replace_match_metrics(gid, [], milestones=[MilestoneRow(1, "t1_geo", 150.0), MilestoneRow(2, "t2_lab", 400.0)], **kw)
    assert [(r["team_id"], r["milestone_id"], r["at_s"]) for r in store.milestones(gid)] == [(1, "t1_geo", 150.0), (2, "t2_lab", 400.0)]
    assert [r["milestone_id"] for r in store.milestones(gid, 2)] == ["t2_lab"]
    store.replace_match_metrics(gid, [], milestones=[MilestoneRow(1, "adv_geo", 380.0)], **kw)
    assert [r["milestone_id"] for r in store.milestones(gid)] == ["adv_geo"]
    store.replace_match_metrics(gid, [], **kw)                 # no milestones given -> none kept
    assert store.milestones(gid) == []


def test_milestone_stats_top_quartile_median_and_hit_rate(store, user_matches):
    from barcoach.milestones import MilestoneRow

    base = user_matches[0]
    me = base["players"][0]["userID"]

    def seed(gid, teams):
        """teams: {team_id: (user_id, skill, spot, {milestone: at_s})}"""
        m = dict(base, id=gid, players=[
            dict(base["players"][0], teamID=t, userID=u, skill=sk, allyTeamID=t % 2) for t, (u, sk, _, _) in teams.items()
        ], teams=[{"teamID": t, "startSpot": f"P{t}", "startSpotLabel": sp} for t, (_, _, sp, _) in teams.items()])
        store.upsert_match(m, events_available=True)
        store.upsert_players(m)
        rows = [MilestoneRow(t, mid, at) for t, (_, _, _, ms) in teams.items() for mid, at in ms.items()]
        store.replace_match_metrics(gid, [], roles={}, shares={}, version=3, computed_at="t", milestones=rows)

    seed("g1", {1: (me, 20.0, "Geo", {"t1_geo": 1.0}),          # the user: excluded everywhere
                2: (201, 40.0, "Geo", {"t1_geo": 100.0, "t2_lab": 400.0}),
                3: (202, 10.0, "Geo", {"t1_geo": 999.0})})       # low skill: outside the top quartile
    seed("g2", {1: (203, 35.0, "geo", {"t1_geo": 120.0}),
                2: (204, 30.0, "Geo", {}),
                3: (205, 45.0, "Front", {"t1_geo": 5.0})})       # other spot
    seed("g3", {1: (206, 50.0, "Geo", {"t1_geo": 140.0, "t2_lab": 500.0})})
    store._db.execute("UPDATE match_metrics SET version = 2 WHERE game_id = 'g3'")   # stale version: out
    store._db.commit()

    stats = store.milestone_stats(base["map"], "geo", version=3, exclude_user=me, min_skill_quantile=0.5)
    # cohort skills (the user excluded, g3 stale): 40, 10, 35, 30 -> nearest-rank q=0.5 cut = 30 -> top = 40, 35, 30
    assert stats["t1_geo"] == (110.0, 2, 3)                   # median of 100, 120; 2 of 3 hit
    assert stats["t2_lab"] == (400.0, 1, 3)
    assert stats["adv_geo"] == (None, 0, 3)                   # true zero: no top-cohort team reached it
    from barcoach.milestones import MILESTONE_IDS

    assert set(stats) == set(MILESTONE_IDS)                   # every catalogue id is present
    assert store.milestone_stats(base["map"], "nowhere", version=3, exclude_user=me) == {}

    # a variant filter narrows the top cohort before medians and n_cohort are taken;
    # a top team with no milestone rows at all is seen as {} (g2 team 2)
    seen: list[dict] = []
    lab = store.milestone_stats(base["map"], "geo", version=3, exclude_user=me, min_skill_quantile=0.5,
                                team_filter=lambda m: seen.append(m) or "t2_lab" in m)
    assert {} in seen and len(seen) == 3
    assert lab["t1_geo"] == (100.0, 1, 1) and lab["t2_lab"] == (400.0, 1, 1)
    no_lab = store.milestone_stats(base["map"], "geo", version=3, exclude_user=me, min_skill_quantile=0.5,
                                   team_filter=lambda m: "t2_lab" not in m)
    assert no_lab["t1_geo"] == (120.0, 1, 2)
    assert store.milestone_stats(base["map"], "geo", version=3, exclude_user=me, min_skill_quantile=0.5,
                                 team_filter=lambda m: False) == {}             # no top team on that line


def test_milestone_stats_rejects_invalid_quantile(store, user_matches):
    gid = _seed_match(store, user_matches)
    for bad in (0, -0.1, 1.0001, 2):
        with pytest.raises(ValueError):
            store.milestone_stats(user_matches[0]["map"], "geo", version=1, exclude_user=1, min_skill_quantile=bad)
    store.milestone_stats(user_matches[0]["map"], "geo", version=1, exclude_user=1, min_skill_quantile=1.0)  # boundary ok


def test_milestone_stats_quantile_guard_avoids_float_rounding_error(store, user_matches):
    """0.28 * 25 == 7.000000000000001 in float -- a naive ceil() would round
    that up to 8 and drop one team from the top cohort. round(..., 9) first
    keeps the rank at 7 (nearest-rank index 6), so 25 - 6 = 19 teams qualify."""
    base = user_matches[0]
    for skill in range(1, 26):
        gid = f"gq{skill}"
        m = dict(
            base, id=gid,
            players=[dict(base["players"][0], teamID=1, userID=5000 + skill, skill=float(skill), allyTeamID=0)],
            teams=[{"teamID": 1, "startSpot": "P1", "startSpotLabel": "Geo"}],
        )
        store.upsert_match(m, events_available=True)
        store.upsert_players(m)
        store.replace_match_metrics(gid, [], roles={}, shares={}, version=3, computed_at="t")
    stats = store.milestone_stats(base["map"], "geo", version=3, exclude_user=base["players"][0]["userID"], min_skill_quantile=0.28)
    assert stats["t1_geo"][2] == 19                            # n_cohort: teams with skill >= 7.0 (7..25)


def test_milestone_stats_edge_cases(store, user_matches):
    from barcoach.milestones import MILESTONE_IDS, MilestoneRow

    base = user_matches[0]
    me = base["players"][0]["userID"]

    def seed(gid, teams, spot):
        """teams: {team_id: (user_id, skill, {milestone: at_s})}"""
        m = dict(base, id=gid, players=[
            dict(base["players"][0], teamID=t, userID=u, skill=sk, allyTeamID=t % 2) for t, (u, sk, _) in teams.items()
        ], teams=[{"teamID": t, "startSpot": f"P{t}", "startSpotLabel": spot} for t in teams])
        store.upsert_match(m, events_available=True)
        store.upsert_players(m)
        rows = [MilestoneRow(t, mid, at) for t, (_, _, ms) in teams.items() for mid, at in ms.items()]
        store.replace_match_metrics(gid, [], roles={}, shares={}, version=3, computed_at="t", milestones=rows)

    # n=1: the lone team on this spot is its own top cohort.
    seed("e1", {1: (301, 25.0, {"t1_geo": 50.0})}, "solo")
    stats = store.milestone_stats(base["map"], "solo", version=3, exclude_user=me)
    assert set(stats) == set(MILESTONE_IDS)
    assert stats["t1_geo"] == (50.0, 1, 1)
    assert stats["t2_lab"] == (None, 0, 1)

    # every skill null on this spot -> no cohort at all
    seed("e2", {1: (302, None, {"t1_geo": 10.0})}, "nullskill")
    assert store.milestone_stats(base["map"], "nullskill", version=3, exclude_user=me) == {}

    # a null-skill team is excluded from the cohort even when it has milestone rows
    seed("e3", {1: (303, 60.0, {"t1_geo": 5.0}), 2: (304, None, {"t1_geo": 1.0})}, "mixed")
    stats = store.milestone_stats(base["map"], "mixed", version=3, exclude_user=me)
    assert stats["t1_geo"] == (5.0, 1, 1)


def test_spot_metrics_wide_spans_matches_and_excludes_user(store, user_matches):
    from barcoach.store import normalize_spot

    def seed(gid, label_by_team, value_by_team):
        m = dict(user_matches[0])
        m["id"] = gid
        m["teams"] = [{"teamID": t, "startSpot": "P1", "startSpotLabel": lbl} for t, lbl in label_by_team.items()]
        store.upsert_match(m, events_available=True)
        store.upsert_players(m)
        rows = [MetricRow(t, 300, "a", v) for t, v in value_by_team.items()]
        store.replace_match_metrics(gid, rows, roles={t: "ECO" for t in value_by_team}, shares={t: .1 for t in value_by_team}, version=2, computed_at="t")

    ps = user_matches[0]["players"]
    t0, t1, t2 = ps[0]["teamID"], ps[1]["teamID"], ps[2]["teamID"]
    seed("g1", {t0: "Geo", t1: "Geo", t2: "Front"}, {t0: 1.0, t1: 2.0, t2: 3.0})
    seed("g2", {t0: "geo", t1: "Tech", t2: "Geo"}, {t0: 4.0, t1: 5.0, t2: 6.0})
    wide = store.spot_metrics_wide(user_matches[0]["map"], normalize_spot("Geo"), exclude_user=ps[0]["userID"])
    assert set(wide) == {("g1", t1), ("g2", t2)}
    assert wide[("g1", t1)] == {300: {"a": 2.0}}
    assert store.spot_metrics_wide("other map", "geo", exclude_user=0) == {}


def _seed_position(store, base, gid, teams, *, version=4, metrics=()):
    """teams: {team_id: (user_id, skill, uncertainty, ally, spot, won)}; metrics: MetricRow list."""
    m = dict(base, id=gid,
             players=[dict(base["players"][0], teamID=t, userID=u, skill=sk, skillUncertainty=unc, allyTeamID=al)
                      for t, (u, sk, unc, al, _, _) in teams.items()],
             teams=[{"teamID": t, "startSpot": f"P{t}", "startSpotLabel": sp} for t, (_, _, _, _, sp, _) in teams.items()],
             allyTeams=[{"allyTeamID": al, "won": w} for _, (_, _, _, al, _, w) in teams.items()])
    store.upsert_match(m, events_available=True)
    store.upsert_players(m)
    store.replace_match_metrics(gid, list(metrics), roles={}, shares={}, version=version, computed_at="t")


def test_position_groups_teams_and_version_filter(store, user_matches):
    from barcoach.metrics import MetricRow

    base = user_matches[0]
    _seed_position(store, base, "g1", {1: (11, 30.0, 3.0, 0, "Geo", True), 2: (12, 20.0, 4.0, 1, "geo", False),
                                       3: (13, 25.0, 3.5, 0, None, True)},
                   metrics=[MetricRow(1, 300, "metal_produced", 900.0)])
    _seed_position(store, base, "g2", {1: (14, 30.0, 3.0, 0, "Front", True)}, version=3)
    assert store.position_groups(4) == [(base["map"], "geo")]
    teams = store.position_teams(base["map"], "geo", version=4)
    assert sorted((r["game_id"], r["team_id"], r["ally_team_id"], r["skill"], r["skill_uncertainty"], r["won"]) for r in teams) == [
        ("g1", 1, 0, 30.0, 3.0, 1), ("g1", 2, 1, 20.0, 4.0, 0)]
    assert store.position_teams(base["map"], "front", version=4) == []           # g2 is stale (v3)
    wide = store.spot_metrics_wide(base["map"], "geo", exclude_user=None, version=4)
    assert wide == {("g1", 1): {300: {"metal_produced": 900.0}}}
    assert store.spot_metrics_wide(base["map"], "geo", exclude_user=11, version=4) == {}
    assert store.spot_metrics_wide(base["map"], "geo", exclude_user=None, version=3) == {}


def test_uncertainty_cut_nearest_rank(store, user_matches):
    base = user_matches[0]
    assert store.uncertainty_cut(0.9) is None                                    # empty database
    _seed_position(store, base, "g1", {t: (100 + t, 20.0, float(t), t % 2, "Geo", None) for t in range(1, 11)})
    # 10 values 1..10 (plus none from other matches): nearest rank ceil(0.9 * 10) = 9 -> 9.0
    assert store.uncertainty_cut(0.9) == 9.0
    assert store.uncertainty_cut(1.0) == 10.0


class _Sig:
    """Duck-typed stand-in for explore.Signal (the store must not import explore)."""

    def __init__(self, map_name, spot, checkpoint_s, metric, verdict="no_signal", concordance=0.5):
        self.map_name, self.spot, self.checkpoint_s, self.metric = map_name, spot, checkpoint_s, metric
        self.n_pairs, self.concordance, self.ci_lo, self.ci_hi, self.p, self.q = 40, concordance, 0.4, 0.6, 0.9, 0.95
        self.win_n, self.win_concordance, self.win_p, self.direction, self.verdict = 40, 0.5, 1.0, 1, verdict


def test_metric_signals_round_trip_and_partial_replace(store):
    assert store.metric_signal_versions() == set()
    store.replace_metric_signals([("M", "geo"), ("M", "front")],
                                 [_Sig("M", "geo", 300, "a"), _Sig("M", "geo", 480, "a"), _Sig("M", "front", 300, "a")],
                                 version=4, computed_at="t1")
    store.replace_metric_signals([("M", "geo")], [_Sig("M", "geo", 300, "b", verdict="tracks_skill", concordance=0.7)],
                                 version=4, computed_at="t2")
    geo = store.metric_signals("M", "geo")
    assert [(r["checkpoint_s"], r["metric"], r["verdict"], r["concordance"], r["computed_at"]) for r in geo] == [
        (300, "b", "tracks_skill", 0.7, "t2")]
    assert [r["metric"] for r in store.metric_signals("M", "front")] == ["a"]   # other group untouched
    assert set(geo[0].keys()) >= {"map_name", "spot", "checkpoint_s", "metric", "n_pairs", "concordance", "ci_lo",
                                  "ci_hi", "p", "q", "win_n", "win_concordance", "win_p", "direction", "verdict",
                                  "metrics_version", "computed_at"}
    assert store.metric_signal_versions() == {4}


def test_replace_metric_signals_groups_none_wipes_orphaned_group(store):
    # "front" has stale v4 rows with no matches left at v5 -- a full explore
    # run (groups=None) must clear it, not just leave it forever at {4, 5}.
    store.replace_metric_signals([("M", "geo"), ("M", "front")],
                                 [_Sig("M", "geo", 300, "a"), _Sig("M", "front", 300, "a")],
                                 version=4, computed_at="t1")
    store.replace_metric_signals(None, [_Sig("M", "geo", 300, "b", verdict="tracks_skill", concordance=0.7)],
                                 version=5, computed_at="t2")
    assert [r["metric"] for r in store.metric_signals("M", "geo")] == ["b"]
    assert store.metric_signals("M", "front") == []
    assert store.metric_signal_versions() == {5}


def test_replace_metric_signals_raises_when_signal_outside_groups(store):
    store.replace_metric_signals([("M", "geo")], [_Sig("M", "geo", 300, "a")], version=4, computed_at="t1")
    with pytest.raises(ValueError):
        store.replace_metric_signals([("M", "geo")],
                                     [_Sig("M", "geo", 300, "b"), _Sig("M", "front", 300, "b")],
                                     version=4, computed_at="t2")
    # rejected before touching the database: the pre-existing row is untouched
    assert [r["metric"] for r in store.metric_signals("M", "geo")] == ["a"]
    assert store.metric_signals("M", "front") == []


def _seed_mine(store, base, gid, start, *, spot="Geo", version=4, me=1001, map_name=None):
    """One match: `me` on team 1 (ally 0), another player on team 2 (ally 1), both on `spot`.

    `map_name=None` keeps `base`'s map; otherwise it overrides "map" in the match dict.
    """
    m = dict(base, id=gid, startTime=start,
             players=[dict(base["players"][0], teamID=1, userID=me, allyTeamID=0),
                      dict(base["players"][0], teamID=2, userID=778, allyTeamID=1)],
             teams=[{"teamID": t, "startSpot": f"P{t}", "startSpotLabel": spot} for t in (1, 2)],
             allyTeams=[{"allyTeamID": 0, "won": True}, {"allyTeamID": 1, "won": False}])
    if map_name is not None:
        m["map"] = map_name
    store.upsert_match(m, events_available=True)
    store.upsert_players(m)
    store.replace_match_metrics(gid, [], roles={}, shares={}, version=version, computed_at="t")


def test_my_positions_counts_current_version_and_known_spot_only(store, user_matches):
    base = user_matches[0]
    for i in range(3):
        _seed_mine(store, base, f"geo{i}", f"2031-09-0{i + 1}T18:00:00Z")
    _seed_mine(store, base, "geo-old", "2031-08-01T18:00:00Z", version=3)          # stale version
    for i in range(2):
        _seed_mine(store, base, f"front{i}", f"2031-09-1{i}T18:00:00Z", spot="Front")
    _seed_mine(store, base, "nospot", "2031-09-20T18:00:00Z", spot=None)           # unknown position
    _seed_mine(store, base, "other", "2031-09-21T18:00:00Z", me=999)               # not the user's match
    _seed_mine(store, base, "other-map", "2031-09-22T18:00:00Z", map_name="A Map")  # different map
    assert store.my_positions(1001, version=4, min_matches=1) == [
        ("A Map", "geo", 1), (base["map"], "geo", 3), (base["map"], "front", 2)]
    assert store.my_positions(1001, version=4, min_matches=3) == [(base["map"], "geo", 3)]
    assert store.my_positions(1001, version=5, min_matches=1) == []


def test_my_position_matches_newest_first_with_limit(store, user_matches):
    base = user_matches[0]
    for gid, start in (("a", "2031-09-01T18:00:00Z"), ("c", "2031-09-03T18:00:00Z"), ("b", "2031-09-02T18:00:00Z")):
        _seed_mine(store, base, gid, start)
    _seed_mine(store, base, "stale", "2031-09-04T18:00:00Z", version=3)
    _seed_mine(store, base, "other-map", "2031-09-05T18:00:00Z", map_name="A Map")  # newer, but different map
    rows = store.my_position_matches(1001, base["map"], "geo", version=4, limit=2)
    assert [(r["game_id"], r["team_id"], r["start_time"]) for r in rows] == [
        ("c", 1, "2031-09-03T18:00:00Z"), ("b", 1, "2031-09-02T18:00:00Z")]
    assert [r["game_id"] for r in store.my_position_matches(1001, base["map"], "geo", version=4, limit=40)] == ["c", "b", "a"]
    assert [r["game_id"] for r in store.my_position_matches(1001, base["map"], "geo", version=4, limit=None)] == ["c", "b", "a"]


def test_upsert_match_stores_duration_frames(store, user_matches):
    m = user_matches[0]
    store.upsert_match(m, events_available=False)
    assert store.match(PROCESSED_8V8)["duration_frames"] == m["durationFrameCount"]


def test_duration_frames_absent_is_null(store, user_matches):
    m = dict(user_matches[0])
    del m["durationFrameCount"]
    store.upsert_match(m, events_available=False)
    assert store.match(PROCESSED_8V8)["duration_frames"] is None


@pytest.mark.parametrize("bad", ["55472", 55472.5, True])
def test_duration_frames_not_an_int_fails_loudly(store, user_matches, bad):
    m = dict(user_matches[0])
    m["durationFrameCount"] = bad
    with pytest.raises(SchemaError, match="durationFrameCount"):
        store.upsert_match(m, events_available=False)


def test_upsert_match_backfills_duration_frames(store, user_matches):
    m = dict(user_matches[0])
    del m["durationFrameCount"]
    store.upsert_match(m, events_available=False)
    store.upsert_match(user_matches[0], events_available=False)
    assert store.match(PROCESSED_8V8)["duration_frames"] == user_matches[0]["durationFrameCount"]


def test_store_adds_duration_frames_to_an_older_db(tmp_path):
    old = """
    CREATE TABLE match (
        game_id TEXT PRIMARY KEY, map TEXT NOT NULL, gamemode INTEGER NOT NULL,
        start_time TEXT NOT NULL, duration_ms INTEGER NOT NULL, engine TEXT NOT NULL,
        game_version TEXT NOT NULL, avg_os REAL, events_available INTEGER NOT NULL DEFAULT 0
    );
    INSERT INTO match VALUES ('g', 'm', 3, 't', 1, 'e', 'v', NULL, 0);
    """
    path = tmp_path / "old.db"
    c = sqlite3.connect(path)
    c.executescript(old)
    c.close()
    for _ in range(2):   # migration is idempotent
        with Store(path) as s:
            cols = {r["name"] for r in s._db.execute("PRAGMA table_info(match)")}
            assert "duration_frames" in cols
            assert s.match("g")["duration_frames"] is None


def test_top_position_teams_is_the_milestone_stats_cohort(store, user_matches):
    base = user_matches[0]
    me = base["players"][0]["userID"]

    def seed(gid, teams, version=3):
        """teams: {team_id: (user_id, skill, spot label)}"""
        m = dict(base, id=gid, players=[
            dict(base["players"][0], teamID=t, userID=u, skill=sk, allyTeamID=t % 2) for t, (u, sk, _) in teams.items()
        ], teams=[{"teamID": t, "startSpot": f"P{t}", "startSpotLabel": sp} for t, (_, _, sp) in teams.items()])
        store.upsert_match(m, events_available=True)
        store.upsert_players(m)
        store.replace_match_metrics(gid, [], roles={}, shares={}, version=version, computed_at="t")

    seed("g1", {1: (me, 99.0, "Geo"), 2: (201, 10.0, "Geo"), 3: (202, None, "Geo")})
    seed("g2", {1: (203, 20.0, "geo"), 2: (204, 30.0, "Geo"), 3: (205, 45.0, "Front")})
    seed("g3", {1: (206, 50.0, "Geo")}, version=2)                     # stale version: out
    cut, rows = store.top_position_teams(base["map"], "geo", version=3, exclude_user=me)
    # skills 10, 20, 30 (the user, the null skill, Front and the stale match left out): nearest-rank 0.75 -> 30
    assert cut == 30.0
    assert [(r["game_id"], r["team_id"], r["skill"], r["user_id"]) for r in rows] == [("g2", 2, 30.0, 204)]
    cut, rows = store.top_position_teams(base["map"], "geo", version=3, exclude_user=me, quantile=0.5)
    assert cut == 20.0 and sorted((r["game_id"], r["team_id"]) for r in rows) == [("g2", 1), ("g2", 2)]
    assert store.top_position_teams(base["map"], "nowhere", version=3, exclude_user=me) == (None, [])
    for bad in (0, -0.1, 1.0001):
        with pytest.raises(ValueError):
            store.top_position_teams(base["map"], "geo", version=3, exclude_user=me, quantile=bad)


def test_teams_with_milestone(store, user_matches):
    from barcoach.milestones import MilestoneRow

    base = user_matches[0]
    m = dict(base, id="g1", players=[
        dict(base["players"][0], teamID=t, userID=200 + t, allyTeamID=t % 2) for t in (1, 2, 3)
    ], teams=[{"teamID": t, "startSpot": f"P{t}", "startSpotLabel": sp} for t, sp in ((1, "Geo"), (2, "Geo"), (3, "Front"))])
    store.upsert_match(m, events_available=True)
    store.upsert_players(m)
    store.replace_match_metrics("g1", [], roles={}, shares={}, version=3, computed_at="t", milestones=[
        MilestoneRow(1, "t2_con_received", 300.0), MilestoneRow(2, "t2_lab", 400.0), MilestoneRow(3, "t2_con_received", 310.0)])
    assert store.teams_with_milestone(base["map"], "geo", "t2_con_received") == {("g1", 1)}
    assert store.teams_with_milestone(base["map"], "geo", "t2_lab") == {("g1", 2)}
    assert store.teams_with_milestone("Other map", "geo", "t2_con_received") == set()
