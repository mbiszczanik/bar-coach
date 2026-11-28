from __future__ import annotations

import statistics

import pytest

from barcoach.benchmark import percentile
from barcoach.stats import bh_qvalues, mann_whitney
from barcoach.trends import MIN_PEERS_TEST, Cell, score_cells

INCOME = Cell(300, "metal_income_rate", 1, 0.7)


def _r(v, mp=1000.0, metric="metal_income_rate", **extra):
    return {300: {metric: v, "metal_produced": mp, **extra}}


PEERS = {k: _r(50.0) for k in range(MIN_PEERS_TEST)}


@pytest.mark.parametrize("peers,x,direction,pct", [
    ([1.0, 2.0, 3.0, 4.0], 3.0, 1, 0.625),     # beats 2, ties 1 -> (2 + 0.5) / 4
    ([1.0, 2.0, 3.0, 4.0], 3.0, -1, 0.375),    # lower is better: beats only 4.0
    ([0.0, 0.0, 0.0, 5.0], 0.0, 1, 0.375),     # three ties count half
    ([1.0, 2.0, 3.0], 4.0, 1, 1.0),
    ([1.0, 2.0, 3.0], 0.0, -1, 1.0),
])
def test_percentile_in_the_metric_direction(peers, x, direction, pct):
    assert percentile(x, peers, direction) == pytest.approx(pct)


def test_recurring_weakness_and_strength():
    weak = score_cells([_r(40.0)] * 12, PEERS, [INCOME])[0]
    assert (weak.worse, weak.better, weak.ties, weak.n, weak.verdict) == (12, 0, 0, 12, "weakness")
    assert weak.p == pytest.approx(mann_whitney([40.0] * 12, [50.0] * MIN_PEERS_TEST)[1])
    assert weak.q == pytest.approx(weak.p)                                  # the only tested cell
    assert weak.pct == pytest.approx(0.0) and weak.concordance == 0.7
    strong = score_cells([_r(60.0)] * 12, PEERS, [INCOME])[0]
    assert (strong.worse, strong.better, strong.verdict, strong.pct) == (0, 12, "strength", 1.0)


def test_ties_at_a_mass_point_are_a_weakness_not_a_strength():
    """Supreme Isthmus / geo, metal_killed at 8:00: about half the peers have killed
    nothing by then, so the median is 0. the user is at 0 in 28 of 38 matches and above it
    in 10. The sign test dropped the 28 ties and called it a strength (10/10); in
    fact the user gets a kill less often than a typical Geo player."""
    peers = {k: _r(0.0) for k in range(101)} | {k: _r(100.0) for k in range(101, 200)}
    mine = [_r(0.0)] * 28 + [_r(100.0)] * 10
    c = score_cells(mine, peers, [INCOME])[0]
    assert (c.worse, c.better, c.ties, c.n) == (0, 10, 28, 38)
    assert c.pct == pytest.approx(0.3840789473684211)     # (28 * 50.5 + 10 * 150.5) / 200 / 38
    assert c.p == pytest.approx(0.008690170996094182)
    assert c.verdict == "weakness"


def test_always_at_a_skewed_median_is_not_significant():
    # most peers at 0, a few huge values; the user is always at 0: below half the comparisons, not significant
    peers = {k: _r(0.0) for k in range(16)} | {16: _r(500.0), 17: _r(500.0), 18: _r(900.0), 19: _r(900.0)}
    c = score_cells([_r(0.0)] * 12, peers, [INCOME])[0]
    assert (c.worse, c.better, c.ties, c.n) == (0, 0, 12, 12)          # ties count: the cell is tested
    assert c.pct == pytest.approx(0.4)                                  # (0 beaten + 16 ties / 2) / 20
    assert c.p == pytest.approx(0.10385437135660593) and c.verdict == "no_pattern"


def test_too_few_peers_to_test():
    few = {k: _r(50.0) for k in range(MIN_PEERS_TEST - 1)}
    c = score_cells([_r(40.0)] * 12, few, [INCOME])[0]
    assert (c.worse, c.n, c.pct) == (12, 12, 0.0)                       # still described
    assert (c.p, c.q, c.verdict) == (None, None, "insufficient")
    assert score_cells([_r(40.0)] * 12, PEERS, [INCOME])[0].verdict == "weakness"   # one more peer: tested


def test_no_pattern_and_insufficient():
    peers = {k: _r(50.0, metal_spent=50.0) for k in range(MIN_PEERS_TEST)}
    mine = [_r(40.0, metal_spent=45.0 if i < 5 else None) for i in range(6)] + [_r(60.0)] * 6
    spent = Cell(300, "metal_spent", 1, 0.6)
    income, sp = score_cells(mine, peers, [INCOME, spent])
    assert (income.worse, income.better, income.pct, income.verdict) == (6, 6, 0.5, "no_pattern")
    assert income.p == pytest.approx(1.0) and income.q == pytest.approx(1.0)
    assert (sp.worse, sp.n, sp.verdict, sp.p, sp.q) == (5, 5, "insufficient", None, None)


def test_lower_is_better_metric():
    idle = Cell(300, "idle_army_share", -1, 0.66)
    peers = {k: _r(0.5, metric="idle_army_share") for k in range(MIN_PEERS_TEST)}
    bad = score_cells([_r(0.8, metric="idle_army_share")] * 12, peers, [idle])[0]
    assert (bad.worse, bad.better, bad.verdict, bad.pct) == (12, 0, "weakness", 0.0)
    good = score_cells([_r(0.2, metric="idle_army_share")] * 12, peers, [idle])[0]
    assert (good.worse, good.better, good.verdict, good.pct) == (0, 12, "strength", 1.0)


def test_degenerate_null_and_too_few_peers_are_skipped():
    peers = {k: _r(50.0) for k in range(MIN_PEERS_TEST)}
    peers["dead"] = _r(0.0, mp=100.0)                                   # degenerate peer: must not count
    peers.update({f"s{k}": _r(50.0, metal_spent=5.0) for k in range(2)})  # only 2 peers have metal_spent
    mine = [_r(40.0, metal_spent=9.0)] * 10 + [_r(10.0, mp=100.0), _r(None)]
    income, spent = score_cells(mine, peers, [INCOME, Cell(300, "metal_spent", 1, None)])
    assert (income.worse, income.better, income.ties, income.n, income.verdict) == (10, 0, 0, 10, "weakness")
    assert income.pct == pytest.approx(0.0)                             # the dead peer's 0.0 would make it 1/23
    assert (spent.worse, spent.better, spent.ties, spent.pct, spent.verdict) == (0, 0, 0, None, "insufficient")


def test_min_matches_is_a_parameter():
    assert score_cells([_r(40.0)] * 4, PEERS, [INCOME])[0].verdict == "insufficient"
    c = score_cells([_r(40.0)] * 4, PEERS, [INCOME], min_matches=4)[0]
    assert (c.n, c.verdict) == (4, "weakness")
    assert c.p == pytest.approx(mann_whitney([40.0] * 4, [50.0] * MIN_PEERS_TEST)[1])


def test_pct_is_the_mean_of_my_percentiles():
    vals = [0.0] * 8 + [5.0, 5.0, 7.0, 9.0, 12.0, 12.0, 20.0, 30.0, 31.0, 40.0, 41.0, 60.0]   # 20 peers
    peers = {k: _r(v) for k, v in enumerate(vals)}
    xs = [0.0, 0.0, 5.0, 12.0, 13.0, 60.0, 61.0, 0.0, 9.0, 30.0]
    for direction in (1, -1):
        c = score_cells([_r(x) for x in xs], peers, [Cell(300, "metal_income_rate", direction, None)])[0]
        assert c.pct == pytest.approx(statistics.fmean(percentile(x, sorted(vals), direction) for x in xs))


def test_bh_over_tested_cells_only():
    def row(m1, m2, m3):
        return {300: {"m1": m1, "m2": m2, "m3": m3, "metal_produced": 1000.0}}

    peers = {k: row(50.0, 50.0, 50.0) for k in range(MIN_PEERS_TEST)}
    # cell 1: 12/12 worse. cell 2: 10 worse / 2 better. cell 3: only 6 of 12 rows have a value -> untested.
    mine = [row(40.0, 40.0 if i < 10 else 60.0, 60.0 if i < 6 else None) for i in range(12)]
    c1, c2, c3 = Cell(300, "m1", 1, None), Cell(300, "m2", 1, None), Cell(300, "m3", 1, None)
    r1, r2, r3 = score_cells(mine, peers, [c1, c2, c3])

    assert (r1.worse, r1.better, r1.n) == (12, 0, 12)
    assert (r2.worse, r2.better, r2.n) == (10, 2, 12)
    assert (r3.worse, r3.better, r3.n, r3.pct) == (0, 6, 6, 1.0)       # n < MIN_MATCHES -> untested, still described
    assert r3.p is None and r3.q is None

    peer_vals = [50.0] * MIN_PEERS_TEST
    p1 = mann_whitney([40.0] * 12, peer_vals)[1]
    p2 = mann_whitney([40.0] * 10 + [60.0] * 2, peer_vals)[1]
    q1, q2 = bh_qvalues([p1, p2])
    assert r1.p == pytest.approx(p1) and r1.q == pytest.approx(q1)
    assert r2.p == pytest.approx(p2) and r2.q == pytest.approx(q2)

    # If BH had wrongly run over all three cells (including the untested one),
    # the tested cells' q values would come out different from q1/q2 above.
    p3 = mann_whitney([60.0] * 6, peer_vals)[1]
    q_all = bh_qvalues([p1, p2, p3])
    assert not (q_all[0] == pytest.approx(q1) and q_all[1] == pytest.approx(q2))


def seed_trend_history(store, base, my_values, *, metric="metal_income_rate", peer_value=50.0, version=None,
                       signal_metric=None, peer_matches=10):
    """One match per value in `my_values`: the user (MY_USER_ID) on team 1 and one peer on team 2, both on Geo,
    start times 2031-09-01, -02, ... in order; `peer_matches` older matches without the user (2031-08-01, ...),
    two peers each, so the position has enough peers to test; every peer at `peer_value`. Plus a
    tracks_skill signal for (geo, 300, signal_metric or metric). `signal_metric=False` writes no signal at all."""
    from barcoach.compute import METRICS_VERSION
    from barcoach.explore import Signal
    from barcoach.metrics import MetricRow
    from tests.conftest import MY_USER_ID

    version = METRICS_VERSION if version is None else version

    def seed(gid, start, users, values):
        m = dict(base, id=gid, startTime=start,
                 players=[dict(base["players"][0], teamID=t, userID=u, allyTeamID=t - 1)
                          for t, u in zip((1, 2), users)],
                 teams=[{"teamID": t, "startSpot": f"P{t}", "startSpotLabel": "Geo"} for t in (1, 2)],
                 allyTeams=[{"allyTeamID": 0, "won": True}, {"allyTeamID": 1, "won": False}])
        store.upsert_match(m, events_available=True)
        store.upsert_players(m)
        rows = [MetricRow(t, 300, n, x) for t, val in zip((1, 2), values)
                for n, x in (("metal_produced", 1000.0), (metric, val))]
        store.replace_match_metrics(gid, rows, roles={}, shares={}, version=version, computed_at="t")

    for i, v in enumerate(my_values):
        seed(f"t{i:02d}", f"2031-09-{i + 1:02d}T18:00:00Z", (MY_USER_ID, 900 + i), (v, peer_value))
    for i in range(peer_matches):
        seed(f"p{i:02d}", f"2031-08-{i + 1:02d}T18:00:00Z", (700 + 2 * i, 701 + 2 * i), (peer_value, peer_value))
    if signal_metric is not False:
        store.replace_metric_signals(
            None, [Signal(base["map"], "geo", 300, signal_metric or metric, 40, 0.7, 0.55, 0.82, 0.01, 0.04, 40,
                          0.6, 0.2, 1, "tracks_skill")],
            version=version, computed_at="2031-09-25T00:00:00Z")


def test_position_trend_reads_the_window_and_scores_it(tmp_path, user_matches):
    from barcoach.compute import METRICS_VERSION
    from barcoach.store import Store
    from barcoach.trends import run_trends
    from tests.conftest import MY_USER_ID

    base = user_matches[0]
    with Store(tmp_path / "t.db") as store:
        seed_trend_history(store, base, [40.0] * 12)
        (t,) = run_trends(store, MY_USER_ID, version=METRICS_VERSION)
        assert (t.map_name, t.spot, t.total_matches, t.window) == (base["map"], "geo", 12, 12)
        assert (t.first_start, t.last_start) == ("2031-09-01T18:00:00Z", "2031-09-12T18:00:00Z")
        assert t.signals_computed_at == "2031-09-25T00:00:00Z"
        (c,) = t.cells
        assert (c.checkpoint_s, c.metric, c.worse, c.n, c.verdict) == (300, "metal_income_rate", 12, 12, "weakness")
        assert c.pct == 0.0                                                # the user's rows leaking into the peers would tie and lift it
        (short,) = run_trends(store, MY_USER_ID, version=METRICS_VERSION, last=5)
        assert (short.window, short.first_start) == (5, "2031-09-08T18:00:00Z")
        assert short.cells[0].verdict == "insufficient"                    # 5 < MIN_MATCHES


def test_run_trends_filters_and_min_matches(tmp_path, user_matches):
    from barcoach.compute import METRICS_VERSION
    from barcoach.store import Store
    from barcoach.trends import run_trends
    from tests.conftest import MY_USER_ID

    base = user_matches[0]
    with Store(tmp_path / "t.db") as store:
        seed_trend_history(store, base, [40.0] * 9)
        assert run_trends(store, MY_USER_ID, version=METRICS_VERSION) == []                 # 9 < MIN_MATCHES
        assert len(run_trends(store, MY_USER_ID, version=METRICS_VERSION, min_matches=9)) == 1
        assert run_trends(store, MY_USER_ID, version=METRICS_VERSION, min_matches=9, spot="front") == []
        assert run_trends(store, MY_USER_ID, version=METRICS_VERSION, min_matches=9, map_name="No Such Map") == []


def test_unknown_metric_in_signals_is_schema_drift(tmp_path, user_matches):
    from barcoach.compute import METRICS_VERSION
    from barcoach.store import SchemaError, Store
    from barcoach.trends import run_trends
    from tests.conftest import MY_USER_ID

    with Store(tmp_path / "t.db") as store:
        seed_trend_history(store, user_matches[0], [40.0] * 12, signal_metric="not_a_metric")
        with pytest.raises(SchemaError):
            run_trends(store, MY_USER_ID, version=METRICS_VERSION)


def test_unknown_checkpoint_in_signals_is_schema_drift(tmp_path, user_matches):
    from barcoach.compute import METRICS_VERSION
    from barcoach.explore import Signal
    from barcoach.store import SchemaError, Store
    from barcoach.trends import run_trends
    from tests.conftest import MY_USER_ID

    base = user_matches[0]
    with Store(tmp_path / "t.db") as store:
        seed_trend_history(store, base, [40.0] * 12)
        # verdict "no_signal", not "tracks_skill": the schema check must cover
        # every metric_signal row on the position, not only the tested ones.
        store.replace_metric_signals(
            None, [Signal(base["map"], "geo", 400, "metal_income_rate", 40, 0.7, 0.55, 0.82, 0.01, 0.04, 40,
                          0.6, 0.2, 1, "no_signal")],
            version=METRICS_VERSION, computed_at="2031-09-25T00:00:00Z")
        with pytest.raises(SchemaError):
            run_trends(store, MY_USER_ID, version=METRICS_VERSION)


def test_position_without_validated_metrics_has_no_cells(tmp_path, user_matches):
    from barcoach.compute import METRICS_VERSION
    from barcoach.store import Store
    from barcoach.trends import render_model_section, render_trends, run_trends
    from tests.conftest import MY_USER_ID

    with Store(tmp_path / "t.db") as store:
        seed_trend_history(store, user_matches[0], [40.0] * 12, signal_metric=False)
        (t,) = run_trends(store, MY_USER_ID, version=METRICS_VERSION)
        assert (t.cells, t.signals_computed_at) == ([], None)
        assert "no validated metrics on this position" in render_trends([t])
        assert "No validated metrics on this position" in render_model_section(
            [t], generated_at="g", version=METRICS_VERSION)


def _trend():
    from barcoach.trends import PositionTrend, TrendCell

    return PositionTrend(
        "Supreme Isthmus v2.1", "geo", 41, 40, "2031-07-02T18:00:00Z", "2031-09-24T18:00:00Z", "2031-09-25T10:00:00Z",
        [TrendCell(480, "damage_dealt", 1, 20, 5, 0, 25, 0.31, 0.004, 0.004, "weakness", 0.59),
         TrendCell(300, "metal_spent", 1, 22, 8, 10, 40, 0.40, 0.002, 0.009, "weakness", 0.58),
         TrendCell(300, "energy_produced", 1, 3, 23, 0, 26, 0.78, 0.0001, 0.001, "strength", 0.57),
         TrendCell(720, "apm", 1, 10, 12, 0, 22, 0.52, 0.8, 0.9, "no_pattern", 0.6),
         TrendCell(960, "units_killed", 1, 2, 3, 0, 5, 0.4, None, None, "insufficient", 0.61)])


def test_render_trends_lists_weaknesses_then_strengths():
    from barcoach.trends import render_trends

    text = render_trends([_trend()])
    lines = text.splitlines()
    assert lines[0] == "Supreme Isthmus v2.1 / geo -- last 40 of 41 matches (2031-07-02 .. 2031-09-24)"
    assert "damage_dealt" in lines[1] and "w/b/t   20/5/0" in lines[1] and "avg pct  31" in lines[1]  # q 0.004 first
    assert "metal_spent" in lines[2] and "w/b/t  22/8/10" in lines[2]
    assert "energy_produced" in lines[3] and "w/b/t   3/23/0" in lines[3] and "avg pct  78" in lines[3]
    assert lines[-1] == "  not listed: 1 no pattern, 1 insufficient"
    assert "apm" not in text and "units_killed" not in text


def test_render_model_section_markdown():
    from barcoach.trends import render_model_section

    md = render_model_section([_trend()], generated_at="2031-09-26T09:00:00Z", version=4)
    assert "## Supreme Isthmus v2.1 / geo -- last 40 of 41 matches (2031-07-02 .. 2031-09-24)" in md
    assert "| metric | at | worse/better/ties | avg percentile | q | 4a skill |" in md
    assert "| damage_dealt | 8:00 | 20/5/0 | 31 | 0.004 | 59% |" in md
    assert "| metal_spent | 5:00 | 22/8/10 | 40 | 0.009 | 58% |" in md
    assert "| energy_produced | 5:00 | 3/23/0 | 78 | 0.001 | 57% |" in md
    assert md.index("Weaknesses (worse than a typical geo player -- avg percentile below 50):") < md.index(
        "Strengths (better than a typical geo player -- avg percentile above 50):")
    assert "Not listed: 1 no pattern, 1 insufficient." in md
    assert md.rstrip().endswith(
        "_Generated 2031-09-26T09:00:00Z by `trends` (metrics v4; 4a signals computed 2031-09-25T10:00:00Z)._")


def test_to_json_carries_every_cell_and_the_model_path():
    import json

    from barcoach.trends import to_json

    doc = json.loads(to_json([_trend()], player_model="state/player-model.md"))
    assert doc["player_model"] == "state/player-model.md"
    (pos,) = doc["positions"]
    assert (pos["map_name"], pos["spot"], pos["window"], len(pos["cells"])) == ("Supreme Isthmus v2.1", "geo", 40, 5)
    assert pos["cells"][0] == {"checkpoint_s": 480, "metric": "damage_dealt", "direction": 1, "worse": 20, "better": 5,
                               "ties": 0, "n": 25, "pct": 0.31, "p": 0.004, "q": 0.004, "verdict": "weakness",
                               "concordance": 0.59}


def test_checkpoint_window_degeneracy_and_missing_rows():
    def row(mp_prev, mp_cur, v):
        return {300: {"metal_produced": mp_prev}, 480: {"metal_produced": mp_cur, "metal_income_rate": v}}

    peers = {k: row(1000.0, 2000.0, 50.0) for k in range(MIN_PEERS_TEST)}
    peers["dead"] = row(1000.0, 1100.0, 0.0)     # 300->480 window = 100 < 500: degenerate, excluded

    mine = [row(1000.0, 2000.0, 40.0) for _ in range(10)] + [
        row(1000.0, 1100.0, 999.0),              # the user's own degenerate window: skipped despite an extreme value
        {},                                       # row missing entirely (Task 3 passes everyone.get(key, {}))
    ]
    cell = Cell(480, "metal_income_rate", 1, None)
    c = score_cells(mine, peers, [cell])[0]

    assert (c.worse, c.better, c.ties, c.n) == (10, 0, 0, 10)
    assert c.pct == pytest.approx(0.0)           # the dead peer's 0.0, if wrongly included, would give 1/21
    assert c.verdict == "weakness"


def test_odd_peer_count_ties_and_direction():
    peers = {k: _r(v) for k, v in enumerate([10.0, 20.0, 30.0, 40.0, 50.0])}   # median 30
    mine = [_r(30.0), _r(29.0), _r(29.0), _r(31.0)]
    pos, neg = Cell(300, "metal_income_rate", 1, None), Cell(300, "metal_income_rate", -1, None)
    r_pos, r_neg = score_cells(mine, peers, [pos, neg])
    # asymmetric user values (two 29s, one 31) so a direction bug (e.g. ignoring
    # direction) would not accidentally produce the same counts for both cells.
    assert (r_pos.worse, r_pos.better, r_pos.ties) == (2, 1, 1)             # 29,29 worse, 31 better, 30 tie
    assert (r_neg.worse, r_neg.better, r_neg.ties) == (1, 2, 1)             # 31 worse, 29,29 better, 30 tie


def test_player_model_is_created_with_markers_and_notes(tmp_path):
    from barcoach.trends import BEGIN, END, update_player_model

    path = tmp_path / "state" / "player-model.example.md"
    update_player_model(path, "SECTION v1")
    assert path.read_text(encoding="utf-8") == (
        "# Player model\n\n"
        "Generated by `trends` between the markers; everything else is mine.\n\n"
        f"{BEGIN}\nSECTION v1\n{END}\n\n"
        "## Notes\n"
    )


def test_player_model_without_markers_gets_them_appended(tmp_path):
    from barcoach.trends import BEGIN, END, update_player_model

    path = tmp_path / "player-model.md"
    path.write_bytes(b"# Mine\r\n\r\nmy notes\r\n")
    update_player_model(path, "S")
    assert path.read_bytes() == f"# Mine\r\n\r\nmy notes\r\n\n{BEGIN}\nS\n{END}\n".encode()


def test_player_model_update_replaces_only_between_markers(tmp_path):
    from barcoach.trends import BEGIN, END, update_player_model

    path = tmp_path / "player-model.md"
    before, after = "# Player model\r\n\r\nintro ąę\r\n\r\n", "\r\n\r\n## Notes\r\n\r\n### 2031-09-20\r\nfixing trade ratio\r\n"
    path.write_bytes(f"{before}{BEGIN}\nOLD\nOLD\n{END}{after}".encode())
    update_player_model(path, "NEW\n")
    assert path.read_bytes() == f"{before}{BEGIN}\nNEW\n{END}{after}".encode()


@pytest.mark.parametrize("body", [
    "{b}\nx\n",                     # begin without end
    "{b}\nx\n{e}\n{b}\ny\n{e}\n",   # two blocks
    "{e}\nx\n{b}\n",                # end before begin
    "{e}\nx\n",                     # end only
    "{b}\nx\n{b}\ny\n{e}\n",        # two begins, one end
])
def test_malformed_markers_raise_and_leave_the_file_alone(tmp_path, body):
    from barcoach.trends import BEGIN, END, PlayerModelError, update_player_model

    path = tmp_path / "player-model.md"
    original = body.format(b=BEGIN, e=END).encode()
    path.write_bytes(original)
    with pytest.raises(PlayerModelError):
        update_player_model(path, "NEW")
    assert path.read_bytes() == original


def test_update_player_model_is_idempotent_for_the_same_section(tmp_path):
    from barcoach.trends import BEGIN, END, update_player_model

    path = tmp_path / "player-model.md"
    path.write_bytes(b"# Mine\r\n\r\nmy notes\r\n")

    update_player_model(path, "S")
    after_first = path.read_bytes()
    assert after_first == b"# Mine\r\n\r\nmy notes\r\n\n" + f"{BEGIN}\nS\n{END}\n".encode()

    mtime_before = path.stat().st_mtime_ns
    update_player_model(path, "S")
    assert path.read_bytes() == after_first
    assert path.stat().st_mtime_ns == mtime_before


def test_marker_text_inside_a_sentence_is_not_a_marker_line(tmp_path):
    from barcoach.trends import BEGIN, END, update_player_model

    path = tmp_path / "player-model.md"
    before = f"# Player model\r\n\r\nsee `{BEGIN}` in the docs.\r\n\r\n"
    after = "\r\n\r\n## Notes\r\n"
    path.write_bytes(f"{before}{BEGIN}\nOLD\n{END}{after}".encode())
    update_player_model(path, "NEW")
    assert path.read_bytes() == f"{before}{BEGIN}\nNEW\n{END}{after}".encode()


def test_non_utf8_file_raises_and_leaves_file_alone(tmp_path):
    from barcoach.trends import PlayerModelError, update_player_model

    path = tmp_path / "player-model.md"
    original = b"caf\xe9\n"
    path.write_bytes(original)
    with pytest.raises(PlayerModelError, match="not UTF-8"):
        update_player_model(path, "NEW")
    assert path.read_bytes() == original


def test_section_line_equal_to_a_marker_raises_before_writing(tmp_path):
    from barcoach.trends import END, update_player_model

    path = tmp_path / "player-model.md"
    original = b"# Mine\n"
    path.write_bytes(original)
    with pytest.raises(ValueError, match="must not contain a marker line"):
        update_player_model(path, f"line one\n{END}\nline two")
    assert path.read_bytes() == original


def test_crlf_marker_lines_are_found_and_replaced(tmp_path):
    from barcoach.trends import BEGIN, END, update_player_model

    path = tmp_path / "player-model.md"
    before, after = "# Player model\r\n\r\n", "\r\n\r\n## Notes\r\n"
    original = f"{before}{BEGIN}\r\nOLD\r\n{END}\r\n{after}".encode()
    path.write_bytes(original)
    update_player_model(path, "NEW")
    assert path.read_bytes() == f"{before}{BEGIN}\nNEW\n{END}\r\n{after}".encode()


def test_marker_lines_with_surrounding_spaces_are_replaced_not_duplicated(tmp_path):
    from barcoach.trends import BEGIN, END, update_player_model

    path = tmp_path / "player-model.md"
    before, after = "# Player model\r\n\r\n", "\r\n\r\n## Notes\r\n"
    original = f"{before}  {BEGIN}  \r\nOLD\r\n{END}\t\r\n{after}".encode()
    path.write_bytes(original)
    update_player_model(path, "NEW")
    assert path.read_bytes() == f"{before}{BEGIN}\nNEW\n{END}\t\r\n{after}".encode()


def test_my_matches_outside_the_window_are_not_peers(tmp_path, user_matches):
    """Peers exclude every one of the user's matches on the position, not only the ones in the window."""
    from barcoach.compute import METRICS_VERSION
    from barcoach.store import Store
    from barcoach.trends import run_trends
    from tests.conftest import MY_USER_ID

    with Store(tmp_path / "t.db") as store:
        # two old user matches at 100, then ten at 60; every peer is at 50
        seed_trend_history(store, user_matches[0], [100.0] * 2 + [60.0] * 10)
        (t,) = run_trends(store, MY_USER_ID, version=METRICS_VERSION, last=10)
        (c,) = t.cells
        assert (t.window, c.better, c.n) == (10, 10, 10)
        assert c.pct == 1.0                   # below 1 if the user's two old 100s leaked into the peers


def test_tracked_template_takes_the_trends_block_and_keeps_notes(tmp_path):
    from pathlib import Path

    from barcoach.trends import BEGIN, END, update_player_model

    template = Path(__file__).resolve().parent.parent / "state" / "player-model.example.md"
    assert template.read_bytes() == f"# Player model\n\n{BEGIN}\n{END}\n\n## Notes\n".encode()
    path = tmp_path / "player-model.md"
    path.write_bytes(template.read_bytes())
    update_player_model(path, "SECTION")
    assert path.read_text(encoding="utf-8") == f"# Player model\n\n{BEGIN}\nSECTION\n{END}\n\n## Notes\n"
