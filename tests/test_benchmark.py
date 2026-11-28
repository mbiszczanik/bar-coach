from __future__ import annotations

import pytest

from barcoach.benchmark import (
    DIRECTION,
    FINDINGS_EXCLUDED,
    MIN_METAL_PRODUCED,
    BenchRow,
    MatchBenchmark,
    _rank,
    benchmark_match,
    pct_distance,
    percentile,
    top_findings,
)
from barcoach.compute import compute_all
from barcoach.metrics import CHECKPOINTS_S, METRIC_NAMES
from barcoach.store import Store
from tests.conftest import FULL_MATCH, MY_USER_ID, SHORT_MATCH


def test_every_metric_has_a_direction():
    assert set(DIRECTION) == set(METRIC_NAMES)
    assert set(DIRECTION.values()) <= {-1, 0, 1}
    assert DIRECTION["commander_died_s"] == 0 and DIRECTION["commander_selfd_s"] == 0
    assert {"commander_selfd_s", "commander_died_s", "first_t2_s"} <= FINDINGS_EXCLUDED


def test_percentile_direction_ties_and_edges():
    assert percentile(5.0, [1.0, 2.0, 3.0], 1) == 1.0
    assert percentile(5.0, [1.0, 2.0, 3.0], -1) == 0.0
    assert percentile(2.0, [1.0, 2.0, 3.0], 1) == 0.5          # beat one, tie one: (1 + 0.5) / 3
    assert percentile(2.0, [2.0, 2.0, 2.0], 1) == 0.5          # every peer equal to the user -> typical
    assert percentile(2.0, [2.0, 2.0, 2.0], -1) == 0.5
    assert percentile(5.0, [1.0, 2.0, 3.0], 0) == 1.0          # direction 0 treated as +1, like _rank
    assert percentile(0.0, [7.0], 1) == 0.0                    # a single peer is enough


def test_skewed_peers_typical_zero_is_not_a_deviation(tmp_path):
    """18 of 20 peers dealt 0 damage, two dealt a lot. The user's 0 is typical -- a tie
    with most -- which the old mean-based z scored clearly negative."""
    from barcoach.explore import LEAD_PCT_MARGIN

    store = Store(tmp_path / "t.db")
    base = {nm: None for nm in METRIC_NAMES}
    vals = [0.0] * 18 + [900.0, 1500.0]
    wide = {1: {300: dict(base, metal_produced=1000, damage_dealt=0.0)}}
    for t, v in enumerate(vals, start=2):
        wide[t] = {300: dict(base, metal_produced=1000, damage_dealt=v)}
    _seed(store, wide, {t: "FRONT" for t in wide}, {t: .5 for t in wide}, [(t, 100 + t, f"p{t}") for t in wide])
    r = benchmark_match(store, "g", user_id=101, cohort="all").row(300, "damage_dealt")
    assert r.n == 20 and r.median == 0.0
    assert r.pct == pytest.approx(0.45)                        # (0 beaten + 0.5 * 18 ties) / 20
    assert abs(r.pct - 0.5) < LEAD_PCT_MARGIN                  # never a leading deviation
    store.close()


def test_top_findings_skip_the_middle_and_break_ties_by_n(tmp_path):
    store = Store(tmp_path / "t.db")
    base = {nm: None for nm in METRIC_NAMES}
    # the user (team 1) vs 3 FRONT peers at 300 and 480; trade_ratio: worst at both checkpoints
    # (pct 0 twice -> the tie goes to the earlier checkpoint, n being equal);
    # units_lost: exactly in the middle at 300 (pct 0.5) and 480 -> no finding at all.
    def team(mp, tr, ul):
        return {300: dict(base, metal_produced=mp, trade_ratio=tr, units_lost=ul),
                480: dict(base, metal_produced=mp + 1000, trade_ratio=tr, units_lost=ul)}
    wide = {1: team(1000, 0.1, 5), 2: team(1000, 1.0, 4), 3: team(1000, 1.2, 5), 4: team(1000, 0.9, 6)}
    _seed(store, wide, {t: "FRONT" for t in wide}, {t: .5 for t in wide}, [(t, 100 + t, f"p{t}") for t in wide])
    f = top_findings(benchmark_match(store, "g", user_id=101))
    names = [x.name for x in f]
    assert "units_lost" not in names
    tr = next(x for x in f if x.name == "trade_ratio")
    assert tr.pct == 0.0 and tr.checkpoint_s == 300 and tr.median == pytest.approx(1.0) and tr.consistent is True
    store.close()


def test_pct_distance_rounds_so_opposite_sides_of_the_middle_compare_equal():
    # abs(2/3 - 0.5) and abs(1/3 - 0.5) are equal in real numbers but differ in
    # the last bit as floats -- pct_distance must treat them as tied.
    assert pct_distance(2 / 3) == pct_distance(1 / 3)
    assert pct_distance(0.8) == pct_distance(0.2)
    assert pct_distance(0.5) == 0.0
    assert pct_distance(0.0) == pct_distance(1.0) == 0.5


def test_top_findings_tie_break_ignores_float_noise_across_the_middle(tmp_path):
    """abs(pct - 0.5) differs in its last float bit depending on which side of
    0.5 the pct falls on, even when the true distance is identical (here 1/6
    both times) -- without pct_distance's rounding this broke the declared
    "ties go to n, then the earlier checkpoint" order."""
    store = Store(tmp_path / "t.db")
    base = {nm: None for nm in METRIC_NAMES}
    def team(mp, tr300, tr480):
        return {300: dict(base, metal_produced=mp, trade_ratio=tr300),
                480: dict(base, metal_produced=mp + 1000, trade_ratio=tr480)}
    # peers' trade_ratio is 1.0/2.0/3.0 at both checkpoints; the user goes from pct 2/3
    # at 300 down to pct 1/3 at 480 -- equal true distance, equal n (3 peers).
    wide = {1: team(1000, 2.5, 1.5), 2: team(1000, 1.0, 1.0), 3: team(1000, 2.0, 2.0), 4: team(1000, 3.0, 3.0)}
    _seed(store, wide, {t: "FRONT" for t in wide}, {t: .5 for t in wide}, [(t, 100 + t, f"p{t}") for t in wide])
    tr = next(x for x in top_findings(benchmark_match(store, "g", user_id=101)) if x.name == "trade_ratio")
    assert tr.n == 3 and tr.checkpoint_s == 300     # equal distance, equal n -> earlier checkpoint wins


def test_top_findings_larger_n_wins_a_true_tie_over_checkpoint_order(tmp_path):
    """Both rows sit at pct 0 / pct 1 -- an exact, float-noise-free tie in
    distance from the middle -- so this isolates the n tie-break: the larger
    cohort (5 peers, at the later checkpoint) must still win over the smaller
    one (4 peers, earlier), proving checkpoint order is only the last resort."""
    store = Store(tmp_path / "t.db")
    base = {nm: None for nm in METRIC_NAMES}
    def team(mp, dmg300, dmg480):
        return {300: dict(base, metal_produced=mp, damage_dealt=dmg300),
                480: dict(base, metal_produced=mp + 1000, damage_dealt=dmg480)}
    wide = {
        1: team(1000, 5.0, 100.0),   # the user: worst of 4 peers at 300, best of 5 peers at 480
        2: team(1000, 10.0, 10.0), 3: team(1000, 20.0, 20.0), 4: team(1000, 30.0, 30.0), 5: team(1000, 40.0, 40.0),
        6: team(1000, None, 50.0),   # damage_dealt unobserved at 300 only -> n is 4 there, 5 at 480
    }
    _seed(store, wide, {t: "FRONT" for t in wide}, {t: .5 for t in wide}, [(t, 100 + t, f"p{t}") for t in wide])
    dd = next(x for x in top_findings(benchmark_match(store, "g", user_id=101)) if x.name == "damage_dealt")
    assert dd.pct == pytest.approx(1.0) and dd.n == 5 and dd.checkpoint_s == 480


def test_top_findings_output_order_prefers_larger_n_over_name(tmp_path):
    """Two different metrics both sit at the extreme (pct 1.0, distance 0.5
    from the middle) -- an exact tie in distance -- so the output order must
    fall back to n descending before name. `units_lost` has every peer's
    value (n=4) while `trade_ratio` is missing one peer's value (n=3), yet
    'units_lost' sorts after 'trade_ratio' alphabetically -- dropping the
    `-f.n` term from the output sort would let the alphabetically-earlier
    'trade_ratio' lead despite its smaller n."""
    store = Store(tmp_path / "t.db")
    base = {nm: None for nm in METRIC_NAMES}
    wide = {
        1: {300: dict(base, metal_produced=1000, units_lost=1, trade_ratio=10.0)},    # the user: best of both
        2: {300: dict(base, metal_produced=1000, units_lost=5, trade_ratio=5.0)},
        3: {300: dict(base, metal_produced=1000, units_lost=6, trade_ratio=4.0)},
        4: {300: dict(base, metal_produced=1000, units_lost=7, trade_ratio=None)},     # trade_ratio unobserved -> n=3
        5: {300: dict(base, metal_produced=1000, units_lost=8, trade_ratio=3.0)},
    }
    _seed(store, wide, {t: "FRONT" for t in wide}, {t: .5 for t in wide}, [(t, 100 + t, f"p{t}") for t in wide])
    f = top_findings(benchmark_match(store, "g", user_id=101))
    ul = next(x for x in f if x.name == "units_lost")
    tr = next(x for x in f if x.name == "trade_ratio")
    assert ul.pct == pytest.approx(1.0) and ul.n == 4
    assert tr.pct == pytest.approx(1.0) and tr.n == 3
    assert f.index(ul) < f.index(tr)   # larger n leads despite sorting later by name


def test_top_findings_consistent_ignores_the_middle_row(tmp_path):
    """A pct == 0.5 row counts for neither side of `consistent`: two below-middle
    rows plus a middle row is still consistent, but one below and one above
    (plus a middle row) is not, regardless of which of the two extreme rows is
    picked as `best`."""
    def _bench(tr300, tr480, tr720, suffix):
        store = Store(tmp_path / f"t{suffix}.db")
        base = {nm: None for nm in METRIC_NAMES}
        wide = {
            1: {300: dict(base, metal_produced=1000, trade_ratio=tr300),
                480: dict(base, metal_produced=2000, trade_ratio=tr480),
                720: dict(base, metal_produced=3000, trade_ratio=tr720)},
            2: {300: dict(base, metal_produced=1000, trade_ratio=1.0),
                480: dict(base, metal_produced=2000, trade_ratio=2.0),
                720: dict(base, metal_produced=3000, trade_ratio=1.0)},
            3: {300: dict(base, metal_produced=1000, trade_ratio=2.0),
                480: dict(base, metal_produced=2000, trade_ratio=2.0),
                720: dict(base, metal_produced=3000, trade_ratio=2.0)},
            4: {300: dict(base, metal_produced=1000, trade_ratio=3.0),
                480: dict(base, metal_produced=2000, trade_ratio=2.0),
                720: dict(base, metal_produced=3000, trade_ratio=3.0)},
        }
        _seed(store, wide, {t: "FRONT" for t in wide}, {t: .5 for t in wide}, [(t, 100 + t, f"p{t}") for t in wide])
        b = benchmark_match(store, "g", user_id=101)
        store.close()
        return b

    # below (pct 0 @300), middle (pct 0.5 @480, tied with all three peers), below (pct 0 @720)
    b = _bench(0.5, 2.0, 0.5, 1)
    tr = next(x for x in top_findings(b) if x.name == "trade_ratio")
    assert tr.consistent is True

    # below (pct 0 @300), middle (pct 0.5 @480), above (pct 1.0 @720)
    b = _bench(0.5, 2.0, 3.5, 2)
    tr = next(x for x in top_findings(b) if x.name == "trade_ratio")
    assert tr.consistent is False

    # above (pct 1.0 @300), middle (pct 0.5 @480), below (pct 0.0 @720) -- an
    # equal-distance tie between the two extremes, so the best row is @300
    # (earlier checkpoint wins the tie); it's above while @720 is below, so
    # the metric is not consistent.
    b = _bench(3.5, 2.0, 0.5, 3)
    tr300, tr480, tr720 = (b.row(cp, "trade_ratio") for cp in (300, 480, 720))
    assert tr300.pct == pytest.approx(1.0) and tr480.pct == pytest.approx(0.5) and tr720.pct == pytest.approx(0.0)
    tr = next(x for x in top_findings(b) if x.name == "trade_ratio")
    assert tr.checkpoint_s == 300
    assert tr.consistent is False


# -- synthetic store -----------------------------------------------------------

def _seed(store: Store, wide: dict, roles: dict, shares: dict, players: list[tuple[int, int, str]], game_id="g", *, spots: dict[int, str] | None = None, map_name: str = "M", version: int = 1):
    """wide: {team: {cp: {name: value}}}; players: (team_id, user_id, name); spots: {team: startSpotLabel}."""
    from barcoach.metrics import MetricRow

    m = {
        "id": game_id, "map": map_name, "gamemode": 3, "startTime": "2026-01-01T00:00:00Z",
        "durationMs": 1, "engine": "e", "gameVersion": "v", "averageOS": 30.0,
        "players": [{"teamID": t, "userID": u, "name": nm, "allyTeamID": t % 2, "skill": 30.0, "skillUncertainty": 1.0} for t, u, nm in players],
        "allyTeams": [{"allyTeamID": 0, "won": True}, {"allyTeamID": 1, "won": False}],
    }
    if spots:
        m["teams"] = [{"teamID": t, "startSpot": f"P{t}", "startSpotLabel": lbl} for t, lbl in spots.items()]
    store.upsert_match(m, events_available=True)
    store.upsert_players(m)
    rows = [MetricRow(t, cp, nm, v) for t, cps in wide.items() for cp, names in cps.items() for nm, v in names.items()]
    store.replace_match_metrics(game_id, rows, roles=roles, shares=shares, version=version, computed_at="t")


@pytest.fixture
def synthetic(tmp_path):
    store = Store(tmp_path / "t.db")
    base = {nm: None for nm in METRIC_NAMES}
    def row(**kw):
        d = dict(base); d.update(kw); return d
    wide = {
        1: {300: row(metal_produced=1000, trade_ratio=0.5, units_lost=10)},   # the user, FRONT
        2: {300: row(metal_produced=1200, trade_ratio=1.0, units_lost=6)},    # FRONT peer
        3: {300: row(metal_produced=1100, trade_ratio=2.0, units_lost=4)},    # FRONT peer
        4: {300: row(metal_produced=900, trade_ratio=1.5, units_lost=5)},     # FRONT peer
        5: {300: row(metal_produced=1, trade_ratio=9.0, units_lost=0)},       # FRONT but AFK (below floor)
        6: {300: row(metal_produced=3000, trade_ratio=None, units_lost=2)},   # ECO
    }
    roles = {1: "FRONT", 2: "FRONT", 3: "FRONT", 4: "FRONT", 5: "FRONT", 6: "ECO"}
    shares = {t: 0.5 for t in roles}
    players = [(t, 100 + t, f"p{t}") for t in roles]
    _seed(store, wide, roles, shares, players)
    yield store
    store.close()


def test_role_cohort_excludes_me_and_degenerate_teams(synthetic):
    b = benchmark_match(synthetic, "g", user_id=101, cohort="role")
    assert isinstance(b, MatchBenchmark)
    assert b.my_team == 1 and b.my_role == "FRONT" and b.cohort == "role"
    r = b.row(300, "trade_ratio")
    assert r.n == 3                               # teams 2,3,4; team 5 (AFK) excluded; team 6 not FRONT
    assert r.median == pytest.approx(1.5)
    assert r.rank == 4                            # all three peers have a better (higher) trade_ratio
    assert r.direction == 1 and r.pct == 0.0


def test_all_cohort_includes_other_roles(synthetic):
    b = benchmark_match(synthetic, "g", user_id=101, cohort="all")
    r = b.row(300, "units_lost")
    assert r.n == 4                               # teams 2,3,4,6 (team 5 AFK excluded)
    assert r.direction == -1
    assert r.rank == 5                            # the user lost the most
    assert r.pct == 0.0


def test_none_peer_values_are_skipped(synthetic):
    b = benchmark_match(synthetic, "g", user_id=101, cohort="all")
    r = b.row(300, "trade_ratio")
    assert r.n == 3                               # team 6 has None trade_ratio


def test_unobservable_checkpoint_rows_are_null(synthetic):
    b = benchmark_match(synthetic, "g", user_id=101, cohort="role")
    r = b.row(480, "metal_produced")             # no 480 rows seeded at all
    assert r.my_value is None and r.pct is None and r.rank is None and r.n == 0
    assert r.degenerate is False                 # unobservable, not degenerate -- the user has no row to be degenerate


def test_degenerate_me_is_flagged(tmp_path):
    store = Store(tmp_path / "t.db")
    base = {nm: None for nm in METRIC_NAMES}
    wide = {1: {300: dict(base, metal_produced=10, trade_ratio=1.0)},
            2: {300: dict(base, metal_produced=1000, trade_ratio=1.0)},
            3: {300: dict(base, metal_produced=1000, trade_ratio=2.0)}}
    _seed(store, wide, {1: "FRONT", 2: "FRONT", 3: "FRONT"}, {1: .5, 2: .5, 3: .5}, [(1, 101, "a"), (2, 102, "b"), (3, 103, "c")])
    b = benchmark_match(store, "g", user_id=101, cohort="role")
    r = b.row(300, "trade_ratio")
    assert r.degenerate is True and r.pct is None
    store.close()


def test_all_none_row_is_not_degenerate(tmp_path):
    """compute() writes an all-None row (every METRIC_NAMES value None, including
    metal_produced) for a checkpoint a team never reached -- that's unobservable,
    not degenerate (AFK/dead), and must not be flagged degenerate."""
    store = Store(tmp_path / "t.db")
    base = {nm: None for nm in METRIC_NAMES}
    wide = {
        1: {300: dict(base, metal_produced=1000, trade_ratio=1.0), 480: dict(base)},   # the user: all-None row at 480
        2: {300: dict(base, metal_produced=1000, trade_ratio=1.0), 480: dict(base, metal_produced=2000, trade_ratio=1.0)},
        3: {300: dict(base, metal_produced=1000, trade_ratio=1.0), 480: dict(base, metal_produced=2000, trade_ratio=1.0)},
    }
    roles = {t: "FRONT" for t in wide}
    _seed(store, wide, roles, {t: .5 for t in wide}, [(t, 100 + t, f"p{t}") for t in wide])
    b = benchmark_match(store, "g", user_id=101, cohort="role")
    r = b.row(480, "metal_produced")
    assert r.my_value is None and r.pct is None and r.degenerate is False
    store.close()


def test_role_cohort_raises_when_my_role_is_none(tmp_path):
    store = Store(tmp_path / "t.db")
    base = {nm: None for nm in METRIC_NAMES}
    wide = {1: {300: dict(base, metal_produced=1000)},
            2: {300: dict(base, metal_produced=1000)},
            3: {300: dict(base, metal_produced=1000)}}
    _seed(store, wide, {1: None, 2: "FRONT", 3: "FRONT"}, {1: None, 2: .5, 3: .5},
          [(1, 101, "a"), (2, 102, "b"), (3, 103, "c")])
    with pytest.raises(LookupError, match="no role"):
        benchmark_match(store, "g", user_id=101, cohort="role")
    b = benchmark_match(store, "g", user_id=101, cohort="all")
    assert b.my_role is None and b.cohort == "all"
    store.close()


def test_unknown_user_or_match_raise(synthetic):
    with pytest.raises(LookupError, match="not in match"):
        benchmark_match(synthetic, "g", user_id=999)
    with pytest.raises(LookupError, match="no metrics"):
        benchmark_match(synthetic, "nope", user_id=101)


def test_top_findings_rank_by_pct_distance_and_dedupe_per_metric(tmp_path):
    store = Store(tmp_path / "t.db")
    base = {nm: None for nm in METRIC_NAMES}
    def team(mp, tr, ul, dd):
        # metal_produced must grow >= MIN_METAL_PRODUCED between checkpoints, or the
        # window-based degenerate check would exclude everyone at 480.
        return {
            300: dict(base, metal_produced=mp, trade_ratio=tr, units_lost=ul, damage_dealt=dd),
            480: dict(base, metal_produced=mp + 1000, trade_ratio=tr, units_lost=ul, damage_dealt=dd),
        }
    wide = {1: team(1000, 0.2, 20, 100), 2: team(1000, 1.0, 5, 500), 3: team(1000, 1.2, 6, 600), 4: team(1000, 0.9, 4, 550)}
    wide[1][480]["units_lost"] = 5      # at 8:00 the user's losses look normal -> not consistent
    roles = {t: "FRONT" for t in wide}
    _seed(store, wide, roles, {t: .5 for t in wide}, [(t, 100 + t, f"p{t}") for t in wide])
    b = benchmark_match(store, "g", user_id=101)
    f = top_findings(b, k=8)
    names = [x.name for x in f]
    assert len(names) == len(set(names))                  # one row per metric
    assert names[0] in ("trade_ratio", "damage_dealt", "units_lost")
    assert all(abs(f[i].pct - 0.5) >= abs(f[i + 1].pct - 0.5) for i in range(len(f) - 1))
    tr = next(x for x in f if x.name == "trade_ratio")
    assert tr.consistent is True                          # bad at both checkpoints
    ul = next(x for x in f if x.name == "units_lost")
    assert ul.consistent is False
    assert "first_t2_s" not in names and "first_t2_s" in FINDINGS_EXCLUDED
    assert "commander_died_s" not in names and "commander_died_s" in FINDINGS_EXCLUDED
    store.close()


def test_findings_require_n_at_least_3(tmp_path):
    store = Store(tmp_path / "t.db")
    base = {nm: None for nm in METRIC_NAMES}
    wide = {1: {300: dict(base, metal_produced=1000, trade_ratio=0.1)}, 2: {300: dict(base, metal_produced=1000, trade_ratio=2.0)}, 3: {300: dict(base, metal_produced=1000, trade_ratio=3.0)}}
    _seed(store, wide, {1: "FRONT", 2: "FRONT", 3: "FRONT"}, {1: .5, 2: .5, 3: .5}, [(1, 101, "a"), (2, 102, "b"), (3, 103, "c")])
    assert top_findings(benchmark_match(store, "g", user_id=101)) == []   # n == 2
    store.close()


def test_peer_dead_mid_game_is_excluded_at_later_checkpoints(tmp_path):
    """metal_produced is cumulative: a peer that dies mid-game keeps a flat
    total forever, so the floor must apply to the window since the previous
    checkpoint, not to the cumulative value itself."""
    store = Store(tmp_path / "t.db")
    base = {nm: None for nm in METRIC_NAMES}
    wide = {
        1: {720: dict(base, metal_produced=5000), 960: dict(base, metal_produced=6500)},   # the user
        2: {720: dict(base, metal_produced=6000), 960: dict(base, metal_produced=6000)},   # dies mid-game: no growth
        3: {720: dict(base, metal_produced=6000), 960: dict(base, metal_produced=7500)},
        4: {720: dict(base, metal_produced=6000), 960: dict(base, metal_produced=7200)},
    }
    roles = {t: "FRONT" for t in wide}
    _seed(store, wide, roles, {t: .5 for t in wide}, [(t, 100 + t, f"p{t}") for t in wide])
    b = benchmark_match(store, "g", user_id=101, cohort="role")
    assert b.row(720, "metal_produced").n == 3    # no prior checkpoint seeded -> whole cumulative value is the window
    assert b.row(960, "metal_produced").n == 2    # team 2's window is 6000-6000=0 -> excluded
    store.close()


def test_rank_direction_cases():
    assert _rank(5.0, [1.0, 2.0, 3.0], direction=1) == 1          # higher is better, the user is highest
    assert _rank(1.0, [1.0, 2.0, 3.0], direction=1) == 3          # tied-or-lower peers beat the user... two strictly higher
    assert _rank(5.0, [1.0, 2.0, 3.0], direction=-1) == 4         # lower is better, all three peers beat the user
    assert _rank(1.0, [1.0, 2.0, 3.0], direction=-1) == 1         # lower is better, the user is lowest
    assert _rank(5.0, [1.0, 2.0, 3.0], direction=0) == 1          # direction 0 -> larger is "better"
    assert _rank(None, [1.0, 2.0, 3.0], direction=1) is None      # the user's value unknown -> no rank
    assert _rank(5.0, [1.0, None, 9.0], direction=1) == 2         # None peers skipped, one (9.0) beats the user


# -- invented integration scenarios -----------------------------------------------------------------

@pytest.fixture
def real(tmp_path, fixture_raw):
    store = Store(tmp_path / "t.db")
    m = fixture_raw.read(FULL_MATCH, "match")
    store.upsert_match(m, events_available=True)
    store.upsert_players(m)
    compute_all(fixture_raw, store, game_ids=[FULL_MATCH], now=lambda: "t")
    yield store
    store.close()


def test_real_match_benchmark_for_me(real):
    b = benchmark_match(real, FULL_MATCH, user_id=MY_USER_ID)
    assert b.my_role == "FRONT" and b.my_team == 3
    assert b.won is False
    assert len(b.rows) == len(CHECKPOINTS_S) * len(METRIC_NAMES)
    r = b.row(480, "metal_produced")
    assert r.n == 4 and r.my_value is not None and r.pct is not None and 1 <= r.rank <= 5
    f = top_findings(b)
    assert 1 <= len(f) <= 8
    assert all(x.n >= 3 and x.pct is not None for x in f)


@pytest.fixture
def short_real(tmp_path, fixture_raw):
    store = Store(tmp_path / "t.db")
    m = fixture_raw.read(SHORT_MATCH, "match")
    store.upsert_match(m, events_available=True)
    store.upsert_players(m)
    compute_all(fixture_raw, store, game_ids=[SHORT_MATCH], now=lambda: "t")
    yield store
    store.close()


def test_short_match_unobservable_checkpoints_are_not_degenerate(short_real):
    """SHORT_MATCH only reaches the 5:00 checkpoint; the other three checkpoints
    are unobservable (all-None rows written by compute) for every team, not
    degenerate -- the /analyze skill must not read this as "the user was AFK"."""
    b = benchmark_match(short_real, SHORT_MATCH, user_id=MY_USER_ID, cohort="all")
    assert not any(r.degenerate and r.my_value is None for r in b.rows)


def test_spot_cohort_spans_my_history_and_excludes_me(tmp_path):
    store = Store(tmp_path / "t.db")
    base = {nm: None for nm in METRIC_NAMES}
    def row(mp, tr):
        return {300: dict(base, metal_produced=mp, trade_ratio=tr)}
    _seed(store, {1: row(1000, 0.5), 2: row(1000, 1.0), 3: row(1000, 3.0)}, {1: "FRONT", 2: "FRONT", 3: "FRONT"}, {1: .5, 2: .5, 3: .5},
          [(1, 101, "me"), (2, 102, "b"), (3, 103, "c")], game_id="g1", spots={1: "Geo", 2: "Geo", 3: "Front"})
    _seed(store, {1: row(1000, 9.0), 2: row(1000, 2.0), 3: row(1000, 1.5)}, {1: "FRONT", 2: "FRONT", 3: "FRONT"}, {1: .5, 2: .5, 3: .5},
          [(1, 101, "me"), (2, 104, "d"), (3, 105, "e")], game_id="g2", spots={1: "geo", 2: "Geo", 3: "Geo"})
    _seed(store, {1: row(1000, 7.0)}, {1: "FRONT"}, {1: .5}, [(1, 106, "f")], game_id="g3", spots={1: "Geo"}, map_name="Other")
    b = benchmark_match(store, "g1", user_id=101, cohort="spot")
    assert b.cohort == "spot" and b.spot == "geo" and b.my_team == 1
    assert b.peers == ["g1:2", "g2:2", "g2:3"] and b.peer_count == 3     # the user's g2 row and the other map are out
    r = b.row(300, "trade_ratio")
    assert r.n == 3 and r.median == pytest.approx(1.5) and r.rank == 4 and r.pct == 0.0
    with pytest.raises(LookupError, match="no other"):
        benchmark_match(store, "g1", user_id=103, cohort="spot")          # only front on this map
    store.close()


def test_spot_cohort_keeps_only_the_requested_metrics_version(tmp_path):
    store = Store(tmp_path / "t.db")
    base = {nm: None for nm in METRIC_NAMES}
    def row(tr):
        return {300: dict(base, metal_produced=1000, trade_ratio=tr)}
    roles, shares = {1: "FRONT", 2: "FRONT"}, {1: .5, 2: .5}
    _seed(store, {1: row(0.5), 2: row(1.0)}, roles, shares, [(1, 101, "me"), (2, 102, "b")],
          game_id="g1", spots={1: "Geo", 2: "Geo"}, version=2)
    _seed(store, {1: row(9.0), 2: row(2.0)}, roles, shares, [(1, 103, "c"), (2, 104, "d")],
          game_id="g2", spots={1: "Geo", 2: "Geo"}, version=1)
    assert benchmark_match(store, "g1", user_id=101, cohort="spot").peers == ["g1:2", "g2:1", "g2:2"]
    assert benchmark_match(store, "g1", user_id=101, cohort="spot", version=2).peers == ["g1:2"]
    with pytest.raises(LookupError, match="current is v4"):
        benchmark_match(store, "g1", user_id=101, cohort="spot", version=4)
    store.close()


def test_spot_cohort_raises_on_game_id_prefix_collision(tmp_path):
    store = Store(tmp_path / "t.db")
    base = {nm: None for nm in METRIC_NAMES}
    def row(mp, tr):
        return {300: dict(base, metal_produced=mp, trade_ratio=tr)}
    _seed(store, {1: row(1000, 0.5)}, {1: "FRONT"}, {1: .5}, [(1, 101, "me")], game_id="g1", spots={1: "Geo"})
    _seed(store, {1: row(1000, 1.0)}, {1: "FRONT"}, {1: .5}, [(1, 102, "b")], game_id="abcdefgh1", spots={1: "Geo"})
    _seed(store, {1: row(1000, 2.0)}, {1: "FRONT"}, {1: .5}, [(1, 103, "c")], game_id="abcdefgh2", spots={1: "Geo"})
    with pytest.raises(RuntimeError, match="prefix collision"):
        benchmark_match(store, "g1", user_id=101, cohort="spot")
    store.close()


def test_spot_cohort_requires_a_position_label(synthetic):
    with pytest.raises(LookupError, match="no position"):
        benchmark_match(synthetic, "g", user_id=101, cohort="spot")


def test_in_match_peers_are_string_team_ids_sorted_numerically(synthetic):
    b = benchmark_match(synthetic, "g", user_id=101, cohort="all")
    assert b.peers == ["2", "3", "4", "5", "6"]


def test_real_geo_match_spot_cohort(tmp_path, fixture_raw):
    from barcoach.importraw import import_raw
    from tests.conftest import GEO_MATCH

    store = Store(tmp_path / "t.db")
    import_raw(fixture_raw, store)
    compute_all(fixture_raw, store, game_ids=fixture_raw.game_ids(), now=lambda: "t")
    b = benchmark_match(store, GEO_MATCH, user_id=MY_USER_ID, cohort="spot")
    assert b.spot == "geo" and b.my_team == 12 and b.my_role == "ECO"
    assert b.peer_count == 5           # one opposing Geo here, two in each other invented match
    r = b.row(480, "metal_produced")
    assert r.n >= 3 and r.rank == 1    # best Geo economy at 8:00 in this small history
    store.close()


def test_pct100_is_shared_half_up_and_keeps_0_and_100_for_extremes():
    from barcoach.benchmark import pct100

    assert [pct100(p) for p in (0.0, 1.0, 0.125, 0.5)] == [0, 100, 13, 50]   # half-up, not banker's 12
    assert pct100(0.004) == 1 and pct100(0.996) == 99   # 0 and 100 are reserved for truly last / first
    assert pct100(0.145) == 15                          # 0.145 * 100 is 14.499999999999998 in floats


def test_selected_match_must_be_at_the_requested_metrics_version(tmp_path):
    store = Store(tmp_path / "t.db")
    base = {nm: None for nm in METRIC_NAMES}
    row = {300: dict(base, metal_produced=1000, trade_ratio=1.0)}
    _seed(store, {1: row, 2: row}, {1: "FRONT", 2: "FRONT"}, {1: .5, 2: .5},
          [(1, 101, "me"), (2, 102, "b")], game_id="g1", spots={1: "Geo", 2: "Geo"}, version=1)
    assert benchmark_match(store, "g1", user_id=101, cohort="all", version=1).cohort == "all"
    with pytest.raises(LookupError, match="computed at metrics v1, current is v2 -- run compute"):
        benchmark_match(store, "g1", user_id=101, cohort="all", version=2)
    assert benchmark_match(store, "g1", user_id=101, cohort="all").cohort == "all"   # no version asked
    store.close()
